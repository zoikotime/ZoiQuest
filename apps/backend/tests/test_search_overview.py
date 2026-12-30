"""The overview's performance part and its next steps.

Two kinds of test, kept apart:
- Imported files: synthetic CSV files imported through the API.
- Search Console: synced from a MOCK of Google's endpoints (tests.support.search.FakeGoogle) on
  127.0.0.1, with synthetic data. These tests verify ZoiQuest's side only.
"""

import io
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import create_app
from app.search import gsc
from app.search.common import now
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
from tests.test_search_gsc import connected_property
from tests.test_search_period_comparison import (  # noqa: F401 - google is a fixture
    DECEMBER,
    NOVEMBER,
    SOURCE,
    _fresh_settings,
    google,
    imported,
    synced,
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


def get(client, org, project, path: str) -> dict:
    response = client.get(search_url(org, f"/projects/{project['id']}{path}"), headers=as_user(MEMBER))
    assert response.status_code == 200, response.text
    return response.json()


def performance(client, org, project) -> dict:
    return get(client, org, project, "/overview/performance")


def labels(rows: list[dict]) -> list[str]:
    return [r["label"] for r in rows]


def daily(first: str, days: int, rows: dict[str, tuple[int, int]]) -> str:
    """A file with a row per query and day: query -> (clicks, impressions) a day."""
    start = date.fromisoformat(first)
    lines = ["Query,Date,Clicks,Impressions,Position"]
    for n in range(days):
        day = (start + timedelta(days=n)).isoformat()
        lines += [f"{query},{day},{clicks},{shown},5" for query, (clicks, shown) in rows.items()]
    return "\n".join(lines) + "\n"


# Imported files -----------------------------------------------------------------------------------


def test_without_performance_data_there_are_no_figures(client, org, project):
    data = performance(client, org, project)
    assert data["available"] is False and data["reason"] == "no_performance" and data["source"] is None
    assert data["imports"] == [] and "totals" not in data


def test_two_files_give_the_later_period_and_what_changed(client, org, project):
    # Imported in the wrong order: the later period is still the one shown, not the later upload.
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    imported(
        client,
        org,
        project,
        "november.csv",
        NOVEMBER,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    data = performance(client, org, project)
    assert data["available"] is True and data["source"] == "import"
    assert data["import"]["fileName"] == "december.csv"
    assert data["previousImport"]["fileName"] == "november.csv"
    assert data["period"] == {"start": "2026-12-01", "end": "2026-12-31", "days": 31}
    assert data["previousPeriod"] == {"start": "2026-11-01", "end": "2026-11-30", "days": 30}
    assert data["totals"]["clicks"] == 111 and data["previousTotals"]["clicks"] == 56
    assert data["difference"]["clicks"] == 55
    # November leaves one row's impressions out: its total is not known, so neither is the change.
    assert data["previousTotals"]["impressions"] is None and data["difference"]["impressions"] is None
    assert data["comparison"] == {"available": True}

    assert data["metric"] == "clicks" and data["minImpressions"] == 10
    top = data["top"][0]
    assert top["label"] == "trail running shoes" and top["current"]["clicks"] == 80
    assert top["previous"]["clicks"] == 40 and top["difference"]["clicks"] == 40
    assert labels(data["improving"]) == ["trail running shoes", "half stated"]
    assert labels(data["declining"]) == []
    # A query in one period's data only is counted apart: it neither gained nor lost.
    assert data["counts"] == {
        "improving": 2,
        "declining": 0,
        "appeared": 1,
        "disappeared": 1,
        "small": 1,
        "unchecked": 0,
    }


def test_rows_name_the_projects_own_keyword(client, org, project):
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    data = performance(client, org, project)
    rows = {r["label"]: r for r in data["top"]}
    keyword = get(client, org, project, f"/keywords/{rows['trail running shoes']['keywordId']}")
    assert keyword["keyword"]["text"] == "trail running shoes"
    report = get(client, org, project, "/performance?source=import")
    assert {r["key"]: r["keywordId"] for r in report["rows"]}["trail running shoes"] == keyword["keyword"][
        "id"
    ]
    imported(
        client,
        org,
        project,
        "november.csv",
        NOVEMBER,
        SOURCE,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    compared = get(client, org, project, "/performance/comparison/rows?source=import&sort=impressions")
    assert compared["items"][0]["label"] == "trail running shoes"
    assert compared["items"][0]["keywordId"] == keyword["keyword"]["id"]
    # A query that is not one of the project's keywords says so.
    client.request(
        "DELETE",
        search_url(org, f"/projects/{project['id']}/keywords/{keyword['keyword']['id']}"),
        headers=as_user(MEMBER),
    )
    rows = {r["label"]: r for r in performance(client, org, project)["top"]}
    assert rows["trail running shoes"]["keywordId"] is None


def test_one_file_for_one_period_has_totals_and_no_changes(client, org, project):
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    data = performance(client, org, project)
    assert data["available"] is True and data["totals"]["clicks"] == 111
    assert data["previousPeriod"] is None and data["previousTotals"] is None and data["difference"] is None
    assert data["comparison"]["available"] is False and data["comparison"]["reason"] == "one_period"
    assert data["improving"] == [] and data["declining"] == [] and data["counts"] is None
    assert labels(data["top"])[0] == "trail running shoes" and data["top"][0]["previous"] is None


@pytest.mark.parametrize("days", [14, 5])  # two whole weeks to compare, or too few days to
def test_a_search_nobody_clicked_is_not_among_those_doing_best(client, org, project, days):
    rows = {"trail shoes": (3, 100), "only shown": (0, 900)}
    imported(client, org, project, "daily.csv", daily("2026-12-01", days, rows), SOURCE)
    data = performance(client, org, project)
    assert data["metric"] == "clicks" and data["comparison"]["available"] is (days == 14)
    assert labels(data["top"]) == ["trail shoes"]


def test_one_file_with_days_is_compared_with_itself_in_whole_weeks(client, org, project):
    steady = daily("2026-11-01", 20, {"trail running shoes": (2, 40), "hiking boots": (5, 50)})
    rising = daily("2026-11-21", 20, {"trail running shoes": (6, 60), "hiking boots": (1, 50)})
    imported(client, org, project, "daily.csv", steady + rising.split("\n", 1)[1], SOURCE)
    data = performance(client, org, project)
    # 40 days hold two periods of 20; whole weeks keep the same weekdays on both sides.
    assert data["period"] == {"start": "2026-11-27", "end": "2026-12-10", "days": 14}
    assert data["previousPeriod"] == {"start": "2026-11-13", "end": "2026-11-26", "days": 14}
    assert data["import"]["id"] == data["previousImport"]["id"]
    assert data["totals"]["clicks"] == 14 * 7 and len(data["trend"]) == 14
    assert labels(data["improving"]) == ["trail running shoes"]
    assert labels(data["declining"]) == ["hiking boots"]
    assert data["declining"][0]["difference"]["clicks"] < 0


def test_files_that_cannot_be_compared_are_not(client, org, project):
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    imported(
        client,
        org,
        project,
        "same-days.csv",
        NOVEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-30",
    )
    imported(
        client,
        org,
        project,
        "other-tool.csv",
        NOVEMBER,
        "Another tool",
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    data = performance(client, org, project)
    assert data["import"]["fileName"] == "december.csv" and data["previousPeriod"] is None
    assert data["comparison"] == {
        "available": False,
        "reason": "no_comparable_file",
        "message": "No other imported file covers an earlier period of about the same length, from the same "
        "source and with the same kind of rows, so nothing is compared.",
    }


def test_a_month_is_not_compared_with_a_quarter(client, org, project):
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    imported(
        client,
        org,
        project,
        "quarter.csv",
        NOVEMBER,
        SOURCE,
        periodStart="2026-08-01",
        periodEnd="2026-10-31",
    )
    data = performance(client, org, project)
    # A third as many days would read as a third of the clicks.
    assert data["import"]["fileName"] == "december.csv"
    assert data["comparison"]["reason"] == "no_comparable_file" and data["difference"] is None


def test_a_gap_before_the_last_days_is_not_a_period_to_compare_with(client, org, project):
    early = daily("2026-10-01", 10, {"trail running shoes": (2, 40)})
    late = daily("2026-12-01", 14, {"trail running shoes": (6, 60)})
    imported(client, org, project, "daily.csv", early + late.split("\n", 1)[1], SOURCE)
    data = performance(client, org, project)
    assert data["available"] is True and data["previousPeriod"] is None
    assert data["comparison"]["reason"] == "one_period"


def test_files_with_positions_only_say_which_moved_up(client, org, project):
    earlier = "Query,Position\ntrail running shoes,9\nhiking boots,3\n"
    later = "Query,Position\ntrail running shoes,4\nhiking boots,8\n"
    imported(
        client, org, project, "nov.csv", earlier, SOURCE, periodStart="2026-11-01", periodEnd="2026-11-30"
    )
    imported(client, org, project, "dec.csv", later, SOURCE, periodStart="2026-12-01", periodEnd="2026-12-31")
    data = performance(client, org, project)
    # No impressions are stated, so positions cannot be averaged and there is nothing to compare by.
    assert data["totals"]["clicks"] is None and data["totals"]["position"] is None
    assert data["metric"] is None
    assert data["improving"] == [] and data["declining"] == []
    assert data["comparison"]["reason"] == "not_stated"


def keyword_change(client, org, project, text: str) -> dict | None:
    """What a keyword's own page says about how it moved."""
    add_keywords(client, org, project["id"], [text])
    listed = get(client, org, project, "/keywords?limit=100")["items"]
    keyword_id = next(k["id"] for k in listed if k["text"] == text)
    return get(client, org, project, f"/keywords/{keyword_id}")["performance"]["change"]


def test_a_keyword_moves_the_way_the_overview_says(client, org, project):
    assert keyword_change(client, org, project, "trail running shoes") is None  # no figures at all yet
    for name, text, start, end in (
        ("november.csv", NOVEMBER, "2026-11-01", "2026-11-30"),
        ("december.csv", DECEMBER, "2026-12-01", "2026-12-31"),
    ):
        imported(client, org, project, name, text, SOURCE, periodStart=start, periodEnd=end)
    overview = performance(client, org, project)
    moved = keyword_change(client, org, project, "trail running shoes")
    listed = overview["improving"][0]
    assert listed["label"] == "trail running shoes"
    assert moved["change"] == "increased" and moved["metric"] == overview["metric"] == "clicks"
    for part in ("current", "previous", "difference", "percentChange"):
        assert moved[part] == listed[part], part
    for part in ("source", "import", "previousImport", "period", "previousPeriod", "minImpressions"):
        assert moved[part] == overview[part], part
    # Too few impressions in both periods to say anything; in one period's data only; in neither.
    small = keyword_change(client, org, project, "rare query")
    assert small["change"] == "small" and small["current"]["clicks"] == 1
    assert small["difference"]["clicks"] is None
    new = keyword_change(client, org, project, "new query")
    assert new["change"] == "appeared" and new["previous"] is None and new["difference"]["clicks"] is None
    absent = keyword_change(client, org, project, "nobody searched this")
    assert absent["change"] is None and absent["current"] is None and absent["previous"] is None
    assert absent["period"] == overview["period"]


def test_a_keyword_with_one_period_says_why_nothing_is_compared(client, org, project):
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    alone = keyword_change(client, org, project, "trail running shoes")
    assert alone["current"]["clicks"] == 80 and alone["previous"] is None and alone["change"] is None
    assert alone["previousPeriod"] is None and alone["difference"] is None
    assert alone["message"] == performance(client, org, project)["comparison"]["message"]


def test_another_organization_cannot_read_it(client, org, project):
    response = client.get(
        search_url(org, f"/projects/{project['id']}/overview/performance"), headers=as_user(OUTSIDER)
    )
    assert response.status_code == 404


# A chosen source, file or period (the Performance page) --------------------------------------------


def month(client, org, project, name: str, data: str, start: str, end: str) -> str:
    return imported(client, org, project, name, data, SOURCE, periodStart=start, periodEnd=end)


def asked(client, org, project, **params) -> dict:
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return get(client, org, project, f"/overview/performance?{query}")


def refused(client, org, project, **params) -> str:
    """The message of a request the endpoint refuses."""
    query = "&".join(f"{k}={v}" for k, v in params.items())
    response = client.get(
        search_url(org, f"/projects/{project['id']}/overview/performance?{query}"), headers=as_user(MEMBER)
    )
    assert response.status_code == 422, response.text
    return response.json()["error"]["message"]


def forty_days(client, org, project) -> str:
    """A file with a row a day from 1 November to 10 December 2026."""
    steady = daily("2026-11-01", 20, {"trail running shoes": (2, 40), "hiking boots": (5, 50)})
    rising = daily("2026-11-21", 20, {"trail running shoes": (6, 60), "hiking boots": (1, 50)})
    return imported(client, org, project, "daily.csv", steady + rising.split("\n", 1)[1], SOURCE)


def test_a_chosen_file_is_compared_with_the_one_before_it(client, org, project):
    october = month(client, org, project, "october.csv", NOVEMBER, "2026-10-01", "2026-10-31")
    november = month(client, org, project, "november.csv", NOVEMBER, "2026-11-01", "2026-11-30")
    december = month(client, org, project, "december.csv", DECEMBER, "2026-12-01", "2026-12-31")
    data = asked(client, org, project, source="import", importId=november)
    assert data["import"]["id"] == november and data["previousImport"]["id"] == october
    assert data["period"] == {"start": "2026-11-01", "end": "2026-11-30", "days": 30}
    assert data["totals"]["clicks"] == 56 and data["comparison"] == {"available": True}
    # Every file with figures is listed to choose from, the last imported first.
    assert [f["id"] for f in data["imports"]] == [december, november, october]
    assert asked(client, org, project, source="import")["import"]["id"] == december


def test_a_source_without_figures_says_why(client, org, project):
    data = asked(client, org, project, source="import")
    assert (data["available"], data["reason"], data["source"]) == (False, "no_import", "import")
    month(client, org, project, "december.csv", DECEMBER, "2026-12-01", "2026-12-31")
    data = asked(client, org, project, source="gsc")
    assert (data["available"], data["reason"], data["source"]) == (False, "not_linked", "gsc")
    # The connection and the files are given all the same, so that the page can offer them.
    assert data["health"]["state"] == get(client, org, project, "/performance?source=gsc")["health"]["state"]
    assert [f["fileName"] for f in data["imports"]] == ["december.csv"]
    other = "00000000-0000-0000-0000-000000000000"
    data = asked(client, org, project, source="import", importId=other)
    assert (data["available"], data["reason"]) == (False, "no_import")


def test_chosen_days_are_compared_with_as_many_days_before(client, org, project):
    file = forty_days(client, org, project)
    data = asked(client, org, project, importId=file, days=7)
    assert data["period"] == {"start": "2026-12-04", "end": "2026-12-10", "days": 7}
    assert data["previousPeriod"] == {"start": "2026-11-27", "end": "2026-12-03", "days": 7}
    assert data["totals"]["clicks"] == 7 * 7 and data["difference"]["clicks"] == 0
    assert data["dataRange"] == {"start": "2026-11-01", "end": "2026-12-10"}
    # The lengths to offer are those the data holds, with the one shown when nothing is chosen.
    assert data["presets"] == [7, 14, 28]
    # 28 of 40 days leave 12 before them: too few to compare with, which is said and not hidden.
    data = asked(client, org, project, importId=file, days=28)
    assert data["period"] == {"start": "2026-11-13", "end": "2026-12-10", "days": 28}
    assert data["previousPeriod"] is None and data["previousTotals"] is None
    assert data["comparison"]["reason"] == "no_earlier_days"
    # More days than there are: the whole of the data.
    assert asked(client, org, project, importId=file, days=90)["period"]["days"] == 40


def test_chosen_dates_are_compared_with_as_many_days_before(client, org, project):
    file = forty_days(client, org, project)
    data = asked(client, org, project, importId=file, start="2026-11-21", end="2026-11-30")
    assert data["period"] == {"start": "2026-11-21", "end": "2026-11-30", "days": 10}
    assert data["previousPeriod"] == {"start": "2026-11-11", "end": "2026-11-20", "days": 10}
    assert labels(data["improving"]) == ["trail running shoes"]
    # Days beyond the data are left off, as the table of searches leaves them off.
    data = asked(client, org, project, importId=file, start="2026-12-08", end="2026-12-31")
    assert data["period"] == {"start": "2026-12-08", "end": "2026-12-10", "days": 3}


def test_periods_that_cannot_be_read_are_refused_with_the_days_there_are(client, org, project):
    file = forty_days(client, org, project)
    assert "2026-11-01 to 2026-12-10" in refused(
        client, org, project, importId=file, start="2025-01-01", end="2025-01-31"
    )
    assert "both the first and the last day" in refused(
        client, org, project, importId=file, start="2026-11-21"
    )
    assert "ends before it starts" in refused(
        client, org, project, importId=file, start="2026-11-30", end="2026-11-21"
    )
    assert "not both" in refused(
        client, org, project, importId=file, days=7, start="2026-11-21", end="2026-11-30"
    )


def test_a_file_with_one_row_a_month_is_read_whole(client, org, project):
    november = month(client, org, project, "november.csv", NOVEMBER, "2026-11-01", "2026-11-30")
    december = month(client, org, project, "december.csv", DECEMBER, "2026-12-01", "2026-12-31")
    data = asked(client, org, project, importId=december)
    assert data["presets"] == [] and data["dataRange"] == {"start": "2026-12-01", "end": "2026-12-31"}
    message = refused(client, org, project, importId=december, days=7)
    assert "december.csv has no rows within 2026-12-25 to 2026-12-31" in message
    assert "2026-12-01 to 2026-12-31" in message
    # Its whole period, chosen by its dates, is still compared with the file before it.
    data = asked(client, org, project, importId=december, start="2026-12-01", end="2026-12-31")
    assert data["previousImport"]["id"] == november


def test_the_whole_of_a_daily_file_has_no_earlier_days(client, org, project):
    file = forty_days(client, org, project)
    data = asked(client, org, project, importId=file, start="2026-11-01", end="2026-12-10")
    assert data["period"]["days"] == 40 and data["previousPeriod"] is None
    assert data["comparison"]["reason"] == "no_earlier_days" and data["top"][0]["previous"] is None


# Search Console (a mock of Google) ----------------------------------------------------------------


def test_the_full_report_has_the_figures_of_an_imported_file(client, org, project):
    def report():
        path = search_url(org, f"/projects/{project['id']}/exports/report?format=xlsx")
        response = client.get(path, headers=as_user(MEMBER))
        assert response.status_code == 200, response.text
        return load_workbook(io.BytesIO(response.content), read_only=True)

    # Without figures there is no empty sheet that looks as if they were all missing.
    assert "Performance" not in report().sheetnames
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    book = report()
    assert book.sheetnames[-1] == "Performance"
    header, *rows = book["Performance"].iter_rows(values_only=True)
    figures = dict(zip(header, next(r for r in rows if r[0] == "trail running shoes"), strict=True))
    assert figures["Clicks (imported, not verified)"] == 80
    assert (figures["Period start"], figures["Period end"]) == ("2026-12-01", "2026-12-31")
    assert "december.csv" in figures["Source"]
    about = dict(r[:2] for r in book["About"].iter_rows(values_only=True))
    assert about["Sheets"].endswith("Performance")


def test_search_console_is_used_first_when_it_is_synced(client, org, project, google):  # noqa: F811
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    days = synced(client, org, project, google)
    data = performance(client, org, project)
    assert data["source"] == "gsc" and data["property"]["siteUrl"] == "sc-domain:trail.example"
    assert data["import"] is None and data["previousImport"] is None
    assert data["period"] == {"start": days[4].isoformat(), "end": days[7].isoformat(), "days": 4}
    assert data["previousPeriod"] == {"start": days[0].isoformat(), "end": days[3].isoformat(), "days": 4}
    report = get(client, org, project, f"/performance?source=gsc&start={days[4]}&end={days[7]}")
    assert data["totals"] == report["totals"] and data["trend"] == report["trend"]
    assert data["recentDays"]["days"] == 2
    assert labels(data["improving"]) == ["trail running shoes"]
    assert data["counts"]["appeared"] == 1 and data["counts"]["disappeared"] == 1


def test_search_console_days_can_be_chosen(client, org, project, google):  # noqa: F811
    month(client, org, project, "december.csv", DECEMBER, "2026-12-01", "2026-12-31")
    days = synced(client, org, project, google)
    data = asked(client, org, project, source="gsc", days=2)
    assert data["period"] == {"start": days[6].isoformat(), "end": days[7].isoformat(), "days": 2}
    assert data["previousPeriod"] == {"start": days[4].isoformat(), "end": days[5].isoformat(), "days": 2}
    assert data["dataRange"] == {"start": days[0].isoformat(), "end": days[7].isoformat()}
    assert data["presets"] == [4, 7]
    report = get(client, org, project, f"/performance?source=gsc&start={days[6]}&end={days[7]}")
    assert data["totals"] == report["totals"] and data["previousTotals"] == report["previousTotals"]
    assert data["health"]["state"] == report["health"]["state"]
    assert asked(client, org, project, source="import")["import"]["fileName"] == "december.csv"
    # All eight days have no eight before them.
    whole = asked(client, org, project, source="gsc", start=days[0], end=days[7])
    assert whole["period"]["days"] == 8 and whole["comparison"]["reason"] == "no_earlier_days"
    assert f"{days[0]} to {days[7]}" in refused(
        client, org, project, source="gsc", start="2020-01-01", end="2020-01-31"
    )


def test_a_connected_property_without_days_says_so(client, org, project, google):  # noqa: F811
    connected_property(client, org, google, project)
    data = asked(client, org, project, source="gsc")
    assert (data["available"], data["reason"], data["source"]) == (False, "no_data", "gsc")


def test_a_keywords_change_is_measured_when_search_console_is_synced(client, org, project, google):  # noqa: F811
    synced(client, org, project, google)
    moved = keyword_change(client, org, project, "trail running shoes")
    listed = performance(client, org, project)["improving"][0]
    assert moved["source"] == "gsc" and moved["change"] == "increased"
    assert moved["difference"] == listed["difference"] and moved["difference"]["clicks"] == 40
    assert moved["recentDays"]["days"] == 2


def test_a_linked_property_without_a_sync_falls_back_to_the_imported_file(client, org, project, google):  # noqa: F811
    connected_property(client, org, google, project)
    assert performance(client, org, project)["reason"] == "no_performance"
    imported(
        client,
        org,
        project,
        "december.csv",
        DECEMBER,
        SOURCE,
        periodStart="2026-12-01",
        periodEnd="2026-12-31",
    )
    assert performance(client, org, project)["source"] == "import"


def test_keywords_sort_by_search_console_figures(client, org, project, google):  # noqa: F811
    add_keywords(
        client, org, project["id"], ["a keyword nobody searched", "old query", "trail running shoes"]
    )
    synced(client, org, project, google)
    clicks = get(client, org, project, "/keywords?sort=clicks")
    assert [k["text"] for k in clicks["items"]] == [
        "trail running shoes",
        "old query",
        "a keyword nobody searched",
    ]
    position = get(client, org, project, "/keywords?sort=position")
    assert [k["text"] for k in position["items"]][-1] == "a keyword nobody searched"
    shown = [k["searchConsole"].get("position") for k in position["items"]]
    assert shown[0] < shown[1] and shown[2] is None


def test_the_keywords_open_with_those_something_is_known_about(client, org, project):
    add_keywords(client, org, project["id"], ["a quiet keyword", "hiking boots", "trail running shoes"])
    opened = get(client, org, project, "/keywords?sort=auto&limit=2")
    assert opened["order"] == {"sort": "text", "desc": False}
    assert [k["text"] for k in opened["items"]] == ["a quiet keyword", "hiking boots"]

    volumes = "Keyword,Search volume\ntrail running shoes,5400\nhiking boots,900\n"
    imported(client, org, project, "volumes.csv", volumes, "A keyword tool export")
    # A list that was already open goes on in the order it began with.
    rest = get(client, org, project, f"/keywords?sort=auto&limit=2&cursor={opened['nextCursor']}")
    assert rest["order"] == {"sort": "text", "desc": False}
    assert [k["text"] for k in rest["items"]] == ["trail running shoes"]

    opened = get(client, org, project, "/keywords?sort=auto&limit=2")
    assert opened["order"] == {"sort": "volume", "desc": True}
    assert [k["text"] for k in opened["items"]] == ["trail running shoes", "hiking boots"]
    rest = get(client, org, project, f"/keywords?sort=auto&limit=2&cursor={opened['nextCursor']}")
    assert rest["order"] == {"sort": "volume", "desc": True}
    assert [k["text"] for k in rest["items"]] == ["a quiet keyword"]
    # An order that is asked for is kept, whichever way round.
    assert get(client, org, project, "/keywords?sort=newest")["order"] == {"sort": "newest", "desc": True}
    assert get(client, org, project, "/keywords?sort=volume&desc=false")["order"] == {
        "sort": "volume",
        "desc": False,
    }


def test_the_keywords_open_by_clicks_once_search_console_is_synced(client, org, project, google):  # noqa: F811
    add_keywords(
        client, org, project["id"], ["a keyword nobody searched", "old query", "trail running shoes"]
    )
    volumes = "Keyword,Search volume\na keyword nobody searched,5400\n"
    imported(client, org, project, "volumes.csv", volumes, "A keyword tool export")
    synced(client, org, project, google)
    opened = get(client, org, project, "/keywords?sort=auto")
    assert opened["order"] == {"sort": "clicks", "desc": True}
    assert [k["text"] for k in opened["items"]] == [
        "trail running shoes",
        "old query",
        "a keyword nobody searched",
    ]


# Next steps ---------------------------------------------------------------------------------------


def codes(client, org, project) -> list[str]:
    return [s["code"] for s in get(client, org, project, "/overview")["nextSteps"]]


def test_next_steps_start_with_keywords_and_follow_the_project(client, org, project):
    assert codes(client, org, project) == ["add_keywords"]
    add_keywords(
        client, org, project["id"], ["trail running shoes", "best trail running shoes", "hiking boots"]
    )
    steps = get(client, org, project, "/overview")["nextSteps"]
    assert [s["code"] for s in steps] == [
        "add_performance",
        "classify_intent",
        "group_keywords",
        "find_opportunities",
        "map_pages",
    ]
    assert {s["code"]: s.get("count") for s in steps}["classify_intent"] == 3

    client.post(
        search_url(org, f"/projects/{project['id']}/intent/classify"),
        json={"scope": "all"},
        headers=as_user(MEMBER),
    )
    client.post(
        search_url(org, f"/projects/{project['id']}/clustering/runs"), json={}, headers=as_user(MEMBER)
    )
    assert codes(client, org, project) == ["add_performance", "find_opportunities", "map_pages"]

    # A keyword added after the grouping is in no group yet.
    add_keywords(client, org, project["id"], ["trail shoes sale"])
    steps = {s["code"]: s for s in get(client, org, project, "/overview")["nextSteps"]}
    assert steps["regroup_keywords"]["count"] == 1 and steps["classify_intent"]["count"] == 1


def test_a_file_waiting_for_review_comes_first(client, org, project):
    add_keywords(client, org, project["id"], ["trail running shoes"])
    staged = upload(client, org, project["id"], "waiting.csv", b"Keyword\nhiking socks\n").json()
    first = get(client, org, project, "/overview")["nextSteps"][0]
    assert first == {"code": "finish_import", "importId": staged["id"], "fileName": "waiting.csv"}


def test_recent_changes_leave_out_what_changed_nothing(client, org, project):
    """A download, ideas not saved and a file not imported are in the history, not among the changes."""
    pid = project["id"]
    add_keywords(client, org, pid, ["trail running shoes", "hiking boots"])
    for path, body in (("/discoveries", {"seeds": ["trail shoes"]}), ("/lists", {"name": "Spring"})):
        done = client.post(search_url(org, f"/projects/{pid}{path}"), json=body, headers=as_user(MEMBER))
        assert done.status_code == 201, done.text
    exported = client.get(
        search_url(org, f"/projects/{pid}/exports/keywords?format=csv"), headers=as_user(MEMBER)
    )
    assert exported.status_code == 200
    staged = upload(client, org, pid, "k.csv", b"keyword\ntrail socks\n").json()
    client.post(search_url(org, f"/projects/{pid}/imports/{staged['id']}/cancel"), headers=as_user(MEMBER))
    overview = get(client, org, project, "/overview")
    assert [c["action"] for c in overview["recentChanges"]] == [
        "search.list.created",
        "search.keywords.added",
        "search.project.created",
    ]
    assert overview["recentChanges"][0]["detail"]["name"] == "Spring"
    assert overview["recentChanges"][0]["by"] == "member"
    # The full record keeps every one of them.
    assert [c["action"] for c in overview["recentActivity"]][:4] == [
        "search.import.cancelled",
        "search.import.staged",
        "search.export.created",
        "search.list.created",
    ]


def test_open_opportunities_are_a_step_and_new_data_asks_for_another_look(client, org, project):
    data = "Query,Search volume\ntrail running shoes,900\nhiking boots,700\n"
    imported(client, org, project, "volumes.csv", data, "A keyword tool export")
    assert "find_opportunities" in codes(client, org, project)
    found = client.post(
        search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER)
    )
    assert found.status_code == 201, found.text
    steps = {s["code"]: s for s in get(client, org, project, "/overview")["nextSteps"]}
    assert steps["review_opportunities"]["count"] == 2 and "find_opportunities" not in steps
    imported(
        client, org, project, "more.csv", "Query,Search volume\ntent pegs,300\n", "A keyword tool export"
    )
    again = {s["code"] for s in get(client, org, project, "/overview")["nextSteps"]}
    assert {"review_opportunities", "find_opportunities"} <= again


def test_opportunities_come_largest_first_in_words_a_newcomer_knows(client, org, project):
    text = "Keyword,Volume\ntrail shoes,90000\ntrail running shoes,500\ntrail shoe laces,1200\n"
    imported(client, org, project, "volumes.csv", text, SOURCE)
    client.post(
        search_url(org, f"/projects/{project['id']}/clustering/runs"),
        json={"threshold": 0.3},
        headers=as_user(MEMBER),
    )
    client.post(search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER))
    items = get(client, org, project, "/opportunities?status=open")["items"]
    # Those an imported search volume stands behind, by that volume, not in the order they were found.
    volumes = [
        o["evidence"]["importedSearchVolume"]["value"] for o in items if o["kind"] == "unmapped_keyword"
    ]
    assert volumes == [90000, 1200, 500]
    assert {o["kind"] for o in items} == {"unmapped_keyword", "unmapped_cluster"}
    for o in items:
        told = " ".join((o["title"], o["reason"], o["suggestedAction"], o["limitations"])).lower()
        assert "cluster" not in told, told


def test_an_imported_volume_is_told_as_what_the_file_states(client, org, project):
    """ZoiQuest has not checked the figure, so what follows from it is not a fact either."""
    imported(client, org, project, "volumes.csv", "Keyword,Volume\ntrail shoes,90000\n", SOURCE)
    client.post(search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER))
    (found,) = get(client, org, project, "/opportunities")["items"]
    assert (found["kind"], found["evidenceClass"]) == ("unmapped_keyword", "imported")
    assert found["reason"] == (
        "An imported file states a search volume of 90,000 for it. If that is right, people look for it, "
        "and none of your pages is mapped to it."
    )


def test_a_topic_search_console_does_not_list_is_not_told_as_never_seen(client, org, project, google):  # noqa: F811
    """Search Console leaves rare searches out of its lists: a missing one may still have been shown."""
    synced(client, org, project, google)
    kinds = ("small", "large", "steel", "wooden", "plastic")
    add_keywords(client, org, project["id"], [f"tent pegs {kind}" for kind in kinds])
    base = f"/projects/{project['id']}"
    client.post(search_url(org, f"{base}/clustering/runs"), json={"threshold": 0.2}, headers=as_user(MEMBER))
    groups = [g["id"] for g in get(client, org, project, "/clusters")["items"]]
    topic = client.post(
        search_url(org, f"{base}/topics"), json={"name": "Tent pegs"}, headers=as_user(MEMBER)
    )
    client.post(
        search_url(org, f"{base}/topics/{topic.json()['id']}/clusters"),
        json={"clusterIds": groups},
        headers=as_user(MEMBER),
    )
    client.post(search_url(org, f"{base}/opportunities/runs"), headers=as_user(MEMBER))
    items = get(client, org, project, "/opportunities")["items"]
    found = next(o for o in items if o["kind"] == "topic_no_visibility")
    assert found["title"] == "Your website is rarely or never seen for the topic \u201cTent pegs\u201d"
    assert found["limitations"].startswith(
        "Search Console's figures are for these exact words, over the last 28 synced days. It leaves rare "
        "searches out of its lists."
    )
    assert found["limitations"].endswith(" A search it does not list may still have been shown.")


def test_a_connection_that_stopped_working_comes_before_everything_else(client, org, project, google):  # noqa: F811
    synced(client, org, project, google)
    add_keywords(client, org, project["id"], ["trail running shoes"])
    assert "add_performance" not in codes(client, org, project)
    google.state.token_error = "invalid_grant"
    google.state.access_token_lasts = 0
    end = gsc.last_complete_day(now())
    assert end  # the sync below asks for a new token, which Google now refuses
    property_id = get(client, org, project, "/overview")["searchConsole"]["linkedProperty"]["id"]
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    from tests.test_search_gsc import run_worker

    run_worker()
    first = get(client, org, project, "/overview")["nextSteps"][0]
    assert first["code"] == "reconnect_search_console"
