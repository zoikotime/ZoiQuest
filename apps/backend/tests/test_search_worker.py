"""The Search worker: its turns, its hold on a job, jobs stopped by a user, and large files read and
checked outside the API. All file contents are synthetic test data."""

import csv
import io
import threading
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update

from app.db.session import _factory, get_engine
from app.main import create_app
from app.models import (
    AuditEvent,
    SearchCluster,
    SearchImport,
    SearchKeyword,
    SearchMetricObservation,
    SearchRun,
    WorkerTurn,
)
from app.search import clustering, gsc, imports, jobs, topics, worker
from app.search import keywords as kw
from app.search.common import now
from app.search.lease import Hold, RunLost
from app.search.settings import get_search_settings
from tests.support.factories import make_identity
from tests.support.search import (
    ADMIN,
    MEMBER,
    OUTSIDER,
    add_keywords,
    as_user,
    new_project,
    search_url,
    upload,
)
from tests.support.workers import QUIET, heard, listening, until, worker_program
from tests.test_search_imports import xlsx

ROWS = [
    ["Keyword", "Volume", "Clicks"],
    ["trail running shoes", 1300, 4],
    ["hiking boots", 900, None],
    ["camping stove", "1K-10K", 2],
    ["hiking boots", 900, None],
    ["", 5, 5],
]
MAPPING = {
    "columnMapping": {"keyword": 0, "search_volume": 1, "clicks": 2},
    "periodStart": "2026-11-01",
    "periodEnd": "2026-11-30",
}


@pytest.fixture
def client(db) -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def org(db):
    _, org = make_identity(db, ADMIN, "Fernway test organization")
    make_identity(db, MEMBER, org=org, role="member")
    make_identity(db, OUTSIDER, "Another test organization")
    return org


@pytest.fixture
def project(client, org) -> dict:
    return new_project(client, org)


@pytest.fixture
def small_limits(monkeypatch):
    """Every workbook is read by the worker, and files of more than two rows are checked and imported
    by it."""
    monkeypatch.setenv("ZQ_SEARCH_XLSX_INLINE_MAX_BYTES", "1")
    monkeypatch.setenv("ZQ_SEARCH_IMPORT_INLINE_MAX_ROWS", "2")
    get_search_settings.cache_clear()
    yield monkeypatch
    get_search_settings.cache_clear()


def url(org, project, rest=""):
    return search_url(org, f"/projects/{project['id']}/imports{rest}")


def get(client, org, project, import_id, user=MEMBER) -> dict:
    response = client.get(url(org, project, f"/{import_id}"), headers=as_user(user))
    assert response.status_code == 200, response.text
    return response.json()


def post(client, org, project, import_id, action, body=None, user=MEMBER):
    return client.post(url(org, project, f"/{import_id}/{action}"), json=body, headers=as_user(user))


def stop(client, org, run_id, user=MEMBER):
    return client.post(search_url(org, f"/runs/{run_id}/cancel"), headers=as_user(user))


def run_worker() -> int:
    done = 0
    while jobs.run_next(_factory(), "test-worker"):
        done += 1
    return done


def count(db, model, **where) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(model).filter_by(**where))


# Large workbooks are read by the worker -----------------------------------------------------------


def test_a_large_workbook_is_read_by_the_worker_with_the_same_result(client, org, project, small_limits, db):
    data = xlsx(ROWS)
    small_limits.setenv("ZQ_SEARCH_XLSX_INLINE_MAX_BYTES", "2000000")
    get_search_settings.cache_clear()
    at_once = upload(client, org, project["id"], "book.xlsx", data, user=MEMBER).json()
    assert at_once["status"] == "staged"
    small_limits.setenv("ZQ_SEARCH_XLSX_INLINE_MAX_BYTES", "1")
    get_search_settings.cache_clear()

    response = upload(client, org, project["id"], "book.xlsx", data, user=MEMBER)
    assert response.status_code == 201, response.text
    waiting = response.json()
    assert waiting["status"] == "reading" and waiting["run"]["status"] == "queued"
    assert waiting["rowCount"] is None and waiting["header"] == []  # not known yet: never zero
    listed = client.get(url(org, project), headers=as_user(MEMBER)).json()["items"]
    assert next(i for i in listed if i["id"] == waiting["id"])["rowCount"] is None
    for action, body in (("validate", MAPPING), ("commit", MAPPING)):
        refused = post(client, org, project, waiting["id"], action, body)
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "reading"

    assert run_worker() == 1
    done = get(client, org, project, waiting["id"])
    fresh = get(client, org, project, at_once["id"])
    different = {k for k in fresh if done.get(k) != fresh[k]}
    assert different <= {"id", "createdAt", "expiresAt"}, different
    assert done["rowCount"] == 5 and done["sample"][0] == ["trail running shoes", 1300, 4]
    kept = db.scalars(select(SearchImport.staged_file).order_by(SearchImport.created_at)).all()
    assert kept[0] == kept[1]  # the same table, and no longer the workbook itself
    assert count(db, SearchRun) == 0  # the helper job is gone once its result is on the file
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "search.import.staged")).all()[-1]
    assert event.actor_user_id is not None and event.detail["rows"] == 5


