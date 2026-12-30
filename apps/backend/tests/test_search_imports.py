"""Customer file uploads through the API: size limits, hostile files, preview, validation, invalid
and duplicate rows, templates and import history. All file contents are synthetic test data."""

import io
import zipfile
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select, update

from app.db.session import _factory
from app.main import create_app
from app.models import AuditEvent, SearchImport, SearchKeyword, SearchPerformanceRow, SearchRun
from app.search import imports, jobs
from app.search.common import now
from app.search.settings import get_search_settings
from tests.support.factories import make_identity
from tests.support.search import ADMIN, MEMBER, OUTSIDER, as_user, new_project, search_url, upload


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


def path(org, project, rest=""):
    return search_url(org, f"/projects/{project['id']}/imports{rest}")


def xlsx(rows: list[list]) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_upload_preview_and_suggested_columns(client, org, project):
    data = b"Keyword,Avg. monthly searches,Competition\ntrail running shoes,1300,High\nhiking boots,900,Low\n"
    response = upload(client, org, project["id"], "planner.csv", data, user=MEMBER)
    assert response.status_code == 201, response.text
    staged = response.json()
    assert staged["status"] == "staged" and staged["rowCount"] == 2
    assert staged["header"] == ["Keyword", "Avg. monthly searches", "Competition"]
    assert staged["suggestedMapping"] == {"keyword": 0, "search_volume": 1, "competition": 2}
    assert staged["sample"][0] == ["trail running shoes", "1300", "High"]
    assert staged["expiresAt"]


def test_upload_needs_the_right_request(client, org, project):
    plain = client.post(
        path(org, project), content=b"keyword\nx\n", headers=as_user(MEMBER) | {"Content-Type": "text/csv"}
    )
    assert plain.status_code == 415
    unnamed = client.post(
        path(org, project),
        content=b"keyword\nx\n",
        headers=as_user(MEMBER) | {"Content-Type": "application/octet-stream"},
    )
    assert unnamed.status_code == 422 and unnamed.json()["error"]["code"] == "file_name_required"
    assert upload(client, org, project["id"], "x.csv", b"keyword\nx\n", user=OUTSIDER).status_code == 404


def test_oversized_upload_is_refused_before_it_is_read_whole(client, org, project):
    big = b"keyword\n" + b"trail running shoes\n" * 300_000  # about 6 MB
    response = upload(client, org, project["id"], "big.csv", big)
    assert response.status_code == 413 and response.json()["error"]["code"] == "file_too_large"


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("macro.xlsm", xlsx([["keyword"], ["trail shoes"]])),
        ("old.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 512),
        ("fake.xlsx", b"this is not a workbook"),
        ("binary.csv", b"keyword\n\x00\x01\x02\n"),
    ],
)
def test_hostile_files_are_refused_and_recorded(client, org, project, db, name, data):
    response = upload(client, org, project["id"], name, data)
    assert response.status_code == 422 and response.json()["error"]["code"] == "file_refused"
    failed = db.scalars(select(SearchImport).where(SearchImport.status == "failed")).all()
    assert len(failed) == 1 and failed[0].staged_file is None and failed[0].error


def test_formula_cells_are_reported_and_never_imported(client, org, project):
    book = Workbook()
    book.active.append(["keyword", "search volume"])
    book.active.append(["trail running shoes", 100])
    book.active.append(["hiking boots", None])
    book.active["B3"] = "=1+1"
    out = io.BytesIO()
    book.save(out)
    staged = upload(client, org, project["id"], "formulas.xlsx", out.getvalue()).json()
    assert staged["sample"][1][1] == {"formula": "=1+1"}
    body = {"columnMapping": {"keyword": 0, "search_volume": 1}}
    checked = client.post(
        path(org, project, f"/{staged['id']}/validate"), json=body, headers=as_user(MEMBER)
    ).json()
    assert checked["validRows"] == 1 and checked["invalidRows"] == 1
    assert "formula" in checked["invalid"][0]["reason"].lower()


