"""The PDF report: the page it prints from (escaped, self-contained, nothing estimated) and the route,
on a real crawl of the local test site's "structure" variant. Synthetic data only."""

import re
from datetime import UTC, datetime
from types import SimpleNamespace

from app.checks import insights
from app.reports import pdf
from tests.test_crawls import ADMIN, OUTSIDER, client, crawl_and_run, setup, start
from tests.test_structure import structure_site

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}


def synthetic_report(**overrides) -> dict:
    """A report as collect() returns it, for a made-up site."""
    report = {
        "host": "tea.example",
        "origin": "https://tea.example",
        "public": True,
        "analysed_at": datetime(2026, 3, 2, 10, 0, tzinfo=UTC),
        "max_pages": 25,
        "coverage": ("partial", "page_limit"),
        "ruleset_version": "9",
        "score": {
            "state": "withheld",
            "value": None,
            "withheld_reason": "too_little_judged",
            "unavailable": [{"area": "core_web_vitals", "needs": "measurements"}],
        },
        "findings": {"high": {"errors": 2, "warnings": 0}, "low": {"errors": 0, "warnings": 3}},
        "rules": {"issues": 2, "passed": 5, "incomplete": 1, "not_checked": 1, "not_applicable": 0},
        "rules_total": 9,
        "by_group": {"metadata": 3, "links": 2},
        "recommendations": [
            {
                "rule_id": "meta.title_missing",
                "group": "metadata",
                "title": "Missing <script>alert(1)</script> title",
                "severity": "high",
                "confidence": "confirmed",
                "affected": 2,
                "findings": 2,
                "judged": 20,
                "why": "Titles name the page.",
                "how": "Add a <title>.",
                "examples": [{"url": "https://tea.example/green?q=<b>", "subject": "page", "finding_id": 1}],
                "causes": [
                    {"kind": "section", "value": "/green/", "pages": 2, "out_of": 20, "explanation": ""}
                ],
            },
            {
                "rule_id": "robots.missing",
                "group": "links",
                "title": "Whole-site issue",
                "severity": "low",
                "confidence": "likely",
                "affected": 1,
                "findings": 1,
                "judged": 1,
                "why": "Why.",
                "how": "How.",
                "examples": [{"url": None, "subject": "site", "finding_id": 2}],
                "causes": [],
            },
        ],
        "overview": {
            "addresses": 30,
            "fetched": {"pages_read": 20},
            "indexability": {"known": 20, "states": [{"state": "indexable", "addresses": 18}]},
            "status": {
                "classes": [{"class": "2xx", "addresses": 20}],
                "codes": [{"status": 200, "addresses": 20}],
            },
            "depth": {"buckets": [{"depth": 0, "pages": 1}, {"depth": 1, "pages": 19}], "not_linked": None},
        },
        "links": {},
        "content": {},
        "certain": False,
        "link_checks": {"status": None, "kinds": []},
    }
    return {**report, **overrides}


def test_the_report_page_escapes_what_it_shows_and_loads_nothing():
    page = pdf.page_html(synthetic_report())
    # Text from crawled pages is shown as text, never as markup.
    assert "<script>" not in page and "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "/green?q=&lt;b&gt;" in page and "Add a &lt;title&gt;." in page
    # Self-contained: no script, stylesheet, image or frame to fetch.
    for tag in ("<script", "<link", "<img", "<iframe", "@import", "url("):
        assert tag not in page
    assert "None" not in page and "null" not in page


def test_the_report_says_what_it_could_not_judge():
    page = pdf.page_html(synthetic_report())
    assert "Not scored" in page and pdf.WITHHELD["too_little_judged"] in page
    assert "Stopped at the 25-page limit" in page and "20 pages read" in page and "30 addresses found" in page
    assert "The whole site" in page and "Metadata" in page
    assert "/green/, so start with that section" in page
    assert "Not measured by crawling: Core Web Vitals." in page
    scored = pdf.page_html(synthetic_report(score={"state": "provisional", "value": 72}))
    assert "72<span" in scored and "Needs work" in scored


def duplicate_titles(example: dict) -> dict:
    """A recommendation whose finding is a group of pages sharing one title."""
    return {
        "rule_id": "meta.title_duplicate",
        "group": "metadata",
        "title": "Duplicate title",
        "severity": "medium",
        "confidence": "confirmed",
        "affected": 3,
        "findings": 1,
        "judged": 20,
        "why": "Why.",
        "how": "How.",
        "examples": [example],
        "causes": [],
    }


def test_the_report_uses_the_dashboards_words():
    unavailable = [{"area": "keyword_demand", "needs": "a keyword data source"}]
    page = pdf.page_html(
        synthetic_report(
            coverage=("partial", "cancelled"),
            score={"state": "withheld", "value": None, "withheld_reason": None, "unavailable": unavailable},
        )
    )
    assert "Search demand for keywords" in page and "the crawl was cancelled" in page


