"""Content store: integrity, interrupted writes, cleanup safety, disk limits, budgets, separation.

All content here is synthetic test data, and every store lives in a pytest temporary folder.
"""

import gzip
import hashlib
import os
import random
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.storage import content_store as cs
from app.storage.content_store import (
    GB,
    MARKER,
    BlobCorrupt,
    BlobMissing,
    Budgets,
    ContentStore,
    DiskThresholds,
    StorageRefused,
    UnsafeRoot,
    content_store,
)

BACKEND = Path(__file__).resolve().parents[1]
ORG_A = uuid.UUID("00000000-0000-4000-8000-00000000000a")  # synthetic test organizations
ORG_B = uuid.UUID("00000000-0000-4000-8000-00000000000b")
PAGE = b"<html><body><h1>Synthetic test page</h1><p>Test data only.</p></body></html>"


class ShiftClock:
    """Real time plus an offset, so file times and the store's clock agree."""

    def __init__(self) -> None:
        self.offset = 0.0

    def __call__(self) -> float:
        return time.time() + self.offset


class FakeDisk:
    def __init__(self, free: int = 100 * GB, total: int = 200 * GB) -> None:
        self.free, self.total = free, total

    def __call__(self, path):
        return (self.total, self.total - self.free, self.free)


def make_store(root: Path, **options) -> ContentStore:
    defaults = {
        "budgets": Budgets(
            mode_bytes={"owned": 10 * GB, "public": 5 * GB},
            organization_bytes={"owned": 5 * GB, "public": 2 * GB},
        ),
        "thresholds": DiskThresholds(warn=25 * GB, refuse=15 * GB, pause=8 * GB),
        "max_raw_bytes": 5_000_000,
        "grace_seconds": 3600,
        "clock": ShiftClock(),
        "disk_usage": FakeDisk(),
    }
    defaults.update(options)
    return ContentStore(root, **defaults)


@pytest.fixture
def root(tmp_path) -> Path:
    return tmp_path / "content"


@pytest.fixture
def store(root) -> ContentStore:
    return make_store(root)


def org_dir(store: ContentStore, mode: str, org: uuid.UUID) -> Path:
    return store.root / mode / str(org)


def blob_files(store, mode="owned", org=ORG_A) -> list[Path]:
    return sorted((org_dir(store, mode, org) / "blobs").rglob("*.gz"))


def files_in(store, folder: str, mode="owned", org=ORG_A) -> list[Path]:
    d = org_dir(store, mode, org) / folder
    return sorted(d.iterdir()) if d.is_dir() else []


def age(path: Path, seconds: float) -> None:
    t = time.time() - seconds
    os.utime(path, (t, t))


def noise(n: int, seed: int) -> bytes:
    """Synthetic bytes that gzip cannot shrink, for budget arithmetic."""
    return random.Random(seed).randbytes(n)  # noqa: S311 - test data, not security


# Writing, reading and integrity


def test_round_trip_stores_gzip_named_by_sha256(store):
    ref = store.put("owned", ORG_A, PAGE)
    assert ref.sha256 == hashlib.sha256(PAGE).hexdigest()
    assert (ref.raw_bytes, ref.created) == (len(PAGE), True)
    [path] = blob_files(store)
    assert path.name == f"{ref.sha256}.gz" and path.parent.parent.name == ref.sha256[:2]
    assert gzip.decompress(path.read_bytes()) == PAGE and ref.stored_bytes == path.stat().st_size
    assert store.get("owned", ORG_A, ref.sha256) == PAGE
    assert store.exists("owned", ORG_A, ref.sha256)
    assert files_in(store, "tmp") == []


def test_stores_bytes_exactly_including_empty_and_binary(store):
    for data in (b"", bytes(range(256)) * 10, "Café ünïcode".encode("cp1252")):
        assert store.get("owned", ORG_A, store.put("owned", ORG_A, data).sha256) == data


def test_identical_content_is_stored_once_per_organization(store):
    first, second = store.put("owned", ORG_A, PAGE), store.put("owned", ORG_A, PAGE)
    assert first.sha256 == second.sha256 and (first.created, second.created) == (True, False)
    assert len(blob_files(store)) == 1


