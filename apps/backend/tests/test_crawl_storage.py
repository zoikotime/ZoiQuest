"""Stored page content during crawls: snapshots, links, images, content references and usage;
pausing for disk space and budgets; storage failures, crashes, tenant and mode separation; the
migration. Local test website only, and all content is synthetic test data.
"""

import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select, update
from sqlalchemy.exc import DataError, IntegrityError

from app.crawling import service
from app.crawling.runner import CrawlRunner, _Job
from app.crawling.service import claim_next
from app.db.session import _factory, get_engine
from app.fetching.fetcher import SafeFetcher
from app.models import (
    AuditEvent,
    ContentBlob,
    Crawl,
    CrawlUrl,
    PageImage,
    PageLink,
    PageSnapshot,
    SiteUrl,
    StorageUsage,
)
from app.processing.html import EXTRACTOR_VERSION, process_page
from app.storage import accounting
from app.storage.content_store import GB, Budgets, ContentStore, DiskThresholds
from app.worker import run_once
from tests.conftest import BACKEND, SHOP_HOST, TEST_DB
from tests.support.coverage import recorded_coverage
from tests.support.factories import make_authorized_site, make_identity
from tests.test_crawls import ADMIN, H, Sleeps, client, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

MEMBER = "member@zoiquest.test"


class FakeDisk:
    def __init__(self, free: int = 100 * GB) -> None:
        self.free = free

    def __call__(self, path):
        return (500 * GB, 500 * GB - self.free, self.free)


def make_store(root, disk=None, *, org_budget=5 * GB, mode_budget=10 * GB) -> ContentStore:
    return ContentStore(
        root,
        budgets=Budgets(
            mode_bytes={"owned": mode_budget, "public": 5 * GB},
            organization_bytes={"owned": org_budget, "public": 2 * GB},
        ),
        thresholds=DiskThresholds(warn=25 * GB, refuse=15 * GB, pause=8 * GB),
        max_raw_bytes=5_000_000,
        disk_usage=disk or FakeDisk(),
    )


def make_runner(settings, store, worker="test-worker", **overrides) -> CrawlRunner:
    s = settings.model_copy(update=overrides) if overrides else settings
    return CrawlRunner(s, SafeFetcher(s), _factory(), worker, sleep=Sleeps(), store=store)


def run(settings, store, worker="test-worker", **overrides) -> bool:
    return run_once(make_runner(settings, store, worker, **overrides))


@pytest.fixture
def store(tmp_path, monkeypatch) -> ContentStore:
    """A store in a temporary folder, also used by the API's start and resume checks."""
    created = make_store(tmp_path / "content")
    monkeypatch.setattr(service, "content_store", lambda settings: created)
    return created


def small_site(shop) -> None:
    """Two pages: the home page and /queued-target."""
    shop.state.home_mode = "small"
    shop.state.sitemap_mode = "missing"


def get(client, org, crawl_id, user=ADMIN) -> dict:
    return client.get(f"/v1/orgs/{org.id}/crawls/{crawl_id}", headers={"X-ZoiQuest-Test-User": user}).json()


def post(client, org, crawl_id, action, user=ADMIN):
    return client.post(
        f"/v1/orgs/{org.id}/crawls/{crawl_id}/{action}", headers={"X-ZoiQuest-Test-User": user}
    )


def snapshots(db, crawl_id) -> list[PageSnapshot]:
    db.expire_all()
    return list(
        db.scalars(select(PageSnapshot).where(PageSnapshot.crawl_id == crawl_id).order_by(PageSnapshot.id))
    )


def snapshot_for(db, crawl_id, path) -> PageSnapshot | None:
    for snap in snapshots(db, crawl_id):
        if db.get(CrawlUrl, snap.crawl_url_id).url.endswith(path):
            return snap
    return None


