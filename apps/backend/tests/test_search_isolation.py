"""Organization isolation across every Search Intelligence route.

Every route under /v1/orgs/{org_id}/search, and every export kind, is called by a user of another
organization in three ways:

(a) at the victim's organization, with the victim's ids: 404 "Not found.", as for an organization
    that does not exist. Without a signed-in user: 401.
(b) at the user's own organization, with the victim's project or property id: 404.
(c) at the user's own organization and project, naming the victim's objects (keywords, lists,
    clusters, topics, segments, mappings, opportunities, runs, imports, pages, properties) in the
    path, the body or the query: never the victim's data, and the objects named in the path are
    not found.

After each test, every row of the victim's Search data, source grants and memberships is as it was
before. The Search Console callback is checked too: another organization cannot finish the victim's
sign-in. The victim's Search Console data comes from the MOCK of Google (tests.support.search).
"""

import io
import json
import zipfile
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import get_engine
from app.main import create_app
from app.search.settings import get_search_settings
from tests.support.factories import make_identity
from tests.support.search import (
    ADMIN,
    MEMBER,
    OUTSIDER,
    FakeGoogle,
    add_keywords,
    as_user,
    search_url,
    upload,
)
from tests.test_search_gsc import connected_property, run_worker

PREFIX = "/v1/orgs/{org_id}/search"
MARK = "fernwaysecret"  # in the victim's names and texts: never in another organization's answers
EXPORT_KINDS = (
    "keywords",
    "intent",
    "clusters",
    "topics",
    "mappings",
    "opportunities",
    "performance",
    "comparison",
    "performance_comparison",
    "report",
)
CSV = b"Keyword,Search volume\nprobe keyword one,10\nprobe keyword two,20\n"