def test_content_is_never_shared_between_organizations_or_modes(store):
    refs = [
        store.put("owned", ORG_A, PAGE),
        store.put("owned", ORG_B, PAGE),
        store.put("public", ORG_A, PAGE),
    ]
    assert all(r.created for r in refs)
    paths = (
        blob_files(store, "owned", ORG_A)
        + blob_files(store, "owned", ORG_B)
        + blob_files(store, "public", ORG_A)
    )
    assert len(set(paths)) == 3


def test_an_organization_cannot_read_another_organizations_content(store):
    ref = store.put("owned", ORG_B, PAGE)
    with pytest.raises(BlobMissing):
        store.get("owned", ORG_A, ref.sha256)
    with pytest.raises(BlobMissing):
        store.get("public", ORG_B, ref.sha256)
    assert not store.exists("owned", ORG_A, ref.sha256)


@pytest.mark.parametrize(
    ("mode", "org", "sha"),
    [
        ("shared", ORG_A, "a" * 64),
        ("owned", "../../outside", "a" * 64),
        ("owned", "not-a-uuid", "a" * 64),
        ("owned", ORG_A, "../../../outside"),
        ("owned", ORG_A, "A" * 64),
        ("owned", ORG_A, "a" * 63),
    ],
)
def test_names_that_could_escape_the_folder_are_refused(store, mode, org, sha):
    with pytest.raises(ValueError):
        store.get(mode, org, sha)


@pytest.mark.parametrize("mode", ["shared", "../owned"])
def test_unknown_modes_are_refused_for_writes(store, mode):
    with pytest.raises(ValueError):
        store.put(mode, ORG_A, PAGE)
    assert sorted(p.name for p in store.root.iterdir()) == [MARKER]


def test_content_over_the_size_limit_is_refused(root):
    store = make_store(root, max_raw_bytes=1000)
    with pytest.raises(StorageRefused) as refused:
        store.put("owned", ORG_A, b"x" * 1001)
    assert refused.value.reason == "too_large" and blob_files(store) == []
    assert store.put("owned", ORG_A, b"x" * 1000).created