def row_for(db, crawl_id, path) -> CrawlUrl:
    db.expire_all()
    return next(
        r for r in db.scalars(select(CrawlUrl).where(CrawlUrl.crawl_id == crawl_id)) if r.url.endswith(path)
    )


def blob_hash(db, blob_id) -> str:
    return db.get(ContentBlob, blob_id).sha256


def assert_usage_matches_references(db, org) -> None:
    db.expire_all()
    usage = db.get(StorageUsage, (org.id, "owned"))
    total, count = db.execute(
        select(func.coalesce(func.sum(ContentBlob.stored_bytes), 0), func.count(ContentBlob.id)).where(
            ContentBlob.organization_id == org.id, ContentBlob.mode == "owned"
        )
    ).one()
    assert (usage.stored_bytes if usage else 0, usage.blobs if usage else 0) == (total, count)


def blob_files(store, org) -> dict[str, str]:
    folder = store.root / "owned" / str(org.id) / "blobs"
    return {p.name[:-3]: str(p) for p in folder.rglob("*.gz")} if folder.exists() else {}


def fetch_direct(shop, path: str) -> bytes:
    return httpx.get(
        f"http://127.0.0.1:{shop.port}{path}", headers={"Host": f"{SHOP_HOST}:{shop.port}"}
    ).content


# What is stored


def test_each_page_read_is_stored_with_its_links_and_markdown(client, setup, settings, db, shop, store):
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store)
    body = get(client, org, crawl["id"])
    stored = snapshots(db, crawl["id"])
    analysed = db.scalars(
        select(CrawlUrl.id).where(
            CrawlUrl.crawl_id == crawl["id"], CrawlUrl.status == "completed", CrawlUrl.reason.is_(None)
        )
    ).all()
    assert set(analysed) <= {s.crawl_url_id for s in stored}
    assert body["progress"]["pagesStored"] == len(stored) >= body["progress"]["pagesAnalysed"] > 5
    assert body["mode"] == "owned" and body["pauseReason"] is None

    home = snapshot_for(db, crawl["id"], f":{shop.port}/")
    raw = store.get("owned", org.id, blob_hash(db, home.html_blob_id))
    assert raw == fetch_direct(shop, "/")  # the original bytes, exactly
    assert home.raw_bytes == len(raw) and home.http_status == 200
    assert (home.extraction, home.extractor_version, home.markdown_status) == (
        "ok",
        EXTRACTOR_VERSION,
        "generated",
    )
    markdown = store.get("owned", org.id, blob_hash(db, home.markdown_blob_id)).decode()
    assert markdown.strip() and home.title and home.title in raw.decode()

    page = process_page(db.get(CrawlUrl, home.crawl_url_id).url, raw, "utf-8")
    expected = [link.url for link in page.internal_links + page.external_links + page.site_variant_links]
    links = db.scalars(
        select(PageLink).where(PageLink.snapshot_id == home.id).order_by(PageLink.position)
    ).all()
    assert [db.get(SiteUrl, link.target_url_id).url for link in links] == expected
    assert home.links_total == home.links_stored == len(expected) > 0

    hashes = set(db.scalars(select(ContentBlob.sha256).where(ContentBlob.organization_id == org.id)))
    assert hashes <= set(blob_files(store, org))  # every reference has its file
    assert_usage_matches_references(db, org)
    assert db.scalar(select(func.count(SiteUrl.id))) == db.scalar(
        select(func.count(func.distinct(SiteUrl.url_hash)))
    )