# Every route: method, path after the prefix, JSON body (None: no body) and query. "{name}" is
# filled from the ids of the call; in a body and a query too.
ROUTES: list[tuple[str, str, object, str]] = [
    ("GET", "/settings", None, ""),
    ("GET", "/projects", None, ""),
    ("POST", "/projects", {"name": "Isolation probe project", "language": "en"}, ""),
    ("GET", "/projects/{project_id}", None, ""),
    ("POST", "/projects/{project_id}", {"category": "probe", "gscPropertyId": "{property_id}"}, ""),
    ("POST", "/projects/{project_id}/delete", {"confirmName": "{project_name}"}, ""),
    ("GET", "/projects/{project_id}/overview", None, ""),
    ("GET", "/projects/{project_id}/overview/performance", None, ""),
    ("GET", "/projects/{project_id}/segments", None, ""),
    ("POST", "/projects/{project_id}/segments", {"name": "Probe segment", "terms": ["probe"]}, ""),
    ("POST", "/projects/{project_id}/segments/{segment_id}", {"name": "Renamed segment"}, ""),
    ("DELETE", "/projects/{project_id}/segments/{segment_id}", None, ""),
    (
        "GET",
        "/projects/{project_id}/keywords",
        None,
        "listId={list_id}&clusterId={cluster_id}&topicId={topic_id}",
    ),
    (
        "POST",
        "/projects/{project_id}/keywords",
        {"keywords": [{"text": "probe keyword"}], "listId": "{list_id}"},
        "",
    ),
    ("GET", "/projects/{project_id}/keywords/duplicates", None, ""),
    (
        "POST",
        "/projects/{project_id}/keywords/bulk",
        {"action": "delete", "keywordIds": ["{keyword_id}"]},
        "",
    ),
    ("GET", "/projects/{project_id}/keywords/{keyword_id}", None, ""),
    ("DELETE", "/projects/{project_id}/keywords/{keyword_id}", None, ""),
    ("POST", "/projects/{project_id}/keywords/{keyword_id}/intent", {"intent": "transactional"}, ""),
    ("DELETE", "/projects/{project_id}/keywords/{keyword_id}/intent", None, ""),
    ("GET", "/projects/{project_id}/lists", None, ""),
    ("POST", "/projects/{project_id}/lists", {"name": "Probe list"}, ""),
    ("GET", "/projects/{project_id}/lists/{list_id}", None, ""),
    ("POST", "/projects/{project_id}/lists/{list_id}", {"name": "Renamed list"}, ""),
    ("POST", "/projects/{project_id}/lists/{list_id}/delete", {"confirmName": "{list_name}"}, ""),
    ("POST", "/projects/{project_id}/discoveries", {"seeds": ["probe seed"], "methods": ["modifiers"]}, ""),
    ("GET", "/projects/{project_id}/discoveries", None, ""),
    ("GET", "/projects/{project_id}/discoveries/{run_id}", None, ""),
    ("GET", "/import-template", None, "format=csv"),
    ("GET", "/projects/{project_id}/imports", None, ""),
    ("POST", "/projects/{project_id}/imports", CSV, ""),  # a file, sent as it is
    ("GET", "/projects/{project_id}/imports/{import_id}", None, ""),
    ("POST", "/projects/{project_id}/imports/{staged_id}/validate", {"columnMapping": {"keyword": 0}}, ""),
    ("POST", "/projects/{project_id}/imports/{staged_id}/commit", {"columnMapping": {"keyword": 0}}, ""),
    ("POST", "/projects/{project_id}/imports/{staged_id}/cancel", None, ""),
    ("GET", "/projects/{project_id}/comparisons", None, "base={import_id}&target={import2_id}"),
    ("GET", "/projects/{project_id}/comparisons/rows", None, "base={import_id}&target={import2_id}"),
    ("GET", "/projects/{project_id}/intent", None, ""),
    ("POST", "/projects/{project_id}/intent/classify", {"scope": "all"}, ""),
    ("GET", "/projects/{project_id}/clustering/runs", None, ""),
    ("POST", "/projects/{project_id}/clustering/runs", {}, ""),
    ("GET", "/projects/{project_id}/clusters", None, "runId={clustering_id}&topicId={topic_id}"),
    (
        "POST",
        "/projects/{project_id}/clusters",
        {"name": "Probe cluster", "keywordIds": ["{keyword_id}"], "topicId": "{topic_id}"},
        "",
    ),
    ("GET", "/projects/{project_id}/clusters/{cluster_id}", None, ""),
    (
        "POST",
        "/projects/{project_id}/clusters/{cluster_id}",
        {"name": "Renamed", "topicId": "{topic_id}"},
        "",
    ),
    ("DELETE", "/projects/{project_id}/clusters/{cluster_id}", None, ""),
    ("POST", "/projects/{project_id}/clusters/{cluster_id}/members", {"add": ["{keyword_id}"]}, ""),
    ("POST", "/projects/{project_id}/clusters/{cluster_id}/merge", {"intoClusterId": "{cluster2_id}"}, ""),
    ("GET", "/projects/{project_id}/topics", None, "includeArchived=true"),
    ("POST", "/projects/{project_id}/topics", {"name": "Probe topic", "parentId": "{topic_id}"}, ""),
    ("GET", "/projects/{project_id}/topics/{topic_id}", None, ""),
    ("POST", "/projects/{project_id}/topics/{topic_id}", {"name": "Renamed topic"}, ""),
    ("POST", "/projects/{project_id}/topics/{topic_id}/clusters", {"clusterIds": ["{cluster_id}"]}, ""),
    ("GET", "/projects/{project_id}/pages", None, ""),
    ("GET", "/projects/{project_id}/pages/{url_hash}/history", None, ""),
    (
        "POST",
        "/projects/{project_id}/mappings",
        {"url": "https://probe.example/", "keywordIds": ["{keyword_id}"]},
        "",
    ),
    ("GET", "/projects/{project_id}/mappings/conflicts", None, ""),
    ("GET", "/projects/{project_id}/mappings/history", None, ""),
    ("POST", "/projects/{project_id}/mappings/{mapping_id}", {"note": "probe"}, ""),
    ("DELETE", "/projects/{project_id}/mappings/{mapping_id}", None, ""),
    ("GET", "/projects/{project_id}/opportunities", None, ""),
    ("POST", "/projects/{project_id}/opportunities/runs", None, ""),
    ("GET", "/projects/{project_id}/opportunities/{opportunity_id}", None, ""),
    ("POST", "/projects/{project_id}/opportunities/{opportunity_id}/status", {"status": "dismissed"}, ""),
    ("GET", "/projects/{project_id}/performance", None, "source=import&importId={performance_id}"),
    ("GET", "/projects/{project_id}/performance/segments", None, "source=import&importId={performance_id}"),
    (
        "GET",
        "/projects/{project_id}/performance/comparison",
        None,
        "source=import&base={performance_id}&target={performance_id}",
    ),
    (
        "GET",
        "/projects/{project_id}/performance/comparison/rows",
        None,
        "source=import&base={performance_id}&target={performance_id}",
    ),
    ("GET", "/projects/{project_id}/history", None, ""),
    ("GET", "/projects/{project_id}/history/overview", None, ""),
    ("GET", "/projects/{project_id}/runs", None, ""),
    ("POST", "/runs/{run_id}/cancel", None, ""),
    *[
        ("GET", f"/projects/{{project_id}}/exports/{kind}", None, query)
        for kind, query in (
            ("keywords", "format=xlsx&listId={list_id}&topicId={topic_id}&clusterId={cluster_id}"),
            ("intent", "format=csv"),
            ("clusters", "format=csv&cluster={cluster_id}"),
            ("topics", "format=csv"),
            ("mappings", "format=csv"),
            ("opportunities", "format=csv"),
            ("performance", "format=csv&source=import&importId={performance_id}"),
            ("comparison", "format=csv&base={import_id}&target={import2_id}"),
            (
                "performance_comparison",
                "format=csv&source=import&base={performance_id}&target={performance_id}",
            ),
            ("report", "format=xlsx"),
        )
    ],
    ("GET", "/gsc", None, ""),
    ("POST", "/gsc/connect", {"returnTo": "/search/settings"}, ""),
    ("POST", "/gsc/properties/refresh", None, ""),
    ("POST", "/gsc/properties/{property_id}/select", {"selected": False}, ""),
    ("POST", "/gsc/properties/{property_id}/auto-sync", {"enabled": False}, ""),
    ("POST", "/gsc/properties/{property_id}/sync", {}, ""),
    ("POST", "/gsc/disconnect", None, ""),
    ("POST", "/gsc/delete-data", {"confirm": "delete"}, ""),
]

