"""Page content storage on local disk.

Each stored item (a blob) is the gzip of the exact bytes given, named by the SHA-256 of those
bytes. Storage is split by mode (owned, public) and then by organization, so identical content is
stored once per organization and mode, and never shared between organizations or between modes.

Layout under the content root, a folder that holds the marker file `.zoiquest-content-root`:

    {mode}/{organization}/blobs/ab/cd/{sha256}.gz        stored content
    {mode}/{organization}/tmp/{random}.part              being written; never read
    {mode}/{organization}/trash/{sha256}.{time}.gz       removed by a sweep, kept for the grace period
    {mode}/{organization}/quarantine/{sha256}.{time}.gz  failed its check; kept for inspection
    .removed/{mode}.{organization}.{time}/               an organization that no longer exists,
                                                         set aside before deletion
    .zoiquest-installation                               the database this folder belongs to

Write order. put() writes to tmp/, flushes to disk, reads the file back and checks it, then renames
it into blobs/. A caller records a reference to a blob only after put() returns. A crash before the
rename leaves only a file in tmp/; a crash after it leaves a blob nothing refers to yet. sweep()
removes both once they are older than the grace period. A blob that is referenced is never removed,
and one written or reused within the grace period is never removed either.

Deletion. Nothing outside the content root is ever deleted: every path is checked after resolving
links and junctions, links and junctions are never followed, and a folder without the marker file
is refused as a root.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import logging
import os
import re
import shutil
import stat
import time
import uuid
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

log = logging.getLogger("zoiquest.storage")

Mode = Literal["owned", "public"]
MODES: tuple[Mode, ...] = ("owned", "public")
MARKER = ".zoiquest-content-root"
INSTALLATION_FILE = ".zoiquest-installation"
REMOVED = ".removed"
GB = 1_000_000_000

_SHA = re.compile(r"^[0-9a-f]{64}$")
_TRASH_NAME = re.compile(r"^([0-9a-f]{64})\.(\d+)\.gz$")
_REMOVED_NAME = re.compile(r"^(owned|public)\.([0-9a-f-]{36})\.(\d+)$")
_SWEEP_BATCH = 500
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT


class StorageError(Exception):
    """Base class for content storage errors."""


class StorageRefused(StorageError):
    """A write was refused before anything was written. `reason` is one of: disk_low, budget_mode,
    budget_organization, too_large."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class BlobMissing(StorageError):
    """No blob with this hash exists for this mode and organization."""


class BlobCorrupt(StorageError):
    """The stored file does not decompress to bytes with its own hash."""


class UnsafeRoot(StorageError):
    """The content root is not a folder ZoiQuest may manage."""


@dataclass(frozen=True)
class BlobRef:
    sha256: str
    raw_bytes: int
    stored_bytes: int
    created: bool  # False when identical content was already stored (deduplicated)


@dataclass(frozen=True)
class Budgets:
    """Most bytes stored per mode (all organizations) and per organization within a mode."""

    mode_bytes: dict[str, int]
    organization_bytes: dict[str, int]


@dataclass(frozen=True)
class DiskThresholds:
    """Free space on the content drive: below `warn` a warning, below `refuse` no new crawls,
    below `pause` no writes at all (running crawls pause)."""

    warn: int
    refuse: int
    pause: int


DiskLevel = Literal["ok", "warn", "refuse_new", "pause"]


@dataclass(frozen=True)
class DiskState:
    free_bytes: int
    total_bytes: int
    level: DiskLevel


@dataclass(frozen=True)
class Usage:
    """Bytes on disk, by file size (the drive may allocate slightly more per file)."""

    blob_bytes: int = 0
    blobs: int = 0
    trash_bytes: int = 0
    quarantine_bytes: int = 0

    @property
    def total_bytes(self) -> int:
        return self.blob_bytes + self.trash_bytes + self.quarantine_bytes

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.blob_bytes + other.blob_bytes,
            self.blobs + other.blobs,
            self.trash_bytes + other.trash_bytes,
            self.quarantine_bytes + other.quarantine_bytes,
        )


@dataclass(frozen=True)
class Stored:
    """Bytes stored by one organization and by all organizations of a mode, as recorded by the
    caller (the database). Without it, the store counts the files itself."""

    organization_bytes: int
    mode_bytes: int


