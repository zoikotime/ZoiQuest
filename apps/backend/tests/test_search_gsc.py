"""Google Search Console, tested against a MOCK of Google's endpoints (tests.support.search.FakeGoogle)
on 127.0.0.1, with synthetic data.

These tests verify ZoiQuest's side of the integration: the OAuth state and PKCE checks, encrypted
token storage, the source grant, property selection, sync slices run by the worker, error handling,
disconnection and deletion. They do not show that Google's live service works with ZoiQuest: that
needs a real OAuth client, which has not been configured.
"""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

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
    SearchOpportunity,
    SearchPerformanceRow,
    SearchRun,
    SourceGrant,
)
from app.search import gsc, jobs
from app.search.common import now
from app.search.settings import get_search_settings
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
from tests.support.workers import heard, listening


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


def connect(client, org, google) -> dict:
    started = client.post(
        search_url(org, "/gsc/connect"), json={"returnTo": "/search/settings"}, headers=as_user(ADMIN)
    )
    assert started.status_code == 200, started.text
    query = {k: v[0] for k, v in parse_qs(urlsplit(started.json()["authorizationUrl"]).query).items()}
    google.state.challenge = query["code_challenge"]
    return query


def finish(client, state: str, google, user=ADMIN):
    return client.post(
        "/v1/search/gsc/callback", json={"state": state, "code": google.state.code}, headers=as_user(user)
    )


def run_worker() -> int:
    """Runs the worker's Search jobs until there is nothing left to do. Returns the pieces done."""
    done = 0
    while jobs.run_next(_factory(), "test-worker"):
        done += 1
        assert done < 50
    return done


def run_one_slice() -> None:
    """Runs one piece of the worker's Search jobs: for a sync, up to three days."""
    assert jobs.run_next(_factory(), "test-worker")


def connected_property(client, org, google, project=None) -> str:
    query = connect(client, org, google)
    assert finish(client, query["state"], google).json()["outcome"] == "connected"
    props = client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()["properties"]
    trail = next(p for p in props if p["siteUrl"] == "sc-domain:trail.example")
    selected = client.post(
        search_url(org, f"/gsc/properties/{trail['id']}/select"),
        json={"selected": True},
        headers=as_user(ADMIN),
    )
    assert selected.status_code == 200
    if project:
        linked = client.post(
            search_url(org, f"/projects/{project['id']}"),
            json={"gscPropertyId": trail["id"]},
            headers=as_user(ADMIN),
        )
        assert linked.status_code == 200, linked.text
    return trail["id"]


def test_without_a_client_search_console_is_not_configured(client, org, monkeypatch):
    monkeypatch.setenv("ZQ_SEARCH_GSC_CLIENT_ID", "")
    get_search_settings.cache_clear()
    overview = client.get(search_url(org, "/gsc"), headers=as_user(MEMBER)).json()
    assert overview["configured"] is False and overview["connection"] is None and overview["properties"] == []
    refused = client.post(search_url(org, "/gsc/connect"), json={}, headers=as_user(ADMIN))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "not_configured"


def test_connection_uses_state_pkce_and_read_only_scope(client, org, google, db):
    query = connect(client, org, google)
    assert query["scope"] == "https://www.googleapis.com/auth/webmasters.readonly"
    assert query["code_challenge_method"] == "S256" and query["access_type"] == "offline"
    assert query["redirect_uri"] == "http://localhost:3020/api/search/gsc-callback"
    assert len(query["state"]) >= 40

    done = finish(client, query["state"], google)
    assert done.status_code == 200 and done.json() == {"outcome": "connected", "returnTo": "/search/settings"}

    connection = db.scalar(select(SearchGscConnection))
    assert connection.status == "active" and connection.state_hash is None and connection.verifier_enc is None
    assert connection.refresh_token_enc and b"fake-refresh-token" not in connection.refresh_token_enc
    grant = db.get(SourceGrant, connection.source_grant_id)
    assert (grant.source_kind, grant.data_class, grant.status) == ("search_console", "C2", "active")

    overview = client.get(search_url(org, "/gsc"), headers=as_user(MEMBER)).json()
    assert overview["connection"]["status"] == "active"
    # Properties Google lists for the account, except those it is not verified for.
    assert sorted(p["siteUrl"] for p in overview["properties"]) == [
        "https://other.example/",
        "sc-domain:trail.example",
    ]
    assert all(p["selected"] is False for p in overview["properties"])

    # A state works once.
    assert finish(client, query["state"], google).status_code == 404
    # No token or code is written to the audit log.
    for event in db.scalars(select(AuditEvent)).all():
        assert "fake-refresh-token" not in str(event.detail) and google.state.code not in str(event.detail)