# Calls in the outsider's own project that name the victim's objects in a filter or a selection: they
# are accepted and match nothing. Every other call naming the victim's objects is refused.
MATCH_NOTHING = {
    ("GET", "/projects/{project_id}/keywords"),
    ("POST", "/projects/{project_id}/keywords/bulk"),
    ("GET", "/projects/{project_id}/exports/keywords"),
    ("GET", "/projects/{project_id}/exports/clusters"),
}

# The ids each route names in its path, apart from the organization.
PATH_IDS = ("project_id", "property_id")
CHILD_IDS = (
    "segment_id",
    "keyword_id",
    "list_id",
    "run_id",
    "import_id",
    "staged_id",
    "cluster_id",
    "topic_id",
    "url_hash",
    "mapping_id",
    "opportunity_id",
)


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
def orgs(db):
    _, victim = make_identity(db, ADMIN, f"Fernway {MARK} organization")
    make_identity(db, MEMBER, org=victim, role="member")
    _, outsider = make_identity(db, OUTSIDER, "Another test organization")
    return victim, outsider


def ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def stage(client, org, project_id: str, name: str, data: bytes, user: str) -> str:
    return ok(upload(client, org, project_id, name, data, user=user), 201)["id"]


def commit(client, org, project_id: str, import_id: str, mapping: dict, user: str, **extra) -> None:
    body = {"columnMapping": mapping} | extra
    url = search_url(org, f"/projects/{project_id}/imports/{import_id}/commit")
    response = client.post(url, json=body, headers=as_user(user))
    assert response.status_code in (200, 202), response.text