@dataclass(frozen=True)
class Admission:
    allowed: bool
    reason: str | None
    disk: DiskState
    organization_bytes: int
    mode_bytes: int


@dataclass
class SweepReport:
    dry_run: bool
    partial_files_removed: int = 0
    moved_to_trash: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    trash_purged: int = 0
    quarantine_purged: int = 0
    kept_referenced: int = 0
    kept_recent: int = 0
    skipped_in_use: int = 0
    ignored_unknown_files: int = 0


@dataclass
class FolderReport:
    """Files of an organization folder set aside (or that would be), or of set-aside folders
    deleted."""

    folders: int = 0
    files: int = 0
    bytes: int = 0
    kept_recent: int = 0  # set aside later: a file in it changed within the grace period
    skipped_in_use: int = 0
    links_left: int = 0  # links or junctions found inside, never followed, left in place


class InstallationMismatch(StorageError):
    """The content folder belongs to another database."""


class ContentStore:
    def __init__(
        self,
        root: Path,
        *,
        budgets: Budgets,
        thresholds: DiskThresholds,
        max_raw_bytes: int,
        grace_seconds: int = 3600,
        gzip_level: int = 6,
        usage_cache_seconds: float = 900.0,
        clock: Callable[[], float] = time.time,
        disk_usage: Callable[[Path], tuple[int, int, int]] = shutil.disk_usage,
    ) -> None:
        self.root = _open_root(root)
        self._real_root = os.path.realpath(self.root)
        self.budgets = budgets
        self.thresholds = thresholds
        self.max_raw_bytes = max_raw_bytes
        self.grace_seconds = grace_seconds
        self.gzip_level = gzip_level
        self.usage_cache_seconds = usage_cache_seconds
        self.clock = clock
        self._disk_usage = disk_usage
        # (mode, organization) -> (time read, usage). Updated on every write by this process and
        # read again from disk when older than usage_cache_seconds. A scan costs about 0.15 ms a
        # file on this computer, so it is not repeated often; writes by another worker process are
        # seen at the next scan. A usage table in the database replaces this in the next step.
        self._usage_cache: dict[tuple[str, str], tuple[float, Usage]] = {}

    # Writing and reading

    def put(
        self, mode: Mode, organization: uuid.UUID | str, data: bytes, *, used: Stored | None = None
    ) -> BlobRef:
        """Stores `data` and returns its reference. Raises StorageRefused before writing anything
        when the content is too large, the disk is too full or a budget would be exceeded.
        `used` gives the bytes already stored, from the database; without it the files are counted."""
        org_dir = self._org_dir(mode, organization)
        if len(data) > self.max_raw_bytes:
            raise StorageRefused(
                "too_large", f"Content of {len(data):,} bytes is over the {self.max_raw_bytes:,}-byte limit."
            )
        sha = hashlib.sha256(data).hexdigest()
        final = self._blob_path(org_dir, sha)
        reused = self._reuse(org_dir, final, sha, data)
        if reused is not None:
            return reused
        compressed = gzip.compress(data, compresslevel=self.gzip_level, mtime=0)
        self._admit_write(mode, organization, len(compressed), used)
        tmp_dir = org_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"{uuid.uuid4().hex}.part"
        try:
            with open(tmp, "xb") as f:
                f.write(compressed)
                f.flush()
                os.fsync(f.fileno())
            if _gunzip(_retry(tmp.read_bytes), self.max_raw_bytes) != data:
                raise BlobCorrupt(f"The written file for {sha} did not read back correctly.")
            final.parent.mkdir(parents=True, exist_ok=True)
            placed = _place(tmp, final)  # False: another writer stored the same content first
        finally:
            if tmp.exists():
                self._unlink(tmp)
        if placed:
            self._count(mode, organization, Usage(blob_bytes=len(compressed), blobs=1))
        return BlobRef(sha, len(data), len(compressed), created=placed)

    def get(self, mode: Mode, organization: uuid.UUID | str, sha256: str) -> bytes:
        """The stored bytes, checked against their hash. Raises BlobMissing or BlobCorrupt."""
        org_dir = self._org_dir(mode, organization)
        path = self._blob_path(org_dir, sha256)
        try:
            stored = _retry(path.read_bytes)
        except FileNotFoundError:
            if not self._restore_from_trash(org_dir, sha256):
                raise BlobMissing(sha256) from None
            try:
                stored = _retry(path.read_bytes)
            except FileNotFoundError:
                raise BlobMissing(sha256) from None
        data = _gunzip(stored, self.max_raw_bytes)
        if hashlib.sha256(data).hexdigest() != sha256:
            raise BlobCorrupt(f"Stored content for {sha256} does not match its hash.")
        return data

    def exists(self, mode: Mode, organization: uuid.UUID | str, sha256: str) -> bool:
        return self._blob_path(self._org_dir(mode, organization), sha256).is_file()

    # Disk space, budgets and usage

    def disk_state(self) -> DiskState:
        total, _used, free = self._disk_usage(self.root)
        t = self.thresholds
        level: DiskLevel = (
            "pause"
            if free < t.pause
            else "refuse_new"
            if free < t.refuse
            else "warn"
            if free < t.warn
            else "ok"
        )
        return DiskState(free, total, level)

    def usage(self, mode: Mode, organization: uuid.UUID | str | None = None, *, fresh: bool = False) -> Usage:
        """Usage of one organization, or of the whole mode when organization is None."""
        if organization is None:
            mode_dir = self.root / _check_mode(mode)
            orgs = [p.name for p in mode_dir.iterdir() if p.is_dir()] if mode_dir.is_dir() else []
            return sum((self.usage(mode, o, fresh=fresh) for o in orgs if _is_uuid(o)), Usage())
        key = (mode, str(uuid.UUID(str(organization))))
        cached = self._usage_cache.get(key)
        if not fresh and cached and self.clock() - cached[0] < self.usage_cache_seconds:
            return cached[1]
        usage = self._scan_usage(self._org_dir(mode, organization))
        self._usage_cache[key] = (self.clock(), usage)
        return usage

    def admission(
        self, mode: Mode, organization: uuid.UUID | str, *, used: Stored | None = None
    ) -> Admission:
        """Whether a new crawl that stores content may start (or a paused one resume) for this
        organization and mode. New crawls need more free space than running ones (refuse vs pause)."""
        disk = self.disk_state()
        used = used or self._counted(mode, organization)
        reason = None
        if disk.level in ("refuse_new", "pause"):
            reason = "disk_low"
        elif used.organization_bytes >= self.budgets.organization_bytes[mode]:
            reason = "budget_organization"
        elif used.mode_bytes >= self.budgets.mode_bytes[mode]:
            reason = "budget_mode"
        return Admission(reason is None, reason, disk, used.organization_bytes, used.mode_bytes)

    def can_continue(
        self, mode: Mode, organization: uuid.UUID | str, *, used: Stored | None = None
    ) -> str | None:
        """Why a running crawl must pause before its next page, or None. Running crawls continue
        while free space stays above the pause threshold and budgets are not used up."""
        if self.disk_state().level == "pause":
            return "disk_low"
        used = used or self._counted(mode, organization)
        if used.organization_bytes >= self.budgets.organization_bytes[mode]:
            return "budget_organization"
        if used.mode_bytes >= self.budgets.mode_bytes[mode]:
            return "budget_mode"
        return None

    def _counted(self, mode: Mode, organization: uuid.UUID | str) -> Stored:
        return Stored(self.usage(mode, organization).total_bytes, self.usage(mode).total_bytes)

    # Cleanup

    def sweep(
        self,
        mode: Mode,
        organization: uuid.UUID | str,
        referenced: Callable[[set[str]], Iterable[str]],
        *,
        dry_run: bool = False,
        quarantine_seconds: float | None = None,
    ) -> SweepReport:
        """Removes partial writes and blobs nothing refers to, once older than the grace period.

        `referenced` receives a batch of candidate hashes and returns those still referenced (in
        the database, from the next step). Unreferenced blobs go to trash/ first and are deleted
        from there after a further grace period; get() restores a blob found in trash/.
        Quarantined files are deleted after `quarantine_seconds`, when given.
        """
        org_dir = self._org_dir(mode, organization)
        report = SweepReport(dry_run=dry_run)
        now = self.clock()
        old = now - self.grace_seconds

        tmp_dir = org_dir / "tmp"
        for part, modified, _size in _entries(tmp_dir):
            if part.suffix != ".part":
                report.ignored_unknown_files += 1
            elif modified < old:
                report.partial_files_removed += 1
                if not dry_run:
                    self._unlink(part)

        candidates: dict[str, Path] = {}
        for path, modified, _size in _entries(org_dir / "blobs", depth=3):
            sha = path.name[:-3] if path.name.endswith(".gz") else ""
            if not _SHA.match(sha) or path != self._blob_path(org_dir, sha):
                report.ignored_unknown_files += 1
            elif modified >= old:
                report.kept_recent += 1
            else:
                candidates[sha] = path
        names = sorted(candidates)
        for start in range(0, len(names), _SWEEP_BATCH):
            batch = set(names[start : start + _SWEEP_BATCH])
            still_referenced = set(referenced(batch)) & batch
            report.kept_referenced += len(still_referenced)
            for sha in sorted(batch - still_referenced):
                if dry_run:
                    report.moved_to_trash.append(sha)
                    continue
                self._move_to_trash(org_dir, sha, candidates[sha], now, old, report)

        for path in _files(org_dir / "trash"):
            match = _TRASH_NAME.match(path.name)
            if not match:
                report.ignored_unknown_files += 1
            elif int(match.group(2)) < old:
                report.trash_purged += 1
                if not dry_run:
                    self._unlink(path)

        if quarantine_seconds is not None:
            for path in _files(org_dir / "quarantine"):
                match = _TRASH_NAME.match(path.name)
                if not match:
                    report.ignored_unknown_files += 1
                elif int(match.group(2)) < now - quarantine_seconds:
                    report.quarantine_purged += 1
                    if not dry_run:
                        self._unlink(path)
        self._usage_cache.pop((mode, str(uuid.UUID(str(organization)))), None)
        return report

    def blob_hashes(self, mode: Mode, organization: uuid.UUID | str) -> set[str]:
        """Hashes of the blobs stored for an organization (files in the expected place only)."""
        org_dir = self._org_dir(mode, organization)
        found = set()
        for path in _files(org_dir / "blobs", depth=3):
            sha = path.name[:-3] if path.name.endswith(".gz") else ""
            if _SHA.match(sha) and path == self._blob_path(org_dir, sha):
                found.add(sha)
        return found

    def quarantined(self, mode: Mode, organization: uuid.UUID | str) -> list[str]:
        return sorted(p.name for p in _files(self._org_dir(mode, organization) / "quarantine"))

    def scrub(self, mode: Mode, organization: uuid.UUID | str) -> list[str]:
        """Checks every blob of an organization and returns the hashes that fail. Deletes nothing."""
        org_dir = self._org_dir(mode, organization)
        failed = []
        for path in _files(org_dir / "blobs", depth=3):
            sha = path.name[:-3]
            if not _SHA.match(sha):
                continue
            try:
                if hashlib.sha256(_gunzip(_retry(path.read_bytes), self.max_raw_bytes)).hexdigest() != sha:
                    failed.append(sha)
            except BlobCorrupt:
                failed.append(sha)
        return sorted(failed)

    # Organizations, and the database this folder belongs to

    def organizations(self, mode: Mode) -> list[str]:
        """Organization folders of a mode. Links, junctions and other names are not listed."""
        mode_dir = self.root / _check_mode(mode)
        if _is_link(mode_dir) or not mode_dir.is_dir():
            return []
        found = []
        with os.scandir(mode_dir) as listing:
            for entry in listing:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) and not _is_link_info(info) and _is_uuid(entry.name):
                    found.append(entry.name)
        return sorted(found)

    def set_aside_organization(
        self, mode: Mode, organization: uuid.UUID | str, *, dry_run: bool = False
    ) -> FolderReport:
        """Moves the folder of an organization that no longer exists to .removed/, in one step,
        once no file in it changed within the grace period. Deleted later by purge_removed()."""
        org_dir = self._org_dir(mode, organization)
        report = FolderReport()
        if _is_link(org_dir) or not org_dir.is_dir():
            return report
        files, links, newest = _tree(org_dir)
        if newest >= self.clock() - self.grace_seconds:
            report.kept_recent = 1
            return report
        report.folders, report.files, report.bytes = 1, len(files), sum(size for _p, size in files)
        report.links_left = links
        if dry_run:
            return report
        removed = self.root / REMOVED
        removed.mkdir(exist_ok=True)
        target = removed / f"{mode}.{uuid.UUID(str(organization))}.{int(self.clock())}"
        self._check_inside(org_dir)
        try:
            _retry(os.rename, org_dir, target)
        except PermissionError:  # a file in it is open at this moment; the next clean-up tries again
            return FolderReport(skipped_in_use=1)
        self._usage_cache.pop((mode, str(uuid.UUID(str(organization)))), None)
        log.warning("Files of organization %s (%s) set aside: %d files", organization, mode, report.files)
        return report

    def purge_removed(self, older_than_seconds: float, *, dry_run: bool = False) -> FolderReport:
        """Deletes folders set aside longer than `older_than_seconds` ago."""
        report = FolderReport()
        removed = self.root / REMOVED
        if _is_link(removed) or not removed.is_dir():
            return report
        cutoff = self.clock() - older_than_seconds
        for name in sorted(os.listdir(removed)):
            match = _REMOVED_NAME.match(name)
            folder = removed / name
            if not match or int(match.group(3)) >= cutoff or _is_link(folder) or not folder.is_dir():
                continue
            files, links, _newest = _tree(folder)
            report.folders += 1
            report.files += len(files)
            report.bytes += sum(size for _p, size in files)
            report.links_left += links
            if not dry_run:
                self._remove_tree(folder)
        return report

    def recorded_installation(self) -> str | None:
        path = self.root / INSTALLATION_FILE
        try:
            return path.read_text(encoding="ascii").strip() or None
        except FileNotFoundError:
            return None

    def check_installation(self, installation_id: uuid.UUID | str, *, record: bool) -> bool:
        """Raises InstallationMismatch when this folder belongs to another database. Returns True
        when the folder was not bound yet (and binds it when `record` is set)."""
        expected = str(uuid.UUID(str(installation_id)))
        recorded = self.recorded_installation()
        if recorded is not None:
            if recorded != expected:
                raise InstallationMismatch(
                    f"The content folder {self.root} belongs to another ZoiQuest database. Nothing was "
                    "cleaned up. Point this database at its own content folder."
                )
            return False
        if record:
            tmp = self.root / f"{INSTALLATION_FILE}.{uuid.uuid4().hex}.part"
            tmp.write_text(expected + "\n", encoding="ascii")
            if not _place(tmp, self.root / INSTALLATION_FILE):
                self._unlink(tmp)
                return self.check_installation(expected, record=False)
        return True

    # Internals

    def _remove_tree(self, folder: Path) -> None:
        """Deletes a folder below the root, bottom up. Links and junctions are left in place,
        unfollowed, and so is the folder that holds them."""
        self._check_inside(folder)
        with os.scandir(folder) as listing:
            entries = list(listing)
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            path = Path(entry.path)
            if _is_link_info(info):
                log.warning("Left a link or junction in place, unfollowed: %s", path)
            elif stat.S_ISDIR(info.st_mode):
                self._remove_tree(path)
            else:
                self._unlink(path)
        with contextlib.suppress(OSError):  # not empty: something was left in place
            _retry(os.rmdir, folder)

    def _org_dir(self, mode: Mode, organization: uuid.UUID | str) -> Path:
        return self.root / _check_mode(mode) / str(uuid.UUID(str(organization)))

    @staticmethod
    def _blob_path(org_dir: Path, sha: str) -> Path:
        if not _SHA.match(sha):
            raise ValueError("A content hash is 64 lower-case hexadecimal characters.")
        return org_dir / "blobs" / sha[:2] / sha[2:4] / f"{sha}.gz"

    def _reuse(self, org_dir: Path, final: Path, sha: str, data: bytes) -> BlobRef | None:
        """Returns a reference to identical stored content, renewing its time so a sweep keeps
        it. A stored file that fails its check is quarantined and written again."""
        try:
            _retry(os.utime, final)
            stored = _retry(final.read_bytes)
        except FileNotFoundError:
            return None
        try:
            if _gunzip(stored, self.max_raw_bytes) == data:
                return BlobRef(sha, len(data), len(stored), created=False)
        except BlobCorrupt:
            pass
        quarantine = org_dir / "quarantine"
        quarantine.mkdir(parents=True, exist_ok=True)
        target = quarantine / f"{sha}.{int(self.clock())}.gz"
        self._check_inside(final)
        _retry(os.replace, final, target)
        log.warning("Stored content %s failed its check and was quarantined at %s", sha, target)
        return None

    def _move_to_trash(
        self, org_dir: Path, sha: str, path: Path, now: float, old: float, report: SweepReport
    ) -> None:
        trash = org_dir / "trash"
        trash.mkdir(parents=True, exist_ok=True)
        target = trash / f"{sha}.{int(now)}.gz"
        self._check_inside(path)
        try:
            os.replace(path, target)
        except FileNotFoundError:
            return
        except PermissionError:  # open for reading at this moment; the next sweep tries again
            report.skipped_in_use += 1
            return
        # A put() of the same content between the age check and the move renewed the time:
        # the blob is in use, so it goes back.
        if _mtime(target) >= old:
            if not _place(target, path):  # the content was written again meanwhile
                self._unlink(target)
            report.restored.append(sha)
        else:
            report.moved_to_trash.append(sha)

    def _restore_from_trash(self, org_dir: Path, sha: str) -> bool:
        trashed = sorted(p for p in _files(org_dir / "trash") if p.name.startswith(f"{sha}."))
        if not trashed:
            return False
        final = self._blob_path(org_dir, sha)
        final.parent.mkdir(parents=True, exist_ok=True)
        self._check_inside(trashed[-1])
        if _place(trashed[-1], final):
            with contextlib.suppress(FileNotFoundError):
                _retry(os.utime, final)
        log.warning("Content %s was read from trash and restored", sha)
        return True

    def _admit_write(
        self, mode: Mode, organization: uuid.UUID | str, incoming: int, used: Stored | None
    ) -> None:
        disk = self.disk_state()
        if disk.free_bytes - incoming < self.thresholds.pause:
            raise StorageRefused(
                "disk_low",
                f"Only {disk.free_bytes / GB:.1f} GB is free on the content drive; writing stops below "
                f"{self.thresholds.pause / GB:.1f} GB.",
            )
        used = used or self._counted(mode, organization)
        if used.organization_bytes + incoming > self.budgets.organization_bytes[mode]:
            raise StorageRefused(
                "budget_organization",
                f"The organization's {mode} storage budget of "
                f"{self.budgets.organization_bytes[mode] / GB:.1f} GB is used up.",
            )
        if used.mode_bytes + incoming > self.budgets.mode_bytes[mode]:
            raise StorageRefused(
                "budget_mode",
                f"The {mode} storage budget of {self.budgets.mode_bytes[mode] / GB:.1f} GB is used up.",
            )

    def _count(self, mode: Mode, organization: uuid.UUID | str, added: Usage) -> None:
        key = (mode, str(uuid.UUID(str(organization))))
        if key in self._usage_cache:
            read_at, usage = self._usage_cache[key]
            self._usage_cache[key] = (read_at, usage + added)

    @staticmethod
    def _scan_usage(org_dir: Path) -> Usage:
        blobs = [size for _path, _mtime, size in _entries(org_dir / "blobs", depth=3)]
        return Usage(
            blob_bytes=sum(blobs),
            blobs=len(blobs),
            trash_bytes=sum(size for _path, _mtime, size in _entries(org_dir / "trash")),
            quarantine_bytes=sum(size for _path, _mtime, size in _entries(org_dir / "quarantine")),
        )

    def _check_inside(self, path: Path) -> None:
        """Refuses any path that resolves (through links or junctions) outside the content root."""
        real = os.path.realpath(path)
        if os.path.commonpath([real, self._real_root]) != self._real_root or real == self._real_root:
            raise UnsafeRoot(f"Refusing to change a file outside the content folder: {real}")

    def _unlink(self, path: Path) -> None:
        self._check_inside(path)
        with contextlib.suppress(FileNotFoundError):
            _retry(os.unlink, path)


