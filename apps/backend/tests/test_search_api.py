"""The Search Intelligence API end to end against the test database: projects, keywords, lists,
discovery, intent, clustering, topics, page mapping, opportunities, exports, history, permissions
and tenant isolation. All keywords and addresses are synthetic test data."""

import csv
import io

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import event, select

from app.db.session import get_engine
from app.main import create_app
from app.models import AuditEvent, SearchKeyword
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

SHOE_KEYWORDS = [
    "trail running shoes",
    "best trail running shoes",
    "trail running shoes for women",
    "waterproof trail running shoes",
    "how to clean trail running shoes",
    "chocolate cake recipe",
    "easy chocolate cake recipe",
    "chocolate cake recipe without eggs",
    "buy hiking boots",
    "hiking boots sale",
]


@pytest.fixture
def client(db) -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def orgs(db):
    _, org = make_identity(db, ADMIN, "Fernway test organization")
    make_identity(db, MEMBER, org=org, role="member")
    _, outsider_org = make_identity(db, OUTSIDER, "Another test organization")
    return org, outsider_org


@pytest.fixture
def org(orgs):
    return orgs[0]


@pytest.fixture
def outsider_org(orgs):
    return orgs[1]


@pytest.fixture
def project(client, org) -> dict:
    return new_project(client, org)


def url(org, project, path=""):
    return search_url(org, f"/projects/{project['id']}{path}")


# Projects ---------------------------------------------------------------------------------------