def world(client, org, user: str, name: str, google=None) -> dict:
    """A project with an object of every kind a route can name, created through the API."""

    def url(path: str) -> str:
        return search_url(org, f"/projects/{ids['project_id']}{path}")

    headers = as_user(user)
    body = {"name": name, "language": "en", "siteUrl": "https://trail.example/", "brandTerms": ["trail"]}
    project = ok(client.post(search_url(org, "/projects"), json=body, headers=headers), 201)
    ids: dict[str, str] = {"project_id": project["id"], "project_name": project["name"]}
    texts = [f"{name} trail running shoes", f"{name} trail running shoe", f"{name} waterproof hiking boots"]
    keyword_ids = add_keywords(client, org, project["id"], texts, user=user)["keywordIds"]
    ids["keyword_id"] = keyword_ids[0]
    listed = ok(client.post(url("/lists"), json={"name": f"{name} list"}, headers=headers), 201)
    ids |= {"list_id": listed["id"], "list_name": listed["name"]}
    ok(
        client.post(
            url("/keywords/bulk"),
            json={"action": "add_to_list", "keywordIds": keyword_ids, "listId": listed["id"]},
            headers=headers,
        )
    )
    ok(
        client.post(url("/segments"), json={"name": f"{name} segment", "terms": ["boots"]}, headers=headers),
        201,
    )
    segments = ok(client.get(url("/segments"), headers=headers))["segments"]
    ids["segment_id"] = next(s["id"] for s in segments if s["kind"] == "custom")
    ids["run_id"] = ok(
        client.post(url("/discoveries"), json={"seeds": [f"{name} trail shoes"]}, headers=headers), 201
    )["runId"]
    ids["clustering_id"] = ok(
        client.post(url("/clustering/runs"), json={"threshold": 0.45}, headers=headers), 201
    )["id"]
    ids["topic_id"] = ok(client.post(url("/topics"), json={"name": f"{name} topic"}, headers=headers), 201)[
        "id"
    ]
    first = ok(
        client.post(
            url("/clusters"), json={"name": f"{name} cluster", "keywordIds": keyword_ids[:1]}, headers=headers
        ),
        201,
    )
    second = ok(
        client.post(
            url("/clusters"), json={"name": f"{name} other", "keywordIds": keyword_ids[2:]}, headers=headers
        ),
        201,
    )
    ids |= {"cluster_id": first["id"], "cluster2_id": second["id"]}
    ok(
        client.post(
            url("/mappings"),
            json={
                "url": f"https://trail.example/{name}-shoes",
                "keywordIds": keyword_ids[:1],
                "role": "primary",
            },
            headers=headers,
        ),
        201,
    )
    page = ok(client.get(url("/pages"), headers=headers))["items"][0]
    ids["url_hash"] = page["urlHash"]
    history = ok(client.get(url(f"/pages/{page['urlHash']}/history"), headers=headers))
    ids["mapping_id"] = history["active"][0]["id"]
    # Two committed keyword files, a committed performance file and a file still staged.
    for key, number in (("import_id", 1), ("import2_id", 2)):
        data = (
            f"Keyword,Search volume\n{name} trail running shoes,{10 * number}\n"
            f"{name} waterproof hiking boots,{5 * number}\n"
        ).encode()
        ids[key] = stage(client, org, project["id"], f"{name}-{number}.csv", data, user)
        commit(client, org, project["id"], ids[key], {"keyword": 0, "search_volume": 1}, user)
    data = f"Query,Clicks,Impressions,Position\n{name} trail running shoes,3,90,4.5\n".encode()
    ids["performance_id"] = stage(client, org, project["id"], f"{name}-performance.csv", data, user)
    commit(
        client,
        org,
        project["id"],
        ids["performance_id"],
        {"keyword": 0, "clicks": 1, "impressions": 2, "position": 3},
        user,
        periodStart="2026-11-01",
        periodEnd="2026-11-30",
    )
    ids["staged_id"] = stage(client, org, project["id"], f"{name}-staged.csv", CSV, user)
    if google is not None:
        ids["property_id"] = connected_property(client, org, google, project)
        run_worker()
    ok(client.post(url("/opportunities/runs"), headers=headers), 201)
    found = ok(client.get(url("/opportunities"), headers=headers))["items"]
    assert found, "an opportunity is needed for its routes to be tested"
    ids["opportunity_id"] = found[0]["id"]
    return ids


