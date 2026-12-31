"""Brand and query segments.

Three kinds of test, kept apart:
- Matching: the whole-word rule (segments-v1) on its own, and the filters, which keep the rows of the
  texts it finds and must agree with it on every text.
- Imported files: synthetic CSV files imported through the API, split into segments.
- Search Console: synced from a MOCK of Google's endpoints (tests.support.search.FakeGoogle) on
  127.0.0.1, with synthetic data. These tests verify ZoiQuest's side only; they do not show that
  Google's live service works with ZoiQuest, which needs a real OAuth client.
"""

import csv
import io

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select

from app.main import create_app
from app.models import AuditEvent
from app.search import segments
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
    upload,
)
from tests.test_search_gsc import connected_property, run_worker

# Matching ------------------------------------------------------------------------------------------


def brand(*terms: str) -> segments.Segment:
    return segments.brand_segments(list(terms))[0]


def custom(name: str, terms: list[str], exclude: list[str] | None = None) -> segments.Segment:
    return segments.custom_segment(
        {"id": "s000000000001", "name": name, "terms": terms, "exclude": exclude or []}
    )


def matched(segment: segments.Segment, text: str) -> segments.Match:
    return segments.match(segment, segments.normalize(text))


def test_a_brand_term_matches_whole_words_only():
    acme = brand("acme")
    assert matched(acme, "acme trail shoes").term == "acme"
    assert not matched(acme, "trail shoes").inside
    assert not matched(acme, "acmeshoes").inside
    assert not matched(acme, "acme's shoes").inside  # inner punctuation counts: add "acme's" as a term
    assert matched(acme, "Shoes by ACME").inside  # case is ignored


@pytest.mark.parametrize(
    ("text", "inside"),
    [
        ("acme, trail shoes", True),  # punctuation at the end of a word is ignored
        ("(acme) shoes", True),
        ("“acme” shoes", True),  # curly quotes are made straight, then ignored at the ends
        ("acme / shoes", True),
        ("acme-shoes", False),  # a hyphen inside a word keeps it one word
        ("acme.com", False),
        ("acmé shoes", False),  # accents count
    ],
)
def test_punctuation_and_accents(text, inside):
    assert matched(brand("acme"), text).inside is inside


def test_accented_terms_match_only_the_accented_word():
    cafe = custom("Cafés", ["café"])
    assert matched(cafe, "café paris").inside
    assert not matched(cafe, "cafe paris").inside


def test_a_term_of_several_words_matches_them_in_order_and_next_to_each_other():
    running = custom("Trail running", ["trail running"])
    assert matched(running, "best trail running shoes").term == "trail running"
    assert not matched(running, "running trail shoes").inside
    assert not matched(running, "trail shoes for running").inside


def test_an_exclusion_takes_a_query_out_and_says_which():
    running = custom("Running", ["running"], exclude=["running shorts"])
    assert matched(running, "running shoes").inside
    found = matched(running, "running shorts sale")
    assert not found.inside and found.term == "running" and found.excluded_by == "running shorts"


def test_non_brand_is_every_query_without_a_brand_term():
    _, non_brand = segments.brand_segments(["acme", "acme co"])
    assert matched(non_brand, "trail shoes").inside
    assert not matched(non_brand, "acme trail shoes").inside
    assert matched(non_brand, "acmeshoes").inside


def test_no_brand_terms_no_brand_split():
    assert segments.brand_segments([]) == []
    assert segments.brand_segments(["  ", "!!"]) == []  # a term without a word is no term


def test_the_matcher_finds_the_same_segments_as_matching_one_by_one():
    every = [
        *segments.brand_segments(["acme", "acme co"]),
        custom("Running", ["running", "trail running"], exclude=["running shorts"]),
        custom("Cafés", ["café"]),
    ]
    matcher = segments.Matcher(every)
    for text in TRICKY:
        normalized = segments.normalize(text)
        expected = [i for i, s in enumerate(every) if segments.match(s, normalized).inside]
        assert matcher.inside(normalized) == expected, text


