"""Search Console readiness, tested against the MOCK of Google's endpoints
(tests.support.search.FakeGoogle) with synthetic data.

Covered: the automatic daily sync and its place behind crawls, one sync per property and day, retries
that never store a day twice, expired and revoked authorizations, connection health, the recent days
Google may still revise, the check that a project's website is inside its linked property, and that no
secret reaches a log, an answer, the history or an export. No test contacts Google, so none of this shows
that Google's live service works with ZoiQuest.
"""

import csv
import io
import logging
import ssl
import sys
import threading
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.db.session import _factory
from app.main import create_app
from app.models import (
    AuditEvent,
    SearchGscConnection,
    SearchGscProperty,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    SourceGrant,
)
from app.search import gsc, jobs
from app.search.settings import SearchSettings, get_search_settings
from tests.support.factories import make_identity
from tests.support.search import (
    ADMIN,
    MEMBER,
    OUTSIDER,
    FakeGoogle,
    add_keywords,
    as_user,
    new_project,
    search_url,
)
from tests.test_search_gsc import connect, connected_property, finish, run_one_slice, run_worker


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_search_settings.cache_clear()
    yield
    get_search_settings.cache_clear()


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle().start()
    for name, value in fake.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ZQ_SEARCH_TOKEN_KEYS", Fernet.generate_key().decode())
    get_search_settings.cache_clear()
    yield fake
    fake.stop()


@pytest.fixture
def client(db) -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def org(db):
    _, org = make_identity(db, ADMIN, "Fernway test organization")
    make_identity(db, MEMBER, org=org, role="member")
    make_identity(db, OUTSIDER, "Another test organization")
    return org


# 08:00 UTC on 23 December is midnight in California (PST, UTC-8): 22 December is over there.
DEC_23 = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


@pytest.fixture
def clock(monkeypatch) -> Clock:
    """The application's clock for Search Console and the worker's Search jobs."""
    moment = Clock(DEC_23)
    monkeypatch.setattr(gsc, "now", moment)
    monkeypatch.setattr(jobs, "now", moment)
    monkeypatch.setattr(jobs, "_last_schedule", None)  # the worker's once-a-minute timer, per test
    return moment


def schedule(moment: datetime) -> list[UUID]:
    with _factory()() as session:
        return gsc.schedule_daily(session, moment)


def health(client, org, project) -> dict:
    response = client.get(search_url(org, f"/projects/{project['id']}/overview"), headers=as_user(MEMBER))
    assert response.status_code == 200, response.text
    return response.json()["searchConsole"]["health"]


def gsc_rows(db, property_id) -> int:
    return db.scalar(select(func.count()).where(SearchPerformanceRow.property_id == UUID(str(property_id))))


def duplicates(db, property_id) -> int:
    """Rows stored more than once for the same day, grouping and keys."""
    p = SearchPerformanceRow
    keys = select(p.period_start, p.grouping, p.query, p.page, p.country, p.device).where(
        p.property_id == UUID(str(property_id))
    )
    return gsc_rows(db, property_id) - db.scalar(select(func.count()).select_from(keys.distinct().subquery()))


# The website and its property -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("site", "prop", "inside"),
    [
        ("https://trail.example/", "sc-domain:trail.example", True),
        (
            "http://trail.example/shoes",
            "sc-domain:trail.example",
            True,
        ),  # a Domain property has every protocol
        ("https://shop.trail.example", "sc-domain:trail.example", True),  # and every subdomain
        ("https://TRAIL.example:443/", "sc-domain:trail.example", True),
        ("https://nottrail.example/", "sc-domain:trail.example", False),  # ends the same, another domain
        ("https://trail.example.evil/", "sc-domain:trail.example", False),
        ("https://other.example/", "sc-domain:trail.example", False),
        ("https://www.trail.example/", "https://www.trail.example/", True),
        ("https://www.trail.example", "https://www.trail.example/", True),
        ("https://www.trail.example/blog/post", "https://www.trail.example/", True),
        ("http://www.trail.example/", "https://www.trail.example/", False),  # a URL prefix has one protocol
        ("https://trail.example/", "https://www.trail.example/", False),  # and one host
        ("https://shop.www.trail.example/", "https://www.trail.example/", False),
        ("https://www.trail.example:8443/", "https://www.trail.example/", False),
        ("https://www.trail.example/blog/", "https://www.trail.example/blog/", True),
        ("https://www.trail.example/blog-old/", "https://www.trail.example/blog/", False),
        (
            "https://www.trail.example/Blog/",
            "https://www.trail.example/blog/",
            False,
        ),  # paths keep their case
        ("https://münchen.example/", "sc-domain:xn--mnchen-3ya.example", True),
        ("https://xn--mnchen-3ya.example/", "https://münchen.example/", True),
    ],
)
def test_a_website_is_inside_a_domain_or_url_prefix_property(site, prop, inside):
    assert gsc.site_in_property(site, prop) is inside
    assert gsc.property_kind(prop) == ("domain" if prop.startswith("sc-domain:") else "url_prefix")


def test_a_project_website_outside_its_linked_property_is_refused(client, org, google, db):
    project = new_project(client, org, siteUrl="https://other.example/")
    trail = connected_property(client, org, google)  # sc-domain:trail.example, selected, not linked
    url = search_url(org, f"/projects/{project['id']}")

    refused = client.post(url, json={"gscPropertyId": trail}, headers=as_user(ADMIN))
    assert refused.status_code == 422, refused.text
    error = refused.json()["error"]
    assert error["code"] == "site_outside_property"
    assert "https://other.example/" in error["message"] and "sc-domain:trail.example" in error["message"]

    both = client.post(
        url, json={"siteUrl": "https://shop.trail.example/", "gscPropertyId": trail}, headers=as_user(ADMIN)
    )
    assert both.status_code == 200, both.text
    moved = client.post(url, json={"siteUrl": "https://other.example/"}, headers=as_user(MEMBER))
    assert moved.status_code == 422 and moved.json()["error"]["code"] == "site_outside_property"
    assert client.get(url, headers=as_user(MEMBER)).json()["siteUrl"] == "https://shop.trail.example/"

    # Without a website there is nothing to compare; the health says so.
    assert client.post(url, json={"clear": ["siteUrl"]}, headers=as_user(MEMBER)).status_code == 200
    assert health(client, org, project)["siteCheck"]["state"] == "not_set"

    # A project saved before this check, with a website outside its property, is shown as such.
    db.execute(
        update(SearchProject)
        .where(SearchProject.id == UUID(project["id"]))
        .values(site_url="https://other.example/")
    )
    db.commit()
    check = health(client, org, project)["siteCheck"]
    assert check == {
        "state": "outside",
        "siteUrl": "https://other.example/",
        "propertyUrl": "sc-domain:trail.example",
        "propertyKind": "domain",
    }


