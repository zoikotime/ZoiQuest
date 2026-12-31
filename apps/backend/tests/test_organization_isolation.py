"""Organization isolation and admin rights across both modules.

The sweep of the Search routes for other organizations is in test_search_isolation. Here:

- every address under /v1/orgs/{org_id} belongs to one of the two sweeps, so a new one cannot be
  added without a test;
- every Website Intelligence route is called by a user of another organization, at the victim's
  address (404 "Not found.", and 401 when nobody is signed in), at the user's own address with the
  victim's ids, and with the victim's pages, findings and crawls named beside the user's own;
- a member without admin rights is refused exactly the admin changes of both modules, which then
  change nothing, and can do the rest;
- a user of two organizations sees each one's records only at its own address, with the role held
  there, and loses access as soon as a membership ends.

The websites are the local test sites and Search Console is the MOCK of Google.
"""

from collections import Counter

import pytest
from sqlalchemy import delete, select, text, update

from app.db.session import get_engine
from app.main import create_app
from app.models import AuditEvent, Membership, Organization, PageSnapshot, User
from app.reports import pdf
from app.worker import run_once
from tests import test_search_isolation as search
from tests.support.factories import make_authorized_site, make_identity
from tests.support.search import ADMIN, MEMBER, OUTSIDER, as_user, new_project, search_url
from tests.test_crawls import make_runner, rows
from tests.test_search_isolation import _fresh_settings, client, connect_own, fill, google, ok

__all__ = ["_fresh_settings", "client", "google"]  # fixtures shared with test_search_isolation

PREFIX = "/v1/orgs/{org_id}"
MARK = "Fernway isolation"  # in the victim's organization and project names
SHOP = "shop.zoiquest.test"  # the victim's website: in no other organization's answers
SOMEWHERE = {"url": "{address}", "confirmLawfulPurpose": True, "purpose": "market_research"}

# Every Website route: method, path after the organization, JSON body (None: no body) and query.
# "{name}" is filled from the ids of the call.
ROUTES: list[tuple[str, str, dict | None, str]] = [
    ("GET", "/website/overview", None, ""),
    ("GET", "/storage", None, ""),
    ("GET", "/checks/rules", None, ""),
    # Websites
    ("GET", "/sites", None, ""),
    ("POST", "/sites", {"url": "{address}"}, ""),
    ("GET", "/sites/{site_id}", None, ""),
    ("POST", "/sites/{site_id}/challenges", None, ""),
    ("POST", "/sites/{site_id}/verify", {"method": "well_known_file"}, ""),
    ("POST", "/sites/{site_id}/authorize", None, ""),
    ("POST", "/sites/{site_id}/page-preview", {}, ""),
    ("GET", "/sites/{site_id}/crawls", None, ""),
    ("POST", "/sites/{site_id}/crawls", {"maxPages": 1}, ""),
    ("GET", "/sites/{site_id}/comparisons", None, "base={first_crawl_id}&target={crawl_id}"),
    ("GET", "/sites/{site_id}/checks/changes", None, "base={first_crawl_id}&target={crawl_id}"),
    # Public website analysis
    ("GET", "/public-analysis", None, ""),
    ("GET", "/public-sites", None, ""),
    ("POST", "/public-sites", SOMEWHERE, ""),
    ("POST", "/analyses", SOMEWHERE | {"maxPages": 1}, ""),
    # Crawls
    ("GET", "/crawls/{crawl_id}", None, ""),
    ("POST", "/crawls/{crawl_id}/cancel", None, ""),
    ("POST", "/crawls/{crawl_id}/resume", None, ""),
    ("POST", "/crawls/{crawl_id}/pin", None, ""),
    ("DELETE", "/crawls/{crawl_id}/pin", None, ""),
    ("GET", "/crawls/{crawl_id}/urls", None, ""),
    ("GET", "/crawls/{crawl_id}/sitemaps", None, ""),
    ("GET", "/crawls/{crawl_id}/results", None, ""),
    ("GET", "/crawls/{crawl_id}/report.pdf", None, ""),
    ("GET", "/crawls/{crawl_id}/analysis", None, ""),
    ("GET", "/crawls/{crawl_id}/analysis/pages", None, ""),
    ("GET", "/crawls/{crawl_id}/recommendations", None, ""),
    # Pages
    ("GET", "/crawls/{crawl_id}/pages", None, ""),
    ("GET", "/crawls/{crawl_id}/pages/{page_id}", None, ""),
    ("GET", "/crawls/{crawl_id}/pages/{page_id}/content", None, "format=markdown"),
    ("GET", "/crawls/{crawl_id}/pages/{page_id}/findings", None, ""),
    ("GET", "/crawls/{crawl_id}/pages/{page_id}/images", None, ""),
    ("GET", "/crawls/{crawl_id}/pages/{page_id}/links", None, ""),
    # Structure
    ("GET", "/crawls/{crawl_id}/structure", None, ""),
    ("GET", "/crawls/{crawl_id}/structure/pages", None, ""),
    ("GET", "/crawls/{crawl_id}/structure/pages/{page_id}", None, ""),
    ("GET", "/crawls/{crawl_id}/structure/pages/{page_id}/inbound", None, ""),
    # Checks
    ("GET", "/crawls/{crawl_id}/checks", None, ""),
    ("GET", "/crawls/{crawl_id}/checks/score", None, ""),
    ("GET", "/crawls/{crawl_id}/checks/patterns", None, ""),
    ("GET", "/crawls/{crawl_id}/checks/findings", None, ""),
    ("GET", "/crawls/{crawl_id}/checks/findings/{finding_id}", None, ""),
    ("GET", "/crawls/{crawl_id}/checks/resolutions", None, ""),
    ("GET", "/crawls/{crawl_id}/checks/resolutions/{resolution_id}", None, ""),
    ("POST", "/crawls/{crawl_id}/checks/run", None, ""),
]