def test_a_small_workbook_and_every_csv_file_are_read_at_once(client, org, project):
    book = upload(client, org, project["id"], "book.xlsx", xlsx(ROWS)).json()
    assert book["status"] == "staged"
    text_file = "\n".join(["keyword"] + [f"keyword {n}" for n in range(20_000)]).encode()
    assert upload(client, org, project["id"], "large.csv", text_file).json()["status"] == "staged"


def test_a_workbook_that_cannot_be_opened_safely_is_refused_at_once(client, org, project, small_limits, db):
    response = upload(client, org, project["id"], "macro.xlsm", xlsx(ROWS))
    assert response.status_code == 422 and response.json()["error"]["code"] == "file_refused"
    assert count(db, SearchRun) == 0


def test_a_workbook_found_unreadable_later_fails_with_the_reason(client, org, project, small_limits, db):
    small_limits.setenv("ZQ_SEARCH_IMPORT_MAX_ROWS", "3")
    get_search_settings.cache_clear()
    waiting = upload(client, org, project["id"], "long.xlsx", xlsx(ROWS)).json()
    assert run_worker() == 1
    failed = get(client, org, project, waiting["id"])
    assert failed["status"] == "failed" and "more than 3 rows" in failed["error"]
    assert failed["rowCount"] is None
    assert db.scalar(select(SearchImport.staged_file)) is None  # nothing of the file is kept
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "search.import.refused")) is not None


def test_a_file_can_be_discarded_while_it_waits_to_be_read(client, org, project, small_limits, db):
    waiting = upload(client, org, project["id"], "book.xlsx", xlsx(ROWS)).json()
    done = post(client, org, project, waiting["id"], "cancel")
    assert done.status_code == 200 and done.json()["status"] == "cancelled"
    assert run_worker() == 0 and count(db, SearchRun) == 0
    assert db.scalar(select(SearchImport.staged_file)) is None


def test_a_file_discarded_while_the_worker_reads_it_stays_discarded(client, org, project, small_limits, db):
    waiting = upload(client, org, project["id"], "book.xlsx", xlsx(ROWS)).json()
    real = imports.read_table

    def slow(*args, **kwargs):
        assert post(client, org, project, waiting["id"], "cancel").status_code == 200
        return real(*args, **kwargs)

    small_limits.setattr(imports, "read_table", slow)
    assert run_worker() == 1
    assert get(client, org, project, waiting["id"])["status"] == "cancelled"
    assert db.scalar(select(SearchImport.staged_file)) is None


def test_a_file_nobody_read_for_a_day_expires_with_its_job(client, org, project, small_limits, db):
    waiting = upload(client, org, project["id"], "book.xlsx", xlsx(ROWS)).json()
    db.execute(update(SearchImport).values(expires_at=now() - timedelta(minutes=1)))
    db.commit()
    client.get(url(org, project), headers=as_user(MEMBER))
    assert get(client, org, project, waiting["id"])["status"] == "expired"
    assert count(db, SearchRun) == 0 and run_worker() == 0


# Large files are checked by the worker ------------------------------------------------------------