# The automatic daily sync ------------------------------------------------------------------------


def test_each_selected_property_is_synced_automatically_once_a_day(client, org, google, db, clock):
    trail = connected_property(client, org, google)
    created = schedule(clock())
    assert len(created) == 1
    run = db.get(SearchRun, created[0])
    assert run.property_id == UUID(trail) and run.kind == "gsc_sync" and run.status == "queued"
    assert run.params["end"] == "2026-12-22" and run.params["trigger"] == "schedule"
    assert run.requested_by is None
    assert db.scalar(select(func.count()).where(AuditEvent.action == "search.gsc.sync_scheduled")) == 1

    assert schedule(clock() + timedelta(minutes=5)) == []  # the same day, while it waits
    run_worker()
    db.refresh(run)
    assert run.status == "completed"
    assert schedule(clock() + timedelta(hours=10)) == []  # the same day, after it ran
    # 07:59 UTC on 24 December is 23:59 on 23 December in California: that day is not over yet.
    assert schedule(datetime(2026, 12, 24, 7, 59, tzinfo=UTC)) == []
    [following] = schedule(datetime(2026, 12, 24, 8, 0, tzinfo=UTC))
    later = db.get(SearchRun, following)
    assert later.params["end"] == "2026-12-23"
    # It reads again the days Google may still revise, and nothing before them.
    assert later.params["start"] == (date(2026, 12, 22) - timedelta(days=3)).isoformat()


@pytest.mark.parametrize(
    ("before", "at", "day"),
    [
        # Winter (PST, UTC-8): midnight in California is 08:00 UTC.
        (datetime(2026, 1, 15, 7, 59, tzinfo=UTC), datetime(2026, 1, 15, 8, 0, tzinfo=UTC), "2026-01-14"),
        # Summer (PDT, UTC-7): midnight is 07:00 UTC, and the sync waits until 08:00 UTC, an hour later
        # than it must, so it never reads a day not yet over in California.
        (datetime(2026, 7, 15, 7, 59, tzinfo=UTC), datetime(2026, 7, 15, 8, 0, tzinfo=UTC), "2026-07-14"),
        # The days clocks change: 8 March 2026 (23 hours long) and 1 November 2026 (25 hours long).
        (datetime(2026, 3, 9, 7, 59, tzinfo=UTC), datetime(2026, 3, 9, 8, 0, tzinfo=UTC), "2026-03-08"),
        (datetime(2026, 11, 2, 7, 59, tzinfo=UTC), datetime(2026, 11, 2, 8, 0, tzinfo=UTC), "2026-11-01"),
    ],
)
def test_a_new_day_is_scheduled_at_0800_utc_once_it_is_over_in_california(
    client, org, google, db, clock, before, at, day
):
    clock.moment = before  # the day before `day` is the last one over in California
    connected_property(client, org, google)
    assert len(schedule(clock())) == 1  # the first sync, for the day before
    run_worker()
    assert schedule(before) == []
    [run_id] = schedule(at)
    assert db.get(SearchRun, run_id).params["end"] == day


def test_an_automatic_sync_never_overlaps_another_sync_of_the_property(client, org, google, db, clock):
    trail = connected_property(client, org, google)
    sync_url = search_url(org, f"/gsc/properties/{trail}/sync")
    assert client.post(sync_url, json={}, headers=as_user(ADMIN)).status_code == 201
    assert schedule(clock()) == []  # an admin's sync is waiting: no second one
    assert db.get(SearchGscProperty, UUID(trail)).auto_sync_day is None
    run_worker()
    # The admin's sync read the day already: the day counts as synced, and nothing more is queued.
    assert schedule(clock()) == []
    prop = db.get(SearchGscProperty, UUID(trail))
    db.refresh(prop)
    assert prop.auto_sync_day == date(2026, 12, 22)
    assert db.scalar(select(func.count()).where(SearchRun.kind == "gsc_sync")) == 1

    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    assert len(schedule(clock())) == 1
    again = client.post(sync_url, json={}, headers=as_user(ADMIN))
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_running"


def test_two_workers_scheduling_at_once_queue_one_sync(client, org, google, db, clock):
    connected_property(client, org, google)
    barrier = threading.Barrier(4)
    created: list[UUID] = []

    def worker() -> None:
        barrier.wait()
        created.extend(schedule(clock()))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(created) == 1
    assert db.scalar(select(func.count()).where(SearchRun.kind == "gsc_sync")) == 1


def test_only_selected_available_properties_with_automatic_sync_on_are_scheduled(
    client, org, google, db, clock
):
    trail = connected_property(client, org, google)
    props = {
        p["siteUrl"]: p
        for p in client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()["properties"]
    }
    other = props["https://other.example/"]["id"]
    assert "https://unverified.example/" not in props  # Google lists it, but its user cannot read its data
    client.post(
        search_url(org, f"/gsc/properties/{other}/select"), json={"selected": True}, headers=as_user(ADMIN)
    )

    auto = search_url(org, f"/gsc/properties/{other}/auto-sync")
    refused = client.post(auto, json={"enabled": False}, headers=as_user(MEMBER))
    assert refused.status_code == 403
    paused = client.post(auto, json={"enabled": False}, headers=as_user(ADMIN))
    assert paused.status_code == 200, paused.text
    assert {p["siteUrl"]: p["autoSync"] for p in paused.json()["properties"]} == {
        "sc-domain:trail.example": True,
        "https://other.example/": False,
    }
    assert db.scalar(select(func.count()).where(AuditEvent.action == "search.gsc.auto_sync_off")) == 1

    [only] = schedule(clock())
    assert db.get(SearchRun, only).property_id == UUID(trail)

    # Google no longer lists the property: not scheduled.
    run_worker()
    db.execute(update(SearchGscProperty).where(SearchGscProperty.id == UUID(trail)).values(available=False))
    db.commit()
    client.post(auto, json={"enabled": True}, headers=as_user(ADMIN))
    [resumed] = schedule(datetime(2026, 12, 24, 8, 0, tzinfo=UTC))
    assert db.get(SearchRun, resumed).property_id == UUID(other)


# Crawls first, but never forever ----------------------------------------------------------------


