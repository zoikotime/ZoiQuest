"""Retention, pinned baselines and the storage clean-up: what is kept, what is removed, dry runs,
tenant and mode separation, deleted organizations, interrupted runs, recovery, locks and the
mode budget. Crawl records here are built directly in the test database; all content is
synthetic test data.
"""

import hashlib
import os
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from app import cli
from app.crawling import service
from app.db.session import _factory
from app.models import (
    AuditEvent,
    ContentBlob,
    Crawl,
    CrawlUrl,
    Organization,
    PageImage,
    PageLink,
    PageSnapshot,
    Site,
    SiteUrl,
    StorageCleanupRun,
    StorageUsage,
    User,
)
from app.storage import accounting, cleanup, retention
from app.storage.cleanup import CleanupBusy, check_storage, due, run_cleanup, run_scheduled
from app.storage.content_store import (
    GB,
    INSTALLATION_FILE,
    REMOVED,
    Budgets,
    ContentStore,
    DiskThresholds,
    InstallationMismatch,
    StorageRefused,
)
from tests.support.factories import make_authorized_site, make_identity
from tests.test_crawl_storage import FakeDisk, assert_usage_matches_references, post
from tests.test_crawls import ADMIN, OUTSIDER, client, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

MEMBER = "member@zoiquest.test"
HOUR = 3600
DAY = 86_400


class Clock:
    def __init__(self) -> None:
        self.t = time.time()

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def new_store(root, clock=None, *, mode_budget=10 * GB, org_budget=5 * GB) -> ContentStore:
    return ContentStore(
        root,
        budgets=Budgets(
            mode_bytes={"owned": mode_budget, "public": 5 * GB},
            organization_bytes={"owned": org_budget, "public": 2 * GB},
        ),
        thresholds=DiskThresholds(warn=25 * GB, refuse=15 * GB, pause=8 * GB),
        max_raw_bytes=5_000_000,
        clock=clock or Clock(),
        disk_usage=FakeDisk(),
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path, clock, monkeypatch) -> ContentStore:
    created = new_store(tmp_path / "content", clock)
    monkeypatch.setattr(service, "content_store", lambda settings: created)
    monkeypatch.setattr(cleanup, "content_store", lambda settings: created)
    return created


def now() -> datetime:
    return datetime.now(UTC)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _site_url(db, site, url: str) -> int:
    found = db.scalar(select(SiteUrl.id).where(SiteUrl.site_id == site.id, SiteUrl.url_hash == _hash(url)))
    if found is None:
        row = SiteUrl(organization_id=site.organization_id, site_id=site.id, url=url, url_hash=_hash(url))
        db.add(row)
        db.flush()
        found = row.id
    return found


def store_blob(db, store, org_id, data: bytes, mode="owned") -> int:
    used = accounting.lock_usage(db, org_id, mode)
    return accounting.record_blob(db, org_id, mode, store.put(mode, org_id, data, used=used))


def add_crawl(
    db, store, site, *, status="completed", days_ago=0.0, pages=None, markdown=True, **extra
) -> Crawl:
    """A crawl with stored pages: each page has its HTML, Markdown, two links and an image."""
    ended = now() - timedelta(days=days_ago)
    crawl = Crawl(
        organization_id=site.organization_id,
        site_id=site.id,
        requested_by=site.created_by,
        status=status,
        host=site.host,
        max_pages=10,
        max_depth=1,
        delay_ms=0,
        page_timeout_seconds=5,
        max_page_bytes=100_000,
        coverage="complete" if status == "completed" else None,
        created_at=ended,
        started_at=ended,
        finished_at=ended if status in ("completed", "failed", "cancelled") else None,
        **extra,
    )
    db.add(crawl)
    db.flush()
    for n, body in enumerate(pages if pages is not None else [f"<p>Crawl {crawl.id} page</p>".encode()]):
        url = f"{site.origin}/page-{n}"
        row = CrawlUrl(
            crawl_id=crawl.id,
            organization_id=site.organization_id,
            url=url,
            url_hash=_hash(url),
            depth=0,
            source="seed",
            status="completed",
        )
        db.add(row)
        db.flush()
        html_id = store_blob(db, store, site.organization_id, body)
        markdown_id = store_blob(db, store, site.organization_id, b"# " + body) if markdown else None
        snapshot = PageSnapshot(
            organization_id=site.organization_id,
            mode="owned",
            crawl_id=crawl.id,
            crawl_url_id=row.id,
            site_id=site.id,
            site_url_id=_site_url(db, site, url),
            fetched_at=ended,
            http_status=200,
            raw_bytes=len(body),
            html_blob_id=html_id,
            markdown_blob_id=markdown_id,
            extraction="ok",
            extractor_version="2",
            markdown_status="generated" if markdown else "not_attempted",
            signals={},
            links_total=2,
            links_stored=2,
            images_total=1,
            images_stored=1,
        )
        db.add(snapshot)
        db.flush()
        for position, target in enumerate(("/a", "/b")):
            db.add(
                PageLink(
                    snapshot_id=snapshot.id,
                    organization_id=site.organization_id,
                    position=position,
                    target_url_id=_site_url(db, site, site.origin + target),
                    kind="internal",
                    element="a",
                    nofollow=False,
                    rel=[],
                )
            )
        db.add(
            PageImage(
                snapshot_id=snapshot.id,
                organization_id=site.organization_id,
                position=0,
                src_url_id=_site_url(db, site, site.origin + "/i.png"),
                alt="",
                has_size=True,
                srcset=False,
            )
        )
    db.commit()
    return crawl