def connect_own(client, org, user: str, google) -> None:
    """Connects an organization to the mock of Google, so its property routes look the id up."""
    started = ok(
        client.post(
            search_url(org, "/gsc/connect"), json={"returnTo": "/search/settings"}, headers=as_user(user)
        )
    )
    query = {k: v[0] for k, v in parse_qs(urlsplit(started["authorizationUrl"]).query).items()}
    google.state.challenge = query["code_challenge"]
    body = {"state": query["state"], "code": google.state.code}
    assert (
        ok(client.post("/v1/search/gsc/callback", json=body, headers=as_user(user)))["outcome"] == "connected"
    )


@pytest.fixture
def victim(client, orgs, google) -> tuple:
    org, _ = orgs
    return org, world(client, org, ADMIN, MARK, google)


def snapshot(organization_id) -> dict:
    """Every row of an organization's Search data, source grants and memberships, as text."""
    with get_engine().connect() as conn:
        tables = conn.execute(
            text(
                "SELECT table_name FROM information_schema.columns WHERE column_name = 'organization_id' "
                "AND table_schema = 'public' AND (table_name LIKE 'search\\_%' OR table_name IN "
                "('source_grants', 'memberships')) ORDER BY table_name"
            )
        ).scalars()
        # The table names come from the database's own catalogue; the organization is bound.
        digest = "SELECT count(*), md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) FROM {} r"
        return {
            t: conn.execute(
                text(digest.format(t) + " WHERE organization_id = :o"),  # noqa: S608 - names from the catalogue
                {"o": str(organization_id)},
            ).one()
            for t in tables
        }


def fill(value, ids: dict):
    if isinstance(value, str):
        return value.format(**ids)
    if isinstance(value, list):
        return [fill(v, ids) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, ids) for k, v in value.items()}
    return value


def call(client, org, route, ids: dict, user: str | None):
    method, path, body, query = route
    url = search_url(org, fill(path, ids)) + (f"?{fill(query, ids)}" if query else "")
    headers = as_user(user) if user else {}
    if isinstance(body, bytes):
        headers |= {"Content-Type": "application/octet-stream", "X-ZoiQuest-File-Name": "probe.csv"}
        return client.request(method, url, content=body, headers=headers)
    if body is None:
        return client.request(method, url, headers=headers)
    return client.request(method, url, json=fill(body, ids), headers=headers)


def leaks(response) -> bool:
    """Whether the victim's names or texts are in an answer; a spreadsheet's sheets are read too."""
    content = response.content
    if content.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(content)) as book:
            content = b"".join(book.read(n) for n in book.namelist())
    return MARK in content.decode("utf-8", "replace").lower()


def names(route) -> set[str]:
    method, path, body, query = route
    return {n for n in (*PATH_IDS, *CHILD_IDS) if f"{{{n}}}" in path + json.dumps(body, default=str) + query}


def test_the_sweep_covers_every_search_route():
    spec = create_app().openapi()["paths"]
    registered = {
        (method.upper(), path.removeprefix(PREFIX))
        for path, operations in spec.items()
        if path.startswith(PREFIX)
        for method in operations
    }
    exports = {("GET", "/projects/{project_id}/exports/{kind}")}
    # A file still staged is named {staged_id} here, so the routes can name the committed one too.
    swept = {(m, p.replace("{staged_id}", "{import_id}")) for m, p, _, _ in ROUTES if "/exports/" not in p}
    assert swept | exports == registered
    assert len(registered) == 81
    assert {p.rsplit("/", 1)[1] for m, p, _, _ in ROUTES if "/exports/" in p} == set(EXPORT_KINDS)