def test_a_query_in_a_segment_holds_one_of_its_probe_words_as_text():
    """Filters and totals ask the database only for the texts that hold one of a segment's probe
    words: a query's words are pieces of its text, so a query without one cannot be in the segment."""
    every = [
        *segments.brand_segments(["acme", "acme co"]),
        custom("Running", ["trail running", "running"], exclude=["running shorts"]),
        custom("Odd", ["c++", "node.js", "100%", "acme_shoes", "acme%"]),
        custom("Cafés", ["café"]),
    ]
    assert segments.probe_words(every[:1]) == ["acme"]  # "acme co" by its longest word; each word once
    assert segments.probe_words([every[2]]) == ["running"]  # exclusions are not looked for
    for text in TRICKY:
        normalized = segments.normalize(text)
        for segment in every:
            # A brand or own segment's queries, and the brand queries that non-brand leaves out.
            looked_for = segments.match(segment, normalized).inside != (segment.kind == segments.NON_BRAND)
            if looked_for:
                assert any(w in normalized for w in segments.probe_words([segment])), (text, segment.name)


TRICKY = [
    "acme trail shoes",
    "trail shoes",
    "acmeshoes",
    "acme's shoes",
    "acme, trail shoes",
    "(acme) shoes",
    "acme / shoes",
    "acme-shoes",
    "acme.com",
    "acmé shoes",
    "acme co shoes",
    "café paris",
    "cafe paris",
    "best trail running shoes",
    "running trail shoes",
    "running shorts sale",
    "running shoes",
    "trail running",
    "a b c",
    "c++ tutorial",
    "node.js acme",
    'acme" shoes',
    "100% acme",
    "acme_shoes",
    "acme%",
    "x acme \\ y",
]


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_search_settings.cache_clear()
    yield
    get_search_settings.cache_clear()


@pytest.fixture(params=["pre-filtered", "every text read"])
def prefilter(request, monkeypatch):
    """Filters and totals by segment, with the database narrowing the texts to those holding a probe
    word, and with every text read and matched (as when a project's segments have too many words)."""
    if request.param == "every text read":
        monkeypatch.setattr(segments, "PREFILTER_WORDS", 0)
    else:
        assert segments.PREFILTER_WORDS >= segments.MAX_TERMS  # one segment's words are always looked for
    return request.param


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
    return new_project(client, org, brandTerms=["acme"])


def segment_url(org, project, rest=""):
    return search_url(org, f"/projects/{project['id']}/segments{rest}")


def create(client, org, project, user=MEMBER, **body):
    return client.post(segment_url(org, project), json=body, headers=as_user(user))


def keyword_texts(client, org, project, query: str = "") -> list[str]:
    response = client.get(
        search_url(org, f"/projects/{project['id']}/keywords?limit=200{query}"), headers=as_user(MEMBER)
    )
    assert response.status_code == 200, response.text
    return sorted(k["text"] for k in response.json()["items"])


def test_the_filter_keeps_exactly_the_texts_the_rule_finds(client, org, project, prefilter):
    add_keywords(client, org, project["id"], TRICKY)
    made = [
        create(
            client,
            org,
            project,
            name="Running",
            terms=["running", "trail running"],
            exclude=["running shorts"],
        ),
        create(client, org, project, name="Odd", terms=["c++", "node.js", "100%", "acme_shoes", "acme%"]),
        create(client, org, project, name="Cafés", terms=["café"]),
    ]
    assert all(r.status_code == 201 for r in made), [r.text for r in made]
    listed = client.get(segment_url(org, project), headers=as_user(MEMBER)).json()
    every = client.get(
        search_url(org, f"/projects/{project['id']}/keywords?limit=200"), headers=as_user(MEMBER)
    ).json()["items"]
    assert len(listed["segments"]) == 5
    for definition in listed["segments"]:
        segment = segments.from_definition(definition)
        expected = sorted(k["text"] for k in every if segments.match(segment, k["normalized"]).inside)
        assert expected, definition["name"]  # every segment holds some of the texts
        assert keyword_texts(client, org, project, f"&segment={definition['id']}") == expected
        assert definition["keywords"] == len(expected), definition["name"]