def pages_of(db, crawl_id) -> int:
    return db.scalar(select(func.count(PageSnapshot.id)).where(PageSnapshot.crawl_id == crawl_id))


def reload(db, crawl) -> Crawl | None:
    crawl_id = inspect(crawl).identity[0]  # read without loading: the row may be gone
    db.expire_all()
    return db.scalar(select(Crawl).where(Crawl.id == crawl_id))


def every_file(root) -> dict[str, int]:
    return {str(p.relative_to(root)): p.stat().st_size for p in root.rglob("*") if p.is_file()}


def counts(db) -> dict:
    db.expire_all()
    return {
        model.__tablename__: db.scalar(select(func.count()).select_from(model))
        for model in (Crawl, CrawlUrl, PageSnapshot, PageLink, PageImage, ContentBlob, SiteUrl)
    } | {"usage": db.execute(select(StorageUsage.organization_id, StorageUsage.stored_bytes)).all()}


def clean(settings, store, *, dry_run=False, at=None):
    return run_cleanup(settings, _factory(), store=store, dry_run=dry_run, at=at)


def bind(settings, store) -> None:
    """The first clean-up of a folder binds it to this database."""
    assert clean(settings, store).first_bound


def blob_id(db, org_id, data: bytes, mode="owned") -> int | None:
    db.expire_all()
    return db.scalar(
        select(ContentBlob.id).where(
            ContentBlob.organization_id == org_id,
            ContentBlob.mode == mode,
            ContentBlob.sha256 == hashlib.sha256(data).hexdigest(),
        )
    )


SHARED = b"<p>The same footer page in every crawl</p>"


# Retention policy


def test_owned_sites_keep_their_latest_five_crawls_and_the_pinned_baseline(
    client, setup, settings, db, store, clock
):
    org, site = setup
    crawls = [
        add_crawl(db, store, site, days_ago=70 - 10 * n, pages=[SHARED, f"<p>{n}</p>".encode()])
        for n in range(7)
    ]
    oldest, second = crawls[0], crawls[1]
    assert post(client, org, oldest.id, "pin").status_code == 200
    clock.advance(2 * HOUR)  # files are older than the grace period

    report = clean(settings, store)

    kept = [c for c in crawls if c is not second]
    assert [pages_of(db, c.id) for c in kept] == [2] * 6
    assert pages_of(db, second.id) == 0
    removed = reload(db, second)
    assert removed.pages_removed_at is not None and removed.status == "completed"
    assert removed.coverage == "complete"  # the summary stays
    assert db.scalar(select(func.count(CrawlUrl.id)).where(CrawlUrl.crawl_id == second.id)) == 2
    assert (
        report.crawls_pages_removed,
        report.pages_removed,
        report.links_removed,
        report.images_removed,
    ) == (
        1,
        2,
        4,
        2,
    )
    # Its own page and Markdown were released; the shared page is still used by other crawls.
    assert blob_id(db, org.id, b"<p>1</p>") is None and blob_id(db, org.id, b"# <p>1</p>") is None
    assert blob_id(db, org.id, SHARED) is not None
    assert report.content_released == 2 and report.moved_to_trash == 2
    assert store.get("owned", org.id, hashlib.sha256(SHARED).hexdigest()) == SHARED
    assert_usage_matches_references(db, org)

    body = client.get(f"/v1/orgs/{org.id}/crawls/{second.id}", headers={"X-ZoiQuest-Test-User": ADMIN}).json()
    assert body["pagesRemovedAt"] and body["progress"]["pagesStored"] == 0 and body["pinnedAt"] is None
    pinned = client.get(
        f"/v1/orgs/{org.id}/crawls/{oldest.id}", headers={"X-ZoiQuest-Test-User": ADMIN}
    ).json()
    assert pinned["pinnedAt"] and pinned["pagesRemovedAt"] is None and pinned["progress"]["pagesStored"] == 2
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "crawl.pages_removed"))
    assert event.target_id == str(second.id) and event.detail["reason"] == "beyond_kept"

    # Unpinned, the old baseline is the oldest of six and loses its pages at the next run.
    assert (
        client.delete(
            f"/v1/orgs/{org.id}/crawls/{oldest.id}/pin", headers={"X-ZoiQuest-Test-User": ADMIN}
        ).json()["pinnedAt"]
        is None
    )
    clean(settings, store)
    assert pages_of(db, oldest.id) == 0 and pages_of(db, crawls[2].id) == 2
    assert_usage_matches_references(db, org)