def test_validation_reports_invalid_and_duplicate_rows(client, org, project):
    data = (
        b"keyword,search_volume,keyword_difficulty,country\n"
        b"trail running shoes,1200,40,GB\n"
        b"Trail Running Shoes,1300,41,GB\n"  # the same keyword and market again
        b"hiking boots,lots,30,GB\n"
        b"rain jacket,500,140,GB\n"
        b"winter gloves,300,20,Britain\n"
        b",100,10,GB\n"
        b"tent pegs,200,10,US\n"
    )
    staged = upload(client, org, project["id"], "mixed.csv", data).json()
    body = {"columnMapping": {"keyword": 0, "search_volume": 1, "keyword_difficulty": 2, "country": 3}}
    checked = client.post(
        path(org, project, f"/{staged['id']}/validate"), json=body, headers=as_user(MEMBER)
    ).json()
    assert checked["rows"] == 7 and checked["validRows"] == 2
    assert checked["duplicateRows"] == 1 and checked["invalidRows"] == 5
    by_row = {i["row"]: i for i in checked["invalid"]}
    assert set(by_row) == {3, 4, 5, 6, 7}
    assert "Duplicate of row 2" in by_row[3]["reason"]
    assert by_row[4]["field"] == "search_volume"
    assert by_row[5]["field"] == "keyword_difficulty"
    assert by_row[6]["field"] == "country"
    # Validating writes nothing.
    keywords = client.get(
        search_url(org, f"/projects/{project['id']}/keywords"), headers=as_user(MEMBER)
    ).json()
    assert keywords["total"] == 0

    committed = client.post(
        path(org, project, f"/{staged['id']}/commit"), json=body, headers=as_user(MEMBER)
    ).json()
    assert committed["status"] == "committed"
    assert committed["result"]["addedKeywords"] == 2
    detail = client.get(path(org, project, f"/{staged['id']}"), headers=as_user(MEMBER)).json()
    assert len(detail["invalidRows"]) == 5
    again = client.post(path(org, project, f"/{staged['id']}/commit"), json=body, headers=as_user(MEMBER))
    assert again.status_code == 409  # a file is imported once; the staged copy is gone


def test_a_mistyped_year_is_left_out_with_the_reason(client, org, project):
    today = now().date()
    rows = [
        ("tomorrow already east of here", today + timedelta(days=1)),
        ("not yet", today + timedelta(days=2)),
        ("typed 1026", date(1026, 1, 5)),
        ("long ago", date(2000, 1, 1)),
    ]
    data = "Query,Date,Clicks\n" + "".join(f"{words},{day.isoformat()},3\n" for words, day in rows)
    staged = upload(client, org, project["id"], "dates.csv", data.encode()).json()
    checked = client.post(
        path(org, project, f"/{staged['id']}/validate"),
        json={"columnMapping": staged["suggestedMapping"]},
        headers=as_user(MEMBER),
    ).json()
    assert [(bad["row"], bad["field"], bad["reason"]) for bad in checked["invalid"]] == [
        (3, "date", "Date is in the future: check the year."),
        (4, "date", "Date is before the year 2000: check the year."),
    ]
    assert checked["validRows"] == 2


def test_mapping_must_name_the_keyword_column_and_real_columns(client, org, project):
    staged = upload(client, org, project["id"], "k.csv", b"keyword,volume\ntrail shoes,10\n").json()
    no_keyword = client.post(
        path(org, project, f"/{staged['id']}/validate"),
        json={"columnMapping": {"search_volume": 1}},
        headers=as_user(MEMBER),
    )
    assert no_keyword.status_code == 422
    outside = client.post(
        path(org, project, f"/{staged['id']}/validate"),
        json={"columnMapping": {"keyword": 7}},
        headers=as_user(MEMBER),
    )
    assert outside.status_code == 422 and outside.json()["error"]["code"] == "invalid_mapping"
    twice = client.post(
        path(org, project, f"/{staged['id']}/validate"),
        json={"columnMapping": {"keyword": 0, "search_volume": 0}},
        headers=as_user(MEMBER),
    )
    assert twice.status_code == 422


