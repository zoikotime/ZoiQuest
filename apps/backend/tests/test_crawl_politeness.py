"""How the crawler and the link and image checks respond when a site asks them to slow down or
refuses them: a Retry-After is waited for, up to a limit, and repeated 403 or 429 answers stop the
requests to that site. Synthetic data: the local test websites only."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

from app.collection import verification
from app.collection.verification import HOST_REFUSED, Verifier, VerifyTarget
from app.core.config import Settings
from app.crawling import politeness, robots
from app.crawling.runner import SITE_REFUSED
from app.fetching.fetcher import FetchResult, SafeFetcher
from tests.conftest import OTHER, SHOP
from tests.test_crawls import FakeTime, client, crawl_and_run, make_runner, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

UNUSED_DB = "postgresql+psycopg://unused@127.0.0.1:1/x"


@pytest.fixture(autouse=True)
def _no_refusals():
    """The local sites answer normally unless a test asks them to refuse."""

    def reset() -> None:
        for site in (SHOP, OTHER):
            site.state.refuse_status = None
            site.state.refuse_times = None
            site.state.refuse_headers = {}
            site.state.refuse_after = 0
            site.state.refused = 0

    reset()
    yield
    reset()


# Reading Retry-After


def test_retry_after_in_seconds_or_as_a_date():
    now = datetime(2026, 3, 2, 10, 0, 0, tzinfo=UTC)
    assert politeness.retry_after_seconds("7") == 7.0
    assert politeness.retry_after_seconds(" 120 ") == 120.0
    assert politeness.retry_after_seconds("0") == 0.0
    later = format_datetime(now + timedelta(seconds=45), usegmt=True)
    assert politeness.retry_after_seconds(later, now=now) == 45.0
    earlier = format_datetime(now - timedelta(hours=1), usegmt=True)
    assert politeness.retry_after_seconds(earlier, now=now) == 0.0  # a date already past: no wait


@pytest.mark.parametrize("value", [None, "", "   ", "soon", "-5", "1.5", "7 seconds", "\u0663", "9" * 11])
def test_unreadable_retry_after_is_ignored(value):
    assert politeness.retry_after_seconds(value) is None


def test_refusals_are_counted_only_in_a_row():
    count = politeness.RefusalCount(3)
    assert not count.answer(403) and not count.answer(429)
    assert not count.answer(None)  # no answer at all neither adds nor resets
    assert count.count == 2
    assert not count.answer(200)  # any other answer ends the run
    assert count.count == 0
    assert not count.answer(404) and count.count == 0
    assert [count.answer(s) for s in (429, 403, 403)] == [False, False, True]


def test_settings_bound_the_wait_and_the_refusals():
    with pytest.raises(ValueError):
        Settings(database_url=UNUSED_DB, crawl_max_consecutive_refusals=0)
    with pytest.raises(ValueError):
        Settings(database_url=UNUSED_DB, crawl_retry_after_max_seconds=121)
    # The longest Retry-After wait is part of the longest page cycle, which the lease must outlast.
    s = Settings(database_url=UNUSED_DB)
    room = s.crawl_lease_seconds - s.total_timeout_seconds - s.crawl_processing_allowance_seconds
    with pytest.raises(ValueError, match="crawl_lease_seconds must be more than"):
        Settings(database_url=UNUSED_DB, crawl_retry_after_max_seconds=int(room) + 1)


# The crawler


def test_the_crawler_waits_as_long_as_retry_after_asks(client, setup, settings, shop):
    shop.state.refuse_status, shop.state.refuse_times = 429, 1
    shop.state.refuse_headers = {"Retry-After": "7"}
    org, site = setup
    fake = FakeTime()
    runner = make_runner(settings, sleep=fake.sleep, clock=fake.clock)
    crawl = crawl_and_run(client, org, site, settings, runner=runner, maxPages=4)
    assert crawl["status"] == "completed"
    assert shop.state.refused == 1
    # No delay was set, so nothing waited before the 429. Then the next request waits the 7 s the
    # site asked for, and every later one the doubled delay (at least 1 s) the 429 brought.
    assert fake.sleeps[0] == 7.0
    assert fake.sleeps[1:] and set(fake.sleeps[1:]) == {1.0}


def test_a_long_retry_after_is_capped(client, setup, settings, shop):
    shop.state.refuse_status, shop.state.refuse_times = 429, 1
    shop.state.refuse_headers = {"Retry-After": "600"}
    org, site = setup
    fake = FakeTime()
    runner = make_runner(settings, sleep=fake.sleep, clock=fake.clock)
    crawl = crawl_and_run(client, org, site, settings, runner=runner, maxPages=3)
    assert crawl["status"] == "completed"
    assert fake.sleeps[0] == settings.crawl_retry_after_max_seconds == 60


def test_repeated_429s_slow_the_crawl_and_then_stop_it(client, setup, settings, shop):
    # The home page is read; every page after it answers 429, with no Retry-After.
    shop.state.refuse_status, shop.state.refuse_after = 429, 1
    org, site = setup
    fake = FakeTime()
    runner = make_runner(settings, sleep=fake.sleep, clock=fake.clock)
    crawl = crawl_and_run(client, org, site, settings, runner=runner)
    assert (crawl["status"], crawl["endReason"]) == ("failed", SITE_REFUSED)
    assert shop.state.refused == 5
    # The delay doubles after each 429 and applies from the very next request.
    assert fake.sleeps == [1.0, 2.0, 4.0, 8.0]
    # The page read before the refusals is analysed; the coverage says why the crawl stopped.
    assert crawl["progress"]["completed"] == 1
    assert crawl["coverage"]["state"] == "partial" and crawl["coverage"]["reason"] == SITE_REFUSED


def test_five_refusals_in_a_row_stop_the_crawl(client, setup, settings, shop):
    shop.state.refuse_status, shop.state.refuse_after = 403, 1  # after the home page
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert (crawl["status"], crawl["endReason"]) == ("failed", SITE_REFUSED)
    assert "5 answers in a row" in crawl["message"]
    # The home page and exactly five more pages were asked for; robots.txt and the sitemaps
    # answered normally before them.
    assert shop.state.refused == 5
    assert shop.state.requests[0] == "/robots.txt"
    page_requests = [p for p in shop.state.requests if not p.startswith(("/robots.txt", "/sitemap"))]
    assert page_requests[0] == "/" and len(page_requests) == 6
    assert (crawl["progress"]["completed"], crawl["progress"]["failed"]) == (1, 5)
    assert crawl["coverage"]["state"] == "partial" and crawl["coverage"]["reason"] == SITE_REFUSED


def test_fewer_refusals_than_the_limit_do_not_stop_the_crawl(client, setup, settings, shop):
    shop.state.refuse_status, shop.state.refuse_times, shop.state.refuse_after = 403, 4, 1
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert (crawl["status"], crawl["endReason"]) == ("completed", "finished")
    assert shop.state.refused == 4
    # The crawl went on past the refusals: the home page and the page after them were read.
    page_requests = [p for p in shop.state.requests if not p.startswith(("/robots.txt", "/sitemap"))]
    assert len(page_requests) == 6
    assert (crawl["progress"]["completed"], crawl["progress"]["failed"]) == (2, 4)


def test_the_refusal_limit_is_a_setting(client, setup, settings, shop):
    shop.state.refuse_status = 403
    org, site = setup
    runner = make_runner(settings, crawl_max_consecutive_refusals=2)
    crawl = crawl_and_run(client, org, site, settings, runner=runner)
    assert crawl["endReason"] == SITE_REFUSED and shop.state.refused == 2


# The link and image checks


def _verifier(settings, shop_origin, **overrides) -> Verifier:
    # One request at a time and a short host delay, so the order of answers is exact.
    s = settings.model_copy(update={"verify_host_delay_ms": 100, "verify_concurrency": 1, **overrides})
    return Verifier(s, SafeFetcher(s), shop_origin, robots.allow_all(), 0.0)


def test_link_checks_stop_asking_a_site_that_refuses_them(settings, shop_origin, other_origin):
    OTHER.state.refuse_status = 403
    targets = [VerifyTarget(f"{other_origin}/page-{i}", "external_link", 1) for i in range(8)]
    run = _verifier(settings, shop_origin).run(targets)
    outcomes = Counter((c.status, c.reason) for c in run.checks)
    assert outcomes == {("not_verifiable", "http_403"): 5, ("not_checked", HOST_REFUSED): 3}
    assert OTHER.state.refused == 5
    refused = [c for c in run.checks if c.reason == HOST_REFUSED]
    assert all(c.http_status is None and c.attempts == 0 for c in refused)  # never requested


def test_link_checks_pass_retry_after_to_the_host_delay(settings, shop_origin, other_origin, monkeypatch):
    from crawlee.request_loaders import ThrottlingRequestManager

    asked: list[timedelta | None] = []
    original = ThrottlingRequestManager.record_domain_delay

    def record(self, url, *, retry_after=None):
        asked.append(retry_after)
        return original(self, url, retry_after=retry_after)

    monkeypatch.setattr(ThrottlingRequestManager, "record_domain_delay", record)
    OTHER.state.refuse_status, OTHER.state.refuse_times = 429, 1
    OTHER.state.refuse_headers = {"Retry-After": "1"}
    run = _verifier(settings, shop_origin).run([VerifyTarget(f"{other_origin}/page-0", "external_link", 1)])
    assert asked == [timedelta(seconds=1)]
    # The 429 is temporary: the address is asked for again after the wait, and judged on that answer.
    assert OTHER.state.requests.count("/page-0") == 2
    [check] = run.checks
    assert check.attempts == 2 and check.http_status != 429


def test_retry_after_for_the_link_checks_is_capped():
    def answer(headers: dict[str, str]) -> FetchResult:
        return FetchResult(
            requested_url="http://a.test/",
            final_url="http://a.test/",
            outcome="http_error",
            message="",
            status_code=429,
            headers=headers,
        )

    assert verification._retry_after(answer({"retry-after": "600"}), 60.0) == timedelta(seconds=60)
    assert verification._retry_after(answer({"retry-after": "5"}), 60.0) == timedelta(seconds=5)
    assert verification._retry_after(answer({}), 60.0) is None
    assert verification._retry_after(answer({"retry-after": "later"}), 60.0) is None


# The link and image checks, run after run in one worker


def test_a_second_pass_in_the_same_process_checks_everything_again(settings, shop_origin, other_origin):
    """Crawlee keeps request queues for the whole process. A pass must not leave its handled
    requests behind, or the next pass (a re-crawl, or another crawl linking to the same site)
    would skip those addresses and record them as not reached."""
    targets = [
        VerifyTarget(f"{other_origin}/", "external_link", 1),
        VerifyTarget(f"{other_origin}/no-such-page", "external_link", 1),
        VerifyTarget(f"{shop_origin}/image.png", "image", 1),
    ]
    first = _verifier(settings, shop_origin).run(targets)
    other_requests, shop_requests = len(OTHER.state.requests), len(SHOP.state.requests)
    second = _verifier(settings, shop_origin).run(targets)

    def outcomes(run) -> dict:
        return {(c.kind, c.url): (c.status, c.reason, c.http_status) for c in run.checks}

    assert outcomes(second) == outcomes(first)
    assert not any(c.reason == "not_reached" for c in second.checks)
    # The second pass asked again: the other site's robots.txt and both links, and the image.
    assert OTHER.state.requests[other_requests:].count("/robots.txt") == 1
    assert len(OTHER.state.requests) - other_requests == 3
    assert SHOP.state.requests[shop_requests:] == ["/image.png"]


def test_addresses_left_at_the_time_limit_say_so(settings, shop_origin, other_origin, monkeypatch):
    # Each request to the other site waits 800 ms, so a 1 s limit stops the pass part way.
    monkeypatch.setattr(verification, "MAX_DURATION_SECONDS", 1)
    targets = [VerifyTarget(f"{other_origin}/page-{i}", "external_link", 1) for i in range(6)]
    run = _verifier(settings, shop_origin, verify_host_delay_ms=800).run(targets)
    assert run.summary["timedOut"] is True
    left = [c for c in run.checks if c.status == "not_checked"]
    assert left and all(c.reason == "time_limit" for c in left)