RECORDS = {"site_id", "crawl_id", "first_crawl_id", "page_id", "finding_id", "resolution_id"}

# The changes only an admin may make, in each module. Everything else is open to every member.
ADMIN_ONLY = {
    ("POST", "/sites"),
    ("POST", "/sites/{site_id}/challenges"),
    ("POST", "/sites/{site_id}/verify"),
    ("POST", "/sites/{site_id}/authorize"),
    ("POST", "/sites/{site_id}/crawls"),
    ("POST", "/public-sites"),
    ("POST", "/analyses"),
    ("POST", "/crawls/{crawl_id}/cancel"),
    ("POST", "/crawls/{crawl_id}/resume"),
    ("POST", "/crawls/{crawl_id}/pin"),
    ("DELETE", "/crawls/{crawl_id}/pin"),
    ("POST", "/crawls/{crawl_id}/checks/run"),
}
SEARCH_ADMIN_ONLY = {
    ("POST", "/projects/{project_id}/delete"),
    ("POST", "/gsc/connect"),
    ("POST", "/gsc/properties/refresh"),
    ("POST", "/gsc/properties/{property_id}/select"),
    ("POST", "/gsc/properties/{property_id}/auto-sync"),
    ("POST", "/gsc/properties/{property_id}/sync"),
    ("POST", "/gsc/disconnect"),
    ("POST", "/gsc/delete-data"),
}


