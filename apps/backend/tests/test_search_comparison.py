"""Comparing two imported files: changes per keyword and metric, values that cannot be compared and
why, filters, pages, exports and access. All file contents are synthetic test data."""

import csv
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import create_app
from tests.support.factories import make_identity
from tests.support.search import ADMIN, MEMBER, OUTSIDER, as_user, new_project, search_url, upload

BASE_FILE = (
    "Keyword,Search Volume,Keyword Difficulty,CPC,Competition,Date\n"
    "trail running shoes,1000,40,$1.20,High,2026-10-01\n"
    "hiking boots,1K-10K,,,,2026-10-01\n"
    "rain jacket,500,,\u20ac0.80,,2026-10-01\n"
    "old keyword,300,,,,2026-10-01\n"
    "tent,10K+,,,,2026-10-01\n"
    "camp stove,900,,,,2026-09-01\n"
    "camp stove,950,,,,2026-10-01\n"
    "sleeping bag,800,,,,2026-10-01\n"
)
TARGET_FILE = (
    "Keyword,Search Volume,Keyword Difficulty,CPC,Competition\n"
    "trail running shoes,1300,40,$1.00,Low\n"
    "hiking boots,10K-100K,,,\n"
    "rain jacket,500,,$0.90,\n"
    "new keyword,200,,,\n"
    "tent,10K+,,,\n"
    "camp stove,1000,,,\n"
    "sleeping bag,0,,,\n"
)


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