def test_a_large_file_is_checked_by_the_worker_with_the_same_counts(client, org, project, small_limits, db):
    data = "\n".join(",".join("" if c is None else str(c) for c in row) for row in ROWS).encode()
    add_keywords(client, org, project["id"], ["hiking boots"])
    staged = upload(client, org, project["id"], "large.csv", data, user=MEMBER).json()
    small_limits.setenv("ZQ_SEARCH_IMPORT_INLINE_MAX_ROWS", "5000")
    get_search_settings.cache_clear()
    at_once = post(client, org, project, staged["id"], "validate", MAPPING).json()
    assert at_once["validRows"] == 3 and at_once["existingKeywords"] == 1
    small_limits.setenv("ZQ_SEARCH_IMPORT_INLINE_MAX_ROWS", "2")
    get_search_settings.cache_clear()

    asked = post(client, org, project, staged["id"], "validate", MAPPING)
    assert asked.status_code == 200 and asked.json()["checking"] is True
    assert asked.json()["run"]["status"] == "queued"
    again = post(client, org, project, staged["id"], "validate", MAPPING)
    assert again.json()["checking"] is True and count(db, SearchRun) == 1  # asking again starts nothing new
    assert run_worker() == 1
    assert post(client, org, project, staged["id"], "validate", MAPPING).json() == at_once
    assert run_worker() == 0


def test_a_check_is_made_again_for_other_columns_or_when_the_keywords_changed(
    client, org, project, small_limits, db
):
    data = "\n".join(",".join("" if c is None else str(c) for c in row) for row in ROWS).encode()
    staged = upload(client, org, project["id"], "large.csv", data).json()
    first = {"columnMapping": {"keyword": 0}}
    post(client, org, project, staged["id"], "validate", first)
    # Another choice of columns before the worker began: only the latest is checked.
    assert post(client, org, project, staged["id"], "validate", MAPPING).json()["checking"] is True
    assert count(db, SearchRun) == 1 and run_worker() == 1
    checked = post(client, org, project, staged["id"], "validate", MAPPING).json()
    assert checked["metricValues"] == {"search_volume": 3} and checked["existingKeywords"] == 0

    assert post(client, org, project, staged["id"], "validate", first).json()["checking"] is True
    run_worker()
    assert post(client, org, project, staged["id"], "validate", first).json()["metricValues"] == {}

    add_keywords(client, org, project["id"], ["camping stove"])
    assert post(client, org, project, staged["id"], "validate", first).json()["checking"] is True
    run_worker()
    assert post(client, org, project, staged["id"], "validate", first).json()["existingKeywords"] == 1
    assert count(db, SearchRun) == 1  # one check is kept for a file


def test_a_mapping_that_cannot_work_is_refused_before_anything_is_queued(
    client, org, project, small_limits, db
):
    data = "\n".join(f"{row[0]},{row[1]}" for row in ROWS).encode()
    staged = upload(client, org, project["id"], "large.csv", data).json()
    refused = post(client, org, project, staged["id"], "validate", {"columnMapping": {"keyword": 9}})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "invalid_mapping"
    assert count(db, SearchRun) == 0


@pytest.mark.parametrize("action", ["commit", "cancel"])
def test_a_check_ends_when_its_file_is_imported_or_discarded(client, org, project, small_limits, db, action):
    data = "\n".join(f"{row[0]},{row[1]}" for row in ROWS).encode()
    staged = upload(client, org, project["id"], "large.csv", data).json()
    body = {"columnMapping": {"keyword": 0}}
    assert post(client, org, project, staged["id"], "validate", body).json()["checking"] is True
    done = post(client, org, project, staged["id"], action, body if action == "commit" else None)
    assert done.status_code == 200, done.text
    db.rollback()
    assert db.scalars(select(SearchRun.kind)).all() == (["import"] if action == "commit" else [])


def test_a_check_that_keeps_failing_says_so_and_can_be_asked_for_again(
    client, org, project, small_limits, db
):
    data = "\n".join(f"{row[0]},{row[1]}" for row in ROWS).encode()
    staged = upload(client, org, project["id"], "large.csv", data).json()
    body = {"columnMapping": {"keyword": 0}}
    post(client, org, project, staged["id"], "validate", body)
    real = imports.check_rows
    small_limits.setattr(imports, "check_rows", lambda *a, **k: 1 / 0)
    small_limits.setenv("ZQ_SEARCH_RUN_MAX_ATTEMPTS", "1")
    get_search_settings.cache_clear()
    assert run_worker() == 1
    small_limits.setattr(imports, "check_rows", real)
    failed = post(client, org, project, staged["id"], "validate", body)
    assert failed.status_code == 503 and failed.json()["error"]["code"] == "check_failed"
    assert post(client, org, project, staged["id"], "validate", body).json()["checking"] is True
    run_worker()
    assert post(client, org, project, staged["id"], "validate", body).json()["validRows"] == 3