def test_a_dry_run_changes_nothing_and_matches_what_is_then_removed(setup, settings, db, store, clock):
    org, site = setup
    for n in range(7):
        add_crawl(db, store, site, days_ago=80 - n, pages=[SHARED, f"<p>{n}</p>".encode()])
    add_crawl(db, store, site, status="failed", days_ago=40)
    clock.advance(2 * HOUR)
    before_rows, before_files = counts(db), every_file(store.root)

    preview = clean(settings, store, dry_run=True)

    assert counts(db) == before_rows and every_file(store.root) == before_files
    assert not (store.root / INSTALLATION_FILE).exists()  # not even the folder's binding
    assert preview.dry_run and preview.crawls_pages_removed == 3
    run = db.scalar(select(StorageCleanupRun).order_by(StorageCleanupRun.id.desc()))
    assert (run.status, run.dry_run, run.report["crawls_pages_removed"]) == ("completed", True, 3)

    applied = clean(settings, store)
    fields = ("crawls_pages_removed", "pages_removed", "links_removed", "images_removed", "content_released")
    assert [getattr(applied, f) for f in fields] == [getattr(preview, f) for f in fields] == [3, 5, 10, 5, 6]
    assert applied.bytes_released == preview.bytes_released > 0
    assert_usage_matches_references(db, org)


def test_failed_and_cancelled_crawls_keep_pages_for_thirty_days_and_active_crawls_are_never_touched(
    setup, settings, db, store
):
    org, site = setup
    failed = add_crawl(db, store, site, status="failed", days_ago=31)
    cancelled = add_crawl(db, store, site, status="cancelled", days_ago=29)
    running = add_crawl(db, store, site, status="running", days_ago=900)
    clean(settings, store, at=now() + timedelta(hours=12))
    assert pages_of(db, failed.id) == 0 and reload(db, failed).pages_removed_at is not None
    assert pages_of(db, cancelled.id) == 1  # 29.5 days: still within 30
    assert pages_of(db, running.id) == 1 and reload(db, running).pages_removed_at is None
    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "crawl.pages_removed", AuditEvent.target_id == str(failed.id)
        )
    )
    assert event.detail["reason"] == "unfinished_expired"

    clean(settings, store, at=now() + timedelta(days=3))
    assert pages_of(db, cancelled.id) == 0
    # Two years on, the running crawl still has its pages and its summary.
    clean(settings, store, at=now() + timedelta(days=1000))
    assert pages_of(db, running.id) == 1 and reload(db, running) is not None


def test_paused_crawls_are_never_touched(setup, settings, db, store):
    org, site = setup
    paused = add_crawl(
        db, store, site, status="paused", days_ago=900, pause_reason="disk_low", paused_at=now()
    )
    clean(settings, store, at=now() + timedelta(days=1000))
    assert pages_of(db, paused.id) == 1 and reload(db, paused).status == "paused"