def test_identical_content_is_stored_and_counted_once(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    first = start(client, org, site)
    assert run(settings, store)
    blobs, usage = (
        db.scalar(select(func.count(ContentBlob.id))),
        db.get(StorageUsage, (org.id, "owned")).stored_bytes,
    )
    addresses = db.scalar(select(func.count(SiteUrl.id)))
    second = start(client, org, site)
    assert run(settings, store)
    db.expire_all()
    assert db.scalar(select(func.count(ContentBlob.id))) == blobs
    assert db.get(StorageUsage, (org.id, "owned")).stored_bytes == usage
    assert db.scalar(select(func.count(SiteUrl.id))) == addresses
    assert len(snapshots(db, first["id"])) == len(snapshots(db, second["id"])) == 2


def test_unreadable_html_is_kept_for_processing_again(client, setup, settings, db, shop, store):
    shop.state.home_mode = "corrections"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store)
    row = row_for(db, crawl["id"], "/unreadable")
    assert (row.status, row.reason) == ("failed", "extraction_failed")
    snap = snapshot_for(db, crawl["id"], "/unreadable")
    assert snap.extraction == "failed" and snap.markdown_blob_id is None
    assert store.get("owned", org.id, blob_hash(db, snap.html_blob_id)) == b"<!-- only a comment -->"
    assert get(client, org, crawl["id"])["progress"]["pagesAnalysed"] < len(snapshots(db, crawl["id"]))


def test_large_pages_are_stored_without_markdown(client, setup, settings, db, shop, store):
    shop.state.home_mode = "signals"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store, markdown_max_html_bytes=10_000)
    snap = snapshot_for(db, crawl["id"], "/signals/large")
    assert snap.markdown_status == "skipped_large" and snap.markdown_blob_id is None
    assert len(store.get("owned", org.id, blob_hash(db, snap.html_blob_id))) > 10_000
    assert any("Markdown was not generated" in note for note in snap.signals["notes"])


def test_signals_images_and_per_page_row_limits(client, setup, settings, db, shop, store):
    shop.state.home_mode = "storage"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store, crawl_max_links_stored_per_page=10, crawl_max_images_stored_per_page=5)
    snap = snapshot_for(db, crawl["id"], "/storage/many")
    assert (snap.links_total, snap.links_stored, snap.images_total, snap.images_stored) == (30, 10, 12, 5)
    assert db.scalar(select(func.count()).where(PageLink.snapshot_id == snap.id)) == 10
    images = db.scalars(
        select(PageImage).where(PageImage.snapshot_id == snap.id).order_by(PageImage.position)
    ).all()
    assert [i.alt for i in images] == [f"Image {i}" for i in range(5)]
    assert db.get(SiteUrl, images[0].src_url_id).url.endswith("/img/0.png")
    assert snap.signals["javascript"]["dependence"] == "unlikely"


def test_nul_characters_in_a_page_do_not_stop_it_being_stored(client, setup, settings, db, shop, store):
    shop.state.home_mode = "storage"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store)
    row = row_for(db, crawl["id"], "/storage/nul")
    assert row.reason != "storage_failed"
    snap = snapshot_for(db, crawl["id"], "/storage/nul")
    assert b"\x00" in store.get("owned", org.id, blob_hash(db, snap.html_blob_id))  # original kept as is
    texts = [snap.title or "", snap.description or "", str(snap.signals)]
    texts += [link.text or "" for link in db.scalars(select(PageLink).where(PageLink.snapshot_id == snap.id))]
    assert not any("\x00" in t for t in texts)


# Organizations and modes


def two_organizations(db, shop_origin):
    found = []
    for name in ("a", "b"):
        user, org = make_identity(db, f"{name}-admin@zoiquest.test", f"Test organization {name.upper()}")
        found.append((user.email, org, make_authorized_site(db, org, user, shop_origin)))
    return found