def test_crawls_go_first_but_a_sync_waits_no_longer_than_the_longest_wait(
    client, org, google, db, clock, monkeypatch
):
    monkeypatch.setenv("ZQ_SEARCH_GSC_MAX_WAIT_MINUTES", "60")
    get_search_settings.cache_clear()
    connected_property(client, org, google)
    [run_id] = schedule(clock())

    # The worker's pass before each crawl leaves a sync that has waited less than an hour to idle time.
    clock.moment += timedelta(minutes=59)
    assert jobs.run_due(_factory(), "crawl-worker") is False
    run = db.get(SearchRun, run_id)
    assert run.status == "queued" and run.progress["daysDone"] == 0

    # After an hour it runs one slice, crawls waiting or not.
    clock.moment += timedelta(minutes=1)
    assert jobs.run_due(_factory(), "crawl-worker") is True
    db.refresh(run)
    assert run.status == "queued" and run.progress["daysDone"] == 3  # 5 days, 3 a slice

    # Handed back, it waits from now: the crawls have the next hour.
    clock.moment += timedelta(minutes=30)
    assert jobs.run_due(_factory(), "crawl-worker") is False
    clock.moment += timedelta(minutes=30)
    assert jobs.run_due(_factory(), "crawl-worker") is True
    db.refresh(run)
    assert run.status == "completed" and run.summary["days"] == 5


def test_every_sync_that_has_waited_too_long_gets_its_turn_before_the_next_crawl(
    client, org, google, db, clock
):
    """Not only the oldest: with a crawl between turns, the last of several properties would wait far
    longer than the longest wait that Settings and the README state."""
    connected_property(client, org, google)
    props = client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()["properties"]
    other = next(p["id"] for p in props if p["siteUrl"] == "https://other.example/")
    client.post(
        search_url(org, f"/gsc/properties/{other}/select"), json={"selected": True}, headers=as_user(ADMIN)
    )
    runs = schedule(clock())
    assert len(runs) == 2

    clock.moment += timedelta(minutes=60)
    assert jobs.run_due(_factory(), "crawl-worker") is True
    # One slice each: then the crawls have their turn, and both syncs wait again.
    progress = [db.get(SearchRun, run).progress["daysDone"] for run in runs]
    assert progress == [3, 3]
    assert jobs.run_due(_factory(), "crawl-worker") is False


def test_a_rate_limited_sync_counts_its_wait_from_its_retry_time(client, org, google, db, clock):
    connected_property(client, org, google)
    [run_id] = schedule(clock())
    google.state.query_status = 429
    run_one_slice()
    run = db.get(SearchRun, run_id)
    assert run.status == "queued" and run.lease_expires_at == clock() + timedelta(minutes=15)
    google.state.query_status = None
    clock.moment += timedelta(minutes=15 + 59)  # 59 minutes after it could have been retried
    assert jobs.run_due(_factory(), "crawl-worker") is False
    clock.moment += timedelta(minutes=1)
    assert jobs.run_due(_factory(), "crawl-worker") is True


def test_the_worker_queues_automatic_syncs_at_most_once_a_minute(clock, monkeypatch):
    moments: list[datetime] = []
    monkeypatch.setattr(gsc, "schedule_daily", lambda session, moment: moments.append(moment) or [])
    for seconds in (0, 30, 59, 60, 61, 125):
        clock.moment = DEC_23 + timedelta(seconds=seconds)
        jobs.schedule_due(_factory())
    clock.moment = DEC_23 - timedelta(days=1)  # a clock set back is not left waiting a day
    jobs.schedule_due(_factory())
    assert moments == [
        DEC_23,
        DEC_23 + timedelta(seconds=60),
        DEC_23 + timedelta(seconds=125),
        DEC_23 - timedelta(days=1),
    ]


def test_the_worker_looks_for_overdue_syncs_before_every_other_job(monkeypatch):
    from app.search import worker

    calls: list[str] = []

    class Turns:
        def ask(self, job: str, needs_mb: int) -> bool:
            return True

        def beat(self) -> None:
            pass

        def leave(self) -> None:
            pass

    def other(sessions, worker_id) -> bool:
        calls.append("other")
        if calls.count("other") == 3:
            raise KeyboardInterrupt
        return True  # another job every time: the worker is never idle

    monkeypatch.setattr(sys, "argv", ["app.search.worker"])
    monkeypatch.setattr(worker, "prepare_runtime", lambda settings: None)
    monkeypatch.setattr(worker, "for_worker", lambda *args: Turns())
    monkeypatch.setattr(worker, "_factory", lambda: None)
    monkeypatch.setattr(jobs, "schedule_due", lambda sessions: None)
    monkeypatch.setattr(jobs, "expire_due", lambda sessions: None)
    monkeypatch.setattr(jobs, "next_due", lambda sessions: jobs.Due("import", 200))
    monkeypatch.setattr(jobs, "release", lambda sessions, worker_id: None)
    monkeypatch.setattr(jobs, "run_due", lambda sessions, worker_id: calls.append("due") or False)
    monkeypatch.setattr(jobs, "run_next", other)
    worker.main()
    assert calls == ["due", "other", "due", "other", "due", "other"]


# Retries, lost leases and authorizations ----------------------------------------------------------


def test_a_retried_day_is_stored_once(client, org, google, db, clock):
    trail = connected_property(client, org, google)
    [run_id] = schedule(clock())  # 18 to 22 December
    google.state.fail_once["2026-12-19 page"] = 503
    run_one_slice()
    run = db.get(SearchRun, run_id)
    assert run.status == "queued" and run.progress["daysDone"] == 1 and "server error" in run.error
    p = SearchPerformanceRow
    by_day = dict(
        db.execute(
            select(p.period_start, func.count()).where(p.property_id == UUID(trail)).group_by(p.period_start)
        ).all()
    )
    assert by_day == {date(2026, 12, 18): 15}  # 19 December: nothing kept from the failed attempt

    clock.moment += timedelta(minutes=3)
    run_worker()
    db.refresh(run)
    assert run.status == "completed" and run.summary["days"] == 5
    assert gsc_rows(db, trail) == 15 * 5 and duplicates(db, trail) == 0
    # The next day's sync reads the last four days again and replaces them.
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    schedule(clock())
    run_worker()
    assert gsc_rows(db, trail) == 15 * 6 and duplicates(db, trail) == 0


def test_a_worker_that_lost_its_run_writes_nothing(client, org, google, db, clock, monkeypatch):
    trail = connected_property(client, org, google)
    [run_id] = schedule(clock())
    real_rows = gsc._day_rows

    def slow_rows(*args):
        # While this worker reads Google, its lease runs out and another worker takes the run.
        with _factory()() as other:
            other.execute(update(SearchRun).where(SearchRun.id == run_id).values(lease_owner="worker-b"))
            other.commit()
        return real_rows(*args)

    monkeypatch.setattr(gsc, "_day_rows", slow_rows)
    with _factory()() as session:
        run = jobs.claim(session, "worker-a")
        assert run.id == run_id
        assert gsc.sync_slice(session, run) == "lost"
    assert gsc_rows(db, trail) == 0
    run = db.get(SearchRun, run_id)
    assert run.lease_owner == "worker-b" and run.progress["daysDone"] == 0