def test_summaries_expire_after_24_months_unless_pinned_or_still_holding_pages(setup, settings, db, store):
    org, site = setup
    old_failed = add_crawl(db, store, site, status="failed", days_ago=800)
    old_failed_id = old_failed.id
    newest = add_crawl(db, store, site, days_ago=750)  # the site's only completed crawl: keeps pages
    first = clean(settings, store)
    # Pages first; the summary of the failed crawl goes at the next run.
    assert pages_of(db, old_failed.id) == 0 and first.summaries_removed == 0
    second = clean(settings, store)
    assert second.summaries_removed == 1 and reload(db, old_failed) is None
    assert db.scalar(select(func.count(CrawlUrl.id)).where(CrawlUrl.crawl_id == old_failed_id)) == 0
    assert reload(db, newest) is not None and pages_of(db, newest.id) == 1
    assert db.scalar(select(AuditEvent.id).where(AuditEvent.action == "crawl.summary_removed"))

    # A pinned crawl keeps both, whatever its age.
    for n in range(6):
        add_crawl(db, store, site, days_ago=10 - n)
    db.execute(update(Crawl).where(Crawl.id == newest.id).values(pinned_at=now()))
    db.commit()
    clean(settings, store, at=now() + timedelta(days=2000))
    assert reload(db, newest) is not None and pages_of(db, newest.id) == 1
    assert_usage_matches_references(db, org)


def test_the_public_policy_keeps_fewer_crawls_for_less_time(settings):
    policies = retention.policies(settings)
    assert policies["owned"] == retention.Policy(5, None, 30, 730)
    assert policies["public"] == retention.Policy(3, 90, 7, 365)


# Deletion safety


def test_content_a_page_still_uses_is_never_released(setup, settings, db, store):
    org, site = setup
    crawl = add_crawl(db, store, site, pages=[SHARED])
    shared = blob_id(db, org.id, SHARED)
    accounting.lock_usage(db, org.id, "owned")
    assert accounting.release_blobs(db, org.id, "owned", candidates={shared}) == []
    db.commit()
    # Even a direct delete is refused by the database while a snapshot refers to it.
    with pytest.raises(IntegrityError):
        db.execute(delete(ContentBlob).where(ContentBlob.id == shared))
        db.commit()
    db.rollback()
    assert pages_of(db, crawl.id) == 1 and blob_id(db, org.id, SHARED) == shared
    # A pinned crawl cannot lose its pages, and only a completed crawl can be pinned.
    with pytest.raises(IntegrityError):
        db.execute(update(Crawl).where(Crawl.id == crawl.id).values(pinned_at=now(), pages_removed_at=now()))
        db.commit()
    db.rollback()


def test_organizations_and_modes_stay_separate(setup, settings, db, store, clock, other_origin):
    org, site = setup
    outsider = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    other_user = db.scalar(select(User).where(User.email == OUTSIDER))
    other_site = make_authorized_site(db, outsider, other_user, other_origin)
    mine = [
        add_crawl(db, store, site, days_ago=10 - n, pages=[SHARED, f"<p>mine {n}</p>".encode()])
        for n in range(6)
    ]
    theirs = add_crawl(db, store, other_site, days_ago=100, pages=[SHARED, b"<p>mine 0</p>"])
    public_id = store_blob(db, store, org.id, b"<p>mine 0</p>", mode="public")
    db.commit()
    their_files = every_file(store.root / "owned" / str(outsider.id))
    their_usage = db.get(StorageUsage, (outsider.id, "owned")).stored_bytes
    clock.advance(2 * HOUR)

    clean(settings, store)  # at = now: the public reference, unused by any page, is still recent

    assert pages_of(db, mine[0].id) == 0 and pages_of(db, theirs.id) == 2
    assert blob_id(db, org.id, b"<p>mine 0</p>") is None
    # The other organization's identical content, and the same content in public storage, stay.
    assert blob_id(db, outsider.id, b"<p>mine 0</p>") is not None
    assert blob_id(db, org.id, b"<p>mine 0</p>", mode="public") == public_id
    assert every_file(store.root / "owned" / str(outsider.id)) == their_files
    db.expire_all()
    assert db.get(StorageUsage, (outsider.id, "owned")).stored_bytes == their_usage
    sha = hashlib.sha256(b"<p>mine 0</p>").hexdigest()
    assert store.get("public", org.id, sha) == b"<p>mine 0</p>"
    assert not store.exists("owned", org.id, sha) and store.exists("owned", outsider.id, sha)
    assert_usage_matches_references(db, org)