@pytest.fixture
def victim(client, db, settings, shop, shop_origin, other_origin):
    """An organization with a website crawled twice, so that every kind of record exists, and a public
    website; and an outsider, the admin of another organization."""
    user, org = make_identity(db, ADMIN, f"{MARK} organization")
    make_identity(db, MEMBER, org=org, role="member")
    make_identity(db, OUTSIDER, "Another test organization")
    site = make_authorized_site(db, org, user, shop_origin)
    shop.state.pages_fail = True  # what fails in the first crawl is resolved in the second
    first = crawl(client, org, site.id, ADMIN, settings)
    shop.state.pages_fail = False
    second = crawl(client, org, site.id, ADMIN, settings)
    home = rows(db, second)[""]
    public = ok(
        client.post(
            f"/v1/orgs/{org.id}/public-sites",
            json=fill(SOMEWHERE, {"address": other_origin}),
            headers=as_user(ADMIN),
        ),
        201,
    )
    base = f"/v1/orgs/{org.id}/crawls/{second}/checks"
    finding = ok(client.get(f"{base}/findings", headers=as_user(ADMIN)))["items"][0]
    resolution = ok(client.get(f"{base}/resolutions", headers=as_user(ADMIN)))["items"][0]
    page_id = db.scalar(select(PageSnapshot.id).where(PageSnapshot.crawl_url_id == home.id))
    return org, {
        "site_id": str(site.id),
        "public_site_id": public["id"],
        "first_crawl_id": first,
        "crawl_id": second,
        "page_id": str(page_id),
        "finding_id": str(finding["id"]),
        "resolution_id": str(resolution["id"]),
        "address": other_origin,
    }


def crawl(client, org, site_id, user: str, settings, **limits) -> str:
    response = client.post(f"/v1/orgs/{org.id}/sites/{site_id}/crawls", json=limits, headers=as_user(user))
    crawl_id = ok(response, 202)["id"]
    assert run_once(make_runner(settings))
    state = ok(client.get(f"/v1/orgs/{org.id}/crawls/{crawl_id}/checks", headers=as_user(user)))["state"]
    assert state == "completed"
    return crawl_id


def call(client, org, route, ids: dict, user: str | None):
    method, path, body, query = route
    url = f"/v1/orgs/{org.id}{fill(path, ids)}" + (f"?{fill(query, ids)}" if query else "")
    return client.request(method, url, json=fill(body, ids), headers=as_user(user) if user else {})


def digests(org=None) -> dict[str, tuple]:
    """Each table's number of rows and a digest of them all: of every table, or of an organization's
    rows (crawl_sitemaps, which does not name its organization, through its crawls)."""
    every = "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    owned = "SELECT table_name FROM information_schema.columns WHERE column_name = 'organization_id'"
    digest = "SELECT count(*), md5(coalesce(string_agg(r::text, '|' ORDER BY r::text), '')) FROM {} r"
    with get_engine().connect() as conn:
        if org is None:
            conditions = dict.fromkeys(conn.execute(text(every)).scalars(), "")
        else:
            conditions = dict.fromkeys(conn.execute(text(owned)).scalars(), " WHERE organization_id = :o")
            through_crawls = " WHERE crawl_id IN (SELECT id FROM crawls WHERE organization_id = :o)"
            conditions["crawl_sitemaps"] = through_crawls
        bound = {"o": org.id} if org is not None else {}
        return {
            table: tuple(conn.execute(text(digest.format(table) + condition), bound).one())
            for table, condition in conditions.items()
        }


def named(route) -> set[str]:
    """The records a call names, in its path or its query."""
    _, path, _, query = route
    return {name for name in RECORDS if f"{{{name}}}" in path + query}


def leaked(response, ids: dict) -> list[str]:
    """Which of the victim's names, ids and addresses an answer holds."""
    content = response.content.decode("utf-8", "replace")
    marks = [MARK, SHOP, *(ids[n] for n in ("site_id", "public_site_id", "first_crawl_id", "crawl_id"))]
    return [mark for mark in marks if mark in content]


def not_found(response) -> bool:
    return response.status_code == 404 and response.json()["error"]["message"] == "Not found."


def test_every_organization_address_is_in_a_sweep():
    registered = {
        (method.upper(), path)
        for path, operations in create_app().openapi()["paths"].items()
        for method in operations
    }
    of_an_organization = {(m, p.removeprefix(PREFIX)) for m, p in registered if p.startswith(PREFIX + "/")}
    # test_search_isolation holds the Search routes against the same list.
    website = {(m, p) for m, p in of_an_organization if not p.startswith("/search/")}
    assert {(m, p) for m, p, _, _ in ROUTES} == website
    assert (len(website), len(of_an_organization)) == (48, 129)
    # What is left has no organization in its address: the caller's own list of organizations, the
    # answer from Google (test_search_isolation) and the health checks, which read no records.
    assert {p for _, p in registered if not p.startswith(PREFIX + "/")} == {
        "/v1/me",
        "/v1/search/gsc/callback",
        "/health",
        "/health/ready",
    }