@pytest.mark.parametrize("problem", ["server error", "network"])
def test_a_worker_that_lost_its_run_leaves_a_google_failure_to_the_new_holder(
    client, org, google, db, clock, monkeypatch, problem
):
    connected_property(client, org, google)
    [run_id] = schedule(clock())

    def failing_rows(*args):
        # This worker's lease ran out while it waited for Google; another worker took the run.
        with _factory()() as other:
            other.execute(update(SearchRun).where(SearchRun.id == run_id).values(lease_owner="worker-b"))
            other.commit()
        if problem == "network":
            raise httpx.ConnectError("Google could not be reached")
        raise gsc.GoogleError(503, "backendError", "Backend error.")

    with _factory()() as session:
        run = jobs.claim(session, "worker-a")
        session.commit()  # nothing left to roll back when Google fails
        monkeypatch.setattr(gsc, "_day_rows", failing_rows)
        assert gsc.sync_slice(session, run) == "lost"
    run = db.get(SearchRun, run_id)
    assert run.status == "running" and run.lease_owner == "worker-b" and run.error is None


def test_a_worker_whose_run_was_taken_over_leaves_it_alone_when_it_fails(
    client, org, google, db, clock, monkeypatch
):
    connected_property(client, org, google)
    [run_id] = schedule(clock())

    def broken(session, run):
        # This worker's lease ran out and another worker took the run; then this one failed.
        with _factory()() as other:
            other.execute(update(SearchRun).where(SearchRun.id == run_id).values(lease_owner="worker-b"))
            other.commit()
        raise RuntimeError("the worker failed")

    monkeypatch.setattr(gsc, "sync_slice", broken)
    assert jobs.run_next(_factory(), "worker-a") is True
    run = db.get(SearchRun, run_id)
    assert run.status == "running" and run.lease_owner == "worker-b" and run.error is None


def test_a_revoked_authorization_keeps_the_data_and_resumes_after_reconnection(
    client, org, google, db, clock
):
    project = new_project(client, org, siteUrl="https://trail.example/")
    trail = connected_property(client, org, google, project)
    schedule(clock())
    run_worker()
    kept = gsc_rows(db, trail)
    assert kept == 15 * 5

    google.state.token_error = "invalid_grant"  # the user removed ZoiQuest's access, or the token lapsed
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    [failed] = schedule(clock())
    run_worker()
    assert db.get(SearchRun, failed).status == "failed"
    connection = db.scalar(select(SearchGscConnection))
    assert connection.status == "needs_reconnect" and connection.last_error_code == "invalid_grant"
    assert gsc_rows(db, trail) == kept  # nothing deleted
    state = health(client, org, project)
    assert state["state"] == "needs_reconnect" and state["property"]["syncedThrough"] == "2026-12-22"
    assert "reconnect" in state["message"].lower() and state["nextAutomaticSync"] is None

    clock.moment = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
    assert schedule(clock()) == []  # no sync without a working authorization

    google.state.token_error = None
    query = connect(client, org, google)
    assert finish(client, query["state"], google).json()["outcome"] == "connected"
    [resumed] = schedule(clock())
    run = db.get(SearchRun, resumed)
    assert run.params["end"] == "2026-12-24" and run.params["start"] <= "2026-12-23"
    run_worker()
    prop = db.get(SearchGscProperty, UUID(trail))
    db.refresh(prop)
    assert prop.synced_through == date(2026, 12, 24)
    days = db.scalar(
        select(func.count(SearchPerformanceRow.period_start.distinct())).where(
            SearchPerformanceRow.property_id == UUID(trail), SearchPerformanceRow.grouping == "total"
        )
    )
    assert days == (prop.synced_through - prop.synced_from).days + 1  # every synced day was read: no gap


def test_an_access_token_that_runs_out_in_the_middle_of_a_sync_is_renewed(client, org, google, db, clock):
    """Google's access tokens last about an hour. When the computer sleeps in the middle of a slice, the
    token runs out; that says nothing about the authorization, which is still good."""
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    google.state.access_token_lasts = 5  # requests: fewer than one day of a slice needs
    [run_id] = schedule(clock())
    run_worker()
    run = db.get(SearchRun, run_id)
    assert (run.status, run.error) == ("completed", None)
    connection = db.scalar(select(SearchGscConnection))
    assert (connection.status, connection.last_error_code) == ("active", None)
    assert health(client, org, project)["state"] == "current"
    assert gsc_rows(db, trail) == 15 * 5 and duplicates(db, trail) == 0  # no request's rows lost or doubled


def test_a_new_access_token_google_refuses_as_well_asks_for_reconnection(client, org, google, db, clock):
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    schedule(clock())
    run_worker()
    kept = gsc_rows(db, trail)
    google.state.access_token_lasts = 0  # every access token is refused, new ones too
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    [failed] = schedule(clock())
    run_worker()
    assert db.get(SearchRun, failed).status == "failed"
    state = health(client, org, project)
    assert state["state"] == "needs_reconnect" and state["connection"]["lastErrorCode"] == "authError"
    assert gsc_rows(db, trail) == kept
    clock.moment = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
    assert schedule(clock()) == []


# Every usage limit that Google documents with status 403, the status of a lost permission as well:
# https://developers.google.com/webmaster-tools/v1/errors
LIMITS_ANSWERED_WITH_403 = (
    "concurrentLimitExceeded",
    "dailyLimitExceeded",
    "dailyLimitExceededUnreg",
    "limitExceeded",
    "quotaExceeded",
    "rateLimitExceeded",
    "rateLimitExceededUnreg",
    "servingLimitExceeded",
    "userRateLimitExceeded",
    "userRateLimitExceededUnreg",
    "variableTermExpiredDailyExceeded",
    "variableTermLimitExceeded",
)


def test_a_usage_limit_is_never_taken_for_a_lost_permission(client, org, google, db, clock):
    trail = connected_property(client, org, google)
    [run_id] = schedule(clock())
    google.state.query_status = 403
    taken_for_lost = []
    for reason in LIMITS_ANSWERED_WITH_403:
        google.state.query_error = (reason, "A limit was reached.")
        run_one_slice()
        db.expire_all()
        run = db.get(SearchRun, run_id)
        if run.status != "queued" or run.lease_expires_at != clock() + timedelta(minutes=15):
            taken_for_lost.append(reason)
        # Each reason is tried on its own: a third failure in a row would end the sync.
        db.execute(
            update(SearchRun)
            .where(SearchRun.id == run_id)
            .values(status="queued", attempts=0, lease_expires_at=None, finished_at=None)
        )
        db.commit()
    assert taken_for_lost == []
    prop = db.get(SearchGscProperty, UUID(trail))
    assert prop.available is True
    google.state.query_status = None
    run_worker()
    db.expire_all()
    assert db.get(SearchRun, run_id).status == "completed"