def test_callback_needs_an_admin_of_the_organization_that_started_it(client, org, google):
    query = connect(client, org, google)
    assert finish(client, query["state"], google, user=OUTSIDER).status_code == 404
    assert finish(client, query["state"], google, user=MEMBER).status_code == 403
    assert finish(client, "x" * 43, google).status_code == 404  # a state nobody issued
    assert finish(client, query["state"], google).json()["outcome"] == "connected"


def test_a_wrong_code_or_denied_consent_does_not_connect(client, org, google, db):
    query = connect(client, org, google)
    denied = client.post(
        "/v1/search/gsc/callback",
        json={"state": query["state"], "error": "access_denied"},
        headers=as_user(ADMIN),
    ).json()
    assert denied["outcome"] == "denied"
    query = connect(client, org, google)
    google.state.code = "another-code"
    failed = client.post(
        "/v1/search/gsc/callback", json={"state": query["state"], "code": "wrong"}, headers=as_user(ADMIN)
    ).json()
    assert failed["outcome"] == "failed"
    connection = db.scalar(select(SearchGscConnection))
    db.refresh(connection)
    assert connection.status in ("failed", "disconnected") and connection.refresh_token_enc is None


def test_members_cannot_change_the_connection(client, org, google):
    property_id = connected_property(client, org, google)
    for path, body in (
        (f"/gsc/properties/{property_id}/select", {"selected": False}),
        (f"/gsc/properties/{property_id}/sync", {}),
        ("/gsc/disconnect", {}),
        ("/gsc/delete-data", {"confirm": "delete"}),
    ):
        assert client.post(search_url(org, path), json=body, headers=as_user(MEMBER)).status_code == 403, path


def test_a_sync_wakes_the_worker_as_soon_as_it_is_queued(client, org, google):
    property_id = connected_property(client, org, google, new_project(client, org))
    with listening("search") as bell:
        path = search_url(org, f"/gsc/properties/{property_id}/sync")
        assert client.post(path, json={}, headers=as_user(ADMIN)).status_code == 201
        assert heard(bell)


def test_sync_runs_in_slices_on_the_worker_and_stores_measured_rows(client, org, google, db):
    project = new_project(client, org)
    property_id = connected_property(client, org, google, project)
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    assert queued.json()["status"] == "queued" and queued.json()["progress"]["daysTotal"] == 5
    again = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN)
    )
    assert again.status_code == 409

    assert run_worker() == 2  # 5 days in slices of 3
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "gsc_sync"))
    db.refresh(run)
    assert run.status == "completed" and run.summary["days"] == 5
    bodies = google.state.query_bodies
    assert all(b["type"] == "web" for b in bodies)
    # Each day is read once for each grouping, with the figures Google may still revise.
    figures = [b for b in bodies if b["dataState"] == "all"]
    assert all(b["startDate"] == b["endDate"] for b in figures)
    end = date.fromisoformat(run.params["end"])
    days = [(end - timedelta(days=n)).isoformat() for n in range(5)]
    groupings = [("date",), ("query",), ("page",), ("country",), ("device",), ("query", "page")]
    assert Counter((b["startDate"], tuple(b["dimensions"])) for b in figures) == Counter(
        (day, grouping) for day in days for grouping in groupings
    )
    # And once a slice, Google is asked which of its days are final.
    finals = [b for b in bodies if b["dataState"] != "all"]
    assert [(b["dataState"], b["dimensions"], b["startDate"], b["endDate"]) for b in finals] == [
        ("final", ["date"], days[4], days[2]),
        ("final", ["date"], days[1], days[0]),
    ]

    report = client.get(
        search_url(org, f"/projects/{project['id']}/performance?source=gsc"), headers=as_user(MEMBER)
    ).json()
    assert report["available"] is True and report["totalsBasis"] == "property totals"
    assert report["totals"]["clicks"] == (43 + 3) * 5 and report["totals"]["impressions"] == (1280 + 120) * 5
    rows = {r["key"]: r for r in report["rows"]}
    assert rows["best trail shoes"]["impressions"] == 2500 and rows["best trail shoes"]["position"] == 2.1
    assert rows["best trail shoes"]["ctr"] == pytest.approx(30 / 500)
    countries = client.get(
        search_url(org, f"/projects/{project['id']}/performance?source=gsc&grouping=country"),
        headers=as_user(MEMBER),
    ).json()
    assert [r["key"] for r in countries["rows"]] == ["GBR"]

    # A keyword of the project now shows its measured figures, with their source and period.
    add_keywords(client, org, project["id"], ["trail running shoes", "tent pegs"])
    items = {
        k["normalized"]: k
        for k in client.get(
            search_url(org, f"/projects/{project['id']}/keywords"), headers=as_user(MEMBER)
        ).json()["items"]
    }
    measured = items["trail running shoes"]["searchConsole"]
    assert (
        measured["found"] is True
        and measured["impressions"] == 2000
        and measured["clicks"] == 60
        and measured["source"] == "gsc"
    )
    assert items["tent pegs"]["searchConsole"]["found"] is False  # not seen: says so, no zero figures
    assert "impressions" not in items["tent pegs"]["searchConsole"]