def test_another_organization_finds_nothing_at_the_victims_address(client, victim):
    org, ids = victim
    before = digests()
    for route in ROUTES:
        response = call(client, org, route, ids, OUTSIDER)
        assert not_found(response), (route[:2], response.status_code, response.text[:200])
        assert leaked(response, ids) == [], route[:2]
        assert call(client, org, route, ids, None).status_code == 401, route[:2]
    # Nothing was written anywhere, the audit history included.
    assert digests() == before


def test_another_organization_cannot_reach_the_victims_records_from_its_own_address(
    client, victim, db, settings, shop_origin, other_origin
):
    org, ids = victim
    outsider = db.scalar(select(User).where(User.email == OUTSIDER))
    theirs = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    own_site = make_authorized_site(db, theirs, outsider, other_origin)
    own_crawl = crawl(client, theirs, own_site.id, OUTSIDER, settings, maxPages=2)
    own = {"site_id": str(own_site.id), "first_crawl_id": own_crawl, "crawl_id": own_crawl}
    before = digests(org)

    # The victim's ids, one kind after another, beside the outsider's own.
    refused = Counter()
    for route in ROUTES:
        for name in sorted(named(route)):
            response = call(client, theirs, route, ids | own | {name: ids[name]}, OUTSIDER)
            assert not_found(response), (route[:2], name, response.status_code, response.text[:200])
            refused[name] += 1
        # All of them at once.
        if named(route):
            assert not_found(call(client, theirs, route, ids, OUTSIDER)), route[:2]
    assert set(refused) == RECORDS

    # What names no record is the outsider's own work, and shows nothing of the victim's.
    for route in ROUTES:
        if not named(route):
            response = call(client, theirs, route, ids, OUTSIDER)
            assert response.status_code < 500, (route[:2], response.text[:200])
            assert leaked(response, ids) == [], (route[:2], response.text[:300])
    # The same address can be added by anyone: as a website of their own that nobody has proven yet.
    route = ("POST", "/sites", {"url": "{address}"}, "")
    added = ok(call(client, theirs, route, {"address": shop_origin}, OUTSIDER), 201)["site"]
    assert added["status"] == "pending" and added["id"] != ids["site_id"]
    assert digests(org) == before


def test_a_member_is_refused_exactly_the_admin_changes_and_can_do_the_rest(
    client, victim, db, google, monkeypatch
):
    org, ids = victim
    monkeypatch.setattr(pdf, "print_pdf", lambda *args, **kwargs: b"%PDF-1.7 not printed in this test")
    ids |= search.world(client, org, ADMIN, "isolation", google)
    before = digests(org)
    admins, rest = [], []
    for routes, admin_only, send in (
        (ROUTES, ADMIN_ONLY, call),
        (search.ROUTES, SEARCH_ADMIN_ONLY, search.call),
    ):
        for route in routes:
            (admins if route[:2] in admin_only else rest).append((route, send))
    assert len(admins) == len(ADMIN_ONLY) + len(SEARCH_ADMIN_ONLY)
    for route, send in admins:
        response = send(client, org, route, ids, MEMBER)
        assert response.status_code == 403, (route[:2], response.status_code, response.text[:200])
        assert response.json()["error"]["code"] == "forbidden", route[:2]
    # The refusals changed nothing. The history has only gained the refusals themselves.
    after = digests(org)
    assert {t for t in before if before[t] != after[t]} <= {"audit_events"}
    member = db.scalar(select(User.id).where(User.email == MEMBER))
    outcomes = db.scalars(select(AuditEvent.outcome).where(AuditEvent.actor_user_id == member))
    assert set(outcomes) == {"refused"}

    # Every other route is a member's too: reading first, as the rest changes what there is to read.
    for route, send in rest:
        if route[0] == "GET":
            response = send(client, org, route, ids, MEMBER)
            # The table compares a performance file with itself, which is no comparison for anyone.
            expected = 422 if "target={performance_id}" in route[3] else 200
            assert response.status_code == expected, (route[:2], response.status_code, response.text[:200])
    for route, send in rest:
        if route[0] != "GET":
            response = send(client, org, route, ids, MEMBER)
            assert response.status_code not in (401, 403) and response.status_code < 500, (
                route[:2],
                response.status_code,
                response.text[:200],
            )


