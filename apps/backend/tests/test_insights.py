"""The health score and recommendations: the documented formula on fixed rule results, and the API on
a real crawl of the local test site's "structure" variant."""

from types import SimpleNamespace

from app.checks import insights
from app.checks.engine import RULES
from tests.test_crawls import ADMIN, OUTSIDER, client, crawl_and_run, setup
from tests.test_structure import structure_site

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}
PER_PAGE = sorted(r for r, rule in RULES.items() if not rule.site_wide and rule.counts == "addresses")
SITE_WIDE = sorted(r for r, rule in RULES.items() if rule.site_wide)


def result(rule_id, severity, passed=0, errors=0, warnings=0, not_checked=0, not_applicable=0, state=None):
    subjects = passed + errors + warnings + not_checked
    return SimpleNamespace(
        rule_id=rule_id,
        severity=severity,
        passed=passed,
        errors=errors,
        warnings=warnings,
        not_checked=not_checked,
        not_applicable=not_applicable,
        subjects=subjects,
        state=state or ("issues" if errors or warnings else "passed"),
        findings=errors + warnings,
    )


def run(coverage="complete", status="completed"):
    return SimpleNamespace(crawl_coverage=coverage, status=status, id=1, organization_id=None)


def test_the_score_is_the_severity_weighted_pass_share():
    results = [
        result(PER_PAGE[0], "critical", passed=9, errors=1),  # share 0.9, weight 10
        result(PER_PAGE[1], "low", warnings=2),  # share 0.5 (a warning counts half), weight 1
        result(PER_PAGE[2], "high", not_checked=4, state="not_checked"),  # judged nothing: left out
    ]
    score = insights.score(run(), results)
    assert score["state"] == "provisional" and score["value"] == int(100 * (10 * 0.9 + 1 * 0.5) / 11)
    assert score["rules_counted"] == 2 and score["rules_left_out"] == {"not_checked": 1}
    assert score["top_deductions"][0]["rule_id"] == PER_PAGE[0]


def test_unchecked_subjects_neither_raise_nor_lower_the_score():
    base = [result(PER_PAGE[0], "high", passed=8, errors=2)]
    more = [result(PER_PAGE[0], "high", passed=8, errors=2, not_checked=3)]
    assert insights.score(run(), base)["value"] == insights.score(run(), more)["value"] == 80


def test_site_wide_rules_count_only_with_complete_coverage():
    results = [result(PER_PAGE[0], "low", passed=10), result(SITE_WIDE[0], "critical", passed=10)]
    partial = insights.score(run("partial"), results)
    assert partial["rules_counted"] == 1 and partial["rules_left_out"] == {"coverage_incomplete": 1}


def test_the_score_is_withheld_without_enough_evidence():
    assert (
        insights.score(run("none"), [result(PER_PAGE[0], "low", passed=1)])["withheld_reason"]
        == "no_coverage"
    )
    mostly_unchecked = [result(PER_PAGE[0], "low", passed=1, not_checked=9, state="incomplete")]
    withheld = insights.score(run(), mostly_unchecked)
    assert withheld["state"] == "withheld" and withheld["value"] is None
    assert withheld["withheld_reason"] == "too_little_judged"
    assert all(g["value"] is None for g in withheld["groups"])


def test_preliminary_results_get_no_score():
    # While the crawl runs, the results cover the pages read so far: however good they look, no score.
    results = [result(PER_PAGE[0], "low", passed=10)]
    assert insights.score(run(), results)["value"] == 100
    withheld = insights.score(run("partial", status="preliminary"), results)
    assert (withheld["state"], withheld["value"], withheld["withheld_reason"]) == (
        "withheld",
        None,
        "preliminary",
    )


def test_score_and_recommendations_through_the_api(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    base = f"/v1/orgs/{org.id}/crawls/{crawl['id']}"

    score = client.get(f"{base}/checks/score", headers=H).json()
    assert score["state"] == "provisional", score
    assert 0 <= score["value"] <= 100
    assert score["method"] == insights.METHOD and score["coverage"] == "complete"
    assert {u["area"] for u in score["unavailable"]} >= {"core_web_vitals", "rankings_and_traffic"}
    assert {g["group"] for g in score["groups"]} >= {"links", "content"}

    body = client.get(f"{base}/recommendations", headers=H).json()
    items = {i["ruleId"]: i for i in body["items"]}
    assert body["total"] == len(body["items"]) and [i["priority"] for i in body["items"]] == list(
        range(1, body["total"] + 1)
    )
    deep = items["links.deep_page"]
    assert deep["affected"] == 2 and deep["confidence"] == "likely" and deep["severity"] == "low"
    assert deep["how"] == RULES["links.deep_page"].fix and len(deep["examples"]) == 2
    finding = client.get(f"{base}/checks/findings/{deep['examples'][0]['findingId']}", headers=H)
    assert finding.status_code == 200 and finding.json()["ruleId"] == "links.deep_page"
    severities = [i["severity"] for i in body["items"]]
    assert severities == sorted(severities, key=["critical", "high", "medium", "low"].index)
    only_links = client.get(f"{base}/recommendations", params={"group": "links"}, headers=H).json()
    assert {i["group"] for i in only_links["items"]} == {"links"}

    for path in (f"{base}/checks/score", f"{base}/recommendations"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-ZoiQuest-Test-User": OUTSIDER}).status_code == 404