def corrupt(path: Path, how: str) -> None:
    data = path.read_bytes()
    if how == "flipped":
        middle = len(data) // 2
        path.write_bytes(data[:middle] + bytes([data[middle] ^ 0xFF]) + data[middle + 1 :])
    elif how == "truncated":
        path.write_bytes(data[: len(data) // 2])
    elif how == "swapped":
        path.write_bytes(gzip.compress(b"Different synthetic content"))
    elif how == "extra":
        path.write_bytes(data + gzip.compress(b"more"))
    elif how == "empty":
        path.write_bytes(b"")
    elif how == "not_gzip":
        path.write_bytes(b"<html>plain</html>")


@pytest.mark.parametrize("how", ["flipped", "truncated", "swapped", "extra", "empty", "not_gzip"])
def test_damaged_content_is_reported_never_returned(store, how):
    ref = store.put("owned", ORG_A, PAGE * 20)
    [path] = blob_files(store)
    corrupt(path, how)
    with pytest.raises(BlobCorrupt):
        store.get("owned", ORG_A, ref.sha256)
    assert store.scrub("owned", ORG_A) == [ref.sha256]
    assert path.exists()  # reported, not deleted


def test_content_that_expands_past_the_limit_is_corrupt(root):
    store = make_store(root, max_raw_bytes=1000)
    ref = store.put("owned", ORG_A, b"a" * 1000)
    [path] = blob_files(store)
    path.write_bytes(gzip.compress(b"a" * 10_000_000))  # a small file that expands hugely
    with pytest.raises(BlobCorrupt):
        store.get("owned", ORG_A, ref.sha256)


def test_damaged_content_is_quarantined_and_rewritten_on_the_next_write(store):
    ref = store.put("owned", ORG_A, PAGE)
    [path] = blob_files(store)
    corrupt(path, "flipped")
    again = store.put("owned", ORG_A, PAGE)
    assert again.created and store.get("owned", ORG_A, ref.sha256) == PAGE
    [kept] = files_in(store, "quarantine")
    assert kept.name.startswith(ref.sha256) and store.scrub("owned", ORG_A) == []


def test_scrub_passes_healthy_content(store):
    for i in range(5):
        store.put("owned", ORG_A, PAGE + str(i).encode())
    assert store.scrub("owned", ORG_A) == []


# Interrupted and failed writes


@pytest.mark.parametrize("step", ["fsync", "rename", "read_back"])
def test_a_failed_write_leaves_no_blob_and_no_partial_file(store, monkeypatch, step):
    def fail(*args, **kwargs):
        raise OSError("simulated disk failure")

    if step == "fsync":
        monkeypatch.setattr(cs.os, "fsync", fail)
    elif step == "rename":
        monkeypatch.setattr(cs.os, "rename", fail)
    else:
        monkeypatch.setattr(cs, "_gunzip", lambda stored, limit: b"not what was written")
    with pytest.raises((OSError, BlobCorrupt)):
        store.put("owned", ORG_A, PAGE)
    monkeypatch.undo()
    assert blob_files(store) == [] and files_in(store, "tmp") == []
    assert store.put("owned", ORG_A, PAGE).created


KILLED_WRITER = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from app.storage import content_store as cs
store = cs.ContentStore(Path(sys.argv[2]), budgets=cs.Budgets({"owned": 10**10, "public": 10**10},
    {"owned": 10**10, "public": 10**10}), thresholds=cs.DiskThresholds(3, 2, 1), max_raw_bytes=10**7)
def hang(*args):
    print("written", flush=True)
    time.sleep(60)
cs.os.rename = hang
store.put("owned", sys.argv[3], b"Synthetic page written by a process that is killed. " * 1000)
"""


def test_a_writer_killed_mid_write_leaves_only_a_partial_file_that_sweep_removes(root):
    store = make_store(root)
    writer = subprocess.Popen(  # noqa: S603 - this interpreter and a fixed script
        [sys.executable, "-c", KILLED_WRITER, str(BACKEND), str(root), str(ORG_A)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert writer.stdout.readline().strip() == "written"
    finally:
        writer.kill()
        writer.wait(10)
    sha = hashlib.sha256(b"Synthetic page written by a process that is killed. " * 1000).hexdigest()
    [part] = files_in(store, "tmp")
    assert part.suffix == ".part" and blob_files(store) == []
    with pytest.raises(BlobMissing):
        store.get("owned", ORG_A, sha)

    assert store.sweep("owned", ORG_A, lambda batch: set()).partial_files_removed == 0  # still recent
    age(part, 3601)
    assert store.sweep("owned", ORG_A, lambda batch: set()).partial_files_removed == 1
    assert files_in(store, "tmp") == []


def test_concurrent_writers_of_the_same_content_store_one_blob(store):
    errors, refs = [], []

    def write():
        try:
            for _ in range(20):
                refs.append(store.put("owned", ORG_A, PAGE * 50))
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=write) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len({r.sha256 for r in refs}) == 1
    assert len(blob_files(store)) == 1 and files_in(store, "tmp") == []
    assert store.get("owned", ORG_A, refs[0].sha256) == PAGE * 50


# Cleanup (sweep)


def test_sweep_keeps_referenced_and_recent_content_and_trashes_the_rest(store):
    kept_ref = store.put("owned", ORG_A, b"referenced")
    recent = store.put("owned", ORG_A, b"recent, not referenced yet")
    old = store.put("owned", ORG_A, b"old and unreferenced")
    for ref in (kept_ref, old):
        age(store._blob_path(org_dir(store, "owned", ORG_A), ref.sha256), 4000)
    asked = []

    def referenced(batch):
        asked.append(set(batch))
        return {kept_ref.sha256}

    report = store.sweep("owned", ORG_A, referenced)
    assert asked == [{kept_ref.sha256, old.sha256}]  # only old candidates are looked up
    assert report.moved_to_trash == [old.sha256]
    assert (report.kept_referenced, report.kept_recent) == (1, 1)
    assert store.exists("owned", ORG_A, kept_ref.sha256) and store.exists("owned", ORG_A, recent.sha256)
    assert not store.exists("owned", ORG_A, old.sha256)
    assert len(files_in(store, "trash")) == 1


def test_trash_is_deleted_only_after_a_further_grace_period(root):
    clock = ShiftClock()
    store = make_store(root, clock=clock)
    ref = store.put("owned", ORG_A, PAGE)
    age(blob_files(store)[0], 4000)
    store.sweep("owned", ORG_A, lambda batch: set())
    assert store.sweep("owned", ORG_A, lambda batch: set()).trash_purged == 0
    clock.offset = 3601
    assert store.sweep("owned", ORG_A, lambda batch: set()).trash_purged == 1
    assert files_in(store, "trash") == []
    with pytest.raises(BlobMissing):
        store.get("owned", ORG_A, ref.sha256)


def test_content_in_trash_is_restored_when_read(store):
    ref = store.put("owned", ORG_A, PAGE)
    age(blob_files(store)[0], 4000)
    store.sweep("owned", ORG_A, lambda batch: set())
    assert store.get("owned", ORG_A, ref.sha256) == PAGE
    assert store.exists("owned", ORG_A, ref.sha256) and files_in(store, "trash") == []


def test_dry_run_reports_without_changing_anything(store):
    ref = store.put("owned", ORG_A, PAGE)
    age(blob_files(store)[0], 4000)
    (org_dir(store, "owned", ORG_A) / "tmp" / "stale.part").write_bytes(b"x")
    age(org_dir(store, "owned", ORG_A) / "tmp" / "stale.part", 4000)
    report = store.sweep("owned", ORG_A, lambda batch: set(), dry_run=True)
    assert report.moved_to_trash == [ref.sha256] and report.partial_files_removed == 1
    assert store.exists("owned", ORG_A, ref.sha256) and len(files_in(store, "tmp")) == 1


def test_content_reused_during_a_sweep_is_put_back(store):
    ref = store.put("owned", ORG_A, PAGE)
    age(blob_files(store)[0], 4000)

    def referenced(batch):
        store.put("owned", ORG_A, PAGE)  # a writer reuses the content after the age check
        return set()

    report = store.sweep("owned", ORG_A, referenced)
    assert report.restored == [ref.sha256] and report.moved_to_trash == []
    assert store.exists("owned", ORG_A, ref.sha256) and files_in(store, "trash") == []


def test_content_written_again_after_being_trashed_is_stored_again(store):
    store.put("owned", ORG_A, PAGE)
    age(blob_files(store)[0], 4000)
    store.sweep("owned", ORG_A, lambda batch: set())
    assert store.put("owned", ORG_A, PAGE).created
    assert len(blob_files(store)) == 1


def test_sweep_asks_about_references_in_batches(store, monkeypatch):
    monkeypatch.setattr(cs, "_SWEEP_BATCH", 2)
    for i in range(5):
        store.put("owned", ORG_A, PAGE + bytes([i]))
    for path in blob_files(store):
        age(path, 4000)
    sizes = []
    store.sweep("owned", ORG_A, lambda batch: sizes.append(len(batch)) or set())
    assert sizes == [2, 2, 1]


def test_sweep_touches_only_one_organization_and_mode(store):
    for mode, org in (("owned", ORG_A), ("owned", ORG_B), ("public", ORG_A)):
        store.put(mode, org, PAGE)
        age(blob_files(store, mode, org)[0], 4000)
    store.sweep("owned", ORG_A, lambda batch: set())
    assert blob_files(store, "owned", ORG_A) == []
    assert len(blob_files(store, "owned", ORG_B)) == 1 and len(blob_files(store, "public", ORG_A)) == 1


def test_sweep_ignores_files_it_did_not_create(store):
    ref = store.put("owned", ORG_A, PAGE)
    shard = blob_files(store)[0].parent
    strangers = [
        shard / "notes.txt",
        shard / f"{'b' * 64}.gz",
        org_dir(store, "owned", ORG_A) / "tmp" / "keep.txt",
    ]
    (org_dir(store, "owned", ORG_A) / "tmp").mkdir(exist_ok=True)
    for path in strangers:
        path.write_bytes(b"not ours")
        age(path, 4000)
    report = store.sweep("owned", ORG_A, lambda batch: {ref.sha256})
    assert report.ignored_unknown_files == 3 and all(p.exists() for p in strangers)


_winapi = pytest.importorskip("_winapi") if sys.platform == "win32" else None


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows feature")
def test_sweep_never_deletes_through_a_junction_to_another_folder(tmp_path):
    store = make_store(tmp_path / "content")
    outside = tmp_path / "outside"
    sha = "abcd" + "0" * 60
    (outside / "cd").mkdir(parents=True)
    victim = outside / "cd" / f"{sha}.gz"
    victim.write_bytes(gzip.compress(b"someone else's file"))
    old_trash = outside / f"{'e' * 64}.1.gz"
    old_trash.write_bytes(b"someone else's file")
    blobs = org_dir(store, "owned", ORG_A) / "blobs"
    blobs.mkdir(parents=True)
    _winapi.CreateJunction(str(outside), str(blobs / "ab"))
    _winapi.CreateJunction(str(outside), str(org_dir(store, "owned", ORG_A) / "trash"))
    age(victim, 4000)

    store.sweep("owned", ORG_A, lambda batch: set())
    assert victim.exists() and old_trash.exists()
    with pytest.raises(UnsafeRoot):
        store._unlink(blobs / "ab" / "cd" / f"{sha}.gz")
    assert victim.exists()


# The content folder itself


def test_a_new_folder_is_created_with_the_marker(tmp_path):
    store = make_store(tmp_path / "new" / "content")
    assert (store.root / MARKER).is_file()


def test_an_existing_empty_folder_is_accepted(tmp_path):
    (tmp_path / "empty").mkdir()
    assert (make_store(tmp_path / "empty").root / MARKER).is_file()


def test_a_folder_holding_other_files_is_refused(tmp_path):
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "important.docx").write_bytes(b"x")
    with pytest.raises(UnsafeRoot):
        make_store(tmp_path / "busy")
    assert sorted(p.name for p in (tmp_path / "busy").iterdir()) == ["important.docx"]


def test_a_drive_root_or_relative_folder_is_refused(tmp_path):
    with pytest.raises(UnsafeRoot):
        make_store(Path(tmp_path.anchor))
    with pytest.raises(UnsafeRoot):
        make_store(Path("relative/content"))


def test_a_file_is_refused_as_the_folder(tmp_path):
    (tmp_path / "file").write_bytes(b"x")
    with pytest.raises(UnsafeRoot):
        make_store(tmp_path / "file")


# Disk space


@pytest.mark.parametrize(
    ("free", "level"),
    [
        (25 * GB, "ok"),
        (25 * GB - 1, "warn"),
        (15 * GB, "warn"),
        (15 * GB - 1, "refuse_new"),
        (8 * GB, "refuse_new"),
        (8 * GB - 1, "pause"),
    ],
)
def test_disk_levels(root, free, level):
    store = make_store(root, disk_usage=FakeDisk(free=free))
    assert store.disk_state().level == level and store.disk_state().free_bytes == free


def test_writes_stop_below_the_pause_threshold(root):
    store = make_store(root, disk_usage=FakeDisk(free=8 * GB - 1))
    with pytest.raises(StorageRefused) as refused:
        store.put("owned", ORG_A, PAGE)
    assert refused.value.reason == "disk_low" and blob_files(store) == []


def test_a_write_that_would_cross_the_pause_threshold_is_refused(root):
    data = noise(5000, 1)
    store = make_store(root, disk_usage=FakeDisk(free=8 * GB + 100))
    with pytest.raises(StorageRefused):
        store.put("owned", ORG_A, data)


def test_between_pause_and_refuse_running_crawls_write_but_new_crawls_are_refused(root):
    store = make_store(root, disk_usage=FakeDisk(free=10 * GB))
    assert store.put("owned", ORG_A, PAGE).created
    admission = store.admission("owned", ORG_A)
    assert (admission.allowed, admission.reason, admission.disk.level) == (False, "disk_low", "refuse_new")


def test_new_crawls_are_allowed_with_enough_space_and_budget(store):
    admission = store.admission("owned", ORG_A)
    assert admission.allowed and admission.reason is None and admission.disk.level == "ok"


# Budgets and usage


def small_budget_store(root, *, org=10**9, mode=10**9, public_org=10**9, public_mode=10**9):
    return make_store(
        root,
        budgets=Budgets(
            mode_bytes={"owned": mode, "public": public_mode},
            organization_bytes={"owned": org, "public": public_org},
        ),
    )


def test_the_organization_budget_stops_new_content(root):
    store = small_budget_store(root, org=300)
    first = store.put("owned", ORG_A, noise(200, 1))
    with pytest.raises(StorageRefused) as refused:
        store.put("owned", ORG_A, noise(200, 2))
    assert refused.value.reason == "budget_organization" and len(blob_files(store)) == 1
    assert not store.put("owned", ORG_A, noise(200, 1)).created  # reuse needs no new space
    assert store.get("owned", ORG_A, first.sha256) == noise(200, 1)
    assert store.put("owned", ORG_B, noise(200, 2)).created  # another organization is unaffected


def test_the_mode_budget_covers_all_organizations(root):
    store = small_budget_store(root, mode=300)
    store.put("owned", ORG_A, noise(200, 1))
    with pytest.raises(StorageRefused) as refused:
        store.put("owned", ORG_B, noise(200, 2))
    assert refused.value.reason == "budget_mode"


def test_owned_and_public_budgets_are_separate(root):
    store = small_budget_store(root, org=300, mode=300)
    store.put("owned", ORG_A, noise(200, 1))
    assert store.put("public", ORG_A, noise(200, 2)).created
    with pytest.raises(StorageRefused):
        store.put("owned", ORG_A, noise(200, 3))


def test_a_full_budget_refuses_new_crawls(root):
    store = small_budget_store(root, org=300)
    store.put("owned", ORG_A, noise(250, 1))
    assert store.admission("owned", ORG_A).allowed  # about 270 of 300 bytes used
    store = small_budget_store(root, org=250)
    assert store.admission("owned", ORG_A).reason == "budget_organization"
    assert store.admission("owned", ORG_B).allowed
    store = small_budget_store(root, mode=250)
    assert store.admission("owned", ORG_B).reason == "budget_mode"
    assert store.admission("public", ORG_A).allowed


def test_usage_is_counted_per_organization_and_mode(store):
    a = store.put("owned", ORG_A, PAGE)
    b = store.put("owned", ORG_B, PAGE + b"!")
    p = store.put("public", ORG_A, PAGE)
    assert store.usage("owned", ORG_A).blob_bytes == a.stored_bytes
    assert store.usage("owned").blob_bytes == a.stored_bytes + b.stored_bytes
    assert store.usage("public").blob_bytes == p.stored_bytes
    assert store.usage("owned", ORG_A) == store.usage("owned", ORG_A, fresh=True)


def test_trashed_content_still_counts_until_it_is_deleted(root):
    clock = ShiftClock()
    store = make_store(root, clock=clock)
    ref = store.put("owned", ORG_A, PAGE)
    age(blob_files(store)[0], 4000)
    store.sweep("owned", ORG_A, lambda batch: set())
    usage = store.usage("owned", ORG_A, fresh=True)
    assert (usage.blob_bytes, usage.trash_bytes, usage.total_bytes) == (0, ref.stored_bytes, ref.stored_bytes)
    clock.offset = 3601
    store.sweep("owned", ORG_A, lambda batch: set())
    assert store.usage("owned", ORG_A, fresh=True).total_bytes == 0


# Settings


def settings(**values) -> Settings:
    return Settings(database_url="postgresql+psycopg://synthetic@localhost/none", **values)


def test_default_storage_settings_match_the_approved_limits():
    s = settings()
    # The test run points ZQ_CONTENT_ROOT at a temporary folder; the declared default is on D:.
    assert Settings.model_fields["content_root"].default == Path(r"D:\ZoiQuestLocal\content")
    assert s.content_root != Settings.model_fields["content_root"].default
    assert (s.storage_owned_bytes, s.storage_public_bytes) == (10 * GB, 5 * GB)
    assert (s.storage_owned_organization_bytes, s.storage_public_organization_bytes) == (5 * GB, 2 * GB)
    assert (s.disk_warn_free_bytes, s.disk_refuse_free_bytes, s.disk_pause_free_bytes) == (
        25 * GB,
        15 * GB,
        8 * GB,
    )
    assert (s.content_gzip_level, s.content_grace_seconds) == (6, 3600)


@pytest.mark.parametrize(
    "values",
    [
        {"disk_pause_free_bytes": 16 * GB},
        {"disk_refuse_free_bytes": 30 * GB},
        {"storage_owned_organization_bytes": 11 * GB},
        {"storage_public_organization_bytes": 6 * GB},
        {"content_root": Path("relative")},
        {"content_gzip_level": 0},
        {"content_grace_seconds": 10},
    ],
)
def test_unsafe_storage_settings_are_refused(values):
    with pytest.raises(ValidationError):
        settings(**values)


def test_the_store_is_built_from_settings(tmp_path):
    s = settings(content_root=tmp_path / "configured", storage_public_organization_bytes=1 * GB)
    store = content_store(s)
    assert store.root == tmp_path / "configured" and (store.root / MARKER).is_file()
    assert store.budgets.organization_bytes == {"owned": 5 * GB, "public": 1 * GB}
    assert store.max_raw_bytes == s.max_response_bytes and store.gzip_level == 6
