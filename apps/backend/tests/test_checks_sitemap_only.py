"""The sitemap-only page rule and the revised noindex rules, on crawls of the local test site's
"resources" variant: pages its sitemap lists that no followed link reaches, one linked only with
rel="nofollow", one linked only from a page that asks crawlers not to follow its links, one that asks
not to be indexed, and one whose canonical is another page."""

from tests.test_checks_runs import findings_of, results_of, run_of
from tests.test_crawl_resources import PAGES, resources_site
from tests.test_crawls import client, crawl_and_run, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls


def by_path(findings) -> dict:
    return {"/" + f.url.split("/", 3)[3]: f for f in findings}


def paths_of(evidence_urls) -> list[str]:
    return ["/" + u.split("/", 3)[3] for u in evidence_urls]


def test_pages_reached_only_through_the_sitemap_are_reported(client, setup, settings, db, shop):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    found = by_path(findings_of(db, run.id, "links.sitemap_only"))
    assert sorted(found) == ["/res/from-nofollow-page", "/res/nofollow-only", "/res/sitemap-only"]
    for f in found.values():
        assert (f.severity, f.kind, f.subject) == ("low", "warning", "page")
        assert f.evidence["inSitemap"] is True and f.evidence["followedLinks"] == 0
        assert f.evidence["linkingPagesChecked"] == PAGES
    # rel="nofollow" links and links on a page that says nofollow do not count, and are shown.
    assert paths_of(found["/res/nofollow-only"].evidence["nofollowLinkedFrom"]["items"]) == ["/res/a"]
    assert paths_of(found["/res/from-nofollow-page"].evidence["nofollowLinkedFrom"]["items"]) == ["/res/b"]
    assert found["/res/sitemap-only"].evidence["nofollowLinkedFrom"] == {"items": [], "total": 0}

    result = results_of(db, run.id)["links.sitemap_only"]
    assert result.state == "issues" and result.warnings == 3 and result.errors == 0
    # /res/a and /res/b are linked from the home page.
    assert result.passed == 2
    reasons = result.not_applicable_reasons
    assert reasons["home_page"] == 1
    assert reasons["noindex"] == 1  # /res/noindex-listed
    assert reasons["canonical_elsewhere"] == 1  # /res/canonical-elsewhere
    assert result.not_checked == 0


def test_the_rule_is_not_checked_when_coverage_is_not_complete(client, setup, settings, db, shop):
    """A page the crawl did not reach could link to a listed page: nothing is reported."""
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=PAGES - 1)
    assert crawl["coverage"]["state"] == "partial"
    run = run_of(db, crawl["id"])
    assert findings_of(db, run.id, "links.sitemap_only") == []
    result = results_of(db, run.id)["links.sitemap_only"]
    assert result.state in ("not_checked", "incomplete")
    assert result.not_checked_reasons.get("coverage_incomplete", 0) >= 1
    assert result.passed == 0  # never passed on a partial crawl


def test_a_noindex_page_in_the_sitemap_is_one_high_error_not_two(client, setup, settings, db, shop):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    [listed] = findings_of(db, run.id, "sitemap.entry_noindex")
    assert listed.url.endswith("/res/noindex-listed")
    assert (listed.severity, listed.kind) == ("high", "error")
    # The conflict rule now reports only pages that other pages name as canonical or alternate.
    assert findings_of(db, run.id, "index.noindex_conflict") == []
    # An intentional noindex is low: it is reported so the owner can confirm it is intended.
    [noindex] = findings_of(db, run.id, "index.noindex")
    assert noindex.url.endswith("/res/noindex-listed") and noindex.severity == "low"
