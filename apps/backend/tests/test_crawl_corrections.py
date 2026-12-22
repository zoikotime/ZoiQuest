"""Regression tests for the crawler corrections: coverage, page requests, link depth, redirects,
extraction failures, home-page redirects, active time, the lease and admin-only control."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.crawling import runner as runner_module
from app.db.session import _factory
from app.models import AuditEvent, Crawl, CrawlUrl
from app.worker import run_once
from tests.support.coverage import recorded_coverage
from tests.support.factories import make_identity
from tests.test_crawls import ADMIN, FakeTime, H, client, crawl_and_run, make_runner, rows, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

MEMBER = "member@zoiquest.test"
M = {"X-ZoiQuest-Test-User": MEMBER}


def small_site(shop, mode: str = "corrections") -> None:
    shop.state.home_mode = mode
    shop.state.sitemap_mode = "missing"


# Coverage and counts


def test_complete_coverage(client, setup, settings, shop):
    # A home page with one link to a page without links: everything found is read.
    small_site(shop, "small")
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["status"] == "completed" and crawl["endReason"] == "finished"
    assert crawl["coverage"] == recorded_coverage("complete", None)
    assert crawl["progress"]["pagesAnalysed"] == 2 and crawl["progress"]["pagesRequested"] == 2


def test_depth_zero_is_partial(client, setup, settings, shop):
    small_site(shop, "small")
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxDepth=0)
    assert crawl["coverage"] == recorded_coverage("partial", "depth_limit")


def test_page_limit_makes_coverage_partial_and_counts_requests(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=3)
    assert crawl["status"] == "completed" and crawl["endReason"] == "page_limit"
    assert crawl["coverage"] == recorded_coverage("partial", "page_limit")
    assert crawl["progress"]["pagesRequested"] == 3
    requested = [r for r in rows(db, crawl["id"]).values() if r.source != "redirect" and r.fetched_at]
    assert len(requested) == 3


def test_the_standard_crawl_is_partial_because_of_the_depth_limit(client, setup, settings):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    # It finished its queue, but /archive/5 was left out by the depth limit.
    assert crawl["endReason"] == "finished"
    assert crawl["coverage"] == recorded_coverage("partial", "depth_limit")
    progress = crawl["progress"]
    assert progress["httpErrors"] == 2 and progress["unread"] == 0
    assert progress["notFetched"] == 1 and progress["excluded"] >= 6
    assert (
        progress["pagesAnalysed"] + progress["redirects"] + progress["failed"] + progress["skipped"]
        == (progress["discovered"])
    )


def test_unreadable_robots_means_no_coverage(client, setup, settings, shop):
    shop.state.robots_mode = "error"
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["coverage"] == recorded_coverage("none", "robots_unreachable")


def test_coverage_is_null_while_running(client, setup):
    org, site = setup
    crawl = start(client, org, site)
    assert crawl["coverage"] == recorded_coverage(None, None)
    assert crawl["progress"]["pagesRequested"] == 0 and crawl["activeSeconds"] == 0


# Encodings, empty tags and unreadable pages in a crawl


def test_crawl_reads_encodings_and_keeps_going_past_an_unreadable_page(client, setup, settings, db, shop):
    small_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    assert urls["enc/meta-1252"].title == "Café crème"
    assert urls["enc/bom"].title == "Naïve résumé"
    assert urls["enc/http-wins"].title == "Über"
    assert urls["enc/none-1252"].title == "Señor"
    assert (urls["empty-tags"].status, urls["empty-tags"].title) == ("completed", None)
    unreadable = urls["unreadable"]
    assert (unreadable.status, unreadable.reason, unreadable.http_status) == (
        "failed",
        "extraction_failed",
        200,
    )
    # The crawl went on, and coverage says some pages could not be read.
    assert crawl["status"] == "completed" and crawl["endReason"] == "finished"
    assert crawl["coverage"] == recorded_coverage("partial", "unread_pages")
    assert crawl["progress"]["failedByReason"] == {"extraction_failed": 1}


def test_a_processing_crash_fails_one_page_not_the_crawl(client, setup, settings, db, shop, monkeypatch):
    small_site(shop)
    real = runner_module.process_page

    def crash_on_bom(url, body, charset, **options):
        if url.endswith("/enc/bom"):
            raise RuntimeError("processing crashed")
        return real(url, body, charset, **options)

    monkeypatch.setattr(runner_module, "process_page", crash_on_bom)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    assert (urls["enc/bom"].status, urls["enc/bom"].reason) == ("failed", "extraction_failed")
    assert urls["enc/meta-1252"].status == "completed"
    assert crawl["status"] == "completed" and crawl["coverage"]["state"] == "partial"


def test_base_href_links_are_followed_correctly(client, setup, settings, db, shop):
    small_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    assert "base-target/leaf" in urls and "base/leaf" not in urls
    assert urls["base-target/leaf"].discovered_from_id == urls["base/"].id
    assert urls["base-target/leaf"].status == "completed"


# Site variants and home-page redirects


def test_http_and_www_links_are_recorded_as_site_variants(client, setup, settings, db, shop):
    small_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    db.expire_all()
    variants = db.scalars(
        select(CrawlUrl).where(CrawlUrl.crawl_id == crawl["id"], CrawlUrl.reason == "site_variant")
    ).all()
    assert sorted(v.url.split("://")[0] + ":" + v.url.split("/")[2].split(":")[0] for v in variants) == [
        "http:www.shop.zoiquest.test",
        "https:shop.zoiquest.test",
    ]
    assert all(v.status == "skipped" and v.fetched_at is None for v in variants)
    assert not any("www." in path for path in shop.state.requests)
    assert crawl["progress"]["skippedByReason"]["site_variant"] == 2


@pytest.mark.parametrize("mode", ["redirect_other", "redirect_variant"])
def test_a_home_page_redirecting_elsewhere_fails_the_crawl(client, setup, settings, db, shop, mode):
    shop.state.home_mode = mode
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert (crawl["status"], crawl["endReason"]) == ("failed", "home_redirects_elsewhere")
    assert crawl["coverage"] == recorded_coverage("none", "home_redirects_elsewhere")
    assert "Register and verify that address" in crawl["message"]
    home = rows(db, crawl["id"])[""]
    assert (home.status, home.reason, home.http_status) == ("skipped", "outside_site", 301)


# Redirects


def test_redirected_page_is_recorded_at_its_final_address(client, setup, settings, db, shop):
    small_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    moved, target = urls["move-to-new"], urls["new-home"]
    assert (moved.status, moved.reason, moved.http_status) == ("completed", "redirect", 301)
    assert moved.final_url.endswith("/new-home") and moved.title is None
    assert (target.status, target.reason, target.source) == ("completed", None, "redirect")
    assert (target.title, target.http_status, target.discovered_from_id) == ("New home", 200, moved.id)
    # A queued address reached first through a redirect is not fetched again.
    assert (urls["queued-target"].status, urls["queued-target"].reason) == ("completed", None)
    assert shop.state.requests.count("/queued-target") == 1
    assert crawl["progress"]["redirects"] == 2


# Link depth versus queue depth


def test_link_depth_is_separate_from_queue_depth(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    assert (urls[""].depth, urls[""].link_depth) == (0, 0)
    # /about was queued from the sitemap first, then found as a link on the home page.
    assert (urls["about"].source, urls["about"].link_depth) == ("sitemap", 1)
    # Found only in the sitemap: no link path.
    assert (urls["hidden-landing"].depth, urls["hidden-landing"].link_depth) == (1, None)
    assert urls["products/genmaicha"].link_depth == 2
    listed = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/urls?limit=200", headers=H).json()["items"]
    assert {item["linkDepth"] for item in listed if item["url"].endswith("/hidden-landing")} == {None}


# Time limit counts crawling time only


def test_waiting_for_a_worker_does_not_use_up_the_time_limit(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site, maxPages=3)
    row = db.get(Crawl, crawl["id"])
    row.started_at = datetime.now(UTC) - timedelta(hours=5)  # e.g. a long gap before a worker resumed it
    db.commit()
    assert run_once(make_runner(settings, crawl_max_duration_minutes=30))
    db.expire_all()
    result = db.get(Crawl, crawl["id"])
    assert result.end_reason == "page_limit"  # not time_limit
    assert 0 < result.active_seconds < 600


def test_active_time_limit_still_applies(client, setup, settings, db, shop):
    shop.state.sitemap_mode = "missing"
    org, site = setup
    fake = FakeTime()
    runner = make_runner(settings, sleep=fake.sleep, clock=fake.clock, crawl_max_duration_minutes=1)
    crawl = crawl_and_run(client, org, site, settings, runner=runner, delayMs=20_000)
    # Each request waits 20 s of crawl time, so the 60 s limit ends the crawl after a few requests.
    assert crawl["endReason"] == "time_limit"
    assert crawl["coverage"]["state"] == "partial" and crawl["coverage"]["reason"] == "time_limit"
    assert 60 <= crawl["activeSeconds"] < 120


# Lease


def test_lease_must_outlast_the_longest_page_cycle():
    with pytest.raises(ValueError, match="crawl_lease_seconds must be more than"):
        Settings(database_url="postgresql+psycopg://unused@127.0.0.1:1/x", crawl_lease_seconds=60)
    Settings(database_url="postgresql+psycopg://unused@127.0.0.1:1/x")  # the default is valid


def test_lease_is_renewed_before_each_wait(client, setup, settings, db):
    org, site = setup
    seen: list[datetime] = []

    def check_lease(calls: int) -> None:
        with _factory()() as session:
            lease = session.scalar(select(Crawl.lease_expires_at).where(Crawl.id == crawl_id))
        seen.append(lease)

    crawl_id = start(client, org, site, maxPages=3, delayMs=5000)["id"]
    fake = FakeTime()

    def sleep(seconds: float) -> None:
        fake.sleep(seconds)
        check_lease(len(fake.sleeps))

    assert run_once(make_runner(settings, sleep=sleep, clock=fake.clock))
    assert seen
    assert all(
        lease - datetime.now(UTC) > timedelta(seconds=settings.crawl_lease_seconds - 30) for lease in seen
    )


def test_settings_repr_hides_database_urls(settings):
    text = repr(settings)
    assert "postgresql" not in text and "database_url" not in text


# Only admins start and cancel crawls


@pytest.fixture
def member(db, setup):
    org, _ = setup
    make_identity(db, MEMBER, org=org, role="member")


def test_members_cannot_start_crawls(client, setup, member, db):
    org, site = setup
    response = client.post(f"/v1/orgs/{org.id}/sites/{site.id}/crawls", json={}, headers=M)
    assert response.status_code == 403 and response.json()["error"]["code"] == "forbidden"
    assert db.scalar(select(Crawl.id)) is None
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "crawl.start")).one()
    assert (event.outcome, event.detail["code"]) == ("refused", "forbidden")


def test_members_cannot_cancel_but_can_read(client, setup, member, db):
    org, site = setup
    crawl = start(client, org, site)
    response = client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=M)
    assert response.status_code == 403
    db.expire_all()
    assert db.get(Crawl, crawl["id"]).status == "queued"
    refused = db.scalars(
        select(AuditEvent).where(AuditEvent.action == "crawl.cancel", AuditEvent.outcome == "refused")
    ).one()
    assert refused.actor_user_id is not None
    base = f"/v1/orgs/{org.id}/crawls/{crawl['id']}"
    assert client.get(base, headers=M).status_code == 200
    assert client.get(base + "/urls", headers=M).status_code == 200
    assert client.get(f"/v1/orgs/{org.id}/sites/{site.id}/crawls", headers=M).status_code == 200


def test_admins_still_start_and_cancel(client, setup):
    org, site = setup
    crawl = start(client, org, site)
    response = client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=H)
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    assert ADMIN in H.values()