def test_references_and_files_nothing_uses_are_removed_after_the_grace_period(
    setup, settings, db, store, clock
):
    org, site = setup
    add_crawl(db, store, site, pages=[b"<p>left behind</p>"])
    db.execute(delete(Site).where(Site.id == site.id))  # crawls and snapshots go with the site
    db.commit()
    loose = store.put("owned", org.id, b"<p>never recorded</p>")
    part = store.root / "owned" / str(org.id) / "tmp" / "interrupted.part"
    part.write_bytes(b"half a write")
    quarantine = store.root / "owned" / str(org.id) / "quarantine"
    quarantine.mkdir()
    old_bad = quarantine / f"{'a' * 64}.{int(clock() - 31 * DAY)}.gz"
    new_bad = quarantine / f"{'b' * 64}.{int(clock() - 29 * DAY)}.gz"
    old_bad.write_bytes(b"bad")
    new_bad.write_bytes(b"bad")

    recent = clean(settings, store)  # nothing is old enough yet
    assert recent.orphaned_released == 0 and recent.moved_to_trash == 0 and part.exists()
    assert recent.quarantine_purged == 1 and not old_bad.exists() and new_bad.exists()

    clock.advance(2 * HOUR)
    later = clean(settings, store, at=now() + timedelta(hours=2))
    assert later.orphaned_released == 2 and later.orphaned_bytes_released > 0
    assert later.moved_to_trash == 3 and later.partial_files_removed == 1 and not part.exists()
    assert_usage_matches_references(db, org)
    assert db.get(StorageUsage, (org.id, "owned")).stored_bytes == 0

    # Recovery: content in trash can still be read back until the trash is emptied.
    assert store.get("owned", org.id, loose.sha256) == b"<p>never recorded</p>"
    clock.advance(4 * HOUR)
    emptied = clean(settings, store, at=now() + timedelta(hours=6))
    assert emptied.trash_purged == 2 and emptied.moved_to_trash == 1  # the file read back went again
    assert not any((store.root / "owned" / str(org.id) / "blobs").rglob("*.gz"))


def test_content_stored_again_after_release_survives_the_trash_being_emptied(
    setup, settings, db, store, clock
):
    org, site = setup
    add_crawl(db, store, site, status="failed", days_ago=40, pages=[b"<p>comes back</p>"], markdown=False)
    clock.advance(2 * HOUR)
    clean(settings, store)
    sha = hashlib.sha256(b"<p>comes back</p>").hexdigest()
    assert not store.exists("owned", org.id, sha)
    add_crawl(db, store, site, pages=[b"<p>comes back</p>"], markdown=False)  # a new crawl finds it again
    clock.advance(4 * HOUR)
    report = clean(settings, store, at=now() + timedelta(hours=6))
    assert report.trash_purged == 1 and store.get("owned", org.id, sha) == b"<p>comes back</p>"
    assert_usage_matches_references(db, org)


# Interrupted runs and errors


class Crash(BaseException):
    """Stands for the process being stopped."""


def test_an_interrupted_cleanup_leaves_each_crawl_untouched_or_fully_handled(
    setup, settings, db, store, clock, monkeypatch
):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=20 - n) for n in range(7)]
    real, calls = retention.remove_pages, []

    def crash_on_second(session, item, at):
        calls.append(item.crawl_id)
        if len(calls) == 2:
            raise Crash
        return real(session, item, at)

    monkeypatch.setattr(retention, "remove_pages", crash_on_second)
    with pytest.raises(Crash):
        clean(settings, store)
    run = db.scalar(select(StorageCleanupRun).order_by(StorageCleanupRun.id.desc()))
    assert run.status == "failed" and run.finished_at is not None
    removed = [c for c in crawls[:2] if pages_of(db, c.id) == 0]
    assert len(removed) == 1 and reload(db, removed[0]).pages_removed_at is not None
    assert_usage_matches_references(db, org)

    monkeypatch.setattr(retention, "remove_pages", real)
    clock.advance(2 * HOUR)
    report = clean(settings, store)
    assert report.crawls_pages_removed == 1
    assert [pages_of(db, c.id) for c in crawls] == [0, 0, 1, 1, 1, 1, 1]
    assert_usage_matches_references(db, org)


def test_one_crawl_that_cannot_be_handled_does_not_stop_the_others(setup, settings, db, store, monkeypatch):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=20 - n) for n in range(8)]
    real = retention.remove_pages

    def fail_first(session, item, at):
        if item.crawl_id == crawls[0].id:
            raise RuntimeError("a database error")
        return real(session, item, at)

    monkeypatch.setattr(retention, "remove_pages", fail_first)
    report = clean(settings, store)
    assert report.crawls_pages_removed == 2 and report.errors == [f"pages:{crawls[0].id}:RuntimeError"]
    assert pages_of(db, crawls[0].id) == 1 and pages_of(db, crawls[1].id) == 0
    assert_usage_matches_references(db, org)


