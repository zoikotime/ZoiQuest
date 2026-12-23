"""Recurring causes across a crawl's findings (app.checks.patterns). Synthetic data only."""

import uuid
from collections import namedtuple
from types import SimpleNamespace

from app.checks.patterns import patterns, section_of, shared_facts
from app.worker import run_once
from tests.test_crawls import OUTSIDER, H, client, make_runner, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

Row = namedtuple("Row", "rule_id crawl_url_id url evidence")


def test_a_section_is_the_first_segment_of_the_pages_below_it():
    assert section_of("https://a.test/blog/post") == "/blog/"
    assert section_of("https://a.test/blog/2024/post?page=2") == "/blog/"
    assert section_of("https://a.test/blog/") is None  # the section's own page
    assert section_of("https://a.test/about") is None
    assert section_of("https://a.test/") is None
    assert section_of("https://a.test") is None


def test_shared_facts_come_from_lists_of_items_and_blocking_rules():
    evidence = {
        "images": {"items": ["https://a.test/logo.png", None, ""], "total": 3},
        "brokenLinks": {"items": [{"url": "https://b.test/x", "status": 404}]},
        "links": {"items": [{"href": "https://a.test/y", "images": ["https://a.test/i.png"]}]},
        "linkedFrom": {"items": ["https://a.test/source"]},  # where it is linked from: not a cause
        "blocked": [{"rule": "Disallow: /search", "crawler": "Googlebot"}],
        "h1": {"items": ["Shop now"]},
        "chain": [{"url": "https://a.test/r", "status": 301}],
        "range": [10, 60],
    }
    assert shared_facts(evidence) == {
        ("item", "https://a.test/logo.png"),
        ("item", "https://b.test/x"),
        ("item", "https://a.test/y"),
        ("item", "Shop now"),
        ("robots_rule", "Disallow: /search"),
    }
    assert shared_facts(None) == set() and shared_facts({"items": "not a list"}) == set()


class _Rows(list):
    def all(self):
        return self


class _Session:
    """Answers the two queries patterns() makes: the run's page findings, then the read pages."""

    def __init__(self, findings: list[Row], read: list[str]) -> None:
        self.answers = [_Rows(findings), _Rows([(url,) for url in read])]

    def execute(self, statement):
        return self.answers.pop(0)


def _result(rule_id, severity, passed, errors):
    return SimpleNamespace(rule_id=rule_id, severity=severity, passed=passed, errors=errors, warnings=0)


def test_site_wide_section_and_shared_causes():
    site = "https://shop.test"
    read = [f"{site}/blog/post-{i}" for i in range(10)] + [f"{site}/shop/item-{i}" for i in range(10)]
    hero = f"{site}/img/hero.png"
    findings = [
        # Images without a name: 8 of the 10 blog posts, 7 of them with the same image, and one shop page.
        *(Row("images.alt_missing", i, read[i], {"images": {"items": [hero]}}) for i in range(7)),
        Row("images.alt_missing", 7, read[7], {"images": {"items": [f"{site}/img/side.png"]}}),
        Row("images.alt_missing", 15, read[15], {"images": {"items": [f"{site}/img/other.png"]}}),
        # No description: 19 of 20 pages, blog and shop alike.
        *(Row("meta.description_missing", i, read[i], {"descriptionTags": 0}) for i in range(19)),
        # Two pages only: below every threshold.
        *(Row("headings.h1_missing", i, read[i], {"h1Elements": 0}) for i in (10, 11)),
    ]
    results = [
        _result("images.alt_missing", "low", passed=11, errors=9),
        _result("meta.description_missing", "medium", passed=1, errors=19),
        _result("headings.h1_missing", "medium", passed=18, errors=2),
    ]
    run = SimpleNamespace(id=1, organization_id=uuid.uuid4(), crawl_id=uuid.uuid4())
    found = patterns(_Session(findings, read), run, results)
    summary = [(p["kind"], p["rule_id"], p["value"], p["pages"], p["out_of"]) for p in found]
    assert summary == [
        # Most severe first, then the most pages.
        ("site_wide", "meta.description_missing", None, 19, 20),
        ("section", "images.alt_missing", "/blog/", 8, 10),
        ("shared_value", "images.alt_missing", hero, 7, 9),
    ]
    # A rule that fails nearly everywhere has no section patterns, though the blog is affected too.
    assert all(p["basis"] == "inferred" and len(p["examples"]) <= 5 for p in found)
    shared = found[2]
    assert "same image" in shared["explanation"]
    assert [e["url"] for e in shared["examples"]] == sorted(read[:7])[:5]


def test_a_crawl_s_patterns_and_the_recommendations_that_use_them(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site)
    assert run_once(make_runner(settings, live_analysis_enabled=False))
    base = f"/v1/orgs/{org.id}/crawls/{crawl['id']}"
    body = client.get(f"{base}/checks/patterns", headers=H).json()
    assert body["preliminary"] is False and body["total"] == len(body["items"]) > 0
    by_rule = {p["ruleId"]: p for p in body["items"]}
    # The test site's template has no Open Graph tags: every page read lacks them.
    social = by_rule["meta.social_missing"]
    assert social["kind"] == "site_wide" and social["pages"] == social["outOf"] >= 5
    assert "template" in social["explanation"]
    # Thin pages everywhere point to unseen text first, not to one template change.
    assert "missing from their HTML" in by_rule["content.thin"]["explanation"]
    recommendations = client.get(f"{base}/recommendations", headers=H).json()
    [item] = [r for r in recommendations["items"] if r["ruleId"] == "meta.social_missing"]
    assert [c["id"] for c in item["causes"]] == [social["id"]]
    outsider = {"X-ZoiQuest-Test-User": OUTSIDER}
    assert client.get(f"{base}/checks/patterns", headers=outsider).status_code in (403, 404)
    assert client.get(f"{base}/recommendations", headers=outsider).status_code in (403, 404)