def start_as(client, email, org, site) -> dict:
    response = client.post(
        f"/v1/orgs/{org.id}/sites/{site.id}/crawls", json={}, headers={"X-ZoiQuest-Test-User": email}
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_organizations_never_share_stored_content(client, db, settings, shop, shop_origin, store):
    small_site(shop)
    (email_a, org_a, site_a), (email_b, org_b, site_b) = two_organizations(db, shop_origin)
    crawl_a = start_as(client, email_a, org_a, site_a)
    assert run(settings, store)
    crawl_b = start_as(client, email_b, org_b, site_b)
    assert run(settings, store)

    def blobs(org):
        return {
            b.sha256: b.id
            for b in db.scalars(select(ContentBlob).where(ContentBlob.organization_id == org.id))
        }

    blobs_a, blobs_b = blobs(org_a), blobs(org_b)
    assert set(blobs_a) == set(blobs_b)  # the same pages, stored separately
    assert not set(blobs_a.values()) & set(blobs_b.values())
    assert set(blob_files(store, org_a)) == set(blob_files(store, org_b)) == set(blobs_a)
    for crawl, org in ((crawl_a, org_a), (crawl_b, org_b)):
        for snap in snapshots(db, crawl["id"]):
            assert db.get(ContentBlob, snap.html_blob_id).organization_id == org.id
        assert_usage_matches_references(db, org)

    # The database refuses a reference to another organization's content or addresses.
    snap = snapshots(db, crawl_b["id"])[0]
    with pytest.raises(IntegrityError):
        db.execute(
            update(PageSnapshot)
            .where(PageSnapshot.id == snap.id)
            .values(html_blob_id=next(iter(blobs_a.values())))
        )
    db.rollback()
    other_url = db.scalar(select(SiteUrl.id).where(SiteUrl.organization_id == org_a.id))
    with pytest.raises(IntegrityError):
        db.execute(
            update(PageLink).where(PageLink.organization_id == org_b.id).values(target_url_id=other_url)
        )
    db.rollback()
    # Neither organization can read the other's crawl.
    assert get(client, org_a, crawl_b["id"], email_a).get("error", {}).get("code") == "not_found"
    outsider = client.get(
        f"/v1/orgs/{org_a.id}/crawls/{crawl_a['id']}", headers={"X-ZoiQuest-Test-User": email_b}
    )
    assert outsider.status_code in (403, 404)


def test_the_database_refuses_a_public_crawl_of_an_owned_site(db, setup):
    org, site = setup
    db.add(
        Crawl(
            organization_id=org.id,
            site_id=site.id,
            requested_by=site.created_by,
            mode="public",
            host=site.host,
            max_pages=1,
            max_depth=0,
            delay_ms=0,
            page_timeout_seconds=1,
            max_page_bytes=10_000,
        )
    )
    # A crawl takes its site's mode: an owned site is never crawled as a public one, or the reverse.
    with pytest.raises(IntegrityError, match="fk_crawls_site_mode"):
        db.flush()
    db.rollback()


def test_owned_pages_cannot_point_at_public_content(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store)
    public = ContentBlob(organization_id=org.id, mode="public", sha256="f" * 64, raw_bytes=1, stored_bytes=20)
    db.add(public)
    db.commit()
    with pytest.raises(IntegrityError):
        db.execute(
            update(PageSnapshot)
            .where(PageSnapshot.id == snapshots(db, crawl["id"])[0].id)
            .values(html_blob_id=public.id)
        )
    db.rollback()


def test_one_crawl_runs_per_host_across_organizations(client, db, settings, shop, shop_origin, store):
    small_site(shop)
    (email_a, org_a, site_a), (email_b, org_b, site_b) = two_organizations(db, shop_origin)
    crawl_a = start_as(client, email_a, org_a, site_a)
    crawl_b = start_as(client, email_b, org_b, site_b)
    with _factory()() as session:
        assert str(claim_next(session, "worker-1", settings)) == crawl_a["id"]
    with _factory()() as session:
        assert claim_next(session, "worker-2", settings) is None  # same host is busy
    with pytest.raises(IntegrityError), get_engine().begin() as conn:
        conn.execute(update(Crawl).where(Crawl.id == crawl_b["id"]).values(status="running"))
    assert make_runner(settings, store, "worker-1").run(uuid.UUID(crawl_a["id"])) == "completed"
    with _factory()() as session:
        assert str(claim_next(session, "worker-2", settings)) == crawl_b["id"]


# Disk space and budgets


def pause_after_home(store) -> None:
    """Free space drops below the pause level once the home page is stored."""
    real = store.can_continue
    calls = []

    def can_continue(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            store._disk_usage.free = 7 * GB
        return real(*args, **kwargs)

    store.can_continue = can_continue


def test_low_disk_pauses_a_crawl_that_resumes_when_space_returns(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    pause_after_home(store)
    crawl = start(client, org, site)
    assert run(settings, store)
    body = get(client, org, crawl["id"])
    assert (body["status"], body["pauseReason"]) == ("paused", "disk_low") and body["pausedAt"]
    assert "Paused: free space on the content drive is below 8 GB" in body["message"]
    assert body["coverage"] == recorded_coverage(None, None)
    assert body["progress"]["pagesStored"] == 1
    assert row_for(db, crawl["id"], "/queued-target").status == "queued"
    assert "/queued-target" not in shop.state.requests  # paused before the request
    paused = db.get(Crawl, crawl["id"])
    assert paused.lease_owner is None and paused.lease_expires_at is None
    assert db.scalar(select(func.count()).where(AuditEvent.action == "crawl.pause")) == 1
    with _factory()() as session:
        assert claim_next(session, "another-worker", settings) is None  # paused crawls wait

    store._disk_usage.free = 10 * GB  # above the pause level, still below the level for (re)starting
    response = post(client, org, crawl["id"], "resume")
    assert response.status_code == 409 and response.json()["error"]["code"] == "storage_disk_low"
    store._disk_usage.free = 100 * GB
    response = post(client, org, crawl["id"], "resume")
    assert response.status_code == 200 and response.json()["status"] == "queued"
    assert run(settings, store)
    body = get(client, org, crawl["id"])
    assert body["status"] == "completed" and body["coverage"] == recorded_coverage("complete", None)
    assert body["progress"]["pagesStored"] == 2 and shop.state.requests.count("/") == 1
    assert_usage_matches_references(db, org)


def test_running_out_of_space_while_writing_puts_the_page_back(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    real_put, puts = store.put, []

    def put(*args, **kwargs):
        puts.append(1)
        if len(puts) == 4:  # robots.txt, the home page and its Markdown, then the second page's bytes
            store._disk_usage.free = 7 * GB
        return real_put(*args, **kwargs)

    store.put = put
    crawl = start(client, org, site)
    assert run(settings, store)
    assert get(client, org, crawl["id"])["status"] == "paused"
    assert row_for(db, crawl["id"], "/queued-target").status == "queued"
    assert snapshot_for(db, crawl["id"], "/queued-target") is None
    assert_usage_matches_references(db, org)
    store._disk_usage.free = 100 * GB
    assert post(client, org, crawl["id"], "resume").status_code == 200
    assert run(settings, store)
    assert get(client, org, crawl["id"])["coverage"]["state"] == "complete"
    assert shop.state.requests.count("/queued-target") == 2  # fetched again after the pause
    assert snapshot_for(db, crawl["id"], "/queued-target") is not None


def test_a_used_up_organization_budget_pauses_before_anything_is_stored(
    client, setup, settings, db, shop, tmp_path, monkeypatch
):
    small_site(shop)
    org, site = setup
    tiny = make_store(tmp_path / "tiny", org_budget=1)
    monkeypatch.setattr(service, "content_store", lambda settings: tiny)
    crawl = start(client, org, site)
    assert run(settings, tiny)
    body = get(client, org, crawl["id"])
    assert (body["status"], body["pauseReason"]) == ("paused", "budget_organization")
    assert body["progress"]["pagesStored"] == 0 and not blob_files(tiny, org)
    assert db.scalar(select(func.count(ContentBlob.id))) == 0


def test_a_used_up_mode_budget_pauses_before_the_next_page(
    client, setup, settings, db, shop, tmp_path, monkeypatch
):
    small_site(shop)
    org, site = setup
    _user, other = make_identity(db, "elsewhere@zoiquest.test", "Another organization using storage")
    shared = make_store(tmp_path / "shared", mode_budget=1000)
    monkeypatch.setattr(service, "content_store", lambda settings: shared)
    crawl = start(client, org, site)
    db.add(StorageUsage(organization_id=other.id, mode="owned", stored_bytes=1000, blobs=1))
    db.commit()
    assert run(settings, shared)
    assert get(client, org, crawl["id"])["pauseReason"] == "budget_mode"
    assert "/" not in shop.state.requests


@pytest.mark.parametrize(
    ("free", "used", "code"),
    [(14 * GB, 0, "storage_disk_low"), (100 * GB, 5 * GB, "storage_budget_organization")],
)
def test_crawls_do_not_start_without_room(client, setup, db, store, free, used, code):
    org, site = setup
    store._disk_usage.free = free
    if used:
        db.add(StorageUsage(organization_id=org.id, mode="owned", stored_bytes=used, blobs=1))
        db.commit()
    response = client.post(f"/v1/orgs/{org.id}/sites/{site.id}/crawls", json={}, headers=H)
    assert response.status_code == 409 and response.json()["error"]["code"] == code
    assert db.scalar(select(func.count(Crawl.id))) == 0
    refused = db.scalars(select(AuditEvent).where(AuditEvent.action == "crawl.start")).one()
    assert refused.outcome == "refused" and refused.detail["code"] == code


def test_only_admins_resume_and_only_paused_crawls(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    make_identity(db, MEMBER, org=org, role="member")
    pause_after_home(store)
    crawl = start(client, org, site)
    assert run(settings, store)
    store._disk_usage.free = 100 * GB
    response = post(client, org, crawl["id"], "resume", MEMBER)
    assert response.status_code == 403 and get(client, org, crawl["id"])["status"] == "paused"
    assert post(client, org, crawl["id"], "resume").status_code == 200
    response = post(client, org, crawl["id"], "resume")
    assert response.status_code == 409 and response.json()["error"]["code"] == "crawl_not_paused"
    outcomes = db.scalars(select(AuditEvent.outcome).where(AuditEvent.action == "crawl.resume")).all()
    assert sorted(outcomes) == ["refused", "refused", "succeeded"]


def test_cancelling_a_paused_crawl_ends_it_with_its_coverage(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    pause_after_home(store)
    crawl = start(client, org, site)
    assert run(settings, store)
    assert post(client, org, crawl["id"], "cancel").json()["status"] == "cancelling"
    assert run(settings, store)
    body = get(client, org, crawl["id"])
    assert body["status"] == "cancelled" and body["coverage"] == recorded_coverage("partial", "cancelled")
    assert (row_for(db, crawl["id"], "/queued-target").reason) == "cancelled"


# Failures and interruptions


def test_a_page_that_cannot_be_written_fails_and_the_crawl_goes_on(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    real_put, puts = store.put, []

    def put(*args, **kwargs):
        puts.append(1)
        if len(puts) == 4:  # as above: the second page's original bytes
            raise OSError("simulated disk error")
        return real_put(*args, **kwargs)

    store.put = put
    crawl = start(client, org, site)
    assert run(settings, store)
    row = row_for(db, crawl["id"], "/queued-target")
    assert (row.status, row.reason) == ("failed", "storage_failed")
    body = get(client, org, crawl["id"])
    assert body["status"] == "completed" and body["coverage"] == recorded_coverage("partial", "unread_pages")
    assert body["progress"]["unread"] == 1 and body["progress"]["pagesStored"] == 1
    assert_usage_matches_references(db, org)


def test_a_record_that_fails_leaves_no_rows_and_its_files_are_swept_later(
    client, setup, settings, db, shop, store, monkeypatch
):
    small_site(shop)
    org, site = setup
    real = _Job._site_url_ids

    def failing(self, urls):
        urls = list(urls)
        if urls[0].endswith("/queued-target"):
            raise DataError("simulated", None, Exception("simulated database failure"))
        return real(self, urls)

    monkeypatch.setattr(_Job, "_site_url_ids", failing)
    crawl = start(client, org, site)
    assert run(settings, store)
    assert row_for(db, crawl["id"], "/queued-target").reason == "storage_failed"
    assert snapshot_for(db, crawl["id"], "/queued-target") is None
    assert_usage_matches_references(db, org)

    files = blob_files(store, org)
    referenced = accounting.referenced_hashes(db, org.id, "owned", set(files))
    orphans = set(files) - referenced
    assert len(orphans) == 2  # the page and its Markdown, written before the record failed
    for path in files.values():
        old = time.time() - 4000
        os.utime(path, (old, old))
    report = store.sweep(
        "owned", org.id, lambda batch: accounting.referenced_hashes(db, org.id, "owned", batch)
    )
    assert set(report.moved_to_trash) == orphans and report.kept_referenced == len(referenced)
    assert set(blob_files(store, org)) == referenced


class Crash(BaseException):
    """Stands for the worker process dying: nothing in the runner catches it."""


def test_a_crash_after_writing_leaves_no_reference_and_the_next_worker_finishes(
    client, setup, settings, db, shop, store, monkeypatch
):
    small_site(shop)
    org, site = setup
    real = _Job._record_snapshot

    def crash(self, row, *args):
        if row.url.endswith("/queued-target"):
            raise Crash()
        return real(self, row, *args)

    monkeypatch.setattr(_Job, "_record_snapshot", crash)
    crawl = start(client, org, site)
    with pytest.raises(Crash):
        run(settings, store)
    assert row_for(db, crawl["id"], "/queued-target").status == "fetching"
    assert snapshot_for(db, crawl["id"], "/queued-target") is None
    assert len(blob_files(store, org)) > db.scalar(
        select(func.count(ContentBlob.id))
    )  # written, not referenced

    monkeypatch.setattr(_Job, "_record_snapshot", real)
    db.execute(
        update(Crawl)
        .where(Crawl.id == crawl["id"])
        .values(lease_expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    db.commit()
    assert run(settings, store, worker="next-worker")
    body = get(client, org, crawl["id"])
    assert body["status"] == "completed" and body["progress"]["pagesStored"] == 2
    files = blob_files(store, org)
    assert accounting.referenced_hashes(db, org.id, "owned", set(files)) == set(files)  # nothing orphaned
    assert_usage_matches_references(db, org)


# Migration


def alembic_config() -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.attributes["database_url"] = TEST_DB
    return config


def test_the_migration_round_trip_keeps_crawls_and_fills_in_their_host(db, setup):
    org, site = setup
    host = site.host

    def crawl(status, **extra):
        return Crawl(
            organization_id=org.id,
            site_id=site.id,
            requested_by=site.created_by,
            status=status,
            host=site.host,
            max_pages=1,
            max_depth=0,
            delay_ms=0,
            page_timeout_seconds=1,
            max_page_bytes=10_000,
            **extra,
        )

    done, paused = crawl("completed"), crawl("paused", pause_reason="disk_low")
    db.add_all([done, paused])
    db.commit()
    ids = (done.id, paused.id)
    db.close()
    config = alembic_config()
    try:
        command.downgrade(config, "0003")
        columns = {c["name"] for c in inspect(get_engine()).get_columns("crawls")}
        assert "host" not in columns and "page_snapshots" not in inspect(get_engine()).get_table_names()
    finally:
        command.upgrade(config, "head")
    with _factory()() as session:
        after = [session.get(Crawl, i) for i in ids]
        assert [(c.status, c.mode, c.host) for c in after] == [
            ("completed", "owned", host),
            ("cancelled", "owned", host),  # a paused crawl cannot exist before the upgrade
        ]