def test_storage_check_finds_problems_and_can_recount_usage(setup, settings, db, store):
    org, site = setup
    add_crawl(db, store, site, pages=[b"<p>checked</p>"])
    [ok] = check_storage(settings, _factory(), store=store, verify_content=True)
    assert ok.consistent and ok.reference_rows == 2 and ok.files_without_reference == 0

    db.execute(update(StorageUsage).where(StorageUsage.organization_id == org.id).values(stored_bytes=1))
    db.commit()
    sha = hashlib.sha256(b"<p>checked</p>").hexdigest()
    path = store.root / "owned" / str(org.id) / "blobs" / sha[:2] / sha[2:4] / f"{sha}.gz"
    os.remove(path)
    [bad] = check_storage(settings, _factory(), store=store)
    assert not bad.consistent and bad.usage_bytes == 1 and bad.references_without_file == [sha]
    [fixed] = check_storage(settings, _factory(), store=store, fix_usage=True)
    assert fixed.usage_corrected
    assert_usage_matches_references(db, org)


# Organizations that no longer exist, and the folder's database


def test_files_of_a_deleted_organization_are_set_aside_then_deleted(
    setup, settings, db, store, clock, tmp_path
):
    org, site = setup
    bind(settings, store)
    make_identity(db, "gone@zoiquest.test", "Deleted test organization")
    gone = db.scalar(select(Organization).where(Organization.name == "Deleted test organization"))
    store_blob(db, store, gone.id, b"<p>of a deleted organization</p>")
    add_crawl(db, store, site, pages=[b"<p>kept</p>"])
    db.execute(delete(Organization).where(Organization.id == gone.id))
    db.commit()
    stranger = store.root / "owned" / "not-an-organization"
    stranger.mkdir()
    (stranger / "note.txt").write_text("left alone")
    mine = every_file(store.root / "owned" / str(org.id))

    waiting = clean(settings, store)
    assert waiting.organization_folders_waiting == 1 and (store.root / "owned" / str(gone.id)).is_dir()
    clock.advance(2 * HOUR)
    aside = clean(settings, store)
    assert (aside.organization_folders_set_aside, aside.organization_files_set_aside) == (1, 1)
    assert not (store.root / "owned" / str(gone.id)).exists()
    [set_aside] = list((store.root / REMOVED).iterdir())
    assert set_aside.name.startswith(f"owned.{gone.id}.")
    clock.advance(6 * DAY)
    assert clean(settings, store).removed_folders_deleted == 0  # kept 7 days
    clock.advance(2 * DAY)
    deleted = clean(settings, store)
    assert (deleted.removed_folders_deleted, deleted.removed_files_deleted) == (1, 1)
    assert not set_aside.exists()
    assert (stranger / "note.txt").read_text() == "left alone"
    assert every_file(store.root / "owned" / str(org.id)) == mine


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows feature")
def test_deleting_a_set_aside_folder_never_follows_a_junction(setup, settings, db, store, clock, tmp_path):
    import _winapi

    org, site = setup
    bind(settings, store)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("must survive")
    gone = store.root / "owned" / str(uuid.uuid4())
    (gone / "blobs").mkdir(parents=True)
    (gone / "blobs" / "x.gz").write_bytes(b"x")
    _winapi.CreateJunction(str(outside), str(gone / "trash"))
    old = clock() - 2 * HOUR
    os.utime(gone / "blobs" / "x.gz", (old, old))
    aside = clean(settings, store)
    assert aside.organization_folders_set_aside == 1 and aside.links_left_in_place == 1
    clock.advance(8 * DAY)
    deleted = clean(settings, store)
    assert deleted.removed_files_deleted == 1 and deleted.links_left_in_place == 1
    assert (outside / "precious.txt").read_text() == "must survive"


def test_the_first_cleanup_binds_the_folder_and_leaves_unknown_organizations_alone(
    setup, settings, db, store, clock
):
    unknown = store.root / "owned" / str(uuid.uuid4())
    (unknown / "blobs").mkdir(parents=True)
    (unknown / "blobs" / "x.gz").write_bytes(b"x")
    clock.advance(2 * HOUR)
    preview = clean(settings, store, dry_run=True)
    assert preview.first_bound and preview.organization_folders_left_unbound == 1
    first = clean(settings, store)
    assert first.first_bound and first.organization_folders_left_unbound == 1 and unknown.is_dir()
    installation = db.scalar(text("SELECT installation_id FROM installation"))
    assert (store.root / INSTALLATION_FILE).read_text().strip() == str(installation)
    second = clean(settings, store)
    assert not second.first_bound and second.organization_folders_set_aside == 1