def test_a_user_of_two_organizations_has_each_ones_own_records_and_role(
    client, db, google, shop_origin, other_origin
):
    user, first = make_identity(db, ADMIN, "First test organization")
    second = Organization(name="Second test organization")
    db.add(second)
    db.flush()
    db.add(Membership(organization_id=second.id, user_id=user.id, role="admin"))
    db.commit()
    websites = ((first, shop_origin), (second, other_origin))
    sites = {o.name: str(make_authorized_site(db, o, user, address).id) for o, address in websites}
    projects = {o.name: new_project(client, o, f"{o.name} project")["id"] for o in (first, second)}
    connect_own(client, first, ADMIN, google)  # only the first is connected to Search Console
    db.execute(update(Membership).where(Membership.organization_id == second.id).values(role="member"))
    db.commit()

    def read(org, path: str) -> object:
        return ok(client.get(f"/v1/orgs/{org.id}{path}", headers=as_user(ADMIN)))

    organizations = ok(client.get("/v1/me", headers=as_user(ADMIN)))["organizations"]
    assert [(o["id"], o["name"], o["role"]) for o in organizations] == [
        (str(first.id), first.name, "admin"),
        (str(second.id), second.name, "member"),
    ]
    for org, other in ((first, second), (second, first)):
        # Each address shows its own organization's records only, though the user may read both.
        assert [s["id"] for s in read(org, "/sites")] == [sites[org.name]]
        assert [s["site"]["id"] for s in read(org, "/website/overview")["sites"]] == [sites[org.name]]
        assert [p["id"] for p in read(org, "/search/projects")["items"]] == [projects[org.name]]
        for path in (f"/sites/{sites[other.name]}", f"/search/projects/{projects[other.name]}/overview"):
            assert not_found(client.get(f"/v1/orgs/{org.id}{path}", headers=as_user(ADMIN))), path
    assert read(first, "/search/settings")["isAdmin"] is True
    assert read(second, "/search/settings")["isAdmin"] is False
    assert read(first, "/search/gsc")["connection"]["status"] == "active"
    unconnected = read(second, "/search/gsc")
    assert unconnected["connection"] is None and unconnected["properties"] == []

    # The role is the one held in the organization of the address.
    for org, crawled, deleted in ((first, 202, 204), (second, 403, 403)):
        start = client.post(
            f"/v1/orgs/{org.id}/sites/{sites[org.name]}/crawls", json={}, headers=as_user(ADMIN)
        )
        assert start.status_code == crawled, start.text
        remove = client.post(
            search_url(org, f"/projects/{projects[org.name]}/delete"),
            json={"confirmName": f"{org.name} project"},
            headers=as_user(ADMIN),
        )
        assert remove.status_code == deleted, remove.text

    # A membership that ends counts from the next request on.
    db.execute(delete(Membership).where(Membership.organization_id == second.id))
    db.commit()
    assert not_found(client.get(f"/v1/orgs/{second.id}/sites", headers=as_user(ADMIN)))
    assert not_found(client.get(search_url(second, "/projects"), headers=as_user(ADMIN)))
    left = ok(client.get("/v1/me", headers=as_user(ADMIN)))["organizations"]
    assert [o["id"] for o in left] == [str(first.id)]