def imported(client, org, project, name: str, data: str, source: str | None) -> str:
    staged = upload(client, org, project["id"], name, data.encode("utf-8")).json()
    body = {"columnMapping": staged["suggestedMapping"], "declaredSource": source}
    response = client.post(
        search_url(org, f"/projects/{project['id']}/imports/{staged['id']}/commit"),
        json=body,
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "committed"
    return staged["id"]


@pytest.fixture
def files(client, org, project) -> tuple[str, str]:
    base = imported(client, org, project, "october.csv", BASE_FILE, "Planner export")
    target = imported(client, org, project, "november.csv", TARGET_FILE, "Planner export")
    return base, target


def compare(client, org, project, base, target, rest="", user=MEMBER, **params):
    query = "&".join([f"base={base}", f"target={target}", *(f"{k}={v}" for k, v in params.items())])
    return client.get(
        search_url(org, f"/projects/{project['id']}/comparisons{rest}?{query}"), headers=as_user(user)
    )


def all_rows(client, org, project, base, target, **params) -> dict[tuple[str, str], dict]:
    response = compare(client, org, project, base, target, "/rows", limit=200, **params)
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["nextCursor"] is None
    return {(r["keyword"], r["metric"]): r for r in page["items"]}


def test_changes_per_keyword_and_metric(client, org, project, files):
    rows = all_rows(client, org, project, *files)
    volume = rows[("trail running shoes", "search_volume")]
    assert volume["change"] == "increased"
    assert volume["base"]["valueLow"] == 1000 and volume["target"]["valueLow"] == 1300
    assert volume["difference"] == 300 and volume["percentChange"] == 30.0
    assert volume["base"]["sourceLabel"] == "Planner export"
    assert volume["base"]["observedOn"] == "2026-10-01" and volume["target"]["observedOn"] is None
    assert rows[("trail running shoes", "keyword_difficulty")]["change"] == "unchanged"
    cpc = rows[("trail running shoes", "cpc")]
    assert cpc["change"] == "decreased" and cpc["base"]["unit"] == "USD" and cpc["difference"] == -0.2
    competition = rows[("trail running shoes", "competition")]
    assert competition["change"] == "changed" and competition["difference"] is None
    assert competition["base"]["valueText"] == "High" and competition["target"]["valueText"] == "Low"


def test_ranges_are_compared_by_their_ends_and_never_given_a_number(client, org, project, files):
    rows = all_rows(client, org, project, *files)
    boots = rows[("hiking boots", "search_volume")]
    assert boots["change"] == "increased"
    assert (boots["base"]["valueLow"], boots["base"]["valueHigh"]) == (1000, 10000)
    assert boots["difference"] is None and boots["percentChange"] is None
    assert rows[("tent", "search_volume")]["change"] == "unchanged"  # "10K+" in both, as text


def test_added_removed_and_zero_are_kept_apart(client, org, project, files):
    rows = all_rows(client, org, project, *files)
    added, removed = rows[("new keyword", "search_volume")], rows[("old keyword", "search_volume")]
    assert added["change"] == "added" and added["base"] is None and added["difference"] is None
    assert removed["change"] == "removed" and removed["target"] is None
    # A stated 0 is a value, not a missing one; a percentage from it can be calculated, to it cannot.
    bag = rows[("sleeping bag", "search_volume")]
    assert bag["change"] == "decreased" and bag["target"]["valueLow"] == 0 and bag["percentChange"] == -100.0
    reverse = all_rows(client, org, project, files[1], files[0])
    assert reverse[("sleeping bag", "search_volume")]["percentChange"] is None
    assert reverse[("sleeping bag", "search_volume")]["difference"] == 800


def test_values_that_cannot_be_compared_say_why(client, org, project, files):
    rows = all_rows(client, org, project, *files)
    stove = rows[("camp stove", "search_volume")]
    assert stove["change"] == "not_comparable" and stove["reason"] == "several_values"
    assert stove["base"]["values"] == 2 and stove["base"]["valueLow"] is None
    jacket = rows[("rain jacket", "cpc")]
    assert jacket["change"] == "not_comparable" and jacket["reason"] == "unit"
    assert (jacket["base"]["unit"], jacket["target"]["unit"]) == ("EUR", "USD")
    assert jacket["difference"] is None
    assert rows[("rain jacket", "search_volume")]["change"] == "unchanged"


def test_different_sources_are_shown_side_by_side_not_as_a_change(client, org, project, files):
    other = imported(client, org, project, "other-tool.csv", TARGET_FILE, "Another tool export")
    rows = all_rows(client, org, project, files[0], other)
    volume = rows[("trail running shoes", "search_volume")]
    assert volume["change"] == "not_comparable" and volume["reason"] == "source"
    assert volume["difference"] is None and volume["target"]["valueLow"] == 1300
    summary = compare(client, org, project, files[0], other).json()
    assert any("different sources" in note for note in summary["limitations"])
    assert {r["reason"] for r in summary["notComparable"]} >= {"source"}


def source_notes(client, org, project, base, target) -> list[str]:
    summary = compare(client, org, project, base, target).json()
    return [n for n in summary["limitations"] if "come from" in n or "different sources" in n]


def test_a_source_named_on_each_row_counts_as_named(client, org, project):
    """A file can say where its figures come from in a column of its own, not only in the import form."""

    def file(name: str, *sources: str) -> str:
        rows = "".join(f"keyword {n},{100 + n},{source}\n" for n, source in enumerate(sources))
        return imported(client, org, project, name, "Keyword,Search Volume,Source\n" + rows, None)

    october = file("october.csv", "Planner export", "Planner export")
    november = file("november.csv", "Planner export", "Planner export")
    assert source_notes(client, org, project, october, november) == []
    named = compare(client, org, project, october, november).json()["base"]
    assert named["declaredSource"] is None and named["source"] == "Planner export"

    other = file("other-tool.csv", "Another tool", "Another tool")
    (note,) = source_notes(client, org, project, october, other)
    assert "different sources" in note and '"Planner export"' in note and '"Another tool"' in note

    partly = file("partly.csv", "Planner export", "")
    (note,) = source_notes(client, org, project, october, partly)
    assert "does not say where" in note

    silent = file("silent.csv", "", "")
    assert compare(client, org, project, october, silent).json()["target"]["source"] is None
    about = load_workbook(io.BytesIO(exported(client, org, project, (october, silent), "xlsx")))["About"]
    items = dict(about.iter_rows(min_row=2, values_only=True))
    assert "Planner export" in items["Base file"] and "Planner export" not in items["Compared file"]


def test_summary_counts_and_limitations(client, org, project, files):
    response = compare(client, org, project, *files)
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["base"]["fileName"] == "october.csv" and summary["target"]["fileName"] == "november.csv"
    volume = next(m["counts"] for m in summary["metrics"] if m["metric"] == "search_volume")
    assert volume == {
        "added": 1,
        "removed": 1,
        "increased": 2,
        "decreased": 1,
        "unchanged": 2,
        "changed": 0,
        "not_comparable": 1,
    }
    assert summary["keywords"] == {"inBoth": 6, "onlyInBase": 1, "onlyInTarget": 1}
    assert [m["metric"] for m in summary["metrics"]] == [
        "search_volume",
        "keyword_difficulty",
        "cpc",
        "competition",
    ]
    assert any("not verified" in note for note in summary["limitations"])


def test_filters_sort_and_pages(client, org, project, files):
    increased = all_rows(client, org, project, *files, change="increased")
    assert set(increased) == {("trail running shoes", "search_volume"), ("hiking boots", "search_volume")}
    cpc = all_rows(client, org, project, *files, metric="cpc")
    assert {k for k, _ in cpc} == {"trail running shoes", "rain jacket"}
    assert set(all_rows(client, org, project, *files, q="CAMP")) == {("camp stove", "search_volume")}
    ranked = compare(client, org, project, *files, "/rows", sort="change", limit=3).json()
    assert [r["percentChange"] for r in ranked["items"]] == [-100.0, 30.0, pytest.approx(-16.67)]
    seen, cursor = [], None
    while True:
        params = {"limit": 4} | ({"cursor": cursor} if cursor else {})
        page = compare(client, org, project, *files, "/rows", **params).json()
        seen += [(r["keyword"], r["metric"]) for r in page["items"]]
        cursor = page["nextCursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == len(all_rows(client, org, project, *files))
    assert seen[0][0] == "camp stove"  # in keyword order


def test_only_two_different_committed_files_of_the_project(client, org, project, files):
    assert compare(client, org, project, files[0], files[0]).status_code == 422
    staged = upload(client, org, project["id"], "waiting.csv", b"Keyword\nboots\n").json()
    refused = compare(client, org, project, files[0], staged["id"])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "not_committed"
    elsewhere = new_project(client, org, "Another project")
    assert compare(client, org, elsewhere, *files).status_code == 404
    assert compare(client, org, project, *files, "/rows", metric="clicks").status_code == 422
    assert compare(client, org, project, *files, "/rows", cursor="not-a-cursor").status_code == 422


def test_another_organization_cannot_compare(client, org, project, files):
    assert compare(client, org, project, *files, user=OUTSIDER).status_code in (403, 404)
    assert compare(client, org, project, *files, "/rows", user=OUTSIDER).status_code in (403, 404)


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_export(client, org, project, files, fmt):
    url = search_url(
        org, f"/projects/{project['id']}/exports/comparison?format={fmt}&base={files[0]}&target={files[1]}"
    )
    response = client.get(url, headers=as_user(MEMBER))
    assert response.status_code == 200, response.text
    if fmt == "xlsx":
        assert response.content.startswith(b"PK")
        return
    table = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    header, body = table[0], table[1:]
    assert header[4] == "Base value (imported: october.csv)" and "Difference (calculated)" in header
    by_key = {(r[0], r[3]): r for r in body}
    boots = by_key[("hiking boots", "search_volume")]
    assert boots[4] == "1000\u201310000" and boots[10] == "Increased" and boots[12] == ""
    assert by_key[("old keyword", "search_volume")][7] == ""  # missing, never 0
    assert by_key[("rain jacket", "cpc")][11].startswith("The files use different units")
    missing = client.get(
        search_url(org, f"/projects/{project['id']}/exports/comparison?base={files[0]}"),
        headers=as_user(MEMBER),
    )
    assert missing.status_code == 422


def exported(client, org, project, files, fmt: str, rest: str = "") -> bytes:
    response = client.get(
        search_url(
            org,
            f"/projects/{project['id']}/exports/comparison?format={fmt}&base={files[0]}&target={files[1]}{rest}",
        ),
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    return response.content


def test_export_has_the_rows_the_table_shows(client, org, project, files):
    """The table's search and order go into the file: only the rows it shows, in its order."""
    found = list(
        csv.reader(io.StringIO(exported(client, org, project, files, "csv", "&q=CAMP").decode("utf-8-sig")))
    )
    assert [(r[0], r[3]) for r in found[1:]] == [("camp stove", "search_volume")]
    ranked = list(
        csv.reader(
            io.StringIO(exported(client, org, project, files, "csv", "&sort=change").decode("utf-8-sig"))
        )
    )
    # The largest relative change first, as the table orders it: -100%, then +30%, then -16.67%.
    assert [float(r[13]) for r in ranked[1:4]] == [-100.0, 30.0, pytest.approx(-16.67)]


def test_xlsx_export_has_an_about_sheet_with_the_comparisons_context(client, org, project, files):
    book = load_workbook(
        io.BytesIO(exported(client, org, project, files, "xlsx", "&q=camp&change=increased"))
    )
    assert book.sheetnames == ["About", "Import comparison"]
    about = [(item, value) for item, value in book["About"].iter_rows(min_row=2, values_only=True)]
    items = dict(about)
    assert "october.csv" in items["Base file"] and "november.csv" in items["Compared file"]
    assert 'keyword contains "camp"' in items["Rows included"] and "Increased" in items["Rows included"]
    assert items["Rows exported"] == 0
    assert any("has not verified" in v for k, v in about if k == "Limitation")