def test_a_folder_of_another_database_is_refused(setup, settings, db, store, clock):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=20 - n) for n in range(7)]
    (store.root / INSTALLATION_FILE).write_text(str(uuid.uuid4()))
    clock.advance(2 * HOUR)
    before_rows, before_files = counts(db), every_file(store.root)
    with pytest.raises(InstallationMismatch):
        clean(settings, store)
    assert counts(db) == before_rows and every_file(store.root) == before_files
    assert pages_of(db, crawls[0].id) == 1
    run = db.scalar(select(StorageCleanupRun).order_by(StorageCleanupRun.id.desc()))
    assert run.status == "refused" and "another ZoiQuest database" in run.report["refused"]


# Locks


def test_only_one_cleanup_runs_at_a_time(setup, settings, db, store):
    with _factory()() as holder:
        holder.execute(
            text("SELECT pg_advisory_xact_lock(:n, :k)"),
            {"n": accounting.LOCK_NAMESPACE, "k": accounting.CLEANUP_LOCK},
        )
        with pytest.raises(CleanupBusy):
            clean(settings, store)
        assert run_scheduled(settings, _factory(), store) is None
    assert clean(settings, store).dry_run is False


def _in_thread(action):
    result: dict = {}

    def target():
        try:
            result["value"] = action()
        except BaseException as error:  # noqa: BLE001 - reported to the test
            result["error"] = error

    thread = threading.Thread(target=target)
    thread.start()
    return thread, result


def test_retention_waits_for_a_crawl_storing_pages_for_the_same_organization(setup, settings, db, store):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=20 - n) for n in range(6)]
    item = retention.PagesToRemove(crawls[0].id, org.id, "owned", "beyond_kept")
    with _factory()() as writer:
        accounting.lock_usage(writer, org.id, "owned")  # a crawl is storing a page
        with _factory()() as remover:
            thread, result = _in_thread(lambda: retention.remove_pages(remover, item, now()))
            thread.join(0.5)
            waited = thread.is_alive()
            on_mode_lock = db.scalar(
                text("SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'advisory'")
            )
            db.rollback()
            writer.commit()  # released before any assertion, so a failure cannot leave a thread waiting
            thread.join(10)
    # It waited for the page to be committed, on the mode's lock, before touching any row (so the
    # two cannot deadlock).
    assert waited and on_mode_lock == 1
    assert result["value"].pages == 1


def test_two_organizations_cannot_overshoot_the_mode_budget_together(setup, db, tmp_path):
    org, _site = setup
    outsider = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    store = new_store(tmp_path / "content", mode_budget=5000)
    first_content, second_content = os.urandom(3000), os.urandom(3000)  # do not compress
    with _factory()() as first, _factory()() as second:
        used = accounting.lock_usage(first, org.id, "owned")
        accounting.record_blob(first, org.id, "owned", store.put("owned", org.id, first_content, used=used))

        def store_second():
            used = accounting.lock_usage(second, outsider.id, "owned")
            return store.put("owned", outsider.id, second_content, used=used)

        thread, result = _in_thread(store_second)
        thread.join(0.5)
        waited = thread.is_alive()
        first.commit()
        thread.join(10)
        second.rollback()
    assert waited  # the second organization waited for the first one's commit
    assert isinstance(result.get("error"), StorageRefused) and result["error"].reason == "budget_mode"


# Pinning


