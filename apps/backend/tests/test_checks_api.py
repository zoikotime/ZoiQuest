"""Reading technical check results through the API, on real crawls of the local test website: a
crawl's checks and rule results, findings and gone findings with pagination and filters, a page's
findings, the rule catalogue, findings between two crawls (the pinned baseline by default),
re-running checks, authorization and tenant separation."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.checks.engine import RULES, RULESET_VERSION
from app.models import AuditEvent, Crawl, Organization, PageSnapshot, TechnicalCheckRun, User
from app.storage import retention
from app.worker import run_once
from tests.support.factories import make_authorized_site, make_identity
from tests.test_crawls import ADMIN, OUTSIDER, client, crawl_and_run, make_runner, rows, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

MEMBER = "member@zoiquest.test"


def get(client, path, user=ADMIN, **params):
    return client.get(path, headers={"X-ZoiQuest-Test-User": user} if user else {}, params=params or None)


def post(client, path, user=ADMIN):
    return client.post(path, headers={"X-ZoiQuest-Test-User": user} if user else {})


def base(org) -> str:
    return f"/v1/orgs/{org.id}"


def walk(client, path, limit, **params) -> tuple[list[dict], int]:
    """Every item, following nextCursor; returns the items and the reported total."""
    items, cursor, total = [], None, None
    for _ in range(1000):
        body = get(client, path, limit=limit, **({"cursor": cursor} if cursor else {}), **params).json()
        items += body["items"]
        total = body["total"]
        cursor = body["nextCursor"]
        if cursor is None:
            return items, total
    raise AssertionError("The cursor never ended.")


def page_id(db, crawl, path: str) -> int:
    address = rows(db, crawl["id"])[path]
    return db.scalar(select(PageSnapshot.id).where(PageSnapshot.crawl_url_id == address.id))


# A crawl's checks


def test_a_crawls_checks_and_rule_results(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    body = get(client, f"{base(org)}/crawls/{crawl['id']}/checks").json()
    assert body["state"] == "completed"
    run = body["run"]
    assert run["rulesetVersion"] == run["currentRulesetVersion"] == RULESET_VERSION
    assert run["coverage"]["state"] == crawl["coverage"]["state"]
    assert run["coverageComplete"] is (crawl["coverage"]["state"] == "complete")
    assert run["compared"] == {"crawlId": None, "method": None, "changes": None}
    assert "changes" not in run["summary"] and run["summary"]["rulesTotal"] == len(RULES)
    rules = body["rules"]
    assert len(rules) == len(RULES)
    # Most severe first; the counts add up, and not checked is never counted as passed.
    ranks = ["critical", "high", "medium", "low"]
    assert [ranks.index(r["severity"]) for r in rules] == sorted(ranks.index(r["severity"]) for r in rules)
    for r in rules:
        assert r["subjects"] == r["passed"] + r["errors"] + r["warnings"] + r["notChecked"], r["ruleId"]
        assert r["title"] and r["group"]
        if r["state"] == "passed":
            assert r["notChecked"] == 0
    server = next(r for r in rules if r["ruleId"] == "http.server_error")
    assert server["state"] == "issues" and server["notCheckedReasons"]["blocked_by_robots"] == 3

    issues = get(client, f"{base(org)}/crawls/{crawl['id']}/checks", state="issues").json()["rules"]
    assert issues and {r["state"] for r in issues} == {"issues"}
    meta = get(client, f"{base(org)}/crawls/{crawl['id']}/checks", group="metadata").json()["rules"]
    assert meta and {r["group"] for r in meta} == {"metadata"}
    assert get(client, f"{base(org)}/crawls/{crawl['id']}/checks", group="nonsense").status_code == 422


def test_checks_that_do_not_exist_yet_say_why(client, setup, settings, db):
    org, site = setup
    queued = start(client, org, site)
    body = get(client, f"{base(org)}/crawls/{queued['id']}/checks").json()
    assert (body["state"], body["run"], body["rules"]) == ("crawl_not_finished", None, [])
    for path in ("findings", "resolutions"):
        response = get(client, f"{base(org)}/crawls/{queued['id']}/checks/{path}")
        assert response.status_code == 409 and response.json()["error"]["code"] == "checks_not_available"


def test_an_outdated_run_is_shown_as_outdated(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    db.execute(
        update(TechnicalCheckRun)
        .where(TechnicalCheckRun.crawl_id == uuid.UUID(crawl["id"]))
        .values(ruleset_version="1")
    )
    db.commit()
    body = get(client, f"{base(org)}/crawls/{crawl['id']}/checks").json()
    assert body["state"] == "outdated" and body["run"]["rulesetVersion"] == "1"


# Findings


def test_findings_are_paged_without_evidence_and_shown_whole_one_at_a_time(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    path = f"{base(org)}/crawls/{crawl['id']}/checks/findings"
    everything, total = walk(client, path, limit=7)
    assert len(everything) == total == len({f["id"] for f in everything}) > 7
    assert all("evidence" not in f for f in everything)
    # Never compared: the change is unknown, never "new".
    assert {(f["change"], f["previousOutcome"]) for f in everything} == {(None, None)}
    assert get(client, path, change="unknown").json()["total"] == total
    assert get(client, path, change="new").json()["total"] == 0

    high = get(client, path, severity="high", limit=200).json()
    assert high["items"] and {f["severity"] for f in high["items"]} == {"high"}
    [error] = get(client, path, rule="http.server_error").json()["items"]
    assert error["url"].endswith("/error") and error["subject"] == "page" and error["kind"] == "error"
    assert get(client, path, urlContains="/error", rule="http.server_error").json()["total"] == 1
    assert get(client, path, rule="no.such_rule").json()["total"] == 0
    assert {f["group"] for f in get(client, path, group="images", limit=200).json()["items"]} == {"images"}
    assert get(client, path, limit=0).status_code == 422
    assert get(client, path, limit=201).status_code == 422
    assert get(client, path, cursor="abc").status_code == 422

    detail = get(client, f"{path}/{error['id']}").json()
    assert detail["evidence"]["httpStatus"] == 500
    assert detail["rule"]["id"] == "http.server_error" and detail["rule"]["fix"]
    assert detail["changeDetail"] is None and detail["comparedCrawlId"] is None
    assert get(client, f"{path}/999999999").status_code == 404


def test_a_pages_findings(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    home = page_id(db, crawl, "")
    body = get(client, f"{base(org)}/crawls/{crawl['id']}/pages/{home}/findings").json()
    assert body["url"] == site.origin + "/" and body["groupsListedOnly"] is True
    rules = {f["ruleId"] for f in body["items"]}
    assert "images.alt_missing" in rules
    assert all(f["crawlUrlId"] == body["crawlUrlId"] or f["subject"] == "group" for f in body["items"])
    assert get(client, f"{base(org)}/crawls/{crawl['id']}/pages/999999999/findings").status_code == 404


def test_the_rule_catalogue(client, setup, db):
    org, _site = setup
    body = get(client, f"{base(org)}/checks/rules").json()
    assert body["rulesetVersion"] == RULESET_VERSION and body["total"] == len(RULES) == len(body["items"])
    for rule in body["items"]:
        assert rule["why"] and rule["detection"] and rule["fix"] and rule["limits"]
    indexing = get(client, f"{base(org)}/checks/rules", group="indexing").json()
    assert indexing["total"] and {r["group"] for r in indexing["items"]} == {"indexing"}


# Across crawls


def test_findings_and_gone_findings_against_the_previous_crawl(client, setup, settings, db, shop):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    shop.state.pages_fail = True
    failing = crawl_and_run(client, org, site, settings)
    checks = get(client, f"{base(org)}/crawls/{failing['id']}/checks").json()
    compared = checks["run"]["compared"]
    assert compared["crawlId"] == first["id"] and compared["method"] == "evaluated"
    assert compared["changes"]["findings"]["new"] >= 1

    path = f"{base(org)}/crawls/{failing['id']}/checks/findings"
    new = get(client, path, change="new", rule="http.server_error", limit=200).json()["items"]
    assert new and {(f["previousOutcome"], f["firstSeen"]["crawlId"]) for f in new} == {
        ("passed", failing["id"])
    }

    gone_path = f"{base(org)}/crawls/{failing['id']}/checks/resolutions"
    gone, total = walk(client, gone_path, limit=10)
    assert total == len(gone) == sum(compared["changes"]["gone"].values())
    assert all("evidence" not in g for g in gone)
    assert {g["state"] for g in gone} <= {"not_rechecked", "no_longer_applies"}
    assert {g["previousCrawlId"] for g in gone} == {first["id"]}
    body = get(client, gone_path, state="not_rechecked", rule="images.alt_missing").json()
    assert body["method"] == "evaluated" and body["comparedCrawlId"] == first["id"]
    [alt] = body["items"]
    assert (alt["reason"], alt["firstSeen"]["crawlId"]) == ("http_error", first["id"])
    detail = get(client, f"{gone_path}/{alt['id']}").json()
    assert detail["evidence"]["images"]["items"] == [site.origin + "/images/logo.png"]
    assert detail["rule"]["id"] == "images.alt_missing"
    assert get(client, f"{gone_path}/999999999").status_code == 404

    # Between the two crawls, by default: the stored comparison.
    changes = get(client, f"{base(org)}/sites/{site.id}/checks/changes").json()
    assert (changes["base"]["id"], changes["target"]["id"]) == (first["id"], failing["id"])
    assert (changes["baseChosen"], changes["method"]) == ("previous", "stored")
    assert changes["counts"]["findings"]["new"] == compared["changes"]["findings"]["new"]
    assert changes["counts"]["gone"]["not_rechecked"] == compared["changes"]["gone"]["not_rechecked"]
    assert {i["change"] for i in changes["items"]} == {"new"}


def test_the_pinned_baseline_is_compared_when_read(client, setup, settings, db, shop):
    """Failing, then healthy twice. Pinned on the failing crawl, the latest crawl is compared with
    it: the failing pages' errors are gone and resolved, judged from the latest crawl's own data."""
    org, site = setup
    shop.state.pages_fail = True
    failing = crawl_and_run(client, org, site, settings)
    shop.state.pages_fail = False
    middle = crawl_and_run(client, org, site, settings)
    latest = crawl_and_run(client, org, site, settings)
    assert post(client, f"{base(org)}/crawls/{failing['id']}/pin").status_code == 200

    path = f"{base(org)}/sites/{site.id}/checks/changes"
    body = get(client, path, change="gone").json()
    assert (body["base"]["id"], body["target"]["id"], body["baseChosen"]) == (
        failing["id"],
        latest["id"],
        "pinned",
    )
    assert body["method"] == "computed" and body["base"]["pinned"] is True
    gone = body["items"]
    server = [g for g in gone if g["ruleId"] == "http.server_error"]
    assert server and {(g["state"], g["reason"]) for g in server} == {("resolved", None)}
    assert all(g["findingId"] is None and g["baseFindingId"] == g["id"] for g in gone)
    assert body["counts"]["gone"]["resolved"] >= len(server)
    new = get(client, path, change="new", limit=200).json()
    assert "images.alt_missing" in {i["ruleId"] for i in new["items"]}
    assert all(i["previousOutcome"] is None for i in new["items"])  # not worked out for this base
    resolved = get(client, path, change="gone", state="resolved", limit=1).json()
    assert resolved["total"] == body["counts"]["gone"]["resolved"] and len(resolved["items"]) == 1
    second_page = get(
        client, path, change="gone", state="resolved", limit=1, cursor=resolved["nextCursor"]
    ).json()
    assert second_page["items"][0]["id"] > resolved["items"][0]["id"]

    # Asking for the crawl the latest was compared with gives the stored comparison.
    stored = get(client, path, base=middle["id"]).json()
    assert (stored["baseChosen"], stored["method"]) == ("requested", "stored")

    # Once retention removes the latest crawl's pages, gone findings can no longer be judged.
    retention.remove_pages(
        db,
        retention.PagesToRemove(uuid.UUID(latest["id"]), org.id, "owned", "beyond_kept"),
        datetime.now(UTC),
    )
    after = get(client, path, change="gone").json()
    assert after["method"] == "computed" and after["target"]["pagesRemoved"] is True
    assert {(g["state"], g["reason"]) for g in after["items"]} == {("undetermined", "target_pages_removed")}


def test_choosing_crawls_to_compare(client, setup, settings, db, other_origin):
    org, site = setup
    path = f"{base(org)}/sites/{site.id}/checks/changes"
    assert get(client, path).json()["error"]["code"] == "no_comparison_available"
    first = crawl_and_run(client, org, site, settings)
    assert get(client, path).json()["error"]["code"] == "no_comparison_available"  # nothing earlier
    second = crawl_and_run(client, org, site, settings)
    explicit = get(client, path, base=first["id"], target=second["id"]).json()
    assert (explicit["baseChosen"], explicit["method"]) == ("requested", "stored")
    assert get(client, path, base=second["id"], target=first["id"]).status_code == 422  # base later
    assert get(client, path, base=first["id"], target=first["id"]).status_code == 422
    assert get(client, path, base=str(uuid.uuid4())).status_code == 404
    assert get(client, path, change="moved").status_code == 422

    # A cancelled crawl is never a base.
    db.execute(update(Crawl).where(Crawl.id == uuid.UUID(first["id"])).values(status="cancelled"))
    db.commit()
    response = get(client, path, base=first["id"], target=second["id"])
    assert response.status_code == 422 and response.json()["error"]["code"] == "crawls_not_comparable"
    db.execute(update(Crawl).where(Crawl.id == uuid.UUID(first["id"])).values(status="completed"))
    db.commit()

    # A crawl of another of the organization's sites is not comparable.
    user = db.scalar(select(User).where(User.email == ADMIN))
    other_site = make_authorized_site(db, db.get(Organization, org.id), user, other_origin)
    theirs = crawl_and_run(client, org, other_site, settings)
    response = get(client, path, base=theirs["id"], target=second["id"])
    assert response.status_code == 422 and "another site" in response.json()["error"]["message"]


# Running checks again


def test_admins_run_checks_again_and_members_cannot(client, setup, settings, db):
    org, site = setup
    make_identity(db, MEMBER, org=db.get(Organization, org.id), role="member")
    crawl = crawl_and_run(client, org, site, settings)
    run_path = f"{base(org)}/crawls/{crawl['id']}/checks/run"
    before = get(client, f"{base(org)}/crawls/{crawl['id']}/checks").json()["run"]["id"]
    refused = post(client, run_path, user=MEMBER)
    assert refused.status_code == 403
    body = post(client, run_path).json()
    assert body["state"] == "completed" and body["run"]["id"] != before
    queued = start(client, org, site)
    response = post(client, f"{base(org)}/crawls/{queued['id']}/checks/run")
    assert response.status_code == 409 and response.json()["error"]["code"] == "crawl_not_finished"
    db.expire_all()
    outcomes = [
        (e.outcome, (e.detail or {}).get("code"))
        for e in db.scalars(
            select(AuditEvent).where(AuditEvent.action == "checks.run").order_by(AuditEvent.id)
        )
    ]
    assert outcomes == [("refused", "forbidden"), ("succeeded", None), ("refused", "crawl_not_finished")]


# Authorization and separation


def test_only_members_of_the_organization_can_read_checks(client, setup, settings, db, other_origin):
    org, site = setup
    make_identity(db, MEMBER, org=db.get(Organization, org.id), role="member")
    first = crawl_and_run(client, org, site, settings)
    crawl = crawl_and_run(client, org, site, settings)
    finding = get(client, f"{base(org)}/crawls/{crawl['id']}/checks/findings", limit=1).json()["items"][0]
    home = page_id(db, crawl, "")
    c = f"{base(org)}/crawls/{crawl['id']}"
    paths = [
        f"{base(org)}/checks/rules",
        f"{c}/checks",
        f"{c}/checks/findings",
        f"{c}/checks/findings/{finding['id']}",
        f"{c}/checks/resolutions",
        f"{c}/pages/{home}/findings",
        f"{base(org)}/sites/{site.id}/checks/changes",
    ]
    for path in paths:
        assert get(client, path, user=None).status_code == 401, path
        assert get(client, path, user=OUTSIDER).status_code == 404, path
        assert get(client, path, user=MEMBER).status_code == 200, path
    assert post(client, f"{c}/checks/run", user=None).status_code == 401
    assert post(client, f"{c}/checks/run", user=OUTSIDER).status_code == 404

    # Through the outsider's own organization, this organization's crawls, findings and site are
    # not found, and its crawls are never a base or target.
    theirs = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    outsider = db.scalar(select(User).where(User.email == OUTSIDER))
    their_site = make_authorized_site(db, theirs, outsider, site.origin)
    response = client.post(
        f"{base(theirs)}/sites/{their_site.id}/crawls", json={}, headers={"X-ZoiQuest-Test-User": OUTSIDER}
    )
    assert response.status_code == 202
    assert run_once(make_runner(settings))
    their_crawl = response.json()["id"]
    t = f"{base(theirs)}/crawls"
    for path in (
        f"{t}/{crawl['id']}/checks",
        f"{t}/{crawl['id']}/checks/findings",
        f"{t}/{their_crawl}/checks/findings/{finding['id']}",
        f"{t}/{their_crawl}/pages/{home}/findings",
        f"{base(theirs)}/sites/{site.id}/checks/changes",
        f"{base(theirs)}/sites/{their_site.id}/checks/changes?base={first['id']}",
        f"{base(theirs)}/sites/{their_site.id}/checks/changes?target={crawl['id']}",
    ):
        assert get(client, path, user=OUTSIDER).status_code == 404, path
    # Their own crawl's findings are theirs only.
    body = get(client, f"{t}/{their_crawl}/checks/findings", user=OUTSIDER, limit=200).json()
    mine = {f["id"] for f in walk(client, f"{c}/checks/findings", limit=200)[0]}
    assert body["items"] and not mine & {f["id"] for f in body["items"]}