def _open_root(root: Path) -> Path:
    root = Path(root)
    if not root.is_absolute():
        raise UnsafeRoot("The content folder must be an absolute path.")
    if Path(os.path.realpath(root)).parent == Path(os.path.realpath(root)):
        raise UnsafeRoot("The content folder cannot be the top of a drive.")
    marker = root / MARKER
    if root.exists():
        if not root.is_dir():
            raise UnsafeRoot(f"The content folder {root} is not a folder.")
        if not marker.is_file():
            if any(root.iterdir()):
                raise UnsafeRoot(
                    f"{root} already holds other files and is not a ZoiQuest content folder. Choose an empty "
                    "or new folder."
                )
            marker.write_text("ZoiQuest page content. Managed by ZoiQuest; do not store other files here.\n")
    else:
        root.mkdir(parents=True)
        marker.write_text("ZoiQuest page content. Managed by ZoiQuest; do not store other files here.\n")
    return root


def _place(source: Path, target: Path) -> bool:
    """Moves `source` to `target` only when `target` does not exist, in one step on the same drive.
    A stored blob is never overwritten, so a reader never meets a file being replaced."""
    try:
        if os.name == "nt":
            _retry(os.rename, source, target)  # Windows refuses to rename onto an existing file
        else:
            os.link(source, target)  # fails when the target exists
            os.unlink(source)
    except FileExistsError:
        return False
    return True