# A job is one worker's, or nobody's ----------------------------------------------------------------


def queued_import(client, org, project) -> tuple[dict, str]:
    data = "\n".join(f"{row[0]},{row[1]}" for row in ROWS).encode()
    staged = upload(client, org, project["id"], "large.csv", data, user=MEMBER).json()
    body = {"columnMapping": {"keyword": 0, "search_volume": 1}}
    started = post(client, org, project, staged["id"], "commit", body).json()
    assert started["status"] == "importing" and started["run"]["id"]
    return staged, started["run"]["id"]


def taken_over(run_id: str) -> None:
    with _factory()() as other:
        other.execute(update(SearchRun).where(SearchRun.id == run_id).values(lease_owner="worker-b"))
        other.commit()


def test_a_worker_that_lost_an_import_saves_nothing_of_it(client, org, project, small_limits, db):
    staged, run_id = queued_import(client, org, project)
    real = imports.copy_rows

    def lost_meanwhile(*args):
        taken_over(run_id)
        return real(*args)

    small_limits.setattr(imports, "copy_rows", lost_meanwhile)
    assert jobs.run_next(_factory(), "worker-a") is True
    assert count(db, SearchKeyword) == 0 and count(db, SearchMetricObservation) == 0
    run = db.get(SearchRun, run_id)
    assert (run.status, run.lease_owner) == ("running", "worker-b")
    assert get(client, org, project, staged["id"])["status"] == "importing"


def test_a_worker_that_lost_a_grouping_saves_nothing_of_it(client, org, project, monkeypatch, db):
    """Before, both workers would have saved their groups: every group twice."""
    add_keywords(client, org, project["id"], ["trail shoes", "trail shoe", "hiking boots", "hiking boot"])
    monkeypatch.setattr("app.search.clustering.INLINE_MAX", 1)
    run_id = client.post(
        search_url(org, f"/projects/{project['id']}/clustering/runs"), json={}, headers=as_user(MEMBER)
    ).json()["id"]
    real = topics.generate

    def lost_meanwhile(*args):
        taken_over(run_id)
        return real(*args)

    monkeypatch.setattr(topics, "generate", lost_meanwhile)
    assert jobs.run_next(_factory(), "worker-a") is True
    assert count(db, SearchCluster) == 0
    run = db.get(SearchRun, run_id)
    assert (run.status, run.lease_owner) == ("running", "worker-b")


def test_the_hold_on_a_job_is_renewed_while_it_runs(client, org, project, small_limits, db):
    """However long a job takes, another worker takes it over only when this one has stopped."""
    _, run_id = queued_import(client, org, project)
    real = imports.check_rows
    renewed = threading.Event()

    def slow(*args, **kwargs):
        with _factory()() as other:
            before = other.scalar(select(SearchRun.lease_expires_at).where(SearchRun.id == run_id))
            for _ in range(200):
                other.rollback()
                if other.scalar(select(SearchRun.lease_expires_at).where(SearchRun.id == run_id)) > before:
                    renewed.set()
                    break
                time.sleep(0.02)
        return real(*args, **kwargs)

    small_limits.setattr(imports, "check_rows", slow)
    small_limits.setattr(jobs, "RENEW_SECONDS", 0.05)
    assert run_worker() == 1
    assert renewed.is_set() and count(db, SearchKeyword) == 3


def test_a_lost_hold_stops_the_job_early(client, org, project, small_limits, db):
    _, run_id = queued_import(client, org, project)
    with _factory()() as session:
        run = jobs.claim(session, "worker-a")
        hold = Hold(_factory(), run)
        hold.renew()
        hold.check()
        taken_over(run_id)
        hold.renew()
        with pytest.raises(RunLost):
            hold.check()