def test_a_sync_of_the_last_days_also_reads_the_days_missed_since_the_last_sync(client, org, google, db):
    """Otherwise the days between two syncs would be a gap inside the synced range, and a period that
    spans it would read as a period without impressions."""
    property_id = connected_property(client, org, google)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    run_worker()
    end = gsc.last_complete_day(now())
    # As if the last sync had been 20 days ago.
    db.execute(
        update(SearchGscProperty)
        .where(SearchGscProperty.id == UUID(property_id))
        .values(synced_from=end - timedelta(days=30), synced_through=end - timedelta(days=20))
    )
    db.commit()
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={"days": 7}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    assert queued.json()["params"]["start"] == (end - timedelta(days=19)).isoformat()
    assert queued.json()["progress"]["daysTotal"] == 20


def test_a_longer_sync_counts_as_synced_only_the_days_it_has_read(client, org, google, db, monkeypatch):
    """A sync reaching back before the synced days reads them oldest first. Until it joins the synced
    days, the days between are unread, and the synced range must not take them in."""
    monkeypatch.setenv("ZQ_SEARCH_GSC_INITIAL_DAYS", "8")
    get_search_settings.cache_clear()
    property_id = connected_property(client, org, google)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    run_worker()
    prop = db.get(SearchGscProperty, UUID(property_id))
    end = prop.synced_through
    assert prop.synced_from == end - timedelta(days=7)
    longer = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={"days": 30}, headers=as_user(ADMIN)
    )
    assert longer.status_code == 201, longer.text
    run_one_slice()  # the three oldest days of the thirty
    db.refresh(prop)
    assert (prop.synced_from, prop.synced_through) == (end - timedelta(days=7), end)
    run_worker()
    db.refresh(prop)
    assert (prop.synced_from, prop.synced_through) == (end - timedelta(days=29), end)


def test_the_last_day_read_is_already_over_in_pacific_time():
    """Search Console's days are Pacific Time days (UTC-8, or UTC-7 in summer), so a day is read only
    once it is over there, and at most an hour after that."""
    assert gsc.last_complete_day(datetime(2026, 12, 23, 7, 59, tzinfo=UTC)) == date(2026, 12, 21)
    assert gsc.last_complete_day(datetime(2026, 12, 23, 8, 0, tzinfo=UTC)) == date(2026, 12, 22)
    assert gsc.last_complete_day(datetime(2026, 7, 10, 6, 59, tzinfo=UTC)) == date(2026, 7, 8)
    assert gsc.last_complete_day(datetime(2026, 7, 10, 8, 0, tzinfo=UTC)) == date(2026, 7, 9)
    pacific = ZoneInfo("America/Los_Angeles")
    moment = datetime(2026, 1, 1, tzinfo=UTC)
    while moment.year == 2026:
        over = moment.astimezone(pacific).date() - timedelta(days=1)  # the last day already over there
        assert gsc.last_complete_day(moment) <= over, moment
        assert gsc.last_complete_day(moment + timedelta(hours=1)) >= over, moment
        moment += timedelta(minutes=30)