def _retry(action: Callable, *args, attempts: int = 6):
    """Retries a file operation that Windows refuses for a moment, for example while an antivirus
    scanner or another reader has the file open. Gives up after about 0.3 s."""
    for attempt in range(attempts):
        try:
            return action(*args)
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.01 * 2**attempt)
    return None


def _check_mode(mode: str) -> str:
    if mode not in MODES:
        raise ValueError(f"Storage mode must be one of {', '.join(MODES)}.")
    return mode


def _is_uuid(name: str) -> bool:
    try:
        return str(uuid.UUID(name)) == name
    except ValueError:
        return False


def _gunzip(stored: bytes, limit: int) -> bytes:
    """Decompresses one gzip member of at most `limit` bytes; anything else is BlobCorrupt."""
    try:
        d = zlib.decompressobj(wbits=31)
        data = d.decompress(stored, limit + 1)
        if len(data) > limit or d.unconsumed_tail:
            raise BlobCorrupt("Stored content is larger than the limit.")
        if not d.eof or d.unused_data:
            raise BlobCorrupt("Stored content is incomplete or has extra data.")
        return data
    except zlib.error as error:
        raise BlobCorrupt(f"Stored content cannot be decompressed: {error}") from None


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return float("inf")


def _is_link(path: Path) -> bool:
    """A symbolic link or a Windows junction (Python 3.11 does not report junctions as links)."""
    try:
        return _is_link_info(os.lstat(path))
    except FileNotFoundError:
        return True


