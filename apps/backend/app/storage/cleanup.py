"""The storage clean-up: retention, content nothing refers to, and files left behind.

    python -m app.cli storage-cleanup            shows what would be removed (a dry run)
    python -m app.cli storage-cleanup --apply    removes it

An idle worker also runs it every storage_cleanup_interval_hours. Steps, in order:
1. Retention (app.storage.retention): remove the stored pages of crawls the policy no longer
   keeps, then expired crawl summaries.
2. Release content references no page snapshot uses, unused for the grace period (left by a
   deleted site or crawl).
3. Sweep each organization's files: partial writes and files without a reference go to trash
   once older than the grace period, trash is deleted after a further grace period, quarantined
   files after content_quarantine_days.
4. Set aside the folders of organizations that no longer exist (once nothing in them changed for
   the grace period), and delete set-aside folders after content_removed_organization_days.

Only one clean-up runs at a time. The content folder records which database it belongs to; a
clean-up against a folder of another database is refused before anything is read or changed.
A dry run changes nothing, not even that record.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.models import ContentBlob, Installation, Organization, StorageCleanupRun, StorageUsage
from app.sites import opt_outs
from app.storage import accounting, retention
from app.storage.content_store import (
    MODES,
    ContentStore,
    InstallationMismatch,
    content_store,
)

log = logging.getLogger("zoiquest.storage")
DAY = 86_400


class CleanupBusy(Exception):
    """Another clean-up is running."""


@dataclass
class CleanupReport:
    dry_run: bool
    # Retention
    crawls_pages_removed: int = 0
    pages_removed: int = 0
    links_removed: int = 0
    images_removed: int = 0
    content_released: int = 0
    bytes_released: int = 0
    summaries_removed: int = 0
    crawls_skipped: int = 0  # pinned, or no longer due, when their turn came
    # Public data of sites whose owners opted out, left after the opt-out (app.sites.opt_outs)
    opted_out_hosts: int = 0
    # References left by deleted sites or crawls
    orphaned_released: int = 0
    orphaned_bytes_released: int = 0
    # Files
    partial_files_removed: int = 0
    moved_to_trash: int = 0
    restored: int = 0
    trash_purged: int = 0
    quarantine_purged: int = 0
    kept_referenced: int = 0
    kept_recent: int = 0
    skipped_in_use: int = 0
    ignored_unknown_files: int = 0
    # Organizations that no longer exist
    organization_folders_set_aside: int = 0
    organization_files_set_aside: int = 0
    organization_folders_waiting: int = 0
    organization_folders_left_unbound: int = 0  # first clean-up of this folder: left in place
    removed_folders_deleted: int = 0
    removed_files_deleted: int = 0
    links_left_in_place: int = 0
    first_bound: bool = False
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def now() -> datetime:
    return datetime.now(UTC)


def run_cleanup(
    settings,
    sessions: sessionmaker,
    *,
    store: ContentStore | None = None,
    dry_run: bool = True,
    trigger: str = "command",
    at: datetime | None = None,
) -> CleanupReport:
    """Runs the clean-up and records it. Raises CleanupBusy when another one is running, and
    InstallationMismatch when the content folder belongs to another database."""
    store = store or content_store(settings)
    at = at or now()
    with sessions() as lock:
        if not lock.scalar(
            text("SELECT pg_try_advisory_xact_lock(CAST(:namespace AS integer), CAST(:key AS integer))"),
            {"namespace": accounting.LOCK_NAMESPACE, "key": accounting.CLEANUP_LOCK},
        ):
            raise CleanupBusy("Another storage clean-up is running.")
        with sessions() as session:
            run = StorageCleanupRun(trigger=trigger, dry_run=dry_run, status="running", report={})
            session.add(run)
            session.commit()
            report = CleanupReport(dry_run=dry_run)
            try:
                installation = session.scalar(select(Installation.installation_id))
                if installation is None:
                    raise InstallationMismatch(
                        "This database has no installation record. Run the migrations."
                    )
                report.first_bound = store.check_installation(installation, record=not dry_run)
                _opted_out(session, report, at)
                _retention(session, settings, store, report, at)
                _orphaned_references(session, settings, report, at)
                _files(session, settings, store, report)
            except InstallationMismatch as refused:
                session.rollback()
                _finish(session, run.id, "refused", report.as_dict() | {"refused": str(refused)})
                raise
            except BaseException:
                session.rollback()
                _finish(session, run.id, "failed", report)
                raise
            _finish(session, run.id, "completed", report)
    return report


def due(session: Session, settings, at: datetime | None = None) -> bool:
    """Whether the worker's scheduled clean-up should run: enabled, and no clean-up that changed
    things completed within the interval."""
    if settings.storage_cleanup_interval_hours <= 0:
        return False
    last = session.scalar(
        select(StorageCleanupRun.started_at)
        .where(StorageCleanupRun.status == "completed", StorageCleanupRun.dry_run.is_(False))
        .order_by(StorageCleanupRun.started_at.desc())
        .limit(1)
    )
    return last is None or last < (at or now()) - timedelta(hours=settings.storage_cleanup_interval_hours)


def run_scheduled(
    settings, sessions: sessionmaker, store: ContentStore | None = None
) -> CleanupReport | None:
    """Called by an idle worker. Returns the report, or None when nothing was due or another
    clean-up was running. A refusal is logged and recorded, not raised."""
    with sessions() as session:
        if not due(session, settings):
            return None
    try:
        report = run_cleanup(settings, sessions, store=store, dry_run=False, trigger="worker")
    except CleanupBusy:
        return None
    except InstallationMismatch as refused:
        log.error("Storage clean-up refused: %s", refused)
        return None
    log.info(
        "Storage clean-up: pages of %d crawls removed, %d content items released, %d files to trash, "
        "%d purged",
        report.crawls_pages_removed,
        report.content_released + report.orphaned_released,
        report.moved_to_trash,
        report.trash_purged,
    )
    return report


# Steps


def _opted_out(session: Session, report: CleanupReport, at: datetime) -> None:
    """Deletes public data still stored for hosts on the opt-out list (normally deleted when the
    host was added, or when its crawl stopped)."""
    if report.dry_run:
        report.opted_out_hosts = sum(
            1 for host in opt_outs.listed_hosts(session) if any(opt_outs.remaining(session, host).values())
        )
        session.rollback()
        return
    try:
        report.opted_out_hosts = opt_outs.purge_all(session, at)
    except Exception as error:
        session.rollback()
        report.errors.append(f"opted_out:{type(error).__name__}")
        log.warning("Opted-out public data could not be deleted: %s", type(error).__name__)


def _retention(session: Session, settings, store: ContentStore, report: CleanupReport, at: datetime) -> None:
    plan = retention.plan(session, settings, at)
    if report.dry_run:
        preview = retention.preview(session, plan)
        report.crawls_pages_removed = len(plan.pages)
        report.pages_removed, report.links_removed, report.images_removed = (
            preview.pages,
            preview.links,
            preview.images,
        )
        report.content_released, report.bytes_released = preview.content, preview.bytes
        report.summaries_removed = len(plan.summaries)
        session.rollback()
        return
    for item in plan.pages:
        try:
            released = retention.remove_pages(session, item, at)
        except Exception as error:  # one crawl's failure must not stop the others
            session.rollback()
            report.errors.append(f"pages:{item.crawl_id}:{type(error).__name__}")
            log.warning("Pages of crawl %s could not be removed: %s", item.crawl_id, type(error).__name__)
            continue
        if released is None:
            report.crawls_skipped += 1
            continue
        report.crawls_pages_removed += 1
        report.pages_removed += released.pages
        report.links_removed += released.links
        report.images_removed += released.images
        report.content_released += released.content
        report.bytes_released += released.bytes
    for crawl_id in plan.summaries:
        try:
            if retention.remove_summary(session, crawl_id):
                report.summaries_removed += 1
            else:
                report.crawls_skipped += 1
        except Exception as error:
            session.rollback()
            report.errors.append(f"summary:{crawl_id}:{type(error).__name__}")


def _orphaned_references(session: Session, settings, report: CleanupReport, at: datetime) -> None:
    unused_before = at - timedelta(seconds=settings.content_grace_seconds)
    groups = retention.orphaned(session, unused_before)
    session.rollback()
    for organization_id, mode, rows, size in groups:
        if report.dry_run:
            report.orphaned_released += rows
            report.orphaned_bytes_released += size
            continue
        freed = retention.release_orphaned(session, organization_id, mode, unused_before)
        report.orphaned_released += len(freed)
        report.orphaned_bytes_released += sum(s for _sha, s in freed)


def _files(session: Session, settings, store: ContentStore, report: CleanupReport) -> None:
    organizations = {str(o) for o in session.scalars(select(Organization.id))}
    session.rollback()
    quarantine = settings.content_quarantine_days * DAY
    for mode in MODES:
        for name in store.organizations(mode):
            if name not in organizations:
                if report.first_bound:
                    # The folder was not bound to this database before: its other organization
                    # folders may belong to an earlier database, so they are only reported.
                    report.organization_folders_left_unbound += 1
                    continue
                found = store.set_aside_organization(mode, name, dry_run=report.dry_run)
                report.organization_folders_set_aside += found.folders
                report.organization_files_set_aside += found.files
                report.organization_folders_waiting += found.kept_recent
                report.skipped_in_use += found.skipped_in_use
                report.links_left_in_place += found.links_left
                continue
            org = uuid.UUID(name)

            def referenced(batch: set[str], org=org, mode=mode) -> set[str]:
                found = accounting.referenced_hashes(session, org, mode, batch)
                session.rollback()
                return found

            swept = store.sweep(mode, org, referenced, dry_run=report.dry_run, quarantine_seconds=quarantine)
            report.partial_files_removed += swept.partial_files_removed
            report.moved_to_trash += len(swept.moved_to_trash)
            report.restored += len(swept.restored)
            report.trash_purged += swept.trash_purged
            report.quarantine_purged += swept.quarantine_purged
            report.kept_referenced += swept.kept_referenced
            report.kept_recent += swept.kept_recent
            report.skipped_in_use += swept.skipped_in_use
            report.ignored_unknown_files += swept.ignored_unknown_files
    purged = store.purge_removed(settings.content_removed_organization_days * DAY, dry_run=report.dry_run)
    report.removed_folders_deleted += purged.folders
    report.removed_files_deleted += purged.files
    report.links_left_in_place += purged.links_left


def _finish(session: Session, run_id: int, status: str, report: CleanupReport | dict) -> None:
    values = report.as_dict() if isinstance(report, CleanupReport) else report
    run = session.get(StorageCleanupRun, run_id)
    run.status, run.finished_at, run.report = status, now(), values
    session.commit()


# Consistency check (read-only unless asked to correct usage)


@dataclass
class CheckResult:
    organization_id: str
    mode: str
    usage_bytes: int
    usage_rows: int
    reference_bytes: int
    reference_rows: int
    references_without_file: list[str] = field(default_factory=list)
    files_without_reference: int = 0
    quarantined_files: int = 0
    content_failed_check: list[str] = field(default_factory=list)
    usage_corrected: bool = False

    @property
    def consistent(self) -> bool:
        return (
            (self.usage_bytes, self.usage_rows) == (self.reference_bytes, self.reference_rows)
            and not self.references_without_file
            and not self.content_failed_check
        )


def check_storage(
    settings,
    sessions: sessionmaker,
    *,
    store: ContentStore | None = None,
    verify_content: bool = False,
    fix_usage: bool = False,
) -> list[CheckResult]:
    """Compares usage rows, reference rows and files for every organization and mode. Changes
    nothing, except usage rows when fix_usage is set (recounted from the reference rows)."""
    store = store or content_store(settings)
    results = []
    with sessions() as session:
        pairs = set(session.execute(select(StorageUsage.organization_id, StorageUsage.mode)).all())
        pairs |= set(session.execute(select(ContentBlob.organization_id, ContentBlob.mode).distinct()).all())
        for organization_id, mode in sorted(pairs, key=lambda p: (str(p[0]), p[1])):
            usage = session.get(StorageUsage, (organization_id, mode))
            ref_bytes, ref_rows = accounting.counted(session, organization_id, mode)
            hashes = set(
                session.scalars(
                    select(ContentBlob.sha256).where(
                        ContentBlob.organization_id == organization_id, ContentBlob.mode == mode
                    )
                )
            )
            result = CheckResult(
                str(organization_id),
                mode,
                usage.stored_bytes if usage else 0,
                usage.blobs if usage else 0,
                ref_bytes,
                ref_rows,
            )
            files = store.blob_hashes(mode, organization_id)
            result.references_without_file = sorted(hashes - files)
            result.files_without_reference = len(files - hashes)
            result.quarantined_files = len(store.quarantined(mode, organization_id))
            if verify_content:
                result.content_failed_check = store.scrub(mode, organization_id)
            if fix_usage and (result.usage_bytes, result.usage_rows) != (ref_bytes, ref_rows):
                accounting.recount_usage(session, organization_id, mode)
                session.commit()
                result.usage_corrected = True
            session.rollback()
            results.append(result)
    return results