def test_a_sync_never_asks_for_a_pacific_day_that_is_not_over(client, org, google, monkeypatch):
    property_id = connected_property(client, org, google)
    # 07:30 UTC on 23 December is 23:30 on 22 December in California: 22 December is not over there.
    monkeypatch.setattr(gsc, "now", lambda: datetime(2026, 12, 23, 7, 30, tzinfo=UTC))
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    assert queued.json()["params"]["end"] == "2026-12-21"


def test_a_sync_keeps_every_day_it_reads(client, org, google, db, monkeypatch):
    """The days kept and the days read are counted by the same Pacific Time clock: a sync as long as
    the retention period keeps its first day rather than deleting it as too old."""
    monkeypatch.setenv("ZQ_SEARCH_GSC_RETENTION_DAYS", "30")
    get_search_settings.cache_clear()
    property_id = connected_property(client, org, google)
    monkeypatch.setattr(gsc, "now", lambda: datetime(2026, 12, 23, 7, 30, tzinfo=UTC))
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={"days": 30}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    assert (queued.json()["params"]["start"], queued.json()["params"]["end"]) == ("2026-11-22", "2026-12-21")
    run_worker()
    prop = db.get(SearchGscProperty, UUID(property_id))
    db.refresh(prop)
    assert (prop.synced_from, prop.synced_through) == (date(2026, 11, 22), date(2026, 12, 21))
    first = select(func.count()).where(
        SearchPerformanceRow.property_id == prop.id, SearchPerformanceRow.period_start == date(2026, 11, 22)
    )
    assert db.scalar(first) > 0


def test_measured_opportunities_and_related_queries(client, org, google, db):
    project = new_project(client, org)
    property_id = connected_property(client, org, google, project)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    run_worker()
    add_keywords(client, org, project["id"], ["trail running shoes", "trail shoes for women"])
    found = client.post(
        search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER)
    ).json()
    kinds = set(found["found"])
    assert {"page_two", "missing_query", "multiple_pages", "unmapped_keyword"} <= kinds
    skipped = {rule: s["reason"] for s in found["skipped"] for rule in s["rules"]}
    assert skipped["low_ctr"] == (
        "Too few searches to compare: it takes 10 with at least 100 impressions each at similar positions."
    )
    listed = client.get(
        search_url(org, f"/projects/{project['id']}/opportunities?evidenceClass=measured"),
        headers=as_user(MEMBER),
    ).json()
    page_two = next(o for o in listed["items"] if o["kind"] == "page_two")
    assert (
        page_two["evidence"]["searchConsole"]["position"] == 14.0
        and page_two["periodStart"]
        and page_two["sources"]
    )

    discovery = client.post(
        search_url(org, f"/projects/{project['id']}/discoveries"),
        json={"seeds": ["trail shoes"], "methods": ["related"]},
        headers=as_user(MEMBER),
    ).json()
    from_gsc = [c for c in discovery["candidates"] if c["origin"] == "gsc"]
    assert from_gsc and all(
        c["provenance"]["source"] == "gsc" and c["provenance"]["impressions"] > 0 for c in from_gsc
    )

    # A measured query the project lacks can be added as it is, labelled Search Console; a query
    # Search Console has no row for is refused.
    missing = next(o for o in listed["items"] if o["kind"] == "missing_query")
    query = missing["subject"]["query"]
    added = add_keywords(
        client, org, project["id"], [query, "never measured query"], user=MEMBER, origin="gsc"
    )
    assert added["added"] == 1 and added["invalid"][0]["text"] == "never measured query"
    keyword = client.get(
        search_url(org, f"/projects/{project['id']}/keywords/{added['keywordIds'][0]}"),
        headers=as_user(MEMBER),
    ).json()["keyword"]
    assert keyword["origin"] == "gsc" and keyword["originDetail"]["via"] == "search_console"
    again = client.post(
        search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER)
    ).json()
    assert again["resolved"] >= 1
    unlinked = new_project(client, org, name="No property")
    refused = client.post(
        search_url(org, f"/projects/{unlinked['id']}/keywords"),
        json={"keywords": [{"text": query}], "origin": "gsc"},
        headers=as_user(MEMBER),
    )
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "not_linked"