def test_a_property_the_account_can_no_longer_read_keeps_its_data_and_is_not_asked_for_again(
    client, org, google, db, clock
):
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    schedule(clock())
    run_worker()
    kept = gsc_rows(db, trail)
    google.state.query_status = 403
    google.state.query_error = ("forbidden", "User does not have sufficient permission for site.")
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    [failed] = schedule(clock())
    run_worker()
    assert db.get(SearchRun, failed).status == "failed"
    state = health(client, org, project)
    assert state["state"] == "property_unavailable" and "Synced through 2026-12-22" in state["message"]
    assert gsc_rows(db, trail) == kept
    clock.moment = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
    assert schedule(clock()) == []

    google.state.query_status = None  # the account is given access again, and an admin reads the list again
    listed = client.post(search_url(org, "/gsc/properties/refresh"), headers=as_user(ADMIN))
    assert listed.status_code == 200, listed.text
    assert len(schedule(clock())) == 1


@pytest.mark.parametrize(
    "code, reason",
    [
        ("accessNotConfigured", "Google Search Console API has not been used in project 1234 before."),
        ("accountDisabled", "The user account has been disabled."),
        ("PERMISSION_DENIED", "Permission denied."),
    ],
)
def test_only_a_property_google_forbids_is_taken_for_a_lost_one(client, org, google, db, clock, code, reason):
    """Google answers 403 as well when the Search Console API is off in the Google Cloud project, and for
    other reasons that say nothing about the property: its daily sync goes on, and the reason shown is
    Google's."""
    project = new_project(client, org)
    connected_property(client, org, google, project)
    google.state.query_status = 403
    google.state.query_error = (code, reason)
    schedule(clock())
    run_worker()
    state = health(client, org, project)
    assert state["state"] == "failed" and state["lastFailure"]["error"] == reason
    assert state["property"]["available"] is True and state["connection"]["status"] == "active"
    assert state["connection"]["lastErrorCode"] == code
    google.state.query_status = None
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    assert len(schedule(clock())) == 1
    run_worker()
    assert health(client, org, project)["state"] == "current"


def test_an_expired_source_grant_stops_syncing_until_reconnected(client, org, google, db, clock):
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    [queued] = schedule(clock())
    db.execute(update(SourceGrant).values(expires_at=clock() - timedelta(seconds=1)))
    db.commit()

    run_worker()
    run = db.get(SearchRun, queued)
    assert run.status == "failed" and "grant" in run.error
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    assert schedule(clock()) == []
    refused = client.post(search_url(org, f"/gsc/properties/{trail}/sync"), json={}, headers=as_user(ADMIN))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "grant_expired"
    assert health(client, org, project)["state"] == "grant_expired"

    query = connect(client, org, google)
    assert finish(client, query["state"], google).json()["outcome"] == "connected"
    assert len(schedule(clock())) == 1


# Connection health -------------------------------------------------------------------------------


def test_without_a_client_the_health_says_not_configured(client, org, monkeypatch):
    monkeypatch.setenv("ZQ_SEARCH_GSC_CLIENT_ID", "")
    get_search_settings.cache_clear()
    project = new_project(client, org)
    state = health(client, org, project)
    assert state["state"] == "not_configured" and state["configured"] is False
    assert state["connection"] is None and state["nextAutomaticSync"] is None


def test_connection_health_on_overview_and_performance(client, org, google, db, clock):
    project = new_project(client, org, siteUrl="https://trail.example/")
    assert health(client, org, project)["state"] == "not_connected"
    trail = connected_property(client, org, google)
    assert health(client, org, project)["state"] == "not_linked"
    client.post(
        search_url(org, f"/projects/{project['id']}"), json={"gscPropertyId": trail}, headers=as_user(ADMIN)
    )

    state = health(client, org, project)
    assert state["state"] == "not_synced"
    assert state["nextAutomaticSync"] == "2026-12-23T08:00:00+00:00"  # due now
    assert state["siteCheck"]["state"] == "inside" and state["property"]["kind"] == "domain"

    schedule(clock())
    state = health(client, org, project)
    assert state["state"] == "waiting" and state["activeSync"]["status"] == "queued"

    google.state.query_status = 429
    run_one_slice()
    state = health(client, org, project)
    assert state["state"] == "waiting"
    assert state["activeSync"]["notBefore"] == "2026-12-23T08:15:00+00:00" and "limit" in state["message"]
    google.state.query_status = None

    clock.moment += timedelta(minutes=15)
    run_worker()
    state = health(client, org, project)
    assert state["state"] == "current" and state["daysBehind"] == 0
    assert state["expectedThrough"] == "2026-12-22" and state["property"]["syncedThrough"] == "2026-12-22"
    assert state["lastCompletedAt"] == "2026-12-23T08:15:00+00:00" and state["lastFailure"] is None
    assert state["recentDays"] == {"days": 2, "first": "2026-12-21", "last": "2026-12-22"}
    assert state["nextAutomaticSync"] == "2026-12-24T08:00:00+00:00"

    clock.moment = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
    state = health(client, org, project)
    assert state["state"] == "behind" and state["daysBehind"] == 1
    assert state["nextAutomaticSync"] == "2026-12-24T09:00:00+00:00"  # due now

    report = client.get(
        search_url(org, f"/projects/{project['id']}/performance?source=gsc"), headers=as_user(MEMBER)
    )
    assert report.json()["health"] == state

    # Nothing secret is ever in it.
    text = client.get(search_url(org, f"/projects/{project['id']}/overview"), headers=as_user(MEMBER)).text
    for secret in (
        "fake-client-secret",
        "fake-refresh-token",
        "fake-access-1",
        "fake-access-2",
        "fake-client-id",
    ):
        assert secret not in text and secret not in report.text


def test_a_day_an_admin_has_synced_waits_for_no_automatic_sync(client, org, google, db, clock):
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    client.post(search_url(org, f"/gsc/properties/{trail}/sync"), json={}, headers=as_user(ADMIN))
    run_worker()
    # Before the scheduler's next pass, and after it: the next automatic sync is the next day's.
    for _ in range(2):
        state = health(client, org, project)
        assert state["state"] == "current" and state["nextAutomaticSync"] == "2026-12-24T08:00:00+00:00"
        assert schedule(clock()) == []