def test_performance_columns_need_a_period(client, org, project):
    staged = upload(
        client, org, project["id"], "gsc.csv", b"query,clicks,impressions\ntrail shoes,3,90\n"
    ).json()
    body = {"columnMapping": {"keyword": 0, "clicks": 1, "impressions": 2}}
    refused = client.post(path(org, project, f"/{staged['id']}/commit"), json=body, headers=as_user(MEMBER))
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "period_required"
    ok = client.post(
        path(org, project, f"/{staged['id']}/commit"),
        json=body | {"periodStart": "2026-11-01", "periodEnd": "2026-11-30"},
        headers=as_user(MEMBER),
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["result"]["performanceRows"] == 1


@pytest.mark.parametrize(
    ("start", "end", "reason"),
    [
        ("2062-11-01", "2062-11-30", "The period starts in the future: check the year."),
        ("1026-11-01", "2026-11-30", "The period starts before the year 2000: check the year."),
    ],
)
def test_a_period_with_a_mistyped_year_is_refused(client, org, project, start, end, reason):
    staged = upload(client, org, project["id"], "gsc.csv", b"query,clicks\ntrail shoes,3\n").json()
    refused = client.post(
        path(org, project, f"/{staged['id']}/validate"),
        json={"columnMapping": {"keyword": 0, "clicks": 1}, "periodStart": start, "periodEnd": end},
        headers=as_user(MEMBER),
    )
    assert refused.status_code == 422
    assert [d["problem"] for d in refused.json()["error"]["details"]] == [f"Value error, {reason}"]


def test_xlsx_import_into_a_list(client, org, project):
    lst = client.post(
        search_url(org, f"/projects/{project['id']}/lists"),
        json={"name": "From file"},
        headers=as_user(MEMBER),
    ).json()
    data = xlsx(
        [
            ["Keyword", "Search Volume", "CPC"],
            ["trail running shoes", 2400, 1.25],
            ["hiking boots", "1K-10K", "\u00a30.80"],
        ]
    )
    staged = upload(client, org, project["id"], "export.xlsx", data).json()
    assert staged["fileFormat"] == "xlsx" and staged["sheetName"]
    body = {
        "columnMapping": staged["suggestedMapping"],
        "listId": lst["id"],
        "declaredSource": "Keyword planner export",
    }
    committed = client.post(
        path(org, project, f"/{staged['id']}/commit"), json=body, headers=as_user(MEMBER)
    ).json()
    assert committed["result"]["addedToList"] == 2
    listed = client.get(
        search_url(org, f"/projects/{project['id']}/keywords?listId={lst['id']}"), headers=as_user(MEMBER)
    ).json()
    cpc = {k["normalized"]: k["metrics"]["cpc"] for k in listed["items"]}
    assert cpc["hiking boots"]["unit"] == "GBP" and cpc["hiking boots"]["valueLow"] == 0.8


def test_cancel_and_history(client, org, project):
    staged = upload(client, org, project["id"], "k.csv", b"keyword\ntrail shoes\n").json()
    cancelled = client.post(path(org, project, f"/{staged['id']}/cancel"), headers=as_user(MEMBER)).json()
    assert cancelled["status"] == "cancelled"
    history = client.get(path(org, project), headers=as_user(MEMBER)).json()["items"]
    assert [i["status"] for i in history] == ["cancelled"]
    # The project's history names the file, as it does for every other import.
    events = client.get(
        search_url(org, f"/projects/{project['id']}/history?area=imports"), headers=as_user(MEMBER)
    ).json()["items"]
    assert [(e["action"], e["detail"].get("fileName")) for e in events] == [
        ("import.cancelled", "k.csv"),
        ("import.staged", "k.csv"),
    ]


def test_a_file_that_was_already_imported_is_said_so(client, org, project):
    data = b"Keyword,Volume\ntrail running shoes,900\n"
    first = upload(client, org, project["id"], "keywords.csv", data).json()
    assert first["sameFile"] == []
    # Waiting or cancelled uploads of the same file were never imported.
    second = upload(client, org, project["id"], "keywords again.csv", data).json()
    assert second["sameFile"] == []
    committed = commit(client, org, project, first["id"], {"columnMapping": first["suggestedMapping"]})
    assert committed.status_code == 200, committed.text
    detail = client.get(path(org, project, f"/{second['id']}"), headers=as_user(MEMBER)).json()
    assert detail["sameFile"] == [
        {"id": first["id"], "fileName": "keywords.csv", "committedAt": committed.json()["committedAt"]}
    ]
    # The same name with other contents is another file, and another project's imports are its own.
    changed = upload(client, org, project["id"], "keywords.csv", data + b"hiking boots,5\n").json()
    assert changed["sameFile"] == []
    other = new_project(client, org, "Another project")
    assert upload(client, org, other["id"], "keywords.csv", data).json()["sameFile"] == []


@pytest.mark.parametrize(
    ("kind", "columns"),
    [
        (
            "keywords",
            "keyword,search_volume,keyword_difficulty,cpc,competition,intent,country,language,source,date",
        ),
        ("performance", "keyword,date,page,clicks,impressions,ctr,position"),
    ],
)
def test_a_template_for_each_kind_of_file(client, org, kind, columns):
    response = client.get(
        search_url(org, f"/import-template?format=csv&kind={kind}"), headers=as_user(MEMBER)
    )
    assert response.status_code == 200
    assert response.text.lstrip("\ufeff").strip() == columns
    assert f"zoiquest-{kind}-template.csv" in response.headers["content-disposition"]


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_templates(client, org, fmt):
    response = client.get(search_url(org, f"/import-template?format={fmt}"), headers=as_user(MEMBER))
    assert response.status_code == 200
    if fmt == "csv":
        header = response.content.decode("utf-8-sig").splitlines()[0].split(",")
    else:
        header = [c.value for c in next(load_workbook(io.BytesIO(response.content)).active.iter_rows())]
    assert header[0] == "keyword" and "search_volume" in header and "impressions" in header
    # A template has a header only: no sample figures that could be mistaken for real data.
    if fmt == "csv":
        assert len(response.content.decode("utf-8-sig").splitlines()) == 1


def test_zip_bomb_workbook_is_refused(client, org, project):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("xl/worksheets/sheet1.xml", "<row>" + "0" * (20 * 1024 * 1024) + "</row>")
    response = upload(client, org, project["id"], "bomb.xlsx", buffer.getvalue())
    assert response.status_code == 422
    assert "compresses far more than a normal spreadsheet" in response.json()["error"]["message"]


# Files larger than import_inline_max_rows: imported by the worker ---------------------------------


@pytest.fixture
def worker_imports(monkeypatch):
    """Files of more than two rows are queued for the worker."""
    monkeypatch.setenv("ZQ_SEARCH_IMPORT_INLINE_MAX_ROWS", "2")
    get_search_settings.cache_clear()
    yield
    get_search_settings.cache_clear()


def run_worker() -> int:
    done = 0
    while jobs.run_next(_factory(), "test-worker"):
        done += 1
    return done


def commit(client, org, project, import_id, body, user=MEMBER):
    return client.post(path(org, project, f"/{import_id}/commit"), json=body, headers=as_user(user))


def test_a_large_file_is_imported_by_the_worker(client, org, project, worker_imports, db):
    data = (
        b"keyword,volume,clicks,impressions\n"
        b"trail running shoes,1300,4,120\nhiking boots,900,,\ncamping stove,1K-10K,2,40\n"
    )
    staged = upload(client, org, project["id"], "large.csv", data, user=MEMBER).json()
    body = {
        "columnMapping": {"keyword": 0, "search_volume": 1, "clicks": 2, "impressions": 3},
        "periodStart": "2026-11-01",
        "periodEnd": "2026-11-30",
    }
    queued = commit(client, org, project, staged["id"], body)
    assert queued.status_code == 200, queued.text
    assert queued.json()["status"] == "importing" and queued.json()["run"]["status"] == "queued"
    # While it waits it cannot be cancelled, checked or imported a second time.
    for action, payload in (("cancel", None), ("validate", body), ("commit", body)):
        response = client.post(
            path(org, project, f"/{staged['id']}/{action}"), json=payload, headers=as_user(MEMBER)
        )
        assert response.status_code == 409 and response.json()["error"]["code"] == "importing", action
    # A second large file waits for the first: one import at a time per project.
    other = upload(
        client, org, project["id"], "other.csv", b"keyword\nalpha one\nbeta two\ngamma three\n"
    ).json()
    refused = commit(client, org, project, other["id"], {"columnMapping": {"keyword": 0}})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "already_importing"
    assert (
        client.get(path(org, project, f"/{other['id']}"), headers=as_user(MEMBER)).json()["status"]
        == "staged"
    )

    assert run_worker() == 1
    done = client.get(path(org, project, f"/{staged['id']}"), headers=as_user(MEMBER)).json()
    assert done["status"] == "committed" and "run" not in done
    assert done["result"]["addedKeywords"] == 3 and done["result"]["metricValues"] == {"search_volume": 3}
    assert done["result"]["performanceRows"] == 2
    performance = db.scalars(
        select(SearchPerformanceRow).where(SearchPerformanceRow.import_id == staged["id"])
    ).all()
    assert sorted((p.query, p.clicks, p.impressions) for p in performance) == [
        ("camping stove", 2, 40),
        ("trail running shoes", 4, 120),
    ]
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "import"))
    assert run.status == "completed" and run.summary["validRows"] == 3
    # The history names the member who asked for the import, not the worker.
    event = db.scalar(select(AuditEvent).where(AuditEvent.action == "search.import.committed"))
    assert event.actor_user_id == run.requested_by and run.requested_by is not None
    assert event.detail["inWorker"] is True
    # Now the second file can go.
    assert (
        commit(client, org, project, other["id"], {"columnMapping": {"keyword": 0}}).json()["status"]
        == "importing"
    )


