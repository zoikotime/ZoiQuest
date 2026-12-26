"""Crawls of the local test website, through the API and the runner the worker uses."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from app.crawling.runner import CrawlRunner, _Job
from app.crawling.service import claim_next
from app.db.session import _factory, get_engine
from app.fetching.fetcher import SafeFetcher
from app.main import create_app
from app.models import AuditEvent, Crawl, CrawlSitemap, CrawlUrl, Site
from app.worker import run_once
from tests.conftest import OTHER
from tests.support.factories import make_authorized_site, make_identity

ADMIN, OUTSIDER = "admin@zoiquest.test", "outsider@zoiquest.test"
H = {"X-ZoiQuest-Test-User": ADMIN}


@pytest.fixture
def client(db) -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def setup(db, shop_origin):
    user, org = make_identity(db, ADMIN, "Fernway test organization")
    make_identity(db, OUTSIDER, "Another test organization")
    site = make_authorized_site(db, org, user, shop_origin)
    return org, site


class Sleeps:
    def __init__(self, on_sleep=None):
        self.calls: list[float] = []
        self.on_sleep = on_sleep

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        if self.on_sleep:
            self.on_sleep(len(self.calls))


class FakeTime:
    """A clock that moves only when the runner sleeps, so spacing can be checked exactly."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_runner(settings, sleep=None, worker="test-worker", clock=None, **overrides) -> CrawlRunner:
    s = settings.model_copy(update=overrides) if overrides else settings
    extra = {"clock": clock} if clock else {}
    return CrawlRunner(s, SafeFetcher(s), _factory(), worker, sleep=sleep or Sleeps(), **extra)


def start(client, org, site, **limits):
    response = client.post(f"/v1/orgs/{org.id}/sites/{site.id}/crawls", json=limits, headers=H)
    assert response.status_code == 202, response.text
    return response.json()


def crawl_and_run(client, org, site, settings, runner=None, **limits) -> dict:
    crawl = start(client, org, site, **limits)
    assert run_once(runner or make_runner(settings))
    return client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}", headers=H).json()


def rows(db, crawl_id) -> dict[str, CrawlUrl]:
    db.expire_all()
    return {
        r.url.split(":", 2)[2].split("/", 1)[1]: r
        for r in db.scalars(select(CrawlUrl).where(CrawlUrl.crawl_id == crawl_id))
    }


# A full crawl


def test_full_crawl_of_the_test_site(client, setup, settings, db, shop):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["status"] == "completed" and crawl["endReason"] == "finished"
    assert crawl["robotsStatus"] == "found"
    assert crawl["robotsRules"]["group"] == "zoiquestbot"

    urls = rows(db, crawl["id"])
    status = {path: (r.status, r.reason) for path, r in urls.items()}
    # Fetched pages, including one found only in the sitemap and one from the gzip sitemap.
    for path in (
        "",
        "about",
        "products",
        "hidden-landing",
        "products/sencha",
        "products/genmaicha",
        "archive/1",
    ):
        assert status[path] == ("completed", None), path
    # robots.txt is respected: blocked addresses are recorded but never requested.
    assert status["private/stock-list"] == ("skipped", "robots")
    assert status["private/in-sitemap"] == ("skipped", "robots")
    assert status["files/catalogue.pdf"] == ("skipped", "robots")
    assert not any(p.startswith(("/private", "/files")) for p in shop.state.requests)
    # A redirect into a blocked path is stopped before the blocked address is requested.
    assert status["redirect-to-private"] == ("skipped", "robots")
    # Redirect to a page already fetched: recorded as a redirect with its own status, not processed twice.
    assert status["redirect-to-about"] == ("completed", "redirect")
    assert urls["redirect-to-about"].final_url.endswith("/about")
    assert urls["redirect-to-about"].http_status == 301
    # Other outcomes.
    assert status["missing-page"] == ("failed", "http_error")
    assert urls["missing-page"].http_status == 404
    assert status["error"] == ("failed", "http_error")
    assert status["image.png"] == ("skipped", "not_html")
    assert status["to-other-site"] == ("skipped", "outside_site")
    assert OTHER.state.requests == []
    # The endless archive stops at the depth limit (5).
    assert status["archive/4"] == ("completed", None)
    assert status["archive/5"] == ("skipped", "depth_limit")
    # A page asking not to be followed: its links are not queued.
    assert status["nofollow-page"][0] == "completed"
    assert "should-not-follow" not in urls
    # Each address appears once: fragments and dot segments are the same address.
    assert "about#team" not in urls and list(urls).count("about") == 1
    # Once directly and once at the end of /redirect-to-about; never for the duplicate spellings.
    assert shop.state.requests.count("/about") == 2
    assert not any(p.lower() != p and p.startswith("/About") for p in shop.state.requests)
    # External addresses are never recorded.
    assert not any("example.org" in r.url for r in urls.values())

    progress = crawl["progress"]
    assert progress["discovered"] == len(urls)
    assert progress["completed"] == sum(1 for r in urls.values() if r.status == "completed")
    assert progress["queued"] == 0 and progress["fetching"] == 0
    assert progress["skippedByReason"]["robots"] == 4
    assert progress["failedByReason"] == {"http_error": 2}


