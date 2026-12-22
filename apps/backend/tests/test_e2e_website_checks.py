"""The website workflow end to end, through the API only, on the local test website: register a
site, prove ownership, authorize crawling, crawl, read the technical checks and findings, inspect
a finding's evidence against the stored page, compare crawls, and follow findings that appear and
are resolved. Synthetic test data on this computer only."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models import PageSnapshot
from app.worker import run_once
from tests.support.factories import make_identity
from tests.test_crawls import make_runner

ADMIN, MEMBER, OUTSIDER = "admin@zoiquest.test", "member@zoiquest.test", "outsider@zoiquest.test"


@pytest.fixture
def client(db) -> TestClient:
    return TestClient(create_app())


def as_user(email: str) -> dict:
    return {"X-ZoiQuest-Test-User": email}


def test_the_whole_workflow(client, db, settings, shop, shop_origin):
    _, org = make_identity(db, ADMIN, "Fernway test organization")
    make_identity(db, MEMBER, org=org, role="member")
    make_identity(db, OUTSIDER, "Another test organization")
    api = f"/v1/orgs/{org.id}"
    admin = as_user(ADMIN)

    def get(path, user=ADMIN, **params):
        response = client.get(f"{api}{path}", headers=as_user(user), params=params or None)
        assert response.status_code == 200, (path, response.status_code, response.text[:300])
        return response.json()

    # 1. Register the site and prove ownership with the file the site serves, then authorize.
    registered = client.post(f"{api}/sites", json={"url": shop_origin}, headers=admin)
    assert registered.status_code == 201, registered.text
    site_id = registered.json()["site"]["id"]
    crawl_refused = client.post(f"{api}/sites/{site_id}/crawls", json={}, headers=admin)
    assert crawl_refused.status_code in (403, 409)  # not proven and authorized yet
    shop.state.well_known = registered.json()["challenge"]["token"]
    verified = client.post(f"{api}/sites/{site_id}/verify", json={"method": "well_known_file"}, headers=admin)
    assert verified.status_code == 200 and verified.json()["status"] == "verified"
    assert client.post(f"{api}/sites/{site_id}/authorize", headers=admin).status_code == 200

    def crawl() -> dict:
        started = client.post(f"{api}/sites/{site_id}/crawls", json={}, headers=admin)
        assert started.status_code == 202, started.text
        assert run_once(make_runner(settings))  # the crawl, then its checks
        return get(f"/crawls/{started.json()['id']}")

    # 2. Crawl; the worker checks the crawl when it finishes.
    first = crawl()
    assert first["status"] == "completed"
    checks = get(f"/crawls/{first['id']}/checks")
    assert checks["state"] == "completed"
    assert checks["run"]["coverage"]["state"] == first["coverage"]["state"]
    assert checks["run"]["compared"]["method"] is None  # the first crawl: nothing to compare
    by_rule = {r["ruleId"]: r for r in checks["rules"]}
    # Addresses robots.txt kept the crawler from are not checked, never passed.
    assert by_rule["http.server_error"]["notCheckedReasons"]["blocked_by_robots"] == 3

    # 3. Findings, and one finding's evidence checked against the stored page.
    alt = get(f"/crawls/{first['id']}/checks/findings", rule="images.alt_missing")["items"]
    assert [f["url"] for f in alt] == [shop_origin + "/"]
    detail = get(f"/crawls/{first['id']}/checks/findings/{alt[0]['id']}")
    [image] = detail["evidence"]["images"]["items"]
    assert detail["rule"]["why"] and detail["rule"]["fix"]
    home = db.scalar(select(PageSnapshot.id).where(PageSnapshot.crawl_url_id == alt[0]["crawlUrlId"]))
    html = client.get(f"{api}/crawls/{first['id']}/pages/{home}/content", headers=admin)
    assert html.status_code == 200
    stored = html.content.decode()
    tag = next(t for t in stored.split("<img")[1:] if image.rsplit("/", 1)[1] in t.split(">", 1)[0])
    assert " alt=" not in tag.split(">", 1)[0]  # the stored HTML has no alt on that image
    page_findings = get(f"/crawls/{first['id']}/pages/{home}/findings")
    assert "images.alt_missing" in {f["ruleId"] for f in page_findings["items"]}

    # 4. The site starts failing: errors are new, and what could not be read is not rechecked.
    shop.state.pages_fail = True
    failing = crawl()
    new = get(f"/crawls/{failing['id']}/checks/findings", change="new", rule="http.server_error", limit=200)
    assert new["total"] >= 1 and {f["previousOutcome"] for f in new["items"]} == {"passed"}
    gone = get(f"/crawls/{failing['id']}/checks/resolutions", limit=200)
    assert gone["comparedCrawlId"] == first["id"]
    assert "resolved" not in {g["state"] for g in gone["items"]}

    # 5. Fixed again: the errors are resolved, checked again and passed.
    shop.state.pages_fail = False
    fixed = crawl()
    resolved = get(f"/crawls/{fixed['id']}/checks/resolutions", state="resolved", rule="http.server_error")
    assert {g["url"] for g in resolved["items"]} == {f["url"] for f in new["items"]}

    # 6. Pin the first crawl as the baseline: pages and findings are compared with it.
    assert client.post(f"{api}/crawls/{first['id']}/pin", headers=admin).status_code == 200
    pages = get(f"/sites/{site_id}/comparisons")
    assert (pages["base"]["id"], pages["target"]["id"], pages["baseChosen"]) == (
        first["id"],
        fixed["id"],
        "pinned",
    )
    changes = get(f"/sites/{site_id}/checks/changes", change="persisting", limit=200)
    assert (changes["base"]["id"], changes["target"]["id"]) == (first["id"], fixed["id"])
    assert changes["method"] == "computed" and changes["counts"]["findings"]["new"] == 0
    assert changes["counts"]["gone"]["resolved"] == 0  # the same site as the baseline
    assert "images.alt_missing" in {i["ruleId"] for i in changes["items"]}

    # 7. Members read everything; another organization finds nothing.
    assert get(f"/crawls/{fixed['id']}/checks/findings", user=MEMBER)["total"] >= 1
    for path in (f"/crawls/{fixed['id']}/checks", f"/sites/{site_id}/checks/changes"):
        assert client.get(f"{api}{path}", headers=as_user(OUTSIDER)).status_code == 404