def test_a_failed_sync_is_shown_until_the_next_one_completes(client, org, google, db, clock):
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    google.state.drop_impressions = True  # an answer ZoiQuest cannot store as it is
    schedule(clock())
    run_worker()
    state = health(client, org, project)
    assert state["state"] == "failed" and state["lastFailure"]["error"].startswith(
        "Google's answer had a row"
    )
    google.state.drop_impressions = False
    client.post(search_url(org, f"/gsc/properties/{trail}/sync"), json={}, headers=as_user(ADMIN))
    run_worker()
    assert health(client, org, project)["state"] == "current"


# Recent days -------------------------------------------------------------------------------------


def test_recent_days_are_marked_in_the_report_the_segments_and_the_exports(client, org, google, db, clock):
    project = new_project(client, org, brandTerms=["trail"])
    connected_property(client, org, google, project)
    schedule(clock())  # 18 to 22 December; Google may still revise the last two
    run_worker()
    url = search_url(org, f"/projects/{project['id']}")

    report = client.get(f"{url}/performance?source=gsc", headers=as_user(MEMBER)).json()
    assert [(d["date"], d["recent"]) for d in report["trend"]] == [
        ("2026-12-18", False),
        ("2026-12-19", False),
        ("2026-12-20", False),
        ("2026-12-21", True),
        ("2026-12-22", True),
    ]
    assert report["recentDays"] == {"days": 2, "first": "2026-12-21", "last": "2026-12-22"}
    assert any("2 days" in n and "may still revise" in n for n in report["notes"])

    earlier = client.get(f"{url}/performance?source=gsc&end=2026-12-20", headers=as_user(MEMBER)).json()
    assert earlier["recentDays"] is None and not any("may still revise" in n for n in earlier["notes"])

    segments = client.get(f"{url}/performance/segments?source=gsc", headers=as_user(MEMBER)).json()
    assert segments["recentDays"] == report["recentDays"]

    exported = client.get(f"{url}/exports/performance?format=csv&source=gsc", headers=as_user(MEMBER))
    assert exported.status_code == 200, exported.text
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    column = rows[0].index("Recent days Google may still revise")
    assert {r[column] for r in rows[1:]} == {"2 days: 2026-12-21 to 2026-12-22"}
    older = client.get(
        f"{url}/exports/performance?format=csv&source=gsc&end=2026-12-20", headers=as_user(MEMBER)
    )
    rows = list(csv.reader(io.StringIO(older.content.decode("utf-8-sig"))))
    assert {r[rows[0].index("Recent days Google may still revise")] for r in rows[1:]} == {"None"}


def test_recent_days_are_marked_wherever_search_console_figures_are_quoted(client, org, google, db, clock):
    """The keywords and their export, a keyword's own days, the queries Discovery finds, the topics, the
    opportunities and the export of two compared periods: each quotes Search Console over a period."""
    project = new_project(client, org)
    trail = ["trail running shoes", "waterproof trail shoes", "trail shoes for women", "best trail shoes"]
    boots = ["hiking boots for men", "hiking boots for kids", "red hiking boots"]  # never measured
    add_keywords(client, org, project["id"], trail + boots)
    connected_property(client, org, google, project)
    schedule(clock())  # 18 to 22 December; Google may still revise the last two
    run_worker()
    recent = {"days": 2, "first": "2026-12-21", "last": "2026-12-22"}
    label = "2 days: 2026-12-21 to 2026-12-22"
    url = search_url(org, f"/projects/{project['id']}")

    def read(path: str):
        response = client.get(f"{url}{path}", headers=as_user(MEMBER))
        assert response.status_code == 200, response.text
        return response

    def run(path: str, body: dict | None = None) -> dict:
        response = client.post(f"{url}{path}", json=body, headers=as_user(MEMBER))
        assert response.status_code in (200, 201), response.text
        return response.json()

    def exported(kind: str) -> list[dict]:
        data = read(f"/exports/{kind}format=csv").content.decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(data)))

    keywords = {k["text"]: k for k in read("/keywords").json()["items"]}
    assert {text: k["searchConsole"]["found"] for text, k in keywords.items()} == {
        text: text in trail for text in trail + boots
    }
    assert all(k["searchConsole"]["recentDays"] == recent for k in keywords.values())
    assert {r["Recent days Google may still revise"] for r in exported("keywords?")} == {label}

    own = read(f"/keywords/{keywords[trail[0]]['id']}").json()["performance"]["searchConsole"]
    assert own["recentDays"] == recent
    assert {d["date"]: d["recent"] for d in own["daily"]} == {
        "2026-12-18": False,
        "2026-12-19": False,
        "2026-12-20": False,
        "2026-12-21": True,
        "2026-12-22": True,
    }

    found = run("/discoveries", {"seeds": ["trail shoes"], "methods": ["related"]})
    queries = [c["provenance"] for c in found["candidates"] if c["origin"] == "gsc"]
    assert queries and all(p["recentDays"] == recent for p in queries)

    assert read("/topics").json()["measuredPeriod"] is None  # nothing is counted before the first clustering
    run("/clustering/runs", {"threshold": 0.3})
    for cluster in read("/clusters").json()["items"]:
        topic = run("/topics", {"name": f"About {cluster['name']}"})
        run(f"/topics/{topic['id']}/clusters", {"clusterIds": [cluster["id"]]})
    topics = read("/topics").json()
    assert topics["measuredPeriod"] == {"start": "2026-12-18", "end": "2026-12-22", "recentDays": recent}
    assert sorted(t["measuredKeywords"] for t in topics["items"]) == [0, 4]
    rows = exported("topics?")
    assert {r["Keywords with Search Console impressions"] for r in rows} == {"0", "4"}
    assert {r["Search Console period"] for r in rows} == {"2026-12-18 to 2026-12-22"}
    assert {r["Recent days Google may still revise"] for r in rows} == {label}

    run("/opportunities/runs")
    opportunities = read("/opportunities").json()["items"]
    assert {"unmapped_keyword", "unmapped_cluster"} <= {o["kind"] for o in opportunities if o["periodEnd"]}
    for o in opportunities:
        named = "2 days of this period (2026-12-21 to 2026-12-22)" in o["limitations"]
        assert named is bool(o["periodEnd"]), (o["kind"], o["periodEnd"], o["limitations"])
    # A cluster nobody measured has no measured impressions: not 0 of them.
    clusters = {
        o["evidence"]["keywords"][0] in trail: (o["evidence"]["measuredImpressions"], len(o["sources"]))
        for o in opportunities
        if o["kind"] == "unmapped_cluster"
    }
    assert clusters == {True: (5 * (400 + 300 + 80 + 500), 3), False: (None, 2)}

    compared = exported("performance_comparison?source=gsc&")
    assert {r["Base period: recent days Google may still revise"] for r in compared} == {"None"}
    assert {r["Compared period: recent days Google may still revise"] for r in compared} == {label}