def test_a_queued_import_that_cannot_finish_waits_again_with_the_reason(
    client, org, project, worker_imports, monkeypatch, db
):
    data = b"keyword\ntrail running shoes\nhiking boots\ncamping stove\n"
    staged = upload(client, org, project["id"], "large.csv", data).json()
    assert commit(client, org, project, staged["id"], {"columnMapping": {"keyword": 0}}).json()["status"] == (
        "importing"
    )
    monkeypatch.setenv("ZQ_SEARCH_PROJECT_MAX_KEYWORDS", "2")
    get_search_settings.cache_clear()
    assert run_worker() == 1
    back = client.get(path(org, project, f"/{staged['id']}"), headers=as_user(MEMBER)).json()
    assert back["status"] == "staged" and "2 keywords" in back["error"]
    assert (
        db.scalar(select(func.count()).where(SearchKeyword.project_id == project["id"])) == 0
    )  # nothing half done
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "import"))
    assert run.status == "failed" and run.error == back["error"]
    failed = db.scalar(select(AuditEvent).where(AuditEvent.action == "search.import.failed"))
    assert failed.outcome == "failed" and failed.actor_user_id == run.requested_by
    # With room in the project, the same upload is imported without sending the file again.
    monkeypatch.delenv("ZQ_SEARCH_PROJECT_MAX_KEYWORDS")
    get_search_settings.cache_clear()
    assert commit(client, org, project, staged["id"], {"columnMapping": {"keyword": 0}}).json()["status"] == (
        "importing"
    )
    assert run_worker() == 1
    done = client.get(path(org, project, f"/{staged['id']}"), headers=as_user(MEMBER)).json()
    assert done["status"] == "committed" and done["error"] is None and done["result"]["addedKeywords"] == 3