def test_a_worker_told_to_stop_hands_its_job_back_without_using_up_an_attempt(
    client, org, project, small_limits, db
):
    staged, run_id = queued_import(client, org, project)
    real = imports.check_rows

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    for _ in range(get_search_settings().run_max_attempts + 1):
        small_limits.setattr(imports, "check_rows", interrupted)
        with pytest.raises(KeyboardInterrupt):
            jobs.run_next(_factory(), "worker-a")
        jobs.release(_factory(), "worker-a")
        db.rollback()
        run = db.get(SearchRun, run_id, populate_existing=True)
        assert (run.status, run.lease_owner, run.attempts) == ("queued", None, 0)
    small_limits.setattr(imports, "check_rows", real)
    assert run_worker() == 1
    assert get(client, org, project, staged["id"])["status"] == "committed"


# Stopping a job ------------------------------------------------------------------------------------


def test_a_waiting_import_is_stopped_and_its_file_can_be_imported_later(
    client, org, project, small_limits, db
):
    staged, run_id = queued_import(client, org, project)
    stopped = stop(client, org, run_id)
    assert stopped.status_code == 200 and stopped.json()["status"] == "cancelled"
    assert run_worker() == 0 and count(db, SearchKeyword) == 0
    back = get(client, org, project, staged["id"])
    assert back["status"] == "staged" and "stopped" in back["error"]
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "search.import.stopped"))
    assert event.detail["projectId"] == project["id"] and event.actor_user_id is not None
    assert stop(client, org, run_id).status_code == 409  # already stopped
    body = {"columnMapping": {"keyword": 0}}
    assert post(client, org, project, staged["id"], "commit", body).json()["status"] == "importing"
    assert run_worker() == 1
    assert get(client, org, project, staged["id"])["status"] == "committed"


def test_an_import_stopped_while_it_runs_saves_nothing(client, org, project, small_limits, db):
    staged, run_id = queued_import(client, org, project)
    real = imports.copy_rows

    def stopped_meanwhile(*args):
        assert stop(client, org, run_id).status_code == 200
        return real(*args)

    small_limits.setattr(imports, "copy_rows", stopped_meanwhile)
    assert run_worker() == 1
    assert count(db, SearchKeyword) == 0 and count(db, SearchMetricObservation) == 0
    assert db.get(SearchRun, run_id).status == "cancelled"
    assert get(client, org, project, staged["id"])["status"] == "staged"


def test_a_stopped_jobs_worker_is_free_again_within_ten_seconds(client, org, project, small_limits, db):
    """With the times it really uses: it learns that its job was stopped when it renews its hold."""
    _, run_id = queued_import(client, org, project)
    real = imports.check_rows
    stopped: list[float] = []

    def long_work(*args):
        assert stop(client, org, run_id).status_code == 200
        stopped.append(time.monotonic())
        while time.monotonic() - stopped[0] < 30:
            args[-1]()  # looks whether the job is still its own, as every long loop does
            time.sleep(0.05)
        return real(*args)

    small_limits.setattr(imports, "check_rows", long_work)
    assert run_worker() == 1
    assert time.monotonic() - stopped[0] < 10
    assert count(db, SearchKeyword) == 0


def test_a_large_import_has_the_keywords_counted_before_it_writes_their_figures(
    client, org, project, small_limits, db
):
    """The database checks for each figure that its keyword exists. Counted last while the table was empty,
    as after a stopped import, it read all keywords of the project each time: 30 s instead of 0.7 for
    20,000 figures (measured)."""
    counted = text("SELECT reltuples FROM pg_class WHERE oid = 'search_keywords'::regclass")
    with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("VACUUM search_keywords"))
        assert connection.scalar(counted) == 0
    table = "\n".join(["keyword,volume", *(f"keyword {n},{n}" for n in range(3_000))]).encode()
    staged = upload(client, org, project["id"], "words.csv", table, user=MEMBER).json()
    body = {"columnMapping": {"keyword": 0, "search_volume": 1}}
    post(client, org, project, staged["id"], "commit", body)
    real = imports.copy_rows
    known: list[float] = []

    def copied(session, *args):
        known.append(session.scalar(counted))
        real(session, *args)

    small_limits.setattr(imports, "copy_rows", copied)
    assert run_worker() == 1
    assert known == [3_000]
    assert get(client, org, project, staged["id"])["status"] == "committed"


