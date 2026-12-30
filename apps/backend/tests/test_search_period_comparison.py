"""Comparing two periods of search performance.

Two kinds of test, kept apart:
- Imported files: synthetic CSV files imported through the API, compared file with file and period
  with period.
- Search Console: synced from a MOCK of Google's endpoints (tests.support.search.FakeGoogle) on
  127.0.0.1, with synthetic data. These tests verify ZoiQuest's side only; they do not show that
  Google's live service works with ZoiQuest, which needs a real OAuth client.
"""

import csv
import io
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import create_app
from app.search import gsc
from app.search.common import now
from app.search.settings import get_search_settings
from tests.support.factories import make_identity
from tests.support.search import ADMIN, MEMBER, OUTSIDER, FakeGoogle, as_user, new_project, search_url, upload
from tests.test_search_gsc import connected_property, run_one_slice, run_worker

NOVEMBER = (
    "Query,Clicks,Impressions,Position\n"
    "trail running shoes,40,1600,5\n"
    "old query,8,200,8\n"
    "rare query,0,4,20\n"
    "half stated,3,,6\n"
    '=HYPERLINK("http://evil.example"),5,100,3\n'
)
DECEMBER = (
    "Query,Clicks,Impressions,Position\n"
    "trail running shoes,80,2000,4\n"
    "new query,20,400,7\n"
    "rare query,1,8,18\n"
    "half stated,5,90,5\n"
    '=HYPERLINK("http://evil.example"),5,100,3\n'
)
DAILY = (
    "Query,Date,Clicks,Impressions,Position\n"
    "trail running shoes,2026-11-02,10,400,5\n"
    "trail running shoes,2026-11-09,14,420,4.5\n"
    "hiking boots,2026-11-03,2,50,12\n"
    "tent pegs,2026-11-10,3,60,9\n"
)
SOURCE = "Search Console export"


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_search_settings.cache_clear()
    yield
    get_search_settings.cache_clear()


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