def test_a_keyword_filter_by_brand_needs_brand_terms(client, org):
    project = new_project(client, org, "No brand project")
    add_keywords(client, org, project["id"], ["acme trail shoes"])
    url = search_url(org, f"/projects/{project['id']}/keywords?segment=brand")
    refused = client.get(url, headers=as_user(MEMBER))
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "unknown_segment"
    assert refused.json()["error"]["message"] == (
        "No brand names are set, so searches are not split into brand and non-brand. "
        "Add your brand names in Settings."
    )
    unknown = client.get(url.replace("segment=brand", "segment=s0123456789ab"), headers=as_user(MEMBER))
    assert unknown.status_code == 422 and unknown.json()["error"]["code"] == "unknown_segment"
    odd = client.get(url.replace("segment=brand", "segment=anything"), headers=as_user(MEMBER))
    assert odd.status_code == 422


def test_a_keywords_page_names_its_segments_and_the_term_that_matched(client, org, project):
    create(client, org, project, name="Running", terms=["running"], exclude=["running shorts"])
    ids = add_keywords(client, org, project["id"], ["acme running shorts"])["keywordIds"]
    detail = client.get(
        search_url(org, f"/projects/{project['id']}/keywords/{ids[0]}"), headers=as_user(MEMBER)
    ).json()
    found = {s["name"]: s for s in detail["segments"]}
    assert found["Brand"] == found["Brand"] | {"inside": True, "term": "acme", "excludedBy": None}
    assert found["Non-brand"]["inside"] is False
    assert found["Running"] | {} == found["Running"] | {
        "inside": False,
        "term": "running",
        "excludedBy": "running shorts",
    }


# Definitions ----------------------------------------------------------------------------------------


def test_segments_are_created_changed_and_deleted_by_members_and_recorded(client, org, project, db):
    made = create(
        client, org, project, name=" Trail  running ", terms=["trail running", " Trail Running "], exclude=[]
    )
    assert made.status_code == 201, made.text
    segment = made.json()
    assert segment["name"] == "Trail running" and segment["terms"] == ["trail running"]  # same words once
    changed = client.post(
        segment_url(org, project, f"/{segment['id']}"),
        json={"terms": ["trail running", "fell running"], "exclude": ["running shorts"]},
        headers=as_user(MEMBER),
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["exclude"] == ["running shorts"]
    listed = client.get(segment_url(org, project), headers=as_user(MEMBER)).json()
    assert [s["kind"] for s in listed["segments"]] == ["brand", "non_brand", "custom"]
    assert listed["matching"] == "segments-v1" and listed["rules"]
    deleted = client.delete(segment_url(org, project, f"/{segment['id']}"), headers=as_user(MEMBER))
    assert deleted.status_code == 204
    actions = [
        e.action
        for e in db.scalars(
            select(AuditEvent)
            .where(AuditEvent.action.like("search.segment.%"))
            .order_by(AuditEvent.created_at)
        )
    ]
    assert actions == ["search.segment.created", "search.segment.updated", "search.segment.deleted"]
    history = client.get(
        search_url(org, f"/projects/{project['id']}/history?area=segments"), headers=as_user(MEMBER)
    ).json()
    assert len(history["items"]) == 3


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"name": "Brand", "terms": ["x"]}, 422, "invalid_request"),  # the brand segments' names are taken
        ({"name": "Non-brand", "terms": ["x"]}, 422, "invalid_request"),
        ({"name": "Empty", "terms": []}, 422, "invalid_request"),
        ({"name": "No words", "terms": ["!!", "  "]}, 422, "invalid_request"),
        ({"name": "Long", "terms": ["x" * 101]}, 422, "invalid_request"),
        ({"name": "Many", "terms": [f"term {n}" for n in range(51)]}, 422, "invalid_request"),
        (
            {"name": "Many out", "terms": ["x"], "exclude": [f"term {n}" for n in range(51)]},
            422,
            "invalid_request",
        ),
        ({"name": "Both", "terms": ["running"], "exclude": ["Running"]}, 422, "invalid_request"),
        ({"name": "x" * 61, "terms": ["x"]}, 422, "invalid_request"),
        ({"name": "  ", "terms": ["x"]}, 422, "invalid_request"),
    ],
)
def test_a_definition_out_of_bounds_is_refused(client, org, project, body, status, code):
    response = create(client, org, project, **body)
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def test_a_word_in_both_lists_is_refused_with_what_to_do(client, org, project):
    both = "“Running” is in both lists, the words to contain and the words to leave out. Keep it in one."
    made = create(client, org, project, name="Both", terms=["running"], exclude=["Running"])
    assert [d["problem"] for d in made.json()["error"]["details"]] == [f"Value error, {both}"]
    # One list alone is changed: it is checked against the saved other one.
    saved = create(client, org, project, name="Shoes", terms=["running"], exclude=[]).json()
    changed = client.post(
        segment_url(org, project, f"/{saved['id']}"), json={"exclude": ["Running"]}, headers=as_user(MEMBER)
    )
    assert changed.status_code == 422 and changed.json()["error"]["message"] == both