def test_an_import_stopped_while_its_figures_are_written_does_not_write_them_all(
    client, org, project, small_limits, db
):
    """150,000 of them take 5 s (measured), too long to go on with a stopped job."""
    table = "\n".join(["keyword,volume", *(f"keyword {n},{n}" for n in range(3_000))]).encode()
    staged = upload(client, org, project["id"], "words.csv", table, user=MEMBER).json()
    body = {"columnMapping": {"keyword": 0, "search_volume": 1}}
    run_id = post(client, org, project, staged["id"], "commit", body).json()["run"]["id"]
    real = imports.copy_rows
    written: list[int] = []

    def stopped_meanwhile(session, table, columns, rows):
        real(session, table, columns, rows)
        written.append(len(rows))
        if len(written) == 1:
            assert stop(client, org, run_id).status_code == 200
            time.sleep(0.5)  # until it has renewed its hold

    small_limits.setattr(imports, "copy_rows", stopped_meanwhile)
    small_limits.setattr(imports, "COPY_ROWS", 1_000, raising=False)
    small_limits.setattr(jobs, "RENEW_SECONDS", 0.05)
    assert run_worker() == 1
    assert written == [1_000] and count(db, SearchKeyword) == 0


def test_a_grouping_stopped_while_it_runs_leaves_the_groups_as_they_were(
    client, org, project, monkeypatch, db
):
    add_keywords(client, org, project["id"], ["trail shoes", "trail shoe", "hiking boots", "hiking boot"])
    path = search_url(org, f"/projects/{project['id']}/clustering/runs")
    assert client.post(path, json={}, headers=as_user(MEMBER)).json()["status"] == "completed"
    before = count(db, SearchCluster)
    monkeypatch.setattr("app.search.clustering.INLINE_MAX", 1)
    run_id = client.post(path, json={}, headers=as_user(MEMBER)).json()["id"]
    real = topics.generate

    def stopped_meanwhile(*args):
        assert stop(client, org, run_id).status_code == 200
        return real(*args)

    monkeypatch.setattr(topics, "generate", stopped_meanwhile)
    assert run_worker() == 1
    assert count(db, SearchCluster) == before
    listed = client.get(path, headers=as_user(MEMBER)).json()
    assert listed["active"] is None and listed["items"][0]["status"] == "cancelled"


def waiting_sync(db, org, not_before=None) -> str:
    """A Search Console sync that waits, written as it would be; there is no connection to Google."""
    connection, prop, run = (db.scalar(text("SELECT gen_random_uuid()")) for _ in range(3))
    values = {"c": connection, "p": prop, "r": run, "org": org.id, "not_before": not_before}
    for statement in (
        "INSERT INTO search_gsc_connections (id, organization_id, status) VALUES (:c, :org, 'disconnected')",
        "INSERT INTO search_gsc_properties (id, organization_id, connection_id, site_url, permission_level) "
        "VALUES (:p, :org, :c, 'sc-domain:trail.example', 'siteOwner')",
        "INSERT INTO search_runs (id, organization_id, property_id, kind, status, lease_expires_at) "
        "VALUES (:r, :org, :p, 'gsc_sync', 'queued', :not_before)",
    ):
        db.execute(text(statement), values)
    db.commit()
    return run


def test_only_an_admin_stops_a_sync_and_only_waiting_or_running_jobs_can_be_stopped(client, org, project, db):
    add_keywords(client, org, project["id"], ["trail shoes", "trail shoe"])
    done = client.post(
        search_url(org, f"/projects/{project['id']}/clustering/runs"), json={}, headers=as_user(MEMBER)
    ).json()
    refused = stop(client, org, done["id"])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "not_running"

    run = waiting_sync(db, org)
    assert stop(client, org, run, user=MEMBER).status_code == 403
    stopped = stop(client, org, run, user=ADMIN)
    assert stopped.status_code == 200 and stopped.json()["status"] == "cancelled"
    assert run_worker() == 0


def test_another_organizations_job_cannot_be_stopped(client, org, project, small_limits, db):
    _, run_id = queued_import(client, org, project)
    theirs = client.get("/v1/me", headers=as_user(OUTSIDER)).json()["organizations"][0]["id"]
    for target in (org.id, theirs):
        response = client.post(f"/v1/orgs/{target}/search/runs/{run_id}/cancel", headers=as_user(OUTSIDER))
        assert response.status_code == 404
    assert db.get(SearchRun, run_id).status == "queued"