def synced(db, property_id) -> tuple[date | None, date | None]:
    prop = db.get(SearchGscProperty, UUID(str(property_id)), populate_existing=True)
    return prop.synced_from, prop.synced_through


def days_with_totals(db, property_id) -> list[date]:
    p = SearchPerformanceRow
    stored = select(p.period_start).where(p.property_id == UUID(str(property_id)), p.grouping == "total")
    return list(db.scalars(stored.order_by(p.period_start)))


def test_a_recent_day_google_has_no_figures_for_yet_is_not_a_day_without_impressions(
    client, org, google, db, clock
):
    """Google leaves a day without data out of its answers, and its data can take two to three days to
    come out. A sync starts as soon as a day is over, so the newest day may have no figures yet: it is
    not counted as synced, no period includes it, and the next sync asks for it again."""
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    google.state.published_through = "2026-12-21"
    [queued] = schedule(clock())  # 18 to 22 December
    run_worker()
    run = db.get(SearchRun, queued)
    assert run.status == "completed" and run.progress["daysDone"] == 5
    assert run.progress["daysWithoutFigures"] == 1  # the sync history says so
    assert synced(db, trail) == (date(2026, 12, 18), date(2026, 12, 21))
    # Its total is asked for first; without one, nothing else is asked for that day.
    asked = [b["dimensions"] for b in google.state.query_bodies if b["startDate"] == "2026-12-22"]
    assert asked == [["date"]]

    state = health(client, org, project)
    assert state["state"] == "no_newer_figures" and state["daysBehind"] == 1
    assert "Synced through 2026-12-21" in state["message"]
    assert "Google had no figures for 2026-12-22" in state["message"]
    assert state["recentDays"] == {"days": 1, "first": "2026-12-21", "last": "2026-12-21"}
    assert state["nextAutomaticSync"] == "2026-12-24T08:00:00+00:00"
    assert schedule(clock()) == []  # still one automatic sync a day

    url = search_url(org, f"/projects/{project['id']}")
    report = client.get(f"{url}/performance?source=gsc", headers=as_user(MEMBER)).json()
    assert report["period"]["end"] == report["dataRange"]["end"] == "2026-12-21"
    compared = client.get(f"{url}/performance/comparison?source=gsc", headers=as_user(MEMBER))
    assert compared.status_code == 200, compared.text
    assert compared.json()["dataRange"]["end"] == "2026-12-21"
    assert "no impressions were reported" not in compared.text

    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    google.state.published_through = "2026-12-23"
    schedule(clock())
    run_worker()
    assert synced(db, trail) == (date(2026, 12, 18), date(2026, 12, 23))
    assert days_with_totals(db, trail) == [date(2026, 12, d) for d in range(18, 24)]
    assert health(client, org, project)["state"] == "current"


def test_a_day_without_figures_counts_as_read_once_google_has_had_time_to_publish_it(
    client, org, google, db, clock
):
    """A day without data stays out only while it may still be on its way: a later day with figures, or
    three days after it ended, shows that nothing was shown in search that day."""
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    schedule(clock())  # 18 to 22 December
    run_worker()
    google.state.quiet_days = {"2026-12-23"}
    clock.moment = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)
    [queued] = schedule(clock())
    assert db.get(SearchRun, queued).params["start"] == "2026-12-19"  # later than the first synced day
    run_worker()
    # The 24th has figures, so the 23rd had none; and the days synced before this run stay synced.
    assert synced(db, trail) == (date(2026, 12, 18), date(2026, 12, 24))
    assert health(client, org, project)["state"] == "current"

    google.state.quiet_days |= {f"2026-12-{d}" for d in range(25, 32)}  # nothing shown from the 25th on
    clock.moment = datetime(2026, 12, 27, 8, 0, tzinfo=UTC)
    schedule(clock())  # up to 26 December: the 25th ended a day ago
    run_worker()
    assert synced(db, trail) == (date(2026, 12, 18), date(2026, 12, 24))
    state = health(client, org, project)
    assert state["state"] == "no_newer_figures"
    assert "Google had no figures for 2026-12-25 to 2026-12-26" in state["message"]
    clock.moment = datetime(2026, 12, 29, 8, 0, tzinfo=UTC)
    schedule(clock())  # up to 28 December: the 25th ended three days ago
    run_worker()
    assert synced(db, trail) == (date(2026, 12, 18), date(2026, 12, 25))
    assert days_with_totals(db, trail) == [date(2026, 12, d) for d in (18, 19, 20, 21, 22, 24)]


def test_a_new_property_google_has_no_figures_for_says_so(client, org, google, db, clock, monkeypatch):
    monkeypatch.setenv("ZQ_SEARCH_GSC_INITIAL_DAYS", "2")
    get_search_settings.cache_clear()
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    google.state.published_through = "2026-12-20"
    schedule(clock())  # 21 and 22 December
    run_worker()
    assert synced(db, trail) == (None, None)
    state = health(client, org, project)
    assert state["state"] == "no_newer_figures" and state["daysBehind"] is None
    assert "Google had no figures for 2026-12-21 to 2026-12-22" in state["message"]


def test_google_says_which_days_it_may_still_revise_and_those_are_read_until_they_are_final(
    client, org, google, db, clock
):
    """A day is marked until Google calls its figures final, however long that takes, and every sync
    starts at the oldest marked day, so the next sync does read it again."""
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    google.state.final_through = "2026-12-18"  # Google is slower than usual
    schedule(clock())
    run_worker()
    marked = {"days": 4, "first": "2026-12-19", "last": "2026-12-22"}
    assert health(client, org, project)["recentDays"] == marked
    finals = [b for b in google.state.query_bodies if b["dataState"] == "final"]
    assert [(b["startDate"], b["endDate"]) for b in finals] == [
        ("2026-12-18", "2026-12-20"),
        ("2026-12-21", "2026-12-22"),
    ]
    assert all(b["dimensions"] == ["date"] and b["type"] == "web" for b in finals)

    for day in (24, 25, 26):
        clock.moment = datetime(2026, 12, day, 8, 0, tzinfo=UTC)
        [queued] = schedule(clock())
        assert db.get(SearchRun, queued).params["start"] == "2026-12-19"
        run_worker()
    google.state.final_through = "2026-12-23"
    clock.moment = datetime(2026, 12, 27, 8, 0, tzinfo=UTC)
    schedule(clock())
    run_worker()
    marked = {"days": 3, "first": "2026-12-24", "last": "2026-12-26"}
    assert health(client, org, project)["recentDays"] == marked
    short = client.post(
        search_url(org, f"/gsc/properties/{trail}/sync"), json={"days": 1}, headers=as_user(ADMIN)
    )
    assert short.status_code == 201, short.text
    assert short.json()["params"]["start"] == "2026-12-24"  # also when an admin asks for one day only