def test_fixes_are_counted_apart_from_the_issues_they_cover():
    """One fix covers every issue its check found: 15 fixes can cover the 252 issues of the total."""
    report = synthetic_report()
    page = pdf.page_html(report)
    assert "2 fixes for 3 issues, the most important first." in page and "2 issues to fix" not in page
    page = pdf.page_html({**report, "recommendations": report["recommendations"][1:]})
    assert "1 fix for 1 issue." in page


def test_link_figures_say_how_they_are_counted():
    """400 links can point at 14 addresses, so each figure says what it counts once."""
    links = {"totals": {"internal_followed": 2825, "external": 400}}
    page = pdf.page_html(synthetic_report(links=links))
    assert (
        "2,825 internal links and 400 external links on the pages read, each address counted once per page"
        in page
    )
    assert "Each address counted once for the whole site." in page


def test_a_severity_keeps_its_dot_and_count_together():
    """Each count is one unbreakable piece, so a line never ends with a dot whose label is on the next."""
    page = pdf.page_html(synthetic_report())
    counts = re.findall(r'<span class="pill"><span class="dot"[^>]*></span>(\w+ [\d,]+)</span>', page)
    assert counts == ["High 2", "Low 3"]


def test_a_group_is_named_with_its_pages_and_what_they_share():
    group = {
        "url": "https://tea.example/a",
        "subject": "group",
        "finding_id": 3,
        "pages": ["https://tea.example/a", "https://tea.example/b", "https://tea.example/c?x=<i>"],
        "pages_total": 3,
        "shared": {"field": "title", "value": "Tea & <cakes>"},
    }
    page = pdf.page_html(synthetic_report(recommendations=[duplicate_titles(group)]))
    assert "These 3 pages share the title “Tea &amp; &lt;cakes&gt;”:" in page
    assert all(path in page for path in ("<li>/a</li>", "<li>/b</li>", "<li>/c?x=&lt;i&gt;</li>"))
    assert "and the pages that share it" not in page


def test_a_group_says_how_many_pages_it_does_not_name():
    example = {"url": "https://tea.example/a", "subject": "group", "finding_id": 3}
    stored = {
        "title": "Tea",
        "pages": {"items": [{"url": "https://tea.example/a"}, {"url": "https://tea.example/b"}], "total": 60},
    }
    named = insights.group_pages(example, stored)
    # The evidence names 2 of the 60 pages; the report says how many it does not name.
    page = pdf.page_html(synthetic_report(recommendations=[duplicate_titles(named)]))
    assert "These 60 pages share the title “Tea”:" in page and "and 58 more" in page


def test_issues_by_category_count_issues_as_the_issue_total_does():
    """A group of 5 pages sharing a title is one issue, as in the total of issues found, and a rule no
    longer defined still counts, under other checks, so the categories add up to that total."""
    results = [
        SimpleNamespace(rule_id="meta.title_duplicate", errors=5, warnings=0, findings=1),
        SimpleNamespace(rule_id="meta.title_missing", errors=2, warnings=0, findings=2),
        SimpleNamespace(rule_id="content.near_duplicate", errors=0, warnings=2, findings=1),
        SimpleNamespace(rule_id="links.deep_page", errors=0, warnings=0, findings=0),
        SimpleNamespace(rule_id="retired.rule", errors=1, warnings=0, findings=1),
    ]
    assert pdf.issues_by_group(results) == {"metadata": 3, "content": 1, "other": 1}
    assert sum(pdf.issues_by_group(results).values()) == sum(r.findings for r in results)
    assert pdf._group("other") == "Other checks"


def test_recommendations_say_whether_the_issue_is_confirmed_or_to_be_checked():
    page = pdf.page_html(synthetic_report())
    assert ">Confirmed issue<" in page and ">Likely issue: check before changing<" in page
    assert ">Likely<" not in page and ">Confirmed<" not in page


def test_the_report_counts_checks_in_five_states():
    page = pdf.page_html(synthetic_report())
    assert "9 checks: 2 found issues, 5 passed, 1 incomplete, 1 not checked and 0 not applicable." in page
    for state in ("Incomplete:", "Not checked:", "Not applicable:"):
        assert state in page


def test_the_score_says_what_it_counts_and_what_lowered_it():
    score = {
        "state": "provisional",
        "value": 98,
        "rules_counted": 68,
        "rules_with_issues": 12,
        "top_deductions": [
            {"rule_id": "meta.title_duplicate", "severity": "medium", "pass_share": 0.9, "points": 0.81},
            {"rule_id": "retired.rule", "severity": "low", "pass_share": 0.5, "points": 0.2},
        ],
        "unavailable": [],
    }
    page = pdf.page_html(synthetic_report(score=score))
    assert "98<span" in page and "12 of 68 scored checks found issues" in page
    # The weights are not approved yet, so the score says so wherever it is shown.
    assert "Good (provisional)</div>" in page and "It is provisional" in page
    assert "provisional" not in pdf.page_html(synthetic_report())  # no score is given
    assert "it counts checks, not issues" in page
    assert "Lowered most by: Duplicate title (medium)." in page