# The worker's loop ---------------------------------------------------------------------------------


class Always:
    """Turns that are always granted, or never."""

    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.asked: list[tuple[str, int]] = []
        self.rests = 0

    def ask(self, job: str, needs_mb: int) -> bool:
        self.asked.append((job, needs_mb))
        return self.answer

    def rest(self) -> None:
        self.rests += 1

    def beat(self) -> None: ...


def test_the_worker_asks_for_its_turn_before_it_takes_a_job(client, org, project, small_limits, db):
    staged, run_id = queued_import(client, org, project)
    no, yes = Always(False), Always(True)
    assert worker.work(_factory(), "search-worker", no) is False
    assert [job for job, _ in no.asked] == ["import"] and no.asked[0][1] > 100
    run = db.get(SearchRun, run_id)
    assert (run.status, run.attempts) == ("queued", 0)  # not touched while it waits for memory
    assert worker.work(_factory(), "search-worker", yes) is True
    assert get(client, org, project, staged["id"])["status"] == "committed"
    assert worker.work(_factory(), "search-worker", yes) is False and yes.rests == 1


def test_a_failure_outside_a_job_does_not_end_the_worker(monkeypatch, caplog, db):
    monkeypatch.setattr(jobs, "schedule_due", lambda sessions: 1 / 0)
    assert worker.work(_factory(), "search-worker", Always(True)) is False
    assert "ZeroDivisionError" in caplog.text


def test_every_job_wakes_the_worker_as_soon_as_it_is_queued(client, org, project, small_limits, db):
    small_limits.setattr(clustering, "INLINE_MAX", 1)
    with listening("search") as bell:
        file = upload(client, org, project["id"], "book.xlsx", xlsx(ROWS), user=MEMBER).json()
        assert heard(bell) and run_worker() == 1  # read
        for action in ("validate", "commit"):
            assert post(client, org, project, file["id"], action, MAPPING).status_code == 200
            assert heard(bell) and run_worker() == 1
        runs = search_url(org, f"/projects/{project['id']}/clustering/runs")
        assert client.post(runs, json={}, headers=as_user(MEMBER)).json()["status"] == "queued"
        assert heard(bell)


def test_a_small_grouping_is_done_at_once_and_wakes_nobody(client, org, project):
    add_keywords(client, org, project["id"], ["trail shoes", "trail shoe"])
    with listening("search") as bell:
        runs = search_url(org, f"/projects/{project['id']}/clustering/runs")
        assert client.post(runs, json={}, headers=as_user(MEMBER)).json()["status"] == "completed"
        assert not heard(bell, QUIET)


def test_the_program_does_a_new_job_at_once(client, org, project, small_limits, turns_table, tmp_path):
    with worker_program("app.search.worker", tmp_path):
        file = upload(client, org, project["id"], "book.xlsx", xlsx(ROWS), user=MEMBER).json()
        until(lambda: get(client, org, project, file["id"])["status"] == "staged")


def test_a_larger_job_is_expected_to_need_more_memory():
    small, large = jobs.needs_mb("import", rows=1_000), jobs.needs_mb("import", rows=50_000)
    assert 100 < small < large < 400
    assert jobs.needs_mb("clustering", keywords=10_000) > jobs.needs_mb("clustering", keywords=2_000)
    assert jobs.needs_mb("import_read", unpacked=50_000_000) > jobs.needs_mb(
        "import_read", unpacked=3_000_000
    )


# What the console shows ----------------------------------------------------------------------------


def waiting_worker(db, module: str, state: str, **values) -> None:
    db.add(
        WorkerTurn(
            worker=f"test:{module}", computer="test", module=module, state=state, seen_at=now(), **values
        )
    )
    db.commit()


@pytest.fixture
def turns_table(db):
    db.query(WorkerTurn).delete()
    db.commit()
    yield
    db.rollback()
    db.query(WorkerTurn).delete()
    db.commit()