def test_sitemaps_are_recorded_with_their_problems(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    maps = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/sitemaps", headers=H).json()
    by_name = {m["url"].rsplit("/", 1)[1]: m for m in maps}
    assert by_name["sitemap.xml"]["kind"] == "index" and by_name["sitemap.xml"]["source"] == "robots"
    assert by_name["pages.xml"]["status"] == "read" and by_name["pages.xml"]["entries"] == 5
    assert by_name["products.xml.gz"]["status"] == "read" and by_name["products.xml.gz"]["added"] == 1
    assert by_name["broken.xml"]["status"] == "invalid"
    assert by_name["missing.xml"]["status"] == "failed" and by_name["missing.xml"]["httpStatus"] == 404
    assert by_name["theirs.xml"]["status"] == "skipped"
    assert len([m for m in maps if m["url"].endswith("/sitemap.xml")]) == 1  # the index listing itself


def test_hostile_sitemap_is_read_safely(client, setup, settings, db, shop):
    shop.state.sitemap_mode = "xxe"
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["status"] == "completed"
    for row in rows(db, crawl["id"]).values():
        assert "fonts" not in row.url and "aaaaaaaaaa" not in row.url


# robots.txt outcomes


@pytest.mark.parametrize("mode", ["error", "slow", "redirect_out"])
def test_unreadable_robots_means_nothing_is_crawled(client, setup, settings, db, shop, mode):
    shop.state.robots_mode = mode
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert (crawl["status"], crawl["endReason"]) == ("failed", "robots_unreachable")
    assert crawl["robotsStatus"] == "unreachable"
    assert shop.state.requests == ["/robots.txt"]
    assert OTHER.state.requests == []
    assert crawl["progress"]["discovered"] == 0


@pytest.mark.parametrize("mode", ["missing", "forbidden"])
def test_robots_4xx_means_no_rules(client, setup, settings, db, shop, mode):
    shop.state.robots_mode = mode
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["status"] == "completed" and crawl["robotsStatus"] == "none"
    # With no robots.txt there are no sitemap hints except the usual address.
    assert crawl["progress"]["completed"] > 3


def test_crawl_delay_and_request_spacing(client, setup, settings, db, shop):
    shop.state.crawl_delay = 0.02
    org, site = setup
    fake = FakeTime()
    runner = make_runner(settings, sleep=fake.sleep, clock=fake.clock)
    crawl = crawl_and_run(client, org, site, settings, runner=runner, maxPages=4)
    assert crawl["robotsRules"]["crawlDelay"] == 0.02
    # Every request after the first (robots.txt) waits the full Crawl-delay, as no other time passes.
    requests = len(shop.state.requests)
    assert len(fake.sleeps) == requests - 1
    assert all(abs(s - 0.02) < 1e-9 for s in fake.sleeps)


@pytest.mark.parametrize(("answer_seconds", "expected_wait"), [(0.3, 0.7), (1.5, None)])
def test_requests_start_the_delay_apart_one_at_a_time(
    client, setup, settings, shop, monkeypatch, answer_seconds, expected_wait
):
    # The delay is counted from the start of each request, as robots.txt Crawl-delay usually is: the
    # time a site takes to answer is part of it, and a slower answer is followed at once.
    org, site = setup
    fake = FakeTime()
    runner = make_runner(settings, sleep=fake.sleep, clock=fake.clock)
    fetch = runner.fetcher.fetch

    def answering_slowly(*args, **kwargs):
        try:
            return fetch(*args, **kwargs)
        finally:
            fake.now += answer_seconds

    monkeypatch.setattr(runner.fetcher, "fetch", answering_slowly)
    crawl = start(client, org, site, maxPages=4, delayMs=1000)
    assert run_once(runner)
    assert client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}", headers=H).json()["status"] == "completed"
    if expected_wait is None:
        assert fake.sleeps == []
    else:
        assert fake.sleeps and all(abs(s - expected_wait) < 1e-9 for s in fake.sleeps), fake.sleeps