def test_rate_limits_postpone_the_sync(client, org, google, db):
    property_id = connected_property(client, org, google)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    google.state.query_status = 429
    assert jobs.run_next(_factory(), "test-worker") is True
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "gsc_sync"))
    db.refresh(run)
    # The message first: a 2-minute wait instead means Google (here the mock) could not be reached.
    assert "request limit" in (run.error or ""), run.error
    assert run.status == "queued" and run.lease_expires_at > now() + timedelta(minutes=10)
    assert jobs.run_next(_factory(), "test-worker") is False  # not before the time Google asked for
    google.state.query_status = None
    db.execute(
        update(SearchRun).where(SearchRun.id == run.id).values(lease_expires_at=now() - timedelta(seconds=1))
    )
    db.commit()
    run_worker()
    db.refresh(run)
    assert run.status == "completed"


def test_a_row_without_its_figures_stops_the_sync_and_nothing_is_filled_in(client, org, google, db):
    property_id = connected_property(client, org, google)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    google.state.drop_impressions = True
    run_worker()
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "gsc_sync"))
    db.refresh(run)
    assert run.status == "failed" and "without its clicks or impressions" in run.error
    assert db.scalar(select(func.count()).select_from(SearchPerformanceRow)) == 0


def test_a_revoked_authorization_asks_for_reconnection(client, org, google, db):
    property_id = connected_property(client, org, google)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    google.state.token_error = "invalid_grant"
    run_worker()
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "gsc_sync"))
    db.refresh(run)
    assert run.status == "failed"
    overview = client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()
    assert (
        overview["connection"]["status"] == "needs_reconnect"
        and overview["connection"]["lastErrorCode"] == "invalid_grant"
    )


def test_disconnect_revokes_and_deleting_removes_the_data(client, org, google, db):
    project = new_project(client, org)
    property_id = connected_property(client, org, google, project)
    client.post(search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN))
    run_worker()
    add_keywords(client, org, project["id"], ["trail running shoes"])
    client.post(search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER))
    assert db.scalar(
        select(func.count())
        .select_from(SearchOpportunity)
        .where(SearchOpportunity.evidence_class == "measured")
    )

    still = client.post(
        search_url(org, "/gsc/delete-data"), json={"confirm": "delete"}, headers=as_user(ADMIN)
    )
    assert still.status_code == 409 and still.json()["error"]["code"] == "still_connected"

    gone = client.post(search_url(org, "/gsc/disconnect"), headers=as_user(ADMIN))
    assert gone.status_code == 200 and gone.json()["revokedAtGoogle"] is True
    assert google.state.revoked == ["fake-refresh-token"]
    connection = db.scalar(select(SearchGscConnection))
    db.refresh(connection)
    assert connection.status == "disconnected" and connection.refresh_token_enc is None
    assert db.get(SourceGrant, connection.source_grant_id).status == "revoked"
    # Synced data stays until an admin deletes it.
    assert db.scalar(select(func.count()).select_from(SearchPerformanceRow)) > 0

    unconfirmed = client.post(
        search_url(org, "/gsc/delete-data"), json={"confirm": "yes"}, headers=as_user(ADMIN)
    )
    assert unconfirmed.status_code == 422
    deleted = client.post(
        search_url(org, "/gsc/delete-data"), json={"confirm": "delete"}, headers=as_user(ADMIN)
    ).json()
    assert deleted["deletedRows"] > 0 and deleted["properties"] == []
    assert db.scalar(select(func.count()).select_from(SearchPerformanceRow)) == 0
    assert (
        db.scalar(
            select(func.count())
            .select_from(SearchOpportunity)
            .where(SearchOpportunity.evidence_class == "measured")
        )
        == 0
    )
    detail = client.get(search_url(org, f"/projects/{project['id']}"), headers=as_user(ADMIN)).json()
    assert detail["gscPropertyId"] is None