def test_a_failing_worker_attempt_is_tried_again_then_hands_the_file_back(
    client, org, project, worker_imports, monkeypatch, db
):
    staged = upload(
        client, org, project["id"], "large.csv", b"keyword\nalpha one\nbeta two\ngamma three\n"
    ).json()
    commit(client, org, project, staged["id"], {"columnMapping": {"keyword": 0}})

    def broken(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(imports, "_apply", broken)
    assert jobs.run_next(_factory(), "test-worker") is True
    run = db.scalar(select(SearchRun).where(SearchRun.kind == "import"))
    assert run.status == "queued" and run.error and run.lease_expires_at > now()  # tried again after a pause
    detail = path(org, project, f"/{staged['id']}")
    assert client.get(detail, headers=as_user(MEMBER)).json()["status"] == "importing"
    db.execute(
        update(SearchRun)
        .where(SearchRun.id == run.id)
        .values(
            lease_expires_at=now() - timedelta(seconds=1), attempts=get_search_settings().run_max_attempts - 1
        )
    )
    db.commit()
    assert jobs.run_next(_factory(), "test-worker") is True  # the last attempt fails too
    back = client.get(detail, headers=as_user(MEMBER)).json()
    assert back["status"] == "staged" and "several times" in back["error"]
    db.expire_all()
    assert db.get(SearchRun, run.id).status == "failed"