def test_another_organization_finds_nothing_at_the_victims_address(client, orgs, victim):
    org, ids = victim
    before = snapshot(org.id)
    for route in ROUTES:
        response = call(client, org, route, ids, OUTSIDER)
        assert response.status_code == 404, (route[:2], response.status_code, response.text[:200])
        assert response.json()["error"]["message"] == "Not found.", route[:2]
        assert not leaks(response), route[:2]
        unsigned = call(client, org, route, ids, None)
        assert unsigned.status_code == 401, (route[:2], unsigned.status_code)
    assert snapshot(org.id) == before


def test_another_organization_cannot_reach_the_victims_projects_or_properties(client, orgs, victim, google):
    org, ids = victim
    _, outsider = orgs
    connect_own(client, outsider, OUTSIDER, google)
    before = snapshot(org.id)
    for route in ROUTES:
        response = call(client, outsider, route, ids, OUTSIDER)
        assert not leaks(response), (route[:2], response.text[:300])
        if any(f"{{{n}}}" in route[1] for n in PATH_IDS):
            assert response.status_code == 404, (route[:2], response.status_code, response.text[:200])
    assert snapshot(org.id) == before


def test_another_organization_cannot_name_the_victims_objects_in_its_own_project(
    client, orgs, victim, google
):
    org, ids = victim
    _, outsider = orgs
    own = world(client, outsider, OUTSIDER, "outsider")
    connect_own(client, outsider, OUTSIDER, google)
    before = snapshot(org.id)
    own_before = snapshot(outsider.id)
    probed = 0
    accepted = set()
    for route in ROUTES:
        named = names(route) - {"project_id"}
        if not named:
            continue  # nothing of the victim's is named: the outsider's own work
        probed += 1
        mixed = ids | {"project_id": own["project_id"], "project_name": own["project_name"]}
        response = call(client, outsider, route, mixed, OUTSIDER)
        assert not leaks(response), (route[:2], response.text[:300])
        in_path = [n for n in named if f"{{{n}}}" in route[1]]
        if in_path:
            assert response.status_code == 404, (route[:2], response.status_code, response.text[:200])
        elif response.status_code < 400:
            accepted.add(route[:2])
            if route[1] == "/projects/{project_id}/keywords/bulk":
                assert response.json() == {"selected": 0, "changed": 0}
            elif route[1] == "/projects/{project_id}/keywords":
                assert response.json()["total"] == 0
    assert accepted == MATCH_NOTHING
    assert probed >= 40
    assert snapshot(org.id) == before
    # The outsider's own objects were not tied to the victim's either: none was added to its lists,
    # clusters or pages.
    after = snapshot(outsider.id)
    assert len(after) == 17  # the 15 Search tables, source grants and memberships
    for table in ("search_cluster_members", "search_keyword_list_members", "search_page_mappings"):
        assert after[table] == own_before[table], table


def test_another_organization_cannot_finish_the_victims_search_console_sign_in(client, orgs, google):
    org, _ = orgs
    started = ok(
        client.post(
            search_url(org, "/gsc/connect"), json={"returnTo": "/search/settings"}, headers=as_user(ADMIN)
        )
    )
    state = parse_qs(urlsplit(started["authorizationUrl"]).query)["state"][0]
    before = snapshot(org.id)
    response = client.post(
        "/v1/search/gsc/callback", json={"state": state, "code": google.state.code}, headers=as_user(OUTSIDER)
    )
    assert response.status_code == 404 and response.json()["error"]["message"] == "Not found."
    assert client.post("/v1/search/gsc/callback", json={"state": state, "code": "x"}).status_code == 401
    assert snapshot(org.id) == before
    with get_engine().connect() as conn:
        status, token = conn.execute(
            text("SELECT status, refresh_token_enc FROM search_gsc_connections WHERE organization_id = :o"),
            {"o": str(org.id)},
        ).one()
    assert status == "pending" and token is None