# Limits


def test_page_limit(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=3)
    assert crawl["endReason"] == "page_limit"
    fetched = [r for r in rows(db, crawl["id"]).values() if r.fetched_at is not None]
    assert len(fetched) == 3
    assert crawl["progress"]["skippedByReason"].get("page_limit", 0) >= 1
    assert crawl["progress"]["queued"] == 0


def test_depth_limit(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxDepth=1)
    urls = rows(db, crawl["id"])
    assert all(r.depth <= 1 for r in urls.values() if r.fetched_at)
    assert urls["products/genmaicha"].reason == "depth_limit"


def test_limits_are_checked(client, setup, settings):
    org, site = setup
    url = f"/v1/orgs/{org.id}/sites/{site.id}/crawls"
    assert client.post(url, json={"maxPages": 100_000}, headers=H).status_code == 422
    assert client.post(url, json={"maxDepth": 50}, headers=H).status_code == 422
    assert client.post(url, json={"delayMs": 999_999}, headers=H).status_code == 422
    assert client.post(url, json={"maxPageBytes": 1}, headers=H).status_code == 422


def test_discovery_and_time_limits(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, runner=make_runner(settings, crawl_max_discovered=4))
    assert crawl["progress"]["discovered"] <= 5  # one extra row may record a redirect target
    assert "discovery limit" in crawl["message"]
    db.execute(Crawl.__table__.delete())
    db.commit()
    crawl = crawl_and_run(
        client, org, site, settings, runner=make_runner(settings, crawl_max_duration_minutes=0)
    )
    assert crawl["endReason"] == "time_limit"


def test_recording_addresses_does_not_rewrite_the_crawl_for_each_one(client, setup, settings, db, shop):
    # A sitemap of 300 addresses: each address is one statement, and the crawl's counters are
    # written with the next batch of work, not once for every address recorded.
    shop.state.sitemap_mode = "many"
    org, site = setup
    statements: list[str] = []

    def seen(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(get_engine(), "before_cursor_execute", seen)
    try:
        crawl = crawl_and_run(client, org, site, settings, maxPages=1)
    finally:
        event.remove(get_engine(), "before_cursor_execute", seen)
    assert crawl["progress"]["discovered"] >= 300
    updates = [s for s in statements if s.startswith("UPDATE crawls ")]
    assert len(updates) < 30, len(updates)
    assert db.get(Crawl, crawl["id"]).discovered == crawl["progress"]["discovered"]


def test_a_link_to_an_address_already_recorded_costs_no_statement(client, setup, settings, db):
    # Every page links to the same menu: each address is sent to the database once, however many
    # pages link to it.
    org, site = setup
    statements: list[str] = []

    def seen(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(get_engine(), "before_cursor_execute", seen)
    try:
        crawl = crawl_and_run(client, org, site, settings, maxPages=8)
    finally:
        event.remove(get_engine(), "before_cursor_execute", seen)
    recorded = db.scalar(select(func.count()).select_from(CrawlUrl).where(CrawlUrl.crawl_id == crawl["id"]))
    inserts = [s for s in statements if s.startswith("INSERT INTO crawl_urls ")]
    assert recorded > 10
    assert len(inserts) == recorded


def test_addresses_undone_by_a_rollback_are_recorded_again(client, setup, settings, db):
    # The crawl remembers which addresses it recorded; a rollback can undo some, and they must be
    # recorded again when found again.
    org, site = setup
    crawl_id = start(client, org, site)["id"]
    url = site.origin + "/undone-by-a-rollback"
    with _factory()() as session:
        job = _Job(
            make_runner(settings), session, None, session.get(Crawl, crawl_id), session.get(Site, site.id)
        )
        assert job.enqueue(url, depth=1, source="link", parent=None, link_depth=1) == 1
        session.rollback()
        assert job.enqueue(url, depth=1, source="link", parent=None, link_depth=1) == 1
        session.commit()
    assert db.scalar(select(func.count()).select_from(CrawlUrl).where(CrawlUrl.url == url)) == 1


def test_repeated_failures_stop_the_crawl(client, setup, settings, db, shop):
    shop.state.pages_fail = True
    org, site = setup
    runner = make_runner(settings, crawl_max_consecutive_failures=3)
    crawl = crawl_and_run(client, org, site, settings, runner=runner)
    assert (crawl["status"], crawl["endReason"]) == ("failed", "site_unreachable")
    assert crawl["progress"]["failed"] == 3


# Cancellation, recovery and one crawl at a time


def test_cancel_before_start(client, setup, settings):
    org, site = setup
    crawl = start(client, org, site)
    response = client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=H)
    assert response.json()["status"] == "cancelled"
    assert not run_once(make_runner(settings))
    assert client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=H).status_code == 409