def test_a_waiting_import_says_what_it_waits_for(client, org, project, small_limits, db, turns_table):
    staged, _ = queued_import(client, org, project)
    assert get(client, org, project, staged["id"])["run"]["waitingFor"] == "worker"  # none is running
    waiting_worker(db, "website", "working", job="crawl", needs_mb=700)
    waiting_worker(db, "search", "waiting", job="import", needs_mb=300)
    assert get(client, org, project, staged["id"])["run"]["waitingFor"] == "memory"
    db.execute(update(WorkerTurn).where(WorkerTurn.module == "search").values(state="working"))
    db.commit()
    assert get(client, org, project, staged["id"])["run"]["waitingFor"] == "queue"


def test_a_waiting_grouping_says_what_it_waits_for(client, org, project, monkeypatch, db, turns_table):
    monkeypatch.setattr(clustering, "INLINE_MAX", 1)
    add_keywords(client, org, project["id"], ["trail shoes", "trail shoe"])
    path = f"/projects/{project['id']}"
    client.post(search_url(org, f"{path}/clustering/runs"), json={}, headers=as_user(MEMBER))
    waiting_worker(db, "website", "working", job="crawl", needs_mb=700)
    waiting_worker(db, "search", "waiting", job="clustering", needs_mb=300)
    runs = client.get(search_url(org, f"{path}/clustering/runs"), headers=as_user(MEMBER)).json()
    clusters = client.get(search_url(org, f"{path}/clusters"), headers=as_user(MEMBER)).json()
    for active in (runs["active"], clusters["activeRun"]):
        assert active["waitingFor"] == "memory" and active["busyModules"] == ["website"]
    assert "waitingFor" not in runs["items"][0]  # the history says how each ended
    assert run_worker() == 1
    runs = client.get(search_url(org, f"{path}/clustering/runs"), headers=as_user(MEMBER)).json()
    assert runs["active"] is None


@pytest.mark.parametrize(
    "website, search, waiting_for, words",
    [
        (None, None, "worker", "The Search worker is not running at the moment"),
        ("working", "waiting", "memory", "a website analysis is running"),
        (None, "waiting", "memory", "Waiting for free memory"),
        ("working", "working", "queue", "Other Search jobs may go first, for at most 60 minutes"),
    ],
)
def test_a_waiting_sync_says_what_it_waits_for(
    client, org, db, turns_table, website, search, waiting_for, words
):
    waiting_sync(db, org)
    for module, state in (("website", website), ("search", search)):
        if state is not None:
            waiting_worker(db, module, state, job="job", needs_mb=300)
    sync = client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()["syncs"][0]
    assert sync["waitingFor"] == waiting_for
    assert words in gsc.waiting_message(db)


def test_a_postponed_sync_waits_for_its_time_only(client, org, db, turns_table):
    waiting_sync(db, org, not_before=now() + timedelta(minutes=5))
    sync = client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()["syncs"][0]
    assert sync["notBefore"] is not None and "waitingFor" not in sync


def test_helper_jobs_are_not_in_the_projects_history(client, org, project, small_limits, db):
    upload(client, org, project["id"], "book.xlsx", xlsx(ROWS))
    listed = client.get(search_url(org, f"/projects/{project['id']}/runs"), headers=as_user(MEMBER)).json()
    assert listed["items"] == []
    overview = client.get(
        search_url(org, f"/projects/{project['id']}/history/overview"), headers=as_user(MEMBER)
    ).json()
    assert overview["runs"] == []


def test_numbers_written_with_a_comma_survive_the_way_through_the_worker(
    client, org, project, small_limits, db
):
    """A CSV file and the same table as a workbook give the same keywords and figures."""
    out = io.StringIO()
    csv.writer(out).writerows([["" if c is None else c for c in row] for row in ROWS])
    found = []
    for name, data in (("a.csv", out.getvalue().encode()), ("b.xlsx", xlsx(ROWS))):
        other = new_project(client, org, name=f"Test project {name}")
        staged = upload(client, org, other["id"], name, data).json()
        run_worker()
        assert post(client, org, other, staged["id"], "commit", MAPPING).status_code == 200
        run_worker()
        result = get(client, org, other, staged["id"])["result"]
        db.rollback()
        texts = db.scalars(
            select(SearchKeyword.text)
            .where(SearchKeyword.project_id == other["id"])
            .order_by(SearchKeyword.text)
        ).all()
        found.append((texts, result["metricValues"], result["performanceRows"], result["invalidRows"]))
    assert found[0] == found[1] and len(found[0][0]) == 3
    assert kw.keyword_count(db, project["id"]) == 0