def test_pinning_rules(client, setup, settings, db, store):
    org, site = setup
    make_identity(db, MEMBER, org=db.get(Organization, org.id), role="member")
    first, second = add_crawl(db, store, site, days_ago=2), add_crawl(db, store, site, days_ago=1)
    failed = add_crawl(db, store, site, status="failed", days_ago=1)

    refused = post(client, org, first.id, "pin", user=MEMBER)
    assert refused.status_code == 403
    assert (
        db.scalar(
            select(AuditEvent.outcome).where(
                AuditEvent.action == "crawl.pin", AuditEvent.target_id == str(first.id)
            )
        )
        == "refused"
    )
    assert post(client, org, failed.id, "pin").json()["error"]["code"] == "crawl_not_pinnable"
    other_org = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    assert post(client, other_org, first.id, "pin", user=OUTSIDER).status_code == 404

    assert post(client, org, first.id, "pin").json()["pinnedAt"]
    assert post(client, org, first.id, "pin").status_code == 200  # pinning again changes nothing
    assert post(client, org, second.id, "pin").json()["pinnedAt"]
    assert reload(db, first).pinned_at is None  # one baseline per site: the earlier one is unpinned
    event = db.scalar(
        select(AuditEvent).where(AuditEvent.action == "crawl.pin", AuditEvent.target_id == str(second.id))
    )
    assert event.detail["replaced"] == str(first.id) and event.actor_user_id is not None

    db.execute(update(Crawl).where(Crawl.id == first.id).values(pages_removed_at=now()))
    db.commit()
    assert post(client, org, first.id, "pin").json()["error"]["code"] == "crawl_pages_removed"
    member_unpin = client.delete(
        f"/v1/orgs/{org.id}/crawls/{second.id}/pin", headers={"X-ZoiQuest-Test-User": MEMBER}
    )
    assert member_unpin.status_code == 403 and reload(db, second).pinned_at is not None


# The worker's schedule and the command


def test_the_worker_runs_the_cleanup_when_due(setup, settings, db, store):
    assert due(db, settings)
    assert run_scheduled(settings, _factory(), store) is not None
    db.rollback()
    assert not due(db, settings) and run_scheduled(settings, _factory(), store) is None
    assert due(db, settings, at=now() + timedelta(hours=25))
    assert not due(db, settings.model_copy(update={"storage_cleanup_interval_hours": 0}))
    runs = db.scalars(select(StorageCleanupRun.trigger)).all()
    assert runs == ["worker"]


def test_a_dry_run_does_not_count_as_the_scheduled_cleanup(setup, settings, db, store):
    clean(settings, store, dry_run=True)
    assert due(db, settings)


def test_the_command_is_a_dry_run_unless_asked_to_apply(
    setup, settings, db, store, clock, monkeypatch, capsys
):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=20 - n) for n in range(6)]
    monkeypatch.setattr(sys, "argv", ["app.cli", "storage-cleanup"])
    cli.main()
    out = capsys.readouterr().out
    assert "Dry run: nothing was changed" in out and "Would remove the stored pages of 1 crawls" in out
    assert pages_of(db, crawls[0].id) == 1
    monkeypatch.setattr(sys, "argv", ["app.cli", "storage-cleanup", "--apply"])
    cli.main()
    assert "Removed the stored pages of 1 crawls" in capsys.readouterr().out
    assert pages_of(db, crawls[0].id) == 0

    monkeypatch.setattr(sys, "argv", ["app.cli", "storage-check"])
    cli.main()
    assert "0 with problems" in capsys.readouterr().out
    db.execute(update(StorageUsage).where(StorageUsage.organization_id == org.id).values(stored_bytes=1))
    db.commit()
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1 and "PROBLEM" in capsys.readouterr().out


def test_deleting_an_organization_removes_its_records_and_then_its_files(
    setup, settings, db, store, clock, other_origin
):
    org, site = setup
    bind(settings, store)
    outsider = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    other_user = db.scalar(select(User).where(User.email == OUTSIDER))
    other_site = make_authorized_site(db, outsider, other_user, other_origin)
    for n in range(2):
        add_crawl(db, store, other_site, days_ago=5 - n, pages=[SHARED, f"<p>theirs {n}</p>".encode()])
    add_crawl(db, store, site, pages=[SHARED])
    mine = every_file(store.root / "owned" / str(org.id))
    db.execute(delete(Organization).where(Organization.id == outsider.id))
    db.commit()
    assert (
        db.scalar(select(func.count(ContentBlob.id)).where(ContentBlob.organization_id == outsider.id)) == 0
    )
    clock.advance(2 * HOUR)
    report = clean(settings, store)
    assert report.organization_folders_set_aside == 1 and report.organization_files_set_aside == 6
    assert every_file(store.root / "owned" / str(org.id)) == mine
    assert_usage_matches_references(db, org)


def test_a_crawl_pinned_after_the_plan_keeps_its_pages(client, setup, settings, db, store):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=20 - n) for n in range(6)]
    plan = retention.plan(db, settings, now())
    db.rollback()
    assert [p.crawl_id for p in plan.pages] == [crawls[0].id]
    assert post(client, org, crawls[0].id, "pin").status_code == 200  # pinned while the clean-up runs
    assert retention.remove_pages(db, plan.pages[0], now()) is None
    assert pages_of(db, crawls[0].id) == 1 and reload(db, crawls[0]).pinned_at is not None