def test_figures_already_synced_stay_when_google_answers_with_none_for_a_recent_day(
    client, org, google, db, clock
):
    project = new_project(client, org)
    trail = connected_property(client, org, google, project)
    schedule(clock())
    run_worker()
    before = gsc_rows(db, trail)
    google.state.published_through = "2026-12-21"  # 22 December's figures are gone from the answers
    clock.moment = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    schedule(clock())
    run_worker()
    assert synced(db, trail) == (date(2026, 12, 18), date(2026, 12, 22))
    assert gsc_rows(db, trail) == before and duplicates(db, trail) == 0
    state = health(client, org, project)
    assert state["recentDays"]["last"] == "2026-12-22"
    assert "Google had no figures for 2026-12-23" in state["message"]


# Secrets -----------------------------------------------------------------------------------------


def test_no_secret_reaches_a_log_an_answer_the_history_or_an_export(
    client, org, google, db, clock, caplog, monkeypatch
):
    """Two sign-ins, a sync, a crash, a withdrawn authorization, an export and a disconnection, with every
    logger on: also the HTTP client's and the database's, which the application keeps quiet."""
    for logger in (None, "httpx", "sqlalchemy"):
        caplog.set_level(logging.DEBUG, logger=logger)
    project = new_project(client, org)
    state = connect(client, org, google)["state"]
    settings = get_search_settings()
    secrets = {
        "the client secret": settings.gsc_client_secret,
        "the token key": settings.token_keys,
        "the sign-in's state": state,
        "the PKCE verifier": gsc.decrypt(settings, db.scalar(select(SearchGscConnection.verifier_enc))),
        "the authorization code": google.state.code,
        "the refresh token": google.state.refresh_token,
        "an access token": "fake-access-",
    }
    answers = []  # every answer from here on; the one before sends the admin to Google, with the state
    client.event_hooks["response"].append(lambda response: answers.append(response.read().decode()))

    assert finish(client, state, google).json()["outcome"] == "connected"
    connected_property(client, org, google, project)
    schedule(clock())
    run_worker()
    assert health(client, org, project)["state"] == "current"
    exported = client.get(
        search_url(org, f"/projects/{project['id']}/exports/performance?format=csv&source=gsc"),
        headers=as_user(MEMBER),
    )
    assert exported.status_code == 200 and "trail running shoes" in exported.text

    clock.moment += timedelta(days=1)
    schedule(clock())
    with monkeypatch.context() as defect:
        defect.setattr(gsc, "_row", lambda *_: 1 / 0)  # after the access token was used
        run_one_slice()
    clock.moment += timedelta(minutes=2)
    google.state.token_error = "invalid_grant"
    run_worker()
    assert health(client, org, project)["state"] == "needs_reconnect"
    assert client.post(search_url(org, "/gsc/disconnect"), headers=as_user(ADMIN)).status_code == 200
    assert google.state.revoked == [google.state.refresh_token]

    # Each logger did write: the requests to Google, the statements with their values, the crash.
    assert f"POST {google.base}/token" in caplog.text and f"POST {google.base}/revoke" in caplog.text
    assert "UPDATE search_gsc_connections" in caplog.text and "ZeroDivisionError" in caplog.text
    runs = db.scalars(select(SearchRun)).all()
    places = {
        "the logs": caplog.text,
        "an answer or export": " ".join(answers),
        "the runs": " ".join(str((r.params, r.progress, r.summary, r.error)) for r in runs),
        "the audit log": " ".join(str(d) for d in db.scalars(select(AuditEvent.detail))),
    }
    found = [f"{name} in {place}" for place in places for name in secrets if secrets[name] in places[place]]
    assert found == []


def test_a_refused_setting_does_not_print_the_secrets_beside_it(monkeypatch):
    """The server prints this error when it does not start, and pydantic quotes both ends of its input."""
    monkeypatch.setattr("app.search.settings.get_settings", lambda: SimpleNamespace(is_production=True))
    key = Fernet.generate_key().decode()
    with pytest.raises(ValueError, match="only call Google's own") as refused:
        SearchSettings(_env_file=None, gsc_api_base="http://127.0.0.1:1", token_keys=key)
    assert not [key[i : i + 6] for i in range(len(key) - 5) if key[i : i + 6] in str(refused.value)]


# Migration ----------------------------------------------------------------------------------------


def test_the_schedule_migration_goes_down_and_up_on_the_test_database(client, org, google, db, clock):
    from alembic import command
    from sqlalchemy import inspect

    from app.db.session import get_engine
    from tests.test_crawl_storage import alembic_config

    trail = connected_property(client, org, google)
    schedule(clock())
    run_worker()
    rows = gsc_rows(db, trail)
    db.close()
    config = alembic_config()
    try:
        command.downgrade(config, "c5_0002")
        columns = {c["name"] for c in inspect(get_engine()).get_columns("search_gsc_properties")}
        assert "auto_sync" not in columns and "auto_sync_day" not in columns and "synced_through" in columns
    finally:
        command.upgrade(config, "head")
    columns = {c["name"]: c for c in inspect(get_engine()).get_columns("search_gsc_properties")}
    assert columns["auto_sync"]["nullable"] is False and columns["auto_sync_day"]["nullable"] is True
    with _factory()() as session:
        prop = session.get(SearchGscProperty, UUID(trail))
        # Back on by default, with no day marked: the next pass sees the day is read and queues nothing.
        assert prop.auto_sync is True and prop.auto_sync_day is None
        assert prop.synced_through == date(2026, 12, 22)
        assert gsc_rows(session, trail) == rows  # synced data kept
    assert schedule(clock()) == []


# The cost of a call to Google ------------------------------------------------------------------


def test_a_sync_does_not_read_the_trusted_certificates_again_for_every_call(client, org, google, monkeypatch):
    """Reading them takes hundreds of times longer than a request, and a first sync makes hundreds of
    requests. Read once for the whole process, so not at all when another test has read them already."""
    trail = connected_property(client, org, google)
    client.post(search_url(org, f"/gsc/properties/{trail}/sync"), json={"days": 3}, headers=as_user(ADMIN))
    reads = []
    read = ssl.create_default_context
    monkeypatch.setattr(ssl, "create_default_context", lambda *a, **k: reads.append(1) or read(*a, **k))
    asked = len(google.state.query_bodies)
    run_one_slice()
    assert len(google.state.query_bodies) - asked >= 18  # three days, six groupings each
    assert len(reads) <= 1


def test_googles_certificate_and_host_name_are_still_checked():
    with gsc._client() as http:
        context = http._transport._pool._ssl_context
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