def test_project_lifecycle_and_validation(client, org):
    created = new_project(client, org, brandTerms=["TrailCo", "trailco"], siteUrl="https://trail.example/")
    assert created["brandTerms"] == ["TrailCo"]
    assert created["siteUrlChecked"] is False  # a typed address is never presented as checked
    listed = client.get(search_url(org, "/projects"), headers=as_user(MEMBER)).json()["items"]
    assert [p["name"] for p in listed] == ["Trail shoes test project"]

    again = client.post(
        search_url(org, "/projects"),
        json={"name": "trail shoes test project", "language": "en"},
        headers=as_user(ADMIN),
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "name_taken"
    bad = client.post(
        search_url(org, "/projects"), json={"name": "X", "language": "english"}, headers=as_user(ADMIN)
    )
    assert bad.status_code == 422
    unsafe = client.post(
        search_url(org, "/projects"),
        json={"name": "Y", "language": "en", "siteUrl": "https://u:p@x.example"},
        headers=as_user(ADMIN),
    )
    assert unsafe.status_code == 422

    updated = client.post(
        search_url(org, f"/projects/{created['id']}"),
        json={"category": "Footwear", "clear": ["country"]},
        headers=as_user(MEMBER),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["category"] == "Footwear" and updated.json()["country"] is None


def test_only_admins_delete_projects_and_only_with_the_name(client, org, project):
    path = url(org, project, "/delete")
    assert (
        client.post(path, json={"confirmName": project["name"]}, headers=as_user(MEMBER)).status_code == 403
    )
    wrong = client.post(path, json={"confirmName": "something else"}, headers=as_user(ADMIN))
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "confirmation_mismatch"
    assert client.post(path, json={"confirmName": project["name"]}, headers=as_user(ADMIN)).status_code == 204
    assert client.get(url(org, project), headers=as_user(ADMIN)).status_code == 404


def test_other_organizations_see_nothing(client, org, outsider_org, project):
    add_keywords(client, org, project["id"], ["trail running shoes"])
    for path in (
        "",
        "/overview",
        "/keywords",
        "/lists",
        "/clusters",
        "/topics",
        "/opportunities",
        "/history",
    ):
        response = client.get(url(org, project, path), headers=as_user(OUTSIDER))
        assert response.status_code == 404, path
        assert response.json()["error"]["message"] == "Not found."
    # Through the outsider's own organization, the project does not exist either.
    other = search_url(outsider_org, f"/projects/{project['id']}")
    assert client.get(other, headers=as_user(OUTSIDER)).status_code == 404
    assert client.get(url(org, project), headers={}).status_code == 401


# Keywords and lists ----------------------------------------------------------------------------


def test_keywords_are_normalized_deduplicated_and_never_given_invented_metrics(client, org, project):
    result = add_keywords(
        client, org, project["id"], ["Trail Running Shoes", "trail running shoes ", "\u0007bad", "x" * 301]
    )
    assert result["added"] == 1 and result["existing"] == 0
    assert len(result["invalid"]) == 2
    again = add_keywords(client, org, project["id"], ["TRAIL RUNNING SHOES"])
    assert again["added"] == 0 and again["existing"] == 1

    page = client.get(url(org, project, "/keywords"), headers=as_user(MEMBER)).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["text"] == "Trail Running Shoes" and item["normalized"] == "trail running shoes"
    assert item["origin"] == "user" and item["wordCount"] == 3
    assert item["metrics"] == {}  # nothing imported, so nothing shown
    assert item["searchConsole"] is None  # no property linked: not zero, absent


def test_keyword_filters_sorting_and_cursor_pages(client, org, project):
    add_keywords(client, org, project["id"], SHOE_KEYWORDS)
    first = client.get(url(org, project, "/keywords?limit=4&sort=text"), headers=as_user(MEMBER)).json()
    assert first["total"] == len(SHOE_KEYWORDS) and len(first["items"]) == 4 and first["nextCursor"]
    seen = [k["normalized"] for k in first["items"]]
    cursor = first["nextCursor"]
    while cursor:
        page = client.get(
            url(org, project, f"/keywords?limit=4&sort=text&cursor={cursor}"), headers=as_user(MEMBER)
        ).json()
        seen += [k["normalized"] for k in page["items"]]
        cursor = page["nextCursor"]
    assert seen == sorted(seen) and len(seen) == len(SHOE_KEYWORDS)

    cake = client.get(url(org, project, "/keywords?q=cake"), headers=as_user(MEMBER)).json()
    assert cake["total"] == 3
    long = client.get(url(org, project, "/keywords?minWords=5"), headers=as_user(MEMBER)).json()
    assert all(k["wordCount"] >= 5 for k in long["items"])
    bad = client.get(url(org, project, "/keywords?intent=happy"), headers=as_user(MEMBER))
    assert bad.status_code == 422
    broken = client.get(url(org, project, "/keywords?cursor=nonsense"), headers=as_user(MEMBER))
    assert broken.status_code == 422 and broken.json()["error"]["code"] == "invalid_cursor"


def test_duplicates_and_variants(client, org, project):
    add_keywords(
        client, org, project["id"], ["trail running shoe", "shoes for trail running", "trail running shoes"]
    )
    groups = client.get(url(org, project, "/keywords/duplicates"), headers=as_user(MEMBER)).json()
    assert len(groups["items"]) == 1 and len(groups["items"][0]["keywords"]) == 3


def test_lists_and_bulk_actions(client, org, project):
    ids = add_keywords(client, org, project["id"], SHOE_KEYWORDS)["keywordIds"]
    created = client.post(url(org, project, "/lists"), json={"name": "Shortlist"}, headers=as_user(MEMBER))
    assert created.status_code == 201, created.text
    list_id = created.json()["id"]
    taken = client.post(url(org, project, "/lists"), json={"name": "shortlist"}, headers=as_user(MEMBER))
    assert taken.status_code == 409

    added = client.post(
        url(org, project, "/keywords/bulk"),
        json={"action": "add_to_list", "listId": list_id, "filter": {"q": "trail"}},
        headers=as_user(MEMBER),
    ).json()
    assert added == {"selected": 5, "changed": 5}
    detail = client.get(url(org, project, f"/lists/{list_id}"), headers=as_user(MEMBER)).json()
    assert detail["keywordCount"] == 5 and detail["intents"] == {"unclassified": 5}

    removed = client.post(
        url(org, project, "/keywords/bulk"),
        json={"action": "remove_from_list", "listId": list_id, "keywordIds": ids[:2]},
        headers=as_user(MEMBER),
    ).json()
    assert removed["changed"] == 2
    filtered = client.get(url(org, project, f"/keywords?listId={list_id}"), headers=as_user(MEMBER)).json()
    assert filtered["total"] == 3

    both = client.post(
        url(org, project, "/keywords/bulk"),
        json={"action": "delete", "keywordIds": ids[:1], "filter": {"q": "x"}},
        headers=as_user(MEMBER),
    )
    assert both.status_code == 422

    renamed = client.post(
        url(org, project, f"/lists/{list_id}"), json={"name": "Final list"}, headers=as_user(MEMBER)
    )
    assert renamed.json()["name"] == "Final list"
    refused = client.post(
        url(org, project, f"/lists/{list_id}/delete"),
        json={"confirmName": "Shortlist"},
        headers=as_user(MEMBER),
    )
    assert refused.status_code == 422
    deleted = client.post(
        url(org, project, f"/lists/{list_id}/delete"),
        json={"confirmName": "Final list"},
        headers=as_user(MEMBER),
    )
    assert deleted.status_code == 204
    # Deleting a list keeps its keywords.
    assert client.get(url(org, project, "/keywords"), headers=as_user(MEMBER)).json()["total"] == len(
        SHOE_KEYWORDS
    )


def test_bulk_delete_by_filter(client, org, project):
    add_keywords(client, org, project["id"], SHOE_KEYWORDS)
    result = client.post(
        url(org, project, "/keywords/bulk"),
        json={"action": "delete", "filter": {"q": "cake"}},
        headers=as_user(MEMBER),
    )
    assert result.json() == {"selected": 3, "changed": 3}
    assert (
        client.get(url(org, project, "/keywords"), headers=as_user(MEMBER)).json()["total"]
        == len(SHOE_KEYWORDS) - 3
    )


# Discovery -------------------------------------------------------------------------------------


def test_discovery_generates_labelled_candidates_and_saves_them_with_provenance(client, org, project):
    response = client.post(
        url(org, project, "/discoveries"),
        json={
            "seeds": ["trail running shoes"],
            "brand": "TrailCo",
            "methods": ["modifiers", "questions", "word_order", "context"],
        },
        headers=as_user(MEMBER),
    )
    assert response.status_code == 201, response.text
    run = response.json()
    candidates = run["candidates"]
    assert candidates and len(candidates) <= run["limit"]
    seed = [c for c in candidates if c["origin"] == "user"]
    assert [c["normalized"] for c in seed] == ["trail running shoes"]
    generated = [c for c in candidates if c["origin"] == "generated"]
    assert generated and all(c["provenance"]["source"] == "generated" for c in generated)
    for candidate in candidates:  # no demand figure is ever attached to a generated term
        assert not {"volume", "searchVolume", "impressions", "cpc"} & set(candidate) - {"provenance"}
    questions = [c for c in generated if c["method"] == "questions"]
    assert any(
        c["normalized"].startswith(("how ", "what ", "which ", "where ", "why ", "are ", "do "))
        for c in questions
    )

    chosen = [c["text"] for c in generated[:3]]
    saved = client.post(
        url(org, project, "/keywords"),
        json={"origin": "discovery", "runId": run["runId"], "keywords": [{"text": t} for t in chosen]},
        headers=as_user(MEMBER),
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["added"] == 3
    items = client.get(url(org, project, "/keywords?origin=generated"), headers=as_user(MEMBER)).json()[
        "items"
    ]
    assert len(items) == 3
    assert all(
        i["originDetail"]["via"] == "discovery" and i["originDetail"]["runId"] == run["runId"] for i in items
    )

    # A text that the run did not produce cannot be saved as one of its candidates.
    forged = client.post(
        url(org, project, "/keywords"),
        json={"origin": "discovery", "runId": run["runId"], "keywords": [{"text": "free money"}]},
        headers=as_user(MEMBER),
    ).json()
    assert forged["added"] == 0 and forged["invalid"]

    # Saved candidates are marked as already in the project when the run is opened again.
    reopened = client.get(url(org, project, f"/discoveries/{run['runId']}"), headers=as_user(MEMBER)).json()
    assert sum(1 for c in reopened["candidates"] if c.get("inProject")) == 3


def test_discovery_from_the_organizations_own_datasets(client, org, project):
    other = new_project(client, org, "Second test project")
    add_keywords(client, org, other["id"], ["trail running shoes sale", "trail running socks"])
    run = client.post(
        url(org, project, "/discoveries"),
        json={"seeds": ["trail running shoes"], "methods": ["related"]},
        headers=as_user(MEMBER),
    ).json()
    related = [c for c in run["candidates"] if c["method"] == "related"]
    assert any(c["normalized"] == "trail running shoes sale" for c in related)
    assert all(c["provenance"]["source"] == "dataset" for c in related)


def test_words_that_cannot_be_keywords_are_refused_with_the_reason(client, org, project):
    refused = client.post(
        url(org, project, "/discoveries"),
        json={"seeds": ["!!!", "???"], "methods": ["modifiers"]},
        headers=as_user(MEMBER),
    )
    assert refused.status_code == 422
    assert refused.json()["error"]["message"] == (
        "None of these can be a keyword. “!!!”: The keyword has no letters or digits."
    )


# Intent ----------------------------------------------------------------------------------------


def test_intent_classification_and_manual_corrections_win(client, org, project):
    ids = add_keywords(client, org, project["id"], SHOE_KEYWORDS)["keywordIds"]
    result = client.post(url(org, project, "/intent/classify"), json={}, headers=as_user(MEMBER)).json()
    assert result["classified"] == len(SHOE_KEYWORDS)
    overview = client.get(url(org, project, "/intent"), headers=as_user(MEMBER)).json()
    assert sum(overview["byIntent"].values()) == len(SHOE_KEYWORDS)
    assert "unclassified" not in overview["byIntent"] and overview["rules"]

    detail = client.get(url(org, project, f"/keywords/{ids[4]}"), headers=as_user(MEMBER)).json()
    assert detail["keyword"]["intent"] == "informational"  # "how to clean ..."
    assert detail["intent"]["method"] == "rules" and detail["intent"]["matched"]

    corrected = client.post(
        url(org, project, f"/keywords/{ids[0]}/intent"),
        json={"intent": "transactional", "note": "Product page"},
        headers=as_user(MEMBER),
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["intent"]["method"] == "manual"
    assert corrected.json()["intent"]["setBy"] == "member"

    client.post(url(org, project, "/intent/classify"), json={"scope": "all"}, headers=as_user(MEMBER))
    after = client.get(url(org, project, f"/keywords/{ids[0]}"), headers=as_user(MEMBER)).json()
    assert after["keyword"]["intent"] == "transactional" and after["keyword"]["intentMethod"] == "manual"

    reset = client.delete(url(org, project, f"/keywords/{ids[0]}/intent"), headers=as_user(MEMBER))
    assert reset.status_code == 200
    assert reset.json()["keyword"]["intentMethod"] == "rules"


# Clustering and topics --------------------------------------------------------------------------


def test_clustering_runs_inline_explains_members_and_keeps_edits(client, org, project):
    add_keywords(client, org, project["id"], SHOE_KEYWORDS)
    run = client.post(
        url(org, project, "/clustering/runs"), json={"threshold": 0.45}, headers=as_user(MEMBER)
    )
    assert run.status_code == 201, run.text
    assert run.json()["status"] == "completed"
    summary = run.json()["summary"]
    assert summary["keywords"] == len(SHOE_KEYWORDS) and summary["clusters"] >= 2

    clusters = client.get(url(org, project, "/clusters"), headers=as_user(MEMBER)).json()
    assert clusters["total"] == summary["clusters"]
    shoes = next(c for c in clusters["items"] if "shoe" in c["name"])
    detail = client.get(url(org, project, f"/clusters/{shoes['id']}"), headers=as_user(MEMBER)).json()
    members = detail["members"]
    assert all(m["assigned"] == "algorithm" and 0 < m["similarity"] <= 1.0001 for m in members)

    renamed = client.post(
        url(org, project, f"/clusters/{shoes['id']}"), json={"name": "Trail shoes"}, headers=as_user(MEMBER)
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["nameOrigin"] == "manual" and renamed.json()["locked"] is True

    # A second run carries the edited cluster over unchanged.
    second = client.post(
        url(org, project, "/clustering/runs"), json={"threshold": 0.45}, headers=as_user(MEMBER)
    ).json()
    assert second["summary"]["carriedLocked"] == 1
    names = [
        c["name"] for c in client.get(url(org, project, "/clusters"), headers=as_user(MEMBER)).json()["items"]
    ]
    assert "Trail shoes" in names


def test_manual_cluster_editing(client, org, project):
    ids = add_keywords(client, org, project["id"], SHOE_KEYWORDS)["keywordIds"]
    client.post(url(org, project, "/clustering/runs"), json={"threshold": 0.45}, headers=as_user(MEMBER))
    created = client.post(
        url(org, project, "/clusters"),
        json={"name": "Boots", "keywordIds": ids[8:10]},
        headers=as_user(MEMBER),
    )
    assert created.status_code == 201, created.text
    boots = created.json()
    assert boots["size"] == 2 and boots["nameOrigin"] == "manual"
    moved = client.post(
        url(org, project, f"/clusters/{boots['id']}/members"), json={"add": [ids[0]]}, headers=as_user(MEMBER)
    ).json()
    assert moved["size"] == 3
    members = client.get(url(org, project, f"/clusters/{boots['id']}"), headers=as_user(MEMBER)).json()[
        "members"
    ]
    assert {m["assigned"] for m in members} == {"manual"}
    deleted = client.delete(url(org, project, f"/clusters/{boots['id']}"), headers=as_user(MEMBER))
    assert deleted.status_code == 204


def test_clustering_refuses_too_few_keywords(client, org, project):
    add_keywords(client, org, project["id"], ["trail running shoes"])
    refused = client.post(url(org, project, "/clustering/runs"), json={}, headers=as_user(MEMBER))
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "too_few_keywords"


def test_topics_are_generated_from_clusters_and_editable(client, org, project):
    add_keywords(client, org, project["id"], SHOE_KEYWORDS + ["trail running socks", "trail running jacket"])
    client.post(url(org, project, "/clustering/runs"), json={"threshold": 0.45}, headers=as_user(MEMBER))
    tree = client.get(url(org, project, "/topics"), headers=as_user(MEMBER)).json()
    assert "items" in tree and tree["measuredAvailable"] is False
    manual = client.post(url(org, project, "/topics"), json={"name": "Footwear"}, headers=as_user(MEMBER))
    assert manual.status_code == 201, manual.text
    topic = manual.json()
    assert topic["origin"] == "manual"
    clusters = client.get(url(org, project, "/clusters"), headers=as_user(MEMBER)).json()["items"]
    assigned = client.post(
        url(org, project, f"/topics/{topic['id']}/clusters"),
        json={"clusterIds": [clusters[0]["id"]]},
        headers=as_user(MEMBER),
    )
    assert assigned.status_code == 200, assigned.text
    detail = client.get(url(org, project, f"/topics/{topic['id']}"), headers=as_user(MEMBER)).json()
    assert detail["clusters"] == 1 and detail["clusterList"][0]["id"] == clusters[0]["id"]
    duplicate = client.post(url(org, project, "/topics"), json={"name": "footwear"}, headers=as_user(MEMBER))
    assert duplicate.status_code == 409


# Page mapping ----------------------------------------------------------------------------------


def test_page_mapping_roles_duplicates_and_history(client, org, project):
    ids = add_keywords(client, org, project["id"], SHOE_KEYWORDS)["keywordIds"]
    page = "https://trail.example/shoes#top"
    first = client.post(
        url(org, project, "/mappings"),
        json={"url": page, "keywordIds": [ids[0]], "role": "primary"},
        headers=as_user(MEMBER),
    )
    assert first.status_code == 201, first.text
    assert first.json()["url"] == "https://trail.example/shoes"  # the fragment is not part of the address
    client.post(
        url(org, project, "/mappings"), json={"url": page, "keywordIds": ids[1:3]}, headers=as_user(MEMBER)
    )
    # A new primary demotes the old one to secondary.
    swap = client.post(
        url(org, project, "/mappings"),
        json={"url": page, "keywordIds": [ids[1]], "role": "primary"},
        headers=as_user(MEMBER),
    ).json()
    assert swap["demotedKeywordId"] == ids[0]
    # The same keyword on a second page is reported as duplicate targeting.
    other = client.post(
        url(org, project, "/mappings"),
        json={"url": "https://trail.example/women", "keywordIds": [ids[2]]},
        headers=as_user(MEMBER),
    ).json()
    assert other["duplicateTargeting"] and other["duplicateTargeting"][0]["keywordId"] == ids[2]

    pages = client.get(url(org, project, "/pages"), headers=as_user(MEMBER)).json()
    assert pages["total"] == 2
    shoes = next(p for p in pages["items"] if p["url"] == "https://trail.example/shoes")
    assert shoes["checked"] is False
    conflicts = client.get(url(org, project, "/mappings/conflicts"), headers=as_user(MEMBER)).json()["items"]
    assert [c["keywordId"] for c in conflicts] == [ids[2]]
    history = client.get(
        url(org, project, f"/pages/{shoes['urlHash']}/history"), headers=as_user(MEMBER)
    ).json()
    assert any(h["removalReason"] == "changed" for h in history["history"])  # the demotion closed a row
    assert {m["role"] for m in history["active"]} == {"primary", "secondary"}

    bad = client.post(
        url(org, project, "/mappings"),
        json={"url": "ftp://x.example/", "keywordIds": [ids[0]]},
        headers=as_user(MEMBER),
    )
    assert bad.status_code == 422
    unmapped = client.get(url(org, project, "/keywords?mapped=false"), headers=as_user(MEMBER)).json()
    assert unmapped["total"] == len(SHOE_KEYWORDS) - 3


# Imports, opportunities and performance ---------------------------------------------------------


IMPORT_CSV = (
    "Keyword,Search Volume,KD,CPC,Clicks,Impressions,Position\n"
    "trail running shoes,2400,45,$1.20,40,1800,6.1\n"
    "best trail running shoes,1K-10K,52,$1.50,10,900,8.4\n"
    "waterproof trail running shoes,,38,,0,0,\n"
    '=HYPERLINK("http://evil.example"),10,,,,,\n'
)


def _import(client, org, project, data=IMPORT_CSV, name="tool-export.csv", **extra):
    staged = upload(client, org, project["id"], name, data.encode())
    assert staged.status_code == 201, staged.text
    staged = staged.json()
    mapping = staged["suggestedMapping"]
    body = {"columnMapping": mapping, "declaredSource": "A keyword tool export"} | extra
    committed = client.post(
        url(org, project, f"/imports/{staged['id']}/commit"), json=body, headers=as_user(MEMBER)
    )
    return staged, committed


def test_imported_metrics_keep_their_source_and_ranges(client, org, project):
    _, committed = _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    assert committed.status_code == 200, committed.text
    result = committed.json()["result"]
    assert result["addedKeywords"] == 4
    assert result["performanceRows"] == 3
    items = {
        k["normalized"]: k
        for k in client.get(url(org, project, "/keywords?hasMetrics=true"), headers=as_user(MEMBER)).json()[
            "items"
        ]
    }
    volume = items["trail running shoes"]["metrics"]["search_volume"]
    assert (
        volume["valueLow"] == 2400
        and volume["source"] == "import"
        and volume["sourceLabel"] == "A keyword tool export"
    )
    assert volume["sourceRow"] == 2 and volume["fileName"] == "tool-export.csv"  # the row a spreadsheet shows
    ranged = items["best trail running shoes"]["metrics"]["search_volume"]
    assert (ranged["valueLow"], ranged["valueHigh"]) == (1000, 10000)
    assert "search_volume" not in items["waterproof trail running shoes"]["metrics"]  # empty stays missing
    cpc = items["trail running shoes"]["metrics"]["cpc"]
    assert cpc["valueLow"] == 1.2 and cpc["unit"] == "USD" and cpc["sourceRow"] == 2
    keyword = client.get(
        url(org, project, f"/keywords/{items['best trail running shoes']['id']}"), headers=as_user(MEMBER)
    ).json()
    assert keyword["keyword"]["originDetail"]["row"] == 3


SORT_CSV = (
    "Keyword,Search Volume,KD,CPC\n"
    "trail running shoes,2400,45,$1.20\n"
    "best trail running shoes,1K-10K,52,$1.50\n"
    "waterproof trail running shoes,,38,\n"
    "hiking boots sale,500,,€0.90\n"
    "hiking socks,500,10,\n"
)


def _sorted(client, org, project, sort: str, limit: int = 2) -> list[str]:
    """Every page of the list in one order, two keywords at a time."""
    seen, cursor = [], ""
    while True:
        page = client.get(
            url(org, project, f"/keywords?limit={limit}&sort={sort}{cursor}"), headers=as_user(MEMBER)
        )
        assert page.status_code == 200, page.text
        seen += [k["normalized"] for k in page.json()["items"]]
        if not page.json()["nextCursor"]:
            return seen
        cursor = f"&cursor={page.json()['nextCursor']}"


def test_keywords_sort_by_imported_figures_with_missing_ones_last(client, org, project):
    add_keywords(client, org, project["id"], ["a keyword without figures"])
    _, committed = _import(client, org, project, data=SORT_CSV)
    assert committed.status_code == 200, committed.text
    missing = ["a keyword without figures", "waterproof trail running shoes"]
    # Largest first; a range counts from its lower end; the same volume keeps the alphabet's order.
    largest = ["trail running shoes", "best trail running shoes", "hiking boots sale", "hiking socks"]
    assert _sorted(client, org, project, "volume") == largest + missing
    smallest = ["hiking boots sale", "hiking socks", "best trail running shoes", "trail running shoes"]
    assert _sorted(client, org, project, "volume&desc=false") == smallest + missing
    # Easiest first.
    assert _sorted(client, org, project, "difficulty") == [
        "hiking socks",
        "waterproof trail running shoes",
        "trail running shoes",
        "best trail running shoes",
        "a keyword without figures",
        "hiking boots sale",
    ]
    # Amounts in different currencies are not compared: each currency keeps its own order.
    assert _sorted(client, org, project, "cpc")[:3] == [
        "hiking boots sale",
        "best trail running shoes",
        "trail running shoes",
    ]
    # Without Search Console there is nothing to sort by, and no keyword is left out.
    assert _sorted(client, org, project, "clicks") == sorted(largest + missing)
    assert _sorted(client, org, project, "text&desc=true") == sorted(largest + missing, reverse=True)


def test_a_later_files_figure_is_the_one_shown_and_sorted_by(client, org, project):
    _import(client, org, project, data="Keyword,Search Volume\ntrail shoes,900\nhiking boots,500\n")
    _import(client, org, project, data="Keyword,Search Volume\ntrail shoes,100\n", name="later.csv")
    assert _sorted(client, org, project, "volume") == ["hiking boots", "trail shoes"]


def test_a_sorted_lists_cursor_is_checked(client, org, project):
    _import(client, org, project, data=SORT_CSV)
    page = client.get(url(org, project, "/keywords?limit=2&sort=volume"), headers=as_user(MEMBER)).json()
    other = client.get(
        url(org, project, f"/keywords?limit=2&sort=difficulty&cursor={page['nextCursor']}"),
        headers=as_user(MEMBER),
    )
    assert other.status_code == 422 and other.json()["error"]["code"] == "invalid_cursor"
    unknown = client.get(url(org, project, "/keywords?sort=charm"), headers=as_user(MEMBER))
    assert unknown.status_code == 422


def test_the_keyword_list_says_which_figures_the_project_has(client, org, project):
    add_keywords(client, org, project["id"], ["a keyword without figures"])
    assert (
        client.get(url(org, project, "/keywords"), headers=as_user(MEMBER)).json()["metricsAvailable"] == []
    )
    _import(client, org, project, data=SORT_CSV)
    page = client.get(url(org, project, "/keywords?q=without"), headers=as_user(MEMBER)).json()
    # For the whole project, not for the keywords on this page.
    assert page["total"] == 1 and page["items"][0]["metrics"] == {}
    assert page["metricsAvailable"] == ["search_volume", "keyword_difficulty", "cpc"]


def test_performance_from_an_import_is_labelled_as_imported(client, org, project):
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    report = client.get(url(org, project, "/performance?source=import"), headers=as_user(MEMBER)).json()
    assert report["available"] is True
    assert report["totalsBasis"] == "sum of the file's rows"
    assert report["totals"]["clicks"] == 50 and report["totals"]["impressions"] == 2700
    assert report["calculated"] == ["ctr", "position"]
    rows = {r["key"]: r for r in report["rows"]}
    assert rows["waterproof trail running shoes"]["ctr"] is None  # no impressions: no CTR, not 0
    gsc = client.get(url(org, project, "/performance?source=gsc"), headers=as_user(MEMBER)).json()
    assert gsc["available"] is False and gsc["reason"] == "not_linked"


# One row states no clicks: a figure a file leaves out of a row is missing there, not 0.
PARTIAL_CSV = (
    "Query,Date,Clicks,Impressions,Position\n"
    "trail shoes,2026-12-01,10,100,3\n"
    "trail shoes,2026-12-02,,120,4\n"
    "hiking boots,2026-12-01,5,50,6\n"
)


def test_a_figure_some_rows_leave_out_is_not_summed_as_if_it_were_0(client, org, project):
    """The clicks of the totals, of the day and of the query with a row that states none are not
    available, rather than the sum of the rows that state them; impressions, on every row, are summed."""
    _, committed = _import(client, org, project, PARTIAL_CSV, "partial.csv")
    assert committed.status_code == 200, committed.text
    report = client.get(
        url(org, project, "/performance?source=import&grouping=query"), headers=as_user(MEMBER)
    ).json()
    totals = report["totals"]
    assert totals["clicks"] is None and totals["ctr"] is None
    assert totals["impressions"] == 270 and totals["position"] == 4.0
    assert totals["rows"] == 3 and totals["stated"]["clicks"] == 2
    days = {d["date"]: d for d in report["trend"]}
    assert days["2026-12-01"]["clicks"] == 15 and days["2026-12-02"]["clicks"] is None
    assert days["2026-12-02"]["impressions"] == 120
    rows = {r["key"]: r for r in report["rows"]}
    assert rows["trail shoes"]["clicks"] is None and rows["trail shoes"]["ctr"] is None
    assert rows["trail shoes"]["impressions"] == 220 and rows["hiking boots"]["clicks"] == 5
    by_clicks = client.get(
        url(org, project, "/performance?source=import&grouping=query&sort=clicks"), headers=as_user(MEMBER)
    ).json()
    assert [r["key"] for r in by_clicks["rows"]] == ["hiking boots", "trail shoes"]  # not available goes last
    exported = client.get(
        url(org, project, "/exports/performance?format=csv&source=import"), headers=as_user(MEMBER)
    )
    lines = {r["Query"]: r for r in csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig")))}
    trail = lines["trail shoes"]
    assert trail["Clicks (imported, not verified)"] == ""  # not available: an empty cell, not 0
    assert trail["Impressions (imported, not verified)"] == "220"


def test_a_keywords_imported_figures_are_not_summed_over_rows_that_leave_one_out(client, org, project):
    _import(client, org, project, PARTIAL_CSV, "partial.csv")
    found = client.get(url(org, project, "/keywords?q=trail%20shoes"), headers=as_user(MEMBER)).json()
    keyword_id = next(k["id"] for k in found["items"] if k["normalized"] == "trail shoes")
    detail = client.get(url(org, project, f"/keywords/{keyword_id}"), headers=as_user(MEMBER)).json()
    (stated,) = detail["performance"]["imported"]
    assert stated["fileName"] == "partial.csv" and stated["rows"] == 2
    assert stated["clicks"] is None and stated["ctr"] is None and stated["impressions"] == 220
    assert stated["position"] == 3.55  # (3 x 100 + 4 x 120) / 220, weighted by impressions


PAGES_CSV = (
    "Query,Page,Date,Clicks,Impressions,Position\n"
    "trail running shoes,https://shop.example/trail,2026-11-02,10,400,5.5\n"
    "trail running shoes,https://shop.example/guide,2026-11-02,2,100,9.0\n"
    "hiking boots,https://shop.example/boots,2026-11-03,1,50,12.0\n"
)


def test_a_file_with_pages_shows_its_queries_and_its_pages(client, org, project):
    """Every row of this file names a page: its queries are summed from those rows, not left empty."""
    _, committed = _import(client, org, project, PAGES_CSV, "pages.csv")
    assert committed.status_code == 200, committed.text
    queries = client.get(
        url(org, project, "/performance?source=import&grouping=query"), headers=as_user(MEMBER)
    ).json()
    assert queries["totalsBasis"] == "sum of the file's rows"
    assert queries["totals"]["clicks"] == 13 and queries["totals"]["impressions"] == 550
    trail = next(r for r in queries["rows"] if r["key"] == "trail running shoes")
    assert trail["impressions"] == 500 and trail["position"] == 6.2  # weighted by impressions
    pages = client.get(
        url(org, project, "/performance?source=import&grouping=page"), headers=as_user(MEMBER)
    ).json()
    assert {r["key"] for r in pages["rows"]} == {
        "https://shop.example/trail",
        "https://shop.example/guide",
        "https://shop.example/boots",
    }
    exported = client.get(
        url(org, project, "/exports/performance?format=csv&source=import"), headers=as_user(MEMBER)
    )
    rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert {r["Query"] for r in rows} == {"trail running shoes", "hiking boots"}


def test_a_files_pages_added_together_by_query_are_said_so(client, org, project):
    """A search that showed two of the site's pages is two rows of this file: by query they are added
    together, and the report says so."""
    _import(client, org, project, PAGES_CSV, "pages.csv")
    queries = client.get(
        url(org, project, "/performance?source=import&grouping=query"), headers=as_user(MEMBER)
    )
    assert any("added together" in n and "counts twice" in n for n in queries.json()["notes"])
    pages = client.get(url(org, project, "/performance?source=import&grouping=page"), headers=as_user(MEMBER))
    assert not any("added together" in n for n in pages.json()["notes"])


def test_a_file_naming_some_pages_says_which_rows_each_view_counts(client, org, project):
    mixed = (
        "Query,Page,Clicks,Impressions,Position\n"
        "trail shoes,https://shop.example/a,6,100,3\n"
        "hiking boots,,5,80,6\n"
    )
    _import(client, org, project, mixed, "mixed.csv", periodStart="2026-11-01", periodEnd="2026-11-30")
    pages = client.get(url(org, project, "/performance?source=import&grouping=page"), headers=as_user(MEMBER))
    assert any("Only the rows of this file that name a page" in n for n in pages.json()["notes"])
    queries = client.get(
        url(org, project, "/performance?source=import&grouping=query"), headers=as_user(MEMBER)
    )
    assert any("Some rows of this file name a page" in n for n in queries.json()["notes"])


def test_performance_export_has_the_rows_the_table_shows(client, org, project):
    """The table's search, order and direction go into the file."""
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    chosen = "source=import&q=TRAIL&sort=clicks&descending=false"
    shown = client.get(url(org, project, f"/performance?{chosen}"), headers=as_user(MEMBER)).json()
    exported = client.get(
        url(org, project, f"/exports/performance?format=csv&{chosen}"), headers=as_user(MEMBER)
    )
    assert exported.status_code == 200, exported.text
    rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert (
        [r["Query"] for r in rows]
        == [r["key"] for r in shown["rows"]]
        == [
            "waterproof trail running shoes",
            "best trail running shoes",
            "trail running shoes",
        ]
    )


def test_performance_xlsx_export_has_an_about_sheet(client, org, project):
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    exported = client.get(
        url(
            org, project, "/exports/performance?format=xlsx&source=import&q=trail&sort=clicks&descending=true"
        ),
        headers=as_user(MEMBER),
    )
    assert exported.status_code == 200, exported.text
    book = load_workbook(io.BytesIO(exported.content), read_only=True)
    assert book.sheetnames == ["About", "Performance"]
    about = list(book["About"].iter_rows(min_row=2, values_only=True))
    items = dict(about)
    assert "tool-export.csv" in items["Source"] and '"A keyword tool export"' in items["Source"]
    assert items["Period"] == "2026-11-01 to 2026-11-30"
    assert (
        'query contains "trail"' in items["Rows included"] and "most clicks first" in items["Rows included"]
    )
    assert items["Rows exported"] == 3
    assert any("has not verified" in v for k, v in about if k == "Note")


@pytest.fixture
def two_row_exports(monkeypatch):
    monkeypatch.setenv("ZQ_SEARCH_EXPORT_MAX_ROWS", "2")
    get_search_settings.cache_clear()
    yield
    get_search_settings.cache_clear()


def test_a_performance_export_too_large_is_refused_not_cut(client, org, project, two_row_exports):
    """Rows past the export limit are not dropped without a word: the export is refused."""
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    refused = client.get(
        url(org, project, "/exports/performance?format=csv&source=import"), headers=as_user(MEMBER)
    )
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "export_too_large"
    narrowed = client.get(
        url(org, project, "/exports/performance?format=csv&source=import&q=best"), headers=as_user(MEMBER)
    )
    assert narrowed.status_code == 200, narrowed.text


def test_opportunities_come_with_evidence_and_limits(client, org, project):
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    ids = {
        k["normalized"]: k["id"]
        for k in client.get(url(org, project, "/keywords"), headers=as_user(MEMBER)).json()["items"]
    }
    client.post(
        url(org, project, "/mappings"),
        json={"url": "https://trail.example/a", "keywordIds": [ids["best trail running shoes"]]},
        headers=as_user(MEMBER),
    )
    client.post(
        url(org, project, "/mappings"),
        json={"url": "https://trail.example/b", "keywordIds": [ids["best trail running shoes"]]},
        headers=as_user(MEMBER),
    )
    run = client.post(url(org, project, "/opportunities/runs"), headers=as_user(MEMBER))
    assert run.status_code == 201, run.text
    # Rules that need Search Console say why they did not run, instead of finding nothing.
    skipped = {rule: s["reason"] for s in run.json()["skipped"] for rule in s["rules"]}
    assert {"multiple_pages", "low_ctr", "page_two", "missing_query"} <= set(skipped)
    assert "Search Console" in skipped["low_ctr"]
    listed = client.get(url(org, project, "/opportunities"), headers=as_user(MEMBER)).json()
    kinds = {o["kind"] for o in listed["items"]}
    assert "unmapped_keyword" in kinds and "duplicate_mapping" in kinds
    for o in listed["items"]:
        assert o["reason"] and o["limitations"] and o["suggestedAction"] and o["sources"] and o["calculation"]
        assert "score" not in o
    unmapped = next(o for o in listed["items"] if o["kind"] == "unmapped_keyword")
    assert unmapped["evidenceClass"] == "imported"

    dismissed = client.post(
        url(org, project, f"/opportunities/{unmapped['id']}/status"),
        json={"status": "dismissed", "reason": "Seasonal"},
        headers=as_user(MEMBER),
    )
    assert dismissed.status_code == 200
    again = client.post(url(org, project, "/opportunities/runs"), headers=as_user(MEMBER)).json()
    assert again["new"] == 0
    still = client.get(url(org, project, f"/opportunities/{unmapped['id']}"), headers=as_user(MEMBER)).json()
    assert still["status"] == "dismissed"  # a person's decision is not undone by a re-run
    assert still["history"][0]["action"] == "search.opportunity.status_changed"


def test_an_export_of_opportunities_holds_the_ones_the_page_shows(client, org, project):
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    listed = client.get(url(org, project, "/keywords"), headers=as_user(MEMBER)).json()["items"]
    twice = next(k["id"] for k in listed if k["normalized"] == "best trail running shoes")
    for page in ("https://trail.example/a", "https://trail.example/b"):
        client.post(
            url(org, project, "/mappings"), json={"url": page, "keywordIds": [twice]}, headers=as_user(MEMBER)
        )
    client.post(url(org, project, "/opportunities/runs"), headers=as_user(MEMBER))

    def exported(filters: str = "") -> set[str]:
        response = client.get(
            url(org, project, f"/exports/opportunities?format=csv{filters}"), headers=as_user(MEMBER)
        )
        assert response.status_code == 200, response.text
        return {row["Kind"] for row in csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))}

    assert exported() == {"duplicate_mapping", "unmapped_keyword"}
    assert exported("&opportunityKind=duplicate_mapping") == {"duplicate_mapping"}
    assert exported("&evidenceClass=imported") == {"unmapped_keyword"}
    assert exported("&evidenceClass=imported&status=dismissed") == set()


# Exports, overview and history ------------------------------------------------------------------


def test_exports_are_safe_and_complete(client, org, project):
    _import(client, org, project, periodStart="2026-11-01", periodEnd="2026-11-30")
    csv_response = client.get(url(org, project, "/exports/keywords?format=csv"), headers=as_user(MEMBER))
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
    assert "Search volume (imported, not verified)" in rows[0] and "CTR (calculated)" in rows[0]
    assert any(r["Keyword"].startswith("'=HYPERLINK") for r in rows)  # neutralized, never a live formula
    waterproof = next(r for r in rows if r["Keyword"] == "waterproof trail running shoes")
    assert waterproof["Search volume (imported, not verified)"] == ""  # missing stays empty, never 0
    assert waterproof["Keyword difficulty (imported, not verified)"] == "38"
    assert waterproof["Search Console status"] == "no property linked"

    # A later file's value is the one exported, with its own file and row, and the earlier value is
    # counted, never added to it. A range and a currency stay as the file stated them.
    _, later = _import(client, org, project, "Keyword,Search Volume\ntrail running shoes,2900\n", "later.csv")
    assert later.status_code == 200, later.text
    for file_format in ("csv", "xlsx"):
        address = url(org, project, f"/exports/keywords?format={file_format}")
        response = client.get(address, headers=as_user(MEMBER))
        assert response.status_code == 200
        if file_format == "csv":
            exported = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        else:
            sheet = load_workbook(io.BytesIO(response.content), read_only=True).worksheets[0]
            header, *values = list(sheet.iter_rows(values_only=True))
            exported = [
                {h: "" if v is None else str(v) for h, v in zip(header, row, strict=True)} for row in values
            ]
        by_keyword = {r["Keyword"]: r for r in exported}
        trail = by_keyword["trail running shoes"]
        assert trail["Search volume (imported, not verified)"] == "2900"
        assert trail["Search volume source"] == (
            "A keyword tool export; file later.csv, row 2; unit searches/month; 1 other value(s) on record"
        )
        assert trail["CPC source"] == "A keyword tool export; file tool-export.csv, row 2; unit USD"
        best = by_keyword["best trail running shoes"]
        assert best["Search volume (imported, not verified)"] == "1000\u201310000"
        assert best["CPC (imported, not verified)"] == "1.5"
        assert by_keyword["waterproof trail running shoes"]["Search volume source"] == ""

    report = client.get(url(org, project, "/exports/report?format=xlsx"), headers=as_user(MEMBER))
    assert report.status_code == 200
    book = load_workbook(io.BytesIO(report.content))
    assert book.sheetnames[:3] == ["About", "Keywords", "Intent"]
    assert (
        client.get(url(org, project, "/exports/report?format=csv"), headers=as_user(MEMBER)).status_code
        == 422
    )
    with_session_events = client.get(
        url(org, project, "/history?area=exports"), headers=as_user(MEMBER)
    ).json()
    assert len(with_session_events["items"]) == 4  # every export is recorded


def test_exported_files_call_keyword_groups_what_the_pages_call_them(client, org, project):
    add_keywords(client, org, project["id"], SHOE_KEYWORDS)
    run = client.post(
        url(org, project, "/clustering/runs"), json={"threshold": 0.45}, headers=as_user(MEMBER)
    )
    grouped = run.json()["summary"]["clustered"]
    response = client.get(url(org, project, "/exports/clusters?format=csv"), headers=as_user(MEMBER))
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == grouped > 0
    assert list(rows[0]) == [
        "Group ID",
        "Keyword group",
        "Locked by an edit",
        "Keywords in the group",
        "Main keyword",
        "Topic",
        "Keyword",
        "Similarity to the main keyword (calculated)",
        "Assigned by",
        "Run",
        "Threshold",
    ]
    shoes = [r for r in rows if r["Group ID"] == rows[0]["Group ID"]]
    assert {int(r["Keywords in the group"]) for r in shoes} == {len(shoes)}

    report = client.get(url(org, project, "/exports/report?format=xlsx"), headers=as_user(MEMBER))
    book = load_workbook(io.BytesIO(report.content))
    assert "Keyword groups" in book.sheetnames
    # The file's own words: every sheet's name and column names, and all of the About sheet.
    words = [*book.sheetnames, *(str(cell.value) for sheet in book for cell in sheet[1])]
    words += [str(value) for row in book["About"].iter_rows(values_only=True) for value in row]
    assert [w for w in words if "cluster" in w.lower()] == []


def test_a_projects_figures_are_looked_up_within_its_organization(client, org, project):
    """Their table holds every organization's figures and has no index by project. Without the
    organization, each request would read all of them."""
    statements: list[str] = []

    def seen(connection, cursor, statement, *_) -> None:
        statements.append(statement)

    event.listen(get_engine(), "before_cursor_execute", seen)
    try:
        assert client.get(url(org, project, "/overview"), headers=as_user(MEMBER)).status_code == 200
        assert (
            client.post(url(org, project, "/opportunities/runs"), headers=as_user(MEMBER)).status_code == 201
        )
    finally:
        event.remove(get_engine(), "before_cursor_execute", seen)
    reads = [s for s in statements if "FROM search_metric_observations" in s]
    assert len(reads) == 2
    assert all("search_metric_observations.organization_id = " in s for s in reads)


def test_overview_counts_and_missing_sources(client, org, project):
    add_keywords(client, org, project["id"], SHOE_KEYWORDS)
    overview = client.get(url(org, project, "/overview"), headers=as_user(MEMBER)).json()
    assert overview["keywords"]["total"] == len(SHOE_KEYWORDS)
    assert overview["clusters"] is None  # not run yet: absent, not zero clusters
    assert overview["searchConsole"]["status"] == "not_connected"
    assert overview["searchConsole"]["measuredKeywords"] is None
    assert overview["mapping"]["unmappedKeywords"] == len(SHOE_KEYWORDS)
    assert overview["recentActivity"][0]["action"] == "search.keywords.added"


def test_history_records_who_did_what(client, org, project, db):
    add_keywords(client, org, project["id"], ["trail running shoes"], user=MEMBER)
    history = client.get(url(org, project, "/history"), headers=as_user(MEMBER)).json()
    actions = [e["action"] for e in history["items"]]
    assert actions[0] == "keywords.added" and "project.created" in actions
    assert history["items"][0]["by"] == "member"
    keywords = client.get(url(org, project, "/history?area=keywords"), headers=as_user(MEMBER)).json()
    assert {e["action"] for e in keywords["items"]} == {"keywords.added"}
    # Audit details hold identifiers and counts, never keyword text beyond what was asked.
    events = db.scalars(select(AuditEvent).where(AuditEvent.action.like("search.%"))).all()
    assert all("token" not in str(e.detail).lower() for e in events)


def test_member_cannot_manage_search_console(client, org):
    for path in ("/gsc/connect", "/gsc/disconnect", "/gsc/properties/refresh"):
        response = client.post(search_url(org, path), json={}, headers=as_user(MEMBER))
        assert response.status_code in (403, 409), path
    assert client.post(search_url(org, "/gsc/connect"), json={}, headers=as_user(MEMBER)).status_code == 403


SEARCH_CONSOLE_CLIENT = {
    "ZQ_SEARCH_GSC_CLIENT_ID": "test-client-id",
    "ZQ_SEARCH_GSC_CLIENT_SECRET": "test-client-secret",
    "ZQ_SEARCH_GSC_REDIRECT_URI": "http://localhost:3020/api/search/gsc-callback",
}


@pytest.fixture
def search_console():
    """Sets the four Search Console values for one test, whatever this computer's .env or environment
    holds: a variable in the environment comes before the .env file, and an empty one means none. The
    fixture's own MonkeyPatch puts the environment back before the cached settings are cleared, so
    nothing reaches the next test."""
    with pytest.MonkeyPatch.context() as patch:

        def set_client(present: bool) -> dict[str, str]:
            values = dict.fromkeys([*SEARCH_CONSOLE_CLIENT, "ZQ_SEARCH_TOKEN_KEYS"], "")
            if present:
                values.update(SEARCH_CONSOLE_CLIENT, ZQ_SEARCH_TOKEN_KEYS=Fernet.generate_key().decode())
            for name, value in values.items():
                patch.setenv(name, value)
            get_search_settings.cache_clear()
            return values

        yield set_client
    get_search_settings.cache_clear()


def test_settings_describe_limits_and_connection_state(client, org, search_console):
    search_console(present=False)  # whatever this computer's .env holds
    settings = client.get(search_url(org, "/settings"), headers=as_user(MEMBER)).json()
    assert settings["isAdmin"] is False
    assert settings["imports"]["maxBytes"] == 5 * 1024 * 1024
    assert settings["clustering"]["defaultThreshold"] == 0.6
    assert settings["intent"]["languages"] == ["en"]
    assert settings["searchConsole"]["configured"] is False


def test_with_a_client_settings_say_configured_without_showing_the_client(client, org, search_console):
    client_values = search_console(present=True)
    response = client.get(search_url(org, "/settings"), headers=as_user(MEMBER))
    assert response.json()["searchConsole"] == {
        "configured": True,
        "scope": "https://www.googleapis.com/auth/webmasters.readonly",
    }
    for name in ("ZQ_SEARCH_GSC_CLIENT_ID", "ZQ_SEARCH_GSC_CLIENT_SECRET", "ZQ_SEARCH_TOKEN_KEYS"):
        assert client_values[name] not in response.text, name


def test_keyword_rows_stay_in_their_project(client, org, db):
    a = new_project(client, org, "Project A")
    b = new_project(client, org, "Project B")
    ids = add_keywords(client, org, a["id"], ["trail running shoes"])["keywordIds"]
    # A keyword of project A cannot be read, mapped or listed through project B.
    assert (
        client.get(
            search_url(org, f"/projects/{b['id']}/keywords/{ids[0]}"), headers=as_user(MEMBER)
        ).status_code
        == 404
    )
    mapped = client.post(
        search_url(org, f"/projects/{b['id']}/mappings"),
        json={"url": "https://x.example/", "keywordIds": ids},
        headers=as_user(MEMBER),
    )
    assert mapped.status_code in (404, 422)
    assert db.scalar(select(SearchKeyword.project_id).where(SearchKeyword.id == ids[0])).hex == a[
        "id"
    ].replace("-", "")