def test_ten_segments_at_most_and_names_unique(client, org, project):
    for n in range(10):
        assert create(client, org, project, name=f"Segment {n}", terms=[f"word{n}"]).status_code == 201
    eleventh = create(client, org, project, name="Segment 10", terms=["word10"])
    assert eleventh.status_code == 409 and eleventh.json()["error"]["code"] == "segment_limit"
    first = client.get(segment_url(org, project), headers=as_user(MEMBER)).json()["segments"][2]
    assert first["name"] == "Segment 0"
    client.delete(segment_url(org, project, f"/{first['id']}"), headers=as_user(MEMBER))
    again = create(client, org, project, name="segment 1", terms=["other"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "name_taken"
    renamed = client.post(
        segment_url(org, project, f"/{first['id']}"), json={"name": "Segment 2"}, headers=as_user(MEMBER)
    )
    assert renamed.status_code == 404  # deleted


def test_another_organization_reaches_no_segment(client, org, project):
    made = create(client, org, project, name="Running", terms=["running"]).json()
    for response in (
        client.get(segment_url(org, project), headers=as_user(OUTSIDER)),
        client.post(segment_url(org, project), json={"name": "X", "terms": ["x"]}, headers=as_user(OUTSIDER)),
        client.post(
            segment_url(org, project, f"/{made['id']}"), json={"name": "Y"}, headers=as_user(OUTSIDER)
        ),
        client.delete(segment_url(org, project, f"/{made['id']}"), headers=as_user(OUTSIDER)),
        client.get(
            search_url(org, f"/projects/{project['id']}/performance/segments?source=import"),
            headers=as_user(OUTSIDER),
        ),
    ):
        assert response.status_code == 404, response.text
    missing = client.post(
        segment_url(org, project, "/s000000000000"), json={"name": "Y"}, headers=as_user(MEMBER)
    )
    assert missing.status_code == 404


# Performance by segment: imported files ----------------------------------------------------------

FILE = (
    "Query,Clicks,Impressions,Position\n"
    "acme trail shoes,20,200,1.5\n"
    "acme,50,300,1.1\n"
    "trail running shoes,12,400,4.2\n"
    "acmeshoes outlet,1,50,9\n"
    "running shorts sale,2,100,7\n"
)


def imported(client, org, project, name: str, data: str, **period) -> str:
    staged = upload(client, org, project["id"], name, data.encode("utf-8")).json()
    body = {"columnMapping": staged["suggestedMapping"], "declaredSource": "A keyword tool export"} | period
    response = client.post(
        search_url(org, f"/projects/{project['id']}/imports/{staged['id']}/commit"),
        json=body,
        headers=as_user(MEMBER),
    )
    assert response.status_code == 200, response.text
    return staged["id"]


def by_segment(client, org, project, **params) -> dict:
    query = "&".join(f"{k}={v}" for k, v in params.items())
    response = client.get(
        search_url(org, f"/projects/{project['id']}/performance/segments?{query}"), headers=as_user(MEMBER)
    )
    assert response.status_code == 200, response.text
    return response.json()


def sums(rows: list[tuple[int, int, float]]) -> dict:
    clicks = sum(c for c, _, _ in rows)
    impressions = sum(i for _, i, _ in rows)
    return {
        "clicks": clicks,
        "impressions": impressions,
        "ctr": round(clicks / impressions, 5),
        "position": round(sum(p * i for _, i, p in rows) / impressions, 2),
    }


def _figures(entry: dict) -> dict:
    f = entry["figures"]
    return {k: f[k] for k in ("clicks", "impressions", "ctr", "position")}


def test_an_imported_files_segments_add_up_to_its_rows(client, org, project, prefilter):
    imported(client, org, project, "tool.csv", FILE, periodStart="2026-11-01", periodEnd="2026-11-30")
    create(client, org, project, name="Running", terms=["running"], exclude=["running shorts"])
    create(client, org, project, name="Hiking", terms=["hiking"])
    data = by_segment(client, org, project, source="import")
    assert data["available"] and data["matching"] == "segments-v1"
    found = {s["name"]: s for s in data["segments"]}
    brand_rows = [(20, 200, 1.5), (50, 300, 1.1)]
    other_rows = [(12, 400, 4.2), (1, 50, 9.0), (2, 100, 7.0)]
    assert found["Brand"]["queries"] == 2 and _figures(found["Brand"]) == sums(brand_rows)
    assert found["Non-brand"]["queries"] == 3 and _figures(found["Non-brand"]) == sums(other_rows)
    assert _figures(found["Running"]) == sums([(12, 400, 4.2)])
    # A segment with no matching query says so: no figures, never zero.
    assert found["Hiking"]["queries"] == 0 and found["Hiking"]["figures"] is None
    assert _figures(data["listed"]) == sums(brand_rows + other_rows)  # brand and non-brand add up
    assert data["unlisted"] is None  # a file's totals are its rows
    assert any("today's definitions" in n for n in data["notes"])


def test_a_segment_figure_is_given_only_when_every_row_states_it(client, org, project):
    half = FILE + "acme boots,4,,3\n"  # states no impressions
    imported(client, org, project, "tool.csv", half, periodStart="2026-11-01", periodEnd="2026-11-30")
    found = {s["name"]: s for s in by_segment(client, org, project, source="import")["segments"]}
    brand_figures = found["Brand"]["figures"]
    assert brand_figures["clicks"] == 74 and brand_figures["impressions"] is None
    assert brand_figures["ctr"] is None and brand_figures["position"] is None
    assert _figures(found["Non-brand"])["impressions"] == 550  # untouched


def test_the_query_table_can_be_filtered_by_segment_and_only_by_query(client, org, project):
    imported(client, org, project, "tool.csv", FILE, periodStart="2026-11-01", periodEnd="2026-11-30")
    url = search_url(org, f"/projects/{project['id']}/performance?source=import&grouping=query")
    branded = client.get(f"{url}&segment=brand&sort=key&descending=false", headers=as_user(MEMBER)).json()
    assert [r["key"] for r in branded["rows"]] == ["acme", "acme trail shoes"]
    assert branded["totals"]["clicks"] == 85  # the property's totals are unchanged
    assert branded["segment"]["id"] == "brand"
    by_page = client.get(
        url.replace("grouping=query", "grouping=page") + "&segment=brand", headers=as_user(MEMBER)
    )
    assert by_page.status_code == 422


def test_the_query_table_of_non_brand_holds_every_query_without_a_brand_term(client, org, project, prefilter):
    imported(client, org, project, "tool.csv", FILE, periodStart="2026-11-01", periodEnd="2026-11-30")
    url = search_url(org, f"/projects/{project['id']}/performance?source=import&grouping=query")
    other = client.get(f"{url}&segment=non_brand&sort=key&descending=false", headers=as_user(MEMBER)).json()
    assert [r["key"] for r in other["rows"]] == [
        "acmeshoes outlet",
        "running shorts sale",
        "trail running shoes",
    ]
    assert other["totalRows"] == 3
    assert [r["clicks"] for r in other["rows"]] == [1, 2, 12]


def test_without_brand_terms_there_is_no_brand_split_and_the_page_says_how_to_add_terms(client, org):
    project = new_project(client, org, "No brand project")
    imported(client, org, project, "tool.csv", FILE, periodStart="2026-11-01", periodEnd="2026-11-30")
    data = by_segment(client, org, project, source="import")
    assert data["brandTermsSet"] is False
    assert [s["kind"] for s in data["segments"]] == []
    assert (
        "No brand names are set, so searches are not split into brand and non-brand. "
        "Add your brand names in Settings."
    ) in data["notes"]


# Search Console (MOCK) ---------------------------------------------------------------------------

BRANDED = {
    "acme trail shoes": (20, 200, 1.5),
    "acme": (50, 300, 1.1),
    "trail running shoes": (12, 400, 4.2),
    "acmeshoes outlet": (1, 50, 9.0),
}


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle().start()
    for name, value in fake.env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ZQ_SEARCH_TOKEN_KEYS", Fernet.generate_key().decode())
    monkeypatch.setenv("ZQ_SEARCH_GSC_INITIAL_DAYS", "2")
    get_search_settings.cache_clear()
    yield fake
    fake.stop()


def synced(client, org, project, google, queries: dict) -> str:
    google.state.queries = queries
    property_id = connected_property(client, org, google, project)
    queued = client.post(
        search_url(org, f"/gsc/properties/{property_id}/sync"), json={}, headers=as_user(ADMIN)
    )
    assert queued.status_code == 201, queued.text
    run_worker()
    return property_id


def test_search_console_segments_add_up_and_the_unlisted_queries_are_their_own_line(
    client, org, project, google, prefilter
):
    synced(client, org, project, google, BRANDED)
    data = by_segment(client, org, project, source="gsc")
    found = {s["name"]: s for s in data["segments"]}
    days = 2

    def twice(rows):
        return [(c * days, i * days, p) for c, i, p in rows]

    assert _figures(found["Brand"]) == sums(twice([BRANDED["acme trail shoes"], BRANDED["acme"]]))
    assert _figures(found["Non-brand"]) == sums(
        twice([BRANDED["trail running shoes"], BRANDED["acmeshoes outlet"]])
    )
    listed = sum(c for c, _, _ in BRANDED.values()) * days, sum(i for _, i, _ in BRANDED.values()) * days
    assert (data["listed"]["figures"]["clicks"], data["listed"]["figures"]["impressions"]) == listed
    # The mock's totals are its listed queries plus 3 clicks and 120 impressions a day it does not list.
    assert data["totals"]["clicks"] == listed[0] + 3 * days
    assert data["unlisted"]["figures"]["clicks"] == 3 * days
    assert data["unlisted"]["figures"]["impressions"] == 120 * days
    assert data["unlisted"]["figures"]["position"] is None  # cannot be worked out from the totals


def test_the_overview_shows_the_brand_share_of_listed_clicks(client, org, project, google):
    synced(client, org, project, google, BRANDED)
    overview = client.get(
        search_url(org, f"/projects/{project['id']}/overview"), headers=as_user(MEMBER)
    ).json()
    share = overview["searchConsole"]["brandShare"]
    assert share["brandClicks"] == 140 and share["listedClicks"] == 166
    assert share["share"] == round(140 / 166, 4)


def test_the_overview_gives_no_brand_share_without_brand_terms(client, org, google):
    project = new_project(client, org, "No brand project")
    synced(client, org, project, google, BRANDED)
    overview = client.get(
        search_url(org, f"/projects/{project['id']}/overview"), headers=as_user(MEMBER)
    ).json()
    assert overview["searchConsole"]["brandShare"] is None


# Period comparison of one segment ---------------------------------------------------------------

NOVEMBER = (
    "Query,Clicks,Impressions,Position\n"
    "acme trail shoes,20,200,2\n"
    "trail running shoes,40,1600,5\n"
    "acme outlet,5,100,3\n"
)
DECEMBER = (
    "Query,Clicks,Impressions,Position\n"
    "acme trail shoes,30,300,2\n"
    "trail running shoes,80,2000,4\n"
    "acme sale,10,100,1\n"
)


def test_a_compared_segment_matches_comparing_its_rows_by_hand(client, org, project, prefilter):
    base = imported(
        client, org, project, "november.csv", NOVEMBER, periodStart="2026-11-01", periodEnd="2026-11-30"
    )
    target = imported(
        client, org, project, "december.csv", DECEMBER, periodStart="2026-12-01", periodEnd="2026-12-31"
    )
    params = f"source=import&grouping=query&base={base}&target={target}&segment=brand&minImpressions=0"
    url = f"/projects/{project['id']}/performance/comparison"
    response = client.get(search_url(org, f"{url}?{params}"), headers=as_user(MEMBER))
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["segment"]["id"] == "brand"
    assert (summary["base"]["totals"]["clicks"], summary["target"]["totals"]["clicks"]) == (25, 40)
    assert (summary["base"]["totals"]["impressions"], summary["target"]["totals"]["impressions"]) == (
        300,
        400,
    )
    assert summary["difference"]["clicks"] == 15
    assert any("today's definitions" in c for c in summary["cautions"])
    rows = client.get(
        search_url(org, f"{url}/rows?{params}&metric=clicks&sort=key"), headers=as_user(MEMBER)
    ).json()
    assert [(r["label"], r["change"]) for r in rows["items"]] == [
        ("acme outlet", "disappeared"),
        ("acme sale", "appeared"),
        ("acme trail shoes", "increased"),
    ]
    by_page = client.get(
        search_url(org, f"{url}?{params.replace('grouping=query', 'grouping=page')}"), headers=as_user(MEMBER)
    )
    assert by_page.status_code == 422


def test_a_compared_non_brand_segment_holds_the_queries_without_a_brand_term(client, org, project, prefilter):
    base = imported(
        client, org, project, "november.csv", NOVEMBER, periodStart="2026-11-01", periodEnd="2026-11-30"
    )
    target = imported(
        client, org, project, "december.csv", DECEMBER, periodStart="2026-12-01", periodEnd="2026-12-31"
    )
    params = f"source=import&grouping=query&base={base}&target={target}&segment=non_brand&minImpressions=0"
    url = f"/projects/{project['id']}/performance/comparison"
    summary = client.get(search_url(org, f"{url}?{params}"), headers=as_user(MEMBER)).json()
    assert (summary["base"]["totals"]["clicks"], summary["target"]["totals"]["clicks"]) == (40, 80)
    assert summary["difference"]["clicks"] == 40
    rows = client.get(
        search_url(org, f"{url}/rows?{params}&metric=clicks&sort=key"), headers=as_user(MEMBER)
    ).json()
    assert [(r["label"], r["change"]) for r in rows["items"]] == [("trail running shoes", "increased")]


# Low CTR: brand and non-brand baselines (MOCK) ---------------------------------------------------


def ctr_queries() -> dict:
    queries = {f"acme store {n}": (40, 100, 2.0) for n in range(12)}  # brand: CTR 40%
    queries |= {f"trail shoe {n}": (10, 100, 2.0) for n in range(10)}  # non-brand: CTR 10%
    queries["trail shoes deal"] = (6, 100, 2.0)  # non-brand, CTR 6%: low only against brand queries
    queries["acme outlet"] = (10, 100, 2.0)  # brand, CTR 10%: low against brand queries
    queries |= {f"hiking boot {n}": (5, 100, 6.0) for n in range(3)}  # too few at positions 4-10
    return queries


def low_ctr(client, org, project) -> tuple[dict, list[dict]]:
    run = client.post(
        search_url(org, f"/projects/{project['id']}/opportunities/runs"), headers=as_user(MEMBER)
    )
    assert run.status_code == 201, run.text
    found = client.get(
        search_url(org, f"/projects/{project['id']}/opportunities?kind=low_ctr&limit=50"),
        headers=as_user(MEMBER),
    ).json()["items"]
    return run.json(), found


def test_low_ctr_compares_brand_and_non_brand_queries_with_their_own(client, org, project, google):
    synced(client, org, project, google, ctr_queries())
    add_keywords(client, org, project["id"], ["trail shoes deal", "acme outlet", "hiking boot 0"])
    run, found = low_ctr(client, org, project)
    flagged = {o["subject"]["keyword"]: o for o in found}
    # Against all queries the median (25%) is raised by brand queries and "trail shoes deal" (6%) would be
    # flagged; against the non-brand median (10%) it is not.
    assert "trail shoes deal" not in flagged
    outlet = flagged["acme outlet"]
    assert outlet["evidence"]["baseline"] == "brand" and outlet["evidence"]["bandQueries"] == 13
    assert outlet["reason"] == (
        "Of the times it was shown, 10.0% led to a click (its CTR). That is under half the median, 40.0%, "
        "of your 13 brand searches at positions 1-3."
    )
    skipped = [s["reason"] for s in run["skipped"] if "low_ctr" in s["rules"]]
    assert skipped == [
        "3 non-brand searches at positions 4-10 have at least 100 impressions. It takes 10 to say what is "
        "usual there, so keywords among them are not judged."
    ]


def test_without_brand_terms_low_ctr_says_its_baseline_is_every_query(client, org, google):
    project = new_project(client, org, "No brand project")
    synced(client, org, project, google, ctr_queries())
    add_keywords(client, org, project["id"], ["acme outlet"])
    _, found = low_ctr(client, org, project)
    outlet = next(o for o in found if o["subject"]["keyword"] == "acme outlet")
    assert outlet["evidence"]["baseline"] == "all"
    assert outlet["limitations"].endswith(
        " No brand names are set, so searches with and without your brand's name are compared together, "
        "although people looking for a brand usually click more often. Add your brand names in Settings."
    )


# Exports ------------------------------------------------------------------------------------------


def test_exports_name_each_rows_segments_and_define_them(client, org, project):
    imported(client, org, project, "tool.csv", FILE, periodStart="2026-11-01", periodEnd="2026-11-30")
    create(client, org, project, name="Running", terms=["running"], exclude=["running shorts"])
    add_keywords(client, org, project["id"], ["acme trail shoes", "trail running shoes"])
    url = search_url(
        org,
        f"/projects/{project['id']}/exports/performance?source=import&format=csv&sort=key&descending=false",
    )
    rows = list(csv.reader(io.StringIO(client.get(url, headers=as_user(MEMBER)).content.decode("utf-8-sig"))))
    column = rows[0].index("Segments")
    assert {r[0]: r[column] for r in rows[1:]}["trail running shoes"] == "Non-brand; Running"
    book = load_workbook(
        io.BytesIO(client.get(url.replace("format=csv", "format=xlsx"), headers=as_user(MEMBER)).content)
    )
    about = {r[0]: r[1] for r in book["About"].iter_rows(min_row=2, values_only=True)}
    assert "acme" in about["Segment: Brand"] and "running shorts" in about["Segment: Running"]
    assert "whole words" in about["Segment matching"]
    keywords = client.get(
        search_url(org, f"/projects/{project['id']}/exports/keywords?format=csv"), headers=as_user(MEMBER)
    )
    sheet = list(csv.reader(io.StringIO(keywords.content.decode("utf-8-sig"))))
    column = sheet[0].index("Segments")
    # The imported file's queries were added as keywords too.
    assert {r[0]: r[column] for r in sheet[1:]} == {
        "acme": "Brand",
        "acme trail shoes": "Brand",
        "acmeshoes outlet": "Non-brand",
        "running shorts sale": "Non-brand",
        "trail running shoes": "Non-brand; Running",
    }


def test_a_segment_filtered_keyword_export_holds_only_that_segment(client, org, project):
    add_keywords(client, org, project["id"], ["acme trail shoes", "trail running shoes"])
    keywords = client.get(
        search_url(org, f"/projects/{project['id']}/exports/keywords?format=csv&segment=non_brand"),
        headers=as_user(MEMBER),
    )
    assert keywords.status_code == 200, keywords.text
    sheet = list(csv.reader(io.StringIO(keywords.content.decode("utf-8-sig"))))
    assert [r[0] for r in sheet[1:]] == ["trail running shoes"]


# Migration ----------------------------------------------------------------------------------------


def test_the_segments_migration_goes_down_and_up_on_the_test_database(client, org, project, db):
    from alembic import command
    from sqlalchemy import inspect

    from app.db.session import get_engine
    from tests.test_crawl_storage import alembic_config

    create(client, org, project, name="Running", terms=["running"])
    db.close()
    config = alembic_config()
    # From the latest version, going down is refused while a project exists, and nothing changes.
    with pytest.raises(RuntimeError, match="1 research project"):
        command.downgrade(config, "c5_0001")
    kept = client.get(segment_url(org, project), headers=as_user(MEMBER)).json()
    assert "Running" in [s["name"] for s in kept["segments"]]
    assert client.get("/health/ready").json()["migration"] == "0017"
    try:
        # The step for segments itself, with the project still there. Going down, 0016 only refuses and
        # changes nothing, so marking it as not applied is that same step without its refusal.
        command.downgrade(config, "0016")
        command.stamp(config, ["0015", "c5_0003"], purge=True)
        command.downgrade(config, "c5_0001")
        columns = {c["name"] for c in inspect(get_engine()).get_columns("search_projects")}
        assert "segments" not in columns and "brand_terms" in columns
    finally:
        command.upgrade(config, "head")
    columns = {c["name"]: c for c in inspect(get_engine()).get_columns("search_projects")}
    assert "segments" in columns and columns["segments"]["nullable"] is False
    again = client.get(segment_url(org, project), headers=as_user(MEMBER)).json()
    assert [s["kind"] for s in again["segments"]] == ["brand", "non_brand"]  # brand terms kept; segments gone