def test_cancel_while_running(client, setup, settings, db, shop):
    org, site = setup
    crawl = start(client, org, site, delayMs=2000)  # the recorded sleep returns at once

    def cancel_after_third_request(calls: int) -> None:
        if calls == 3:
            assert (
                client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=H).json()["status"]
                == "cancelling"
            )

    assert run_once(make_runner(settings, sleep=Sleeps(cancel_after_third_request)))
    result = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}", headers=H).json()
    assert (result["status"], result["endReason"]) == ("cancelled", "cancelled")
    assert result["progress"]["queued"] == 0 and result["progress"]["fetching"] == 0
    assert len(shop.state.requests) <= 5


def test_one_active_crawl_per_site(client, setup):
    org, site = setup
    start(client, org, site)
    response = client.post(f"/v1/orgs/{org.id}/sites/{site.id}/crawls", json={}, headers=H)
    assert response.status_code == 409 and response.json()["error"]["code"] == "crawl_active"


def test_a_stopped_worker_is_replaced(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site)
    with _factory()() as session:
        assert claim_next(session, "dead-worker", settings) is not None
    stale = db.get(Crawl, crawl["id"])
    db.refresh(stale)
    stale.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert run_once(make_runner(settings, worker="new-worker"))
    assert client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}", headers=H).json()["status"] == "completed"


def test_a_worker_that_lost_its_lease_changes_nothing(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site)
    with _factory()() as session:
        crawl_id = claim_next(session, "worker-a", settings)
    taken = db.get(Crawl, crawl_id)
    db.refresh(taken)
    taken.lease_owner = "worker-b"
    db.commit()
    assert make_runner(settings, worker="worker-a").run(crawl_id) == "lease_lost"
    db.expire_all()
    assert db.get(Crawl, crawl["id"]).status == "running"


# Permission and isolation


def test_crawl_needs_a_current_permission(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site)
    row = db.get(Site, site.id)
    row.proof_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert run_once(make_runner(settings))
    result = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}", headers=H).json()
    assert (result["status"], result["endReason"]) == ("failed", "not_authorized")
    response = client.post(f"/v1/orgs/{org.id}/sites/{site.id}/crawls", json={}, headers=H)
    assert response.status_code == 409


def test_other_organizations_cannot_see_crawls(client, setup, settings):
    org, site = setup
    crawl = start(client, org, site)
    outsider = {"X-ZoiQuest-Test-User": OUTSIDER}
    for path in ("", "/urls", "/sitemaps"):
        assert (
            client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}{path}", headers=outsider).status_code == 404
        )
    assert client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=outsider).status_code == 404


def test_url_list_pages_and_filters(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    base = f"/v1/orgs/{org.id}/crawls/{crawl['id']}/urls"
    page = client.get(base + "?status=skipped&limit=2", headers=H).json()
    assert page["total"] == crawl["progress"]["skipped"] and len(page["items"]) == 2
    assert all(item["status"] == "skipped" for item in page["items"])
    assert client.get(base + "?limit=500", headers=H).status_code == 422


def test_crawl_is_audited(client, setup, settings, db):
    org, site = setup
    crawl_and_run(client, org, site, settings)
    actions = [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id))]
    assert actions == ["crawl.start", "crawl.finish"]
    assert db.scalar(select(CrawlSitemap.id).limit(1)) is not None