def imported(client, org, project, name: str, data: str, source: str | None, **period) -> str:
    staged = upload(client, org, project["id"], name, data.encode("utf-8")).json()
    body = {"columnMapping": staged["suggestedMapping"], "declaredSource": source} | period
    response = client.post(
        search_url(org, f"/projects/{project['id']}/imports/{staged['id']}/commit"),
        json=body,
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "committed"
    return staged["id"]


def compare(client, org, project, rest="", user=MEMBER, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(
        search_url(org, f"/projects/{project['id']}/performance/comparison{rest}?{query}"),
        headers=as_user(user),
    )


@pytest.fixture
def months(client, org, project) -> tuple[str, str]:
    base = imported(
        client,
        org,
        project,
        "november.csv",
        NOVEMBER,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    target = imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    return base, target


def by_label(page: dict) -> dict:
    return {r["label"]: r for r in page["items"]}


# Imported files -----------------------------------------------------------------------------------


def test_two_files_are_compared_with_their_totals_and_limits(client, org, project, months):
    response = compare(client, org, project, source="import", base=months[0], target=months[1])
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["available"] is True and data["minImpressions"] == 10
    base, target = data["base"], data["target"]
    assert (base["start"], base["end"], base["days"]) == ("2026-11-01", "2026-11-30", 30)
    assert (target["file"]["fileName"], target["days"]) == ("december.csv", 31)
    # One row of November states no impressions: its impressions, CTR and position are not
    # available as totals, rather than a sum of the rows that state them.
    assert base["totals"]["clicks"] == 56 and base["totals"]["impressions"] is None
    assert base["totals"]["ctr"] is None and base["totals"]["position"] is None
    assert base["totals"]["stated"] == {"clicks": 5, "impressions": 4, "position": 5}
    assert target["totals"]["clicks"] == 111 and target["totals"]["impressions"] == 2598
    assert target["totals"]["position"] == 4.5 and target["totals"]["ctr"] == pytest.approx(
        111 / 2598, abs=1e-5
    )
    assert data["difference"]["clicks"] == 55 and data["percentChange"]["clicks"] == pytest.approx(98.21)
    assert data["difference"]["impressions"] is None and data["percentChange"]["impressions"] is None
    assert data["counts"] | {"byMetric": None} == {
        "appeared": 1,
        "disappeared": 1,
        "inBoth": 3,
        "small": 1,
        "unchecked": 0,
        "byMetric": None,
    }
    assert data["counts"]["byMetric"]["clicks"] == {
        "increased": 2,
        "decreased": 0,
        "unchanged": 1,
        "not_comparable": 0,
    }
    assert data["counts"]["byMetric"]["impressions"]["not_comparable"] == 1
    assert data["totalsBasis"] == "the sum of the file's rows"
    assert (
        "10 impressions" in data["threshold"]
        and "not a test of statistical significance" in data["threshold"]
    )
    assert any("differ in length (30 days and 31 days)" in c for c in data["cautions"])
    assert any("not a statistical test" in n for n in data["limitations"])
    assert any("has not verified" in n for n in data["limitations"])
    assert [f["fileName"] for f in data["imports"]] == ["december.csv", "november.csv"]


def test_rows_say_what_changed_and_never_fill_in_a_missing_figure(client, org, project, months):
    page = compare(client, org, project, "/rows", source="import", base=months[0], target=months[1]).json()
    rows = by_label(page)
    trail = rows["trail running shoes"]
    assert trail["change"] == "increased" and trail["difference"]["clicks"] == 40
    assert trail["percentChange"] == {"clicks": 100.0, "impressions": 25.0}
    assert trail["difference"]["position"] == -1.0 and trail["difference"]["ctr"] == pytest.approx(0.015)
    assert rows["new query"]["change"] == "appeared" and rows["new query"]["base"] is None
    assert rows["new query"]["difference"]["clicks"] is None  # not in November: no difference, not +20
    assert rows["old query"]["change"] == "disappeared" and rows["old query"]["target"] is None
    assert rows["rare query"]["change"] == "small"
    assert rows['=HYPERLINK("http://evil.example")']["change"] == "unchanged"
    half = rows["half stated"]
    assert half["change"] == "increased" and half["base"]["impressions"] is None
    assert half["base"]["stated"] == {"clicks": 1, "impressions": 0, "position": 1}
    # The largest change first, then the rows without a difference, largest first.
    assert [r["label"] for r in page["items"]][:2] == ["trail running shoes", "half stated"]

    position = by_label(
        compare(
            client,
            org,
            project,
            "/rows",
            source="import",
            base=months[0],
            target=months[1],
            metric="position",
        ).json()
    )
    assert position["trail running shoes"]["change"] == "decreased"  # nearer the top
    assert position["half stated"]["change"] == "not_comparable"
    assert position["half stated"]["notComparable"] == {"base": "not_stated", "target": None}

    everything = by_label(
        compare(
            client, org, project, "/rows", source="import", base=months[0], target=months[1], minImpressions=0
        ).json()
    )
    assert everything["rare query"]["change"] == "increased"

    appeared = compare(
        client, org, project, "/rows", source="import", base=months[0], target=months[1], change="appeared"
    ).json()
    assert [r["label"] for r in appeared["items"]] == ["new query"]
    found = compare(
        client, org, project, "/rows", source="import", base=months[0], target=months[1], q="TRAIL"
    ).json()
    assert [r["label"] for r in found["items"]] == ["trail running shoes"]
    first = compare(
        client, org, project, "/rows", source="import", base=months[0], target=months[1], sort="key", limit=2
    ).json()
    rest = compare(
        client,
        org,
        project,
        "/rows",
        source="import",
        base=months[0],
        target=months[1],
        sort="key",
        limit=2,
        cursor=first["nextCursor"],
    ).json()
    assert len(first["items"]) == 2 and first["nextCursor"] and len(rest["items"]) == 2


def test_files_with_different_sources_or_overlapping_days_are_not_compared(client, org, project, months):
    bing = imported(
        client,
        org,
        project,
        "bing.csv",
        DECEMBER,
        "Bing Webmaster export",
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    refused = compare(client, org, project, source="import", base=months[0], target=bing)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "different_sources"
    middle = imported(
        client, org, project, "middle.csv", DECEMBER, SOURCE, periodStart="2026-11-15", periodEnd="2026-12-14"
    )
    overlap = compare(client, org, project, source="import", base=months[0], target=middle)
    assert overlap.status_code == 422 and "overlapping days" in overlap.json()["error"]["message"]
    same = compare(client, org, project, source="import", base=months[0], target=months[0])
    assert same.status_code == 422 and "two periods of the file" in same.json()["error"]["message"]
    grouped = compare(client, org, project, source="import", grouping="country").json()
    assert grouped["available"] is False and grouped["reason"] == "grouping_unavailable"


def test_two_periods_of_one_file(client, org, project):
    daily = imported(client, org, project, "daily.csv", DAILY, None)
    one = compare(client, org, project, source="import").json()
    assert one["available"] is False and one["reason"] == "one_import"
    periods = {
        "source": "import",
        "base": daily,
        "target": daily,
        "baseStart": "2026-11-01",
        "baseEnd": "2026-11-07",
        "targetStart": "2026-11-08",
        "targetEnd": "2026-11-14",
    }
    data = compare(client, org, project, **periods).json()
    assert data["available"] is True
    assert (data["base"]["days"], data["base"]["daysWithData"], data["target"]["daysWithData"]) == (7, 2, 2)
    assert any("does not say where its figures come from" in c for c in data["cautions"])
    assert not any("differ in length" in c for c in data["cautions"])
    rows = by_label(compare(client, org, project, "/rows", **periods).json())
    assert rows["trail running shoes"]["change"] == "increased"
    assert rows["hiking boots"]["change"] == "disappeared" and rows["tent pegs"]["change"] == "appeared"
    overlap = compare(
        client, org, project, **(periods | {"baseStart": "2026-11-05", "baseEnd": "2026-11-10"})
    )
    assert overlap.status_code == 422 and "two periods of the file" in overlap.json()["error"]["message"]
    empty = compare(client, org, project, **(periods | {"baseStart": "2026-10-01", "baseEnd": "2026-10-07"}))
    assert empty.status_code == 422 and "no rows within the base period" in empty.json()["error"]["message"]
    half = compare(client, org, project, **{k: v for k, v in periods.items() if k != "baseEnd"})
    assert (
        half.status_code == 422
        and "first and the last day of the base period" in half.json()["error"]["message"]
    )


def test_files_of_another_project_or_organization_are_not_reachable(client, org, project, months):
    other = new_project(client, org, name="Another test project")
    foreign = imported(
        client, org, other, "foreign.csv", DECEMBER, SOURCE, periodStart="2026-12-01", periodEnd="2026-12-31"
    )
    response = compare(client, org, project, source="import", base=months[0], target=foreign)
    assert response.status_code == 404
    for rest in ("", "/rows"):
        outsider = compare(client, org, project, rest, user=OUTSIDER, source="import")
        assert outsider.status_code in (403, 404)
    exported = client.get(
        search_url(org, f"/projects/{project['id']}/exports/performance_comparison?source=import"),
        headers=as_user(OUTSIDER),
    )
    assert exported.status_code in (403, 404)


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_export(client, org, project, months, fmt):
    url = search_url(
        org,
        f"/projects/{project['id']}/exports/performance_comparison?format={fmt}&source=import"
        f"&base={months[0]}&target={months[1]}",
    )
    response = client.get(url, headers=as_user(MEMBER))
    assert response.status_code == 200, response.text
    if fmt == "xlsx":
        sheet = load_workbook(io.BytesIO(response.content), read_only=True)["Period comparison"]
        table = [["" if v is None else v for v in row] for row in sheet.iter_rows(values_only=True)]
    else:
        table = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    header, body = table[0], {r[0]: r for r in table[1:]}
    assert header[:3] == [
        "Query",
        "Change in clicks",
        "Base clicks (imported, not verified; 2026-11-01 to 2026-11-30 of november.csv)",
    ]
    trail = body["trail running shoes"]
    assert trail[1] == "Increased" and float(trail[10]) == 40 and float(trail[11]) == 100.0
    assert body["old query"][1].startswith("Disappeared") and body["old query"][6] == ""  # missing, never 0
    assert body["half stated"][3] == ""  # impressions not stated in November
    assert body["rare query"][1] == "Too few impressions to compare"
    # A text a spreadsheet could take for a formula stays text.
    risky = [k for k in body if "HYPERLINK" in str(k)]
    assert risky and (fmt == "xlsx" or risky[0].startswith("'"))


def export_table(client, org, project, fmt: str, **params) -> list[list]:
    query = "&".join(f"{k}={v}" for k, v in params.items())
    response = client.get(
        search_url(org, f"/projects/{project['id']}/exports/performance_comparison?format={fmt}&{query}"),
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    if fmt == "xlsx":
        sheet = load_workbook(io.BytesIO(response.content), read_only=True)["Period comparison"]
        return [["" if v is None else v for v in row] for row in sheet.iter_rows(values_only=True)]
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_export_has_the_rows_the_table_shows(client, org, project, months, fmt):
    """The table's search and order go into the file: only the rows it shows, in its order."""
    table = export_table(
        client,
        org,
        project,
        fmt,
        source="import",
        base=months[0],
        target=months[1],
        q="QUERY",
        sort="impressions",
    )
    # Most impressions in either period first: new query 400, old query 200, rare query 8.
    assert [r[0] for r in table[1:]] == ["new query", "old query", "rare query"]
    changed = export_table(
        client, org, project, fmt, source="import", base=months[0], target=months[1], change="disappeared"
    )
    assert [r[0] for r in changed[1:]] == ["old query"]


def test_csv_export_names_each_rows_periods_and_source(client, org, project, months):
    table = export_table(client, org, project, "csv", source="import", base=months[0], target=months[1])
    header, trail = table[0], {r[0]: r for r in table[1:]}["trail running shoes"]
    row = dict(zip(header, trail, strict=True))
    assert row["Base period"] == "2026-11-01 to 2026-11-30 of november.csv"
    assert row["Compared period"] == "2026-12-01 to 2026-12-31 of december.csv"
    assert row["Source"] == 'imported files (stated source: "Search Console export")'


def test_xlsx_export_has_an_about_sheet_with_the_comparisons_context(client, org, project, months):
    response = client.get(
        search_url(
            org,
            f"/projects/{project['id']}/exports/performance_comparison?format=xlsx&source=import"
            f"&base={months[0]}&target={months[1]}&metric=impressions&change=disappeared&q=query&sort=impressions",
        ),
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    book = load_workbook(io.BytesIO(response.content), read_only=True)
    assert book.sheetnames == ["About", "Period comparison"]
    about = [(item, value) for item, value in book["About"].iter_rows(min_row=2, values_only=True)]
    items = dict(about)
    assert "november.csv" in items["Base period"] and "30 days" in items["Base period"]
    assert "december.csv" in items["Compared period"] and "31 days" in items["Compared period"]
    assert items["Minimum impressions"] == 10
    assert items["Rows exported"] == 1
    assert 'query contains "query"' in items["Rows included"]
    assert "Disappeared" in items["Rows included"] and "most impressions first" in items["Rows included"]
    assert "impressions" in items["Change shown for"]
    cautions = [v for k, v in about if k == "Caution"]
    assert any("differ in length (30 days and 31 days)" in c for c in cautions)
    limitations = [v for k, v in about if k == "Limitation"]
    assert any("not a statistical test" in n for n in limitations)
    assert any("has not verified" in n for n in limitations)


QUERY_FILE = "Query,Clicks,Impressions,Position\ntrail shoes,10,100,3\nhiking boots,5,80,6\n"
# The same searches as a query-and-page file: one search showed two of the site's pages.
QUERY_PAGE_FILE = (
    "Query,Page,Clicks,Impressions,Position\n"
    "trail shoes,https://www.example.com/a,6,100,3\n"
    "trail shoes,https://www.example.com/b,4,100,5\n"
    "hiking boots,https://www.example.com/c,5,80,6\n"
)
SOME_PAGES_FILE = (
    "Query,Page,Clicks,Impressions,Position\n"
    "trail shoes,https://www.example.com/a,6,100,3\n"
    "hiking boots,,5,80,6\n"
)


def test_files_with_and_without_pages_are_not_compared(client, org, project):
    """A query-and-page file counts a search that showed two of the site's pages once per page; a
    per-query file counts it once. Their figures are not the same unit."""
    by_query = imported(
        client,
        org,
        project,
        "by-query.csv",
        QUERY_FILE,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    by_page = imported(
        client,
        org,
        project,
        "by-page.csv",
        QUERY_PAGE_FILE,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    for rest in ("", "/rows"):
        refused = compare(client, org, project, rest, source="import", base=by_query, target=by_page)
        assert refused.status_code == 409, refused.text
        error = refused.json()["error"]
        assert error["code"] == "different_row_shapes"
        assert "by-query.csv" in error["message"] and "by-page.csv" in error["message"]
    exported = client.get(
        search_url(
            org,
            f"/projects/{project['id']}/exports/performance_comparison?source=import&base={by_query}&target={by_page}",
        ),
        headers=as_user(MEMBER),
    )
    assert exported.status_code == 409


def test_files_without_pages_are_not_compared_by_page(client, org, project, months):
    refused = compare(
        client, org, project, source="import", grouping="page", base=months[0], target=months[1]
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "no_pages"
    assert "november.csv" in refused.json()["error"]["message"]


def test_by_query_a_files_pages_are_added_together_and_the_comparison_says_so(client, org, project):
    first = imported(
        client,
        org,
        project,
        "november.csv",
        QUERY_PAGE_FILE,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    second = imported(
        client,
        org,
        project,
        "december.csv",
        QUERY_PAGE_FILE,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    data = compare(client, org, project, source="import", base=first, target=second).json()
    assert data["available"] is True
    assert data["base"]["totals"]["impressions"] == 280  # 100 + 100 + 80, over the file's pages
    assert data["base"]["leftOut"] is None
    assert any("added together" in c and "counts twice" in c for c in data["cautions"])
    by_page = compare(
        client, org, project, source="import", grouping="page", base=first, target=second
    ).json()
    assert by_page["available"] is True
    assert not any("added together" in c for c in by_page["cautions"])


def test_a_file_with_pages_on_some_rows_only_is_not_compared(client, org, project):
    some = imported(
        client,
        org,
        project,
        "some-pages.csv",
        SOME_PAGES_FILE,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    other = imported(
        client,
        org,
        project,
        "december.csv",
        QUERY_PAGE_FILE,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    refused = compare(client, org, project, source="import", base=some, target=other)
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "mixed_row_shapes"
    assert "some-pages.csv" in refused.json()["error"]["message"]
    # The list of files says which name pages, so the page can say which can be compared by page.
    listed = compare(client, org, project, source="gsc").json()["imports"]
    assert {f["fileName"]: f["rowShape"] for f in listed} == {
        "some-pages.csv": "mixed",
        "december.csv": "query_page",
    }


EDGE_FILE = (
    "Query,Date,Clicks,Impressions,Position\n"
    "trail shoes,2026-11-03,10,200,3\n"
    "trail shoes,2026-11-20,12,220,3\n"
    "hiking boots,,40,900,5\n"
)


def test_rows_that_cross_a_periods_edge_are_left_out_and_named(client, org, project):
    """A row for the whole of November cannot be split between its halves: it is left out of both,
    and the comparison says so with its figures."""
    edge = imported(
        client, org, project, "edge.csv", EDGE_FILE, SOURCE, periodStart="2026-11-01", periodEnd="2026-11-30"
    )
    halves = {
        "baseStart": "2026-11-01",
        "baseEnd": "2026-11-15",
        "targetStart": "2026-11-16",
        "targetEnd": "2026-11-30",
    }
    data = compare(client, org, project, source="import", base=edge, target=edge, **halves).json()
    assert data["available"] is True
    for side in ("base", "target"):
        assert data[side]["totals"]["rows"] == 1
        assert data[side]["leftOut"] == {
            "rows": 1,
            "clicks": 40,
            "impressions": 900,
            "start": "2026-11-01",
            "end": "2026-11-30",
        }
    notes = [c for c in data["cautions"] if "left out" in c]
    assert len(notes) == 2 and all("40 clicks" in n and "900 impressions" in n for n in notes)


def test_a_period_whose_rows_all_cross_its_edges_is_refused_with_the_reason(client, org, project, months):
    halves = {
        "baseStart": "2026-11-01",
        "baseEnd": "2026-11-15",
        "targetStart": "2026-11-16",
        "targetEnd": "2026-11-30",
    }
    refused = compare(client, org, project, source="import", base=months[0], target=months[0], **halves)
    assert refused.status_code == 422
    message = refused.json()["error"]["message"]
    assert "november.csv" in message and "2026-11-01 to 2026-11-30" in message


def test_a_period_the_files_rows_do_not_cover_says_so(client, org, project):
    daily = imported(client, org, project, "daily.csv", DAILY, SOURCE)
    # Rows on 2 and 3 November, then on 9 and 10 November.
    periods = {
        "baseStart": "2026-11-02",
        "baseEnd": "2026-11-05",
        "targetStart": "2026-11-06",
        "targetEnd": "2026-11-10",
    }
    data = compare(client, org, project, source="import", base=daily, target=daily, **periods).json()
    assert (data["base"]["daysWithData"], data["target"]["daysWithData"]) == (2, 2)
    notes = [c for c in data["cautions"] if "no rows for" in c]
    assert any("2 of its 4 days" in n for n in notes) and any("2 of its 5 days" in n for n in notes)
    whole = compare(
        client, org, project, source="import", base=daily, target=daily, **periods | {"baseEnd": "2026-11-03"}
    )
    assert not any("of its 2 days" in c for c in whole.json()["cautions"])


CLICKS_NOVEMBER = "Query,Clicks\ntrail running shoes,40\nold query,8\n"
CLICKS_DECEMBER = "Query,Clicks\ntrail running shoes,80\nnew query,20\n"


def test_files_without_impressions_say_so_first(client, org, project):
    base = imported(
        client,
        org,
        project,
        "november.csv",
        CLICKS_NOVEMBER,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    target = imported(
        client,
        org,
        project,
        "december.csv",
        CLICKS_DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    data = compare(client, org, project, source="import", base=base, target=target).json()
    assert data["noImpressions"] is True and data["counts"]["unchecked"] == 3
    assert "state no impressions" in data["cautions"][0] and "set the minimum to 0" in data["cautions"][0]
    opened = compare(client, org, project, source="import", base=base, target=target, minImpressions=0).json()
    assert opened["noImpressions"] is False
    assert not any("state no impressions" in c for c in opened["cautions"])
    rows = by_label(
        compare(
            client, org, project, "/rows", source="import", base=base, target=target, minImpressions=0
        ).json()
    )
    assert rows["trail running shoes"]["change"] == "increased"


# Search Console (a mock of Google) ----------------------------------------------------------------


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle().start()
    for name, value in fake.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ZQ_SEARCH_TOKEN_KEYS", Fernet.generate_key().decode())
    monkeypatch.setenv("ZQ_SEARCH_GSC_INITIAL_DAYS", "8")
    get_search_settings.cache_clear()
    yield fake
    fake.stop()


def synced(client, org, project, google) -> list:
    """Eight synced days of the mock: four with one set of queries, then four with another."""
    end = gsc.last_complete_day(now())
    days = [end - timedelta(days=n) for n in range(7, -1, -1)]
    earlier = {"trail running shoes": (10, 400, 5.0), "old query": (2, 50, 8.0), "rare query": (0, 1, 20.0)}
    later = {"trail running shoes": (20, 500, 4.0), "new query": (5, 100, 7.0), "rare query": (1, 2, 18.0)}
    google.state.queries_by_day = {d.isoformat(): earlier if i < 4 else later for i, d in enumerate(days)}
    property_id = connected_property(client, org, google, project)
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    run_worker()
    return days


def test_search_console_periods_are_compared_from_the_mock(client, org, project, google):
    days = synced(client, org, project, google)
    data = compare(client, org, project, source="gsc").json()
    assert data["available"] is True and data["property"]["siteUrl"] == "sc-domain:trail.example"
    # By default the last days synced, against as many days just before them.
    assert (data["base"]["start"], data["base"]["end"]) == (days[0].isoformat(), days[3].isoformat())
    assert (data["target"]["start"], data["target"]["end"]) == (days[4].isoformat(), days[7].isoformat())
    assert data["base"]["daysWithData"] == 4 and data["target"]["recentDays"] == 2
    assert data["base"]["totals"]["clicks"] == (10 + 2 + 0 + 3) * 4
    assert data["target"]["totals"]["impressions"] == (500 + 100 + 2 + 120) * 4
    assert data["totalsBasis"] == "Search Console's totals for the property"
    assert any("2 days of the compared period are recent" in c for c in data["cautions"])
    assert any("leaves rare queries out" in n for n in data["limitations"])
    rows = by_label(compare(client, org, project, "/rows", source="gsc").json())
    assert rows["trail running shoes"]["change"] == "increased"
    assert (
        rows["trail running shoes"]["base"]["clicks"] == 40
        and rows["trail running shoes"]["target"]["clicks"] == 80
    )
    assert rows["old query"]["change"] == "disappeared" and rows["old query"]["target"] is None
    assert rows["new query"]["change"] == "appeared" and rows["rare query"]["change"] == "small"
    position = by_label(compare(client, org, project, "/rows", source="gsc", metric="position").json())
    assert position["trail running shoes"]["difference"]["position"] == -1.0


def test_search_console_periods_must_fit_the_synced_days_and_not_overlap(client, org, project, google):
    days = synced(client, org, project, google)
    iso = [d.isoformat() for d in days]
    shorter = compare(
        client,
        org,
        project,
        source="gsc",
        baseStart=iso[0],
        baseEnd=iso[1],
        targetStart=iso[4],
        targetEnd=iso[7],
    ).json()
    assert any("differ in length (2 days and 4 days)" in c for c in shorter["cautions"])
    only_target = compare(client, org, project, source="gsc", targetStart=iso[6], targetEnd=iso[7]).json()
    assert (only_target["base"]["start"], only_target["base"]["end"]) == (iso[4], iso[5])
    overlap = compare(
        client,
        org,
        project,
        source="gsc",
        baseStart=iso[0],
        baseEnd=iso[4],
        targetStart=iso[4],
        targetEnd=iso[7],
    )
    assert overlap.status_code == 422 and "overlap" in overlap.json()["error"]["message"]
    before = (days[0] - timedelta(days=3)).isoformat()
    outside = compare(
        client,
        org,
        project,
        source="gsc",
        baseStart=before,
        baseEnd=iso[1],
        targetStart=iso[4],
        targetEnd=iso[7],
    )
    assert outside.status_code == 422 and "synced from" in outside.json()["error"]["message"]
    only_base = compare(client, org, project, source="gsc", baseStart=iso[0], baseEnd=iso[1])
    assert only_base.status_code == 422


def test_days_at_the_row_limit_are_named(client, org, project, google, monkeypatch):
    monkeypatch.setenv("ZQ_SEARCH_GSC_ROWS_PER_DAY", "2")
    get_search_settings.cache_clear()
    synced(client, org, project, google)
    data = compare(client, org, project, source="gsc").json()
    assert any("as many query rows as a sync reads a day (2)" in c for c in data["cautions"])


def test_without_a_linked_property_there_is_nothing_to_compare(client, org, project):
    data = compare(client, org, project, source="gsc").json()
    assert data["available"] is False and data["reason"] == "not_linked"
    rows = compare(client, org, project, "/rows", source="gsc").json()
    assert rows["available"] is False and rows["items"] == []
    exported = client.get(
        search_url(org, f"/projects/{project['id']}/exports/performance_comparison?source=gsc"),
        headers=as_user(MEMBER),
    )
    assert exported.status_code == 409


def test_search_console_export_says_the_figures_are_measured(client, org, project, google):
    synced(client, org, project, google)
    response = client.get(
        search_url(org, f"/projects/{project['id']}/exports/performance_comparison?format=csv&source=gsc"),
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    header = next(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert header[2].startswith("Base clicks (measured by Search Console;")


def test_search_console_days_are_said_to_be_pacific_time(client, org, project, google):
    synced(client, org, project, google)
    data = compare(client, org, project, source="gsc").json()
    assert any("Pacific Time" in n for n in data["limitations"])
    response = client.get(
        search_url(org, f"/projects/{project['id']}/exports/performance_comparison?format=xlsx&source=gsc"),
        headers=as_user(MEMBER),
    )
    about = dict(
        load_workbook(io.BytesIO(response.content), read_only=True)["About"].iter_rows(values_only=True)
    )
    assert "Pacific Time" in about["Days"]
    assert "sc-domain:trail.example" in about["Source"]


def test_a_period_a_sync_has_not_reached_yet_is_not_compared(client, org, project, google):
    """A longer sync reads its days oldest first. Until it reaches the days already synced, the days
    between are not read: a period over them is refused, not read as days without impressions."""
    days = synced(client, org, project, google)
    end = days[-1]
    properties = client.get(search_url(org, "/gsc"), headers=as_user(ADMIN)).json()["properties"]
    trail = next(p for p in properties if p["siteUrl"] == "sc-domain:trail.example")
    longer = client.post(
        search_url(org, f"/gsc/properties/{trail['id']}/sync"), json={"days": 30}, headers=as_user(ADMIN)
    )
    assert longer.status_code == 201, longer.text
    run_one_slice()  # the three oldest days of the thirty only
    early = compare(
        client,
        org,
        project,
        source="gsc",
        baseStart=(end - timedelta(days=27)).isoformat(),
        baseEnd=(end - timedelta(days=14)).isoformat(),
        targetStart=days[0].isoformat(),
        targetEnd=end.isoformat(),
    )
    assert early.status_code == 422, early.text
    assert "synced from" in early.json()["error"]["message"]
    run_worker()
    read = compare(
        client,
        org,
        project,
        source="gsc",
        baseStart=(end - timedelta(days=27)).isoformat(),
        baseEnd=(end - timedelta(days=14)).isoformat(),
        targetStart=days[0].isoformat(),
        targetEnd=end.isoformat(),
    ).json()
    assert read["available"] is True and read["base"]["daysWithData"] == 14
    assert not any("no data for" in c for c in read["cautions"])