def _is_link_info(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


def _entries(directory: Path, depth: int = 1) -> list[tuple[Path, float, int]]:
    """(path, modified time, size) of regular files exactly `depth` levels below `directory`.
    Read with os.scandir, which on Windows returns times and sizes with the listing. Links and
    junctions are not followed, so nothing outside the content folder is listed."""
    if _is_link(directory) or not directory.is_dir():
        return []
    level, found = [str(directory)], []
    for current in range(depth):
        below = []
        for folder in level:
            try:
                with os.scandir(folder) as listing:
                    for entry in listing:
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        if _is_link_info(info):
                            continue
                        if current < depth - 1:
                            if stat.S_ISDIR(info.st_mode):
                                below.append(entry.path)
                        elif stat.S_ISREG(info.st_mode):
                            found.append((Path(entry.path), info.st_mtime, info.st_size))
            except FileNotFoundError:
                continue
        level = below
    return found


def _tree(folder: Path) -> tuple[list[tuple[Path, int]], int, float]:
    """Every regular file below `folder` with its size, the number of links or junctions found
    (not followed), and the newest modification time (0 when empty)."""
    files: list[tuple[Path, int]] = []
    links, newest, pending = 0, 0.0, [str(folder)]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as listing:
                for entry in listing:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if _is_link_info(info):
                        links += 1
                    elif stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        files.append((Path(entry.path), info.st_size))
                        newest = max(newest, info.st_mtime)
        except FileNotFoundError:
            continue
    return files, links, newest


def _files(directory: Path, depth: int = 1) -> list[Path]:
    return [path for path, _mtime, _size in _entries(directory, depth)]


def content_store(settings) -> ContentStore:
    """The content store configured by the settings."""
    return ContentStore(
        settings.content_root,
        budgets=Budgets(
            mode_bytes={"owned": settings.storage_owned_bytes, "public": settings.storage_public_bytes},
            organization_bytes={
                "owned": settings.storage_owned_organization_bytes,
                "public": settings.storage_public_organization_bytes,
            },
        ),
        thresholds=DiskThresholds(
            warn=settings.disk_warn_free_bytes,
            refuse=settings.disk_refuse_free_bytes,
            pause=settings.disk_pause_free_bytes,
        ),
        max_raw_bytes=settings.max_response_bytes,
        grace_seconds=settings.content_grace_seconds,
        gzip_level=settings.content_gzip_level,
    )