def test_topics_are_listed_by_the_pages_that_use_them():
    topics = [
        {"term": "rooms", "pages": 12, "weight": 9.0},
        {"term": "booking", "pages": 30, "weight": 8.0},
        {"term": "avail", "pages": 5, "weight": 7.0},
        {"term": "hotel", "pages": 30, "weight": 6.0},
    ]
    page = pdf.page_html(synthetic_report(content={"evaluated": True, "topics": topics}))
    shown = ["booking", "hotel", "rooms", "avail"]  # by pages, then by how much the text is about them
    positions = [page.index(f"<span>{term} ") for term in shown]
    assert positions == sorted(positions)
    assert "<span>booking · 30 pages</span>" in page and "<span>avail · 5 pages</span>" in page
    # How the terms are chosen, in the console's words: a term used on more pages may be left out.
    assert "The terms the site's text is most about, and how many pages use them." in page


def test_the_report_pdf_through_the_api(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    path = f"/v1/orgs/{org.id}/crawls/{crawl['id']}/report.pdf"

    response = client.get(path, headers=H)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf" and response.content.startswith(b"%PDF-")
    assert response.headers["content-disposition"].startswith('attachment; filename="zoiquest-')
    assert response.headers["cache-control"] == "no-store"

    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-ZoiQuest-Test-User": OUTSIDER}).status_code == 404


def test_no_report_until_the_analysis_has_finished(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = start(client, org, site)
    response = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/report.pdf", headers=H)
    assert response.status_code == 409


def test_the_report_says_how_links_and_images_were_checked():
    links = {
        "kind": "external_link",
        "found": 14,
        "requested": 8,
        "ok": 6,
        "redirected": 1,
        "broken": 0,
        "not_verifiable": 1,
        "not_verifiable_reasons": {"http_403": 1},
        "not_requested": 6,
        "not_requested_reasons": {"robots": 5, "robots_unreachable": 1},
    }
    checks = {"status": "completed", "kinds": [links]}
    page = pdf.page_html(synthetic_report(link_checks=checks))
    assert (
        "Links to other sites: 14 found, 8 checked: 6 OK, 1 works after a redirect, "
        "1 could not be verified (1 answered 403). 6 not requested: 5 disallowed by robots.txt, "
        "1 robots.txt could not be read." in page
    )
    assert "Links and images were not checked" in pdf.page_html(
        synthetic_report(link_checks={"status": None, "kinds": []})
    )


def test_click_depths_say_how_far_they_are_exact():
    def page_with(depth):
        overview = {**synthetic_report()["overview"], "depth": depth}
        return pdf.page_html(synthetic_report(overview=overview))

    buckets = [{"depth": 0, "pages": 1}, {"depth": 1, "pages": 19}]
    # Every depth shown is at or below the depth up to which they are exact: no warning.
    assert "may be closer" not in page_with({"buckets": buckets, "exact_up_to": 2})
    assert "may be closer" not in page_with({"buckets": buckets, "exact_up_to": None})
    deeper = page_with({"buckets": [*buckets, {"depth": 4, "pages": 2}], "exact_up_to": 2})
    assert "Depths up to 2 clicks are exact; a page shown deeper may be closer" in deeper
    # An analysis from before this was recorded keeps the general warning on a partial crawl.
    assert "On a partial crawl, a page may be closer than shown." in page_with({"buckets": buckets})


def test_structured_data_counts_every_format_it_reads():
    def page_with(**structured):
        overview = {**synthetic_report()["overview"], "structured_data": structured}
        return pdf.page_html(synthetic_report(overview=overview))

    types = [{"type": "Product", "pages": 3}]
    both = page_with(pages_with_structured_data=4, pages_with_json_ld=3, pages_with_microdata=1, types=types)
    # Counted in the HTML as sent: scripts may add more, which the "No structured data" check looks at.
    assert "4 pages with structured data in the HTML (JSON-LD, microdata or RDFa): Product" in both
    assert "No page read has structured data in its HTML (JSON-LD, microdata or RDFa)" in page_with(
        pages_with_structured_data=0, pages_with_json_ld=0, pages_with_microdata=0, types=[]
    )
    # Microdata and RDFa unknown (pages read before they were recorded): JSON-LD alone, said so.
    older = page_with(pages_with_structured_data=None, pages_with_json_ld=3, types=types)
    assert "3 pages with JSON-LD structured data: Product (microdata and RDFa not recorded)" in older
