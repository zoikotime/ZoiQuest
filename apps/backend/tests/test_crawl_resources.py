"""Supporting resources: a site's sitemaps and robots.txt are read as such, never queued as pages,
and a link to them is recorded with the status they answered. A crawl that used exactly its page
limit with nothing left to fetch is finished, not cut short."""

from tests.support.local_site import RESOURCE_SITEMAP_ONLY
from tests.test_crawls import client, crawl_and_run, rows, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

PAGES = 3 + len(RESOURCE_SITEMAP_ONLY)  # the home page, /res/a, /res/b and the sitemap-only pages


def resources_site(shop) -> None:
    shop.state.home_mode = "resources"
    shop.state.sitemap_mode = "resources"


def test_linked_sitemap_and_robots_txt_are_read_once_and_not_crawled_as_pages(
    client, setup, settings, db, shop
):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["status"] == "completed" and crawl["endReason"] == "finished"
    # Each file was requested once: as robots.txt and as a sitemap, never again as a page.
    assert shop.state.requests.count("/robots.txt") == 1
    assert shop.state.requests.count("/sitemap.xml") == 1
    urls = rows(db, crawl["id"])
    sitemap, robots = urls["sitemap.xml"], urls["robots.txt"]
    assert (sitemap.status, sitemap.reason, sitemap.http_status) == ("skipped", "sitemap_file", 200)
    assert (robots.status, robots.reason, robots.http_status) == ("skipped", "robots_file", 200)
    progress = crawl["progress"]
    assert progress["supportingResources"] == 2
    assert progress["pagesAnalysed"] == PAGES
    # Not counted as pages left behind: coverage is complete, recorded under the current definition.
    assert crawl["coverage"]["state"] == "complete" and crawl["coverage"]["reason"] is None
    assert crawl["coverage"]["basis"] == "recorded"
    assert crawl["coverage"]["recorded"] == {"state": "complete", "reason": None}


def test_a_crawl_that_used_exactly_its_page_limit_with_nothing_left_is_finished(
    client, setup, settings, db, shop
):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=PAGES)
    assert crawl["endReason"] == "finished"
    assert crawl["coverage"]["state"] == "complete"
    assert crawl["progress"]["pagesAnalysed"] == PAGES


def test_a_page_left_at_the_limit_still_makes_coverage_partial(client, setup, settings, db, shop):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=PAGES - 1)
    assert crawl["endReason"] == "page_limit"
    assert crawl["coverage"] == {
        "state": "partial",
        "reason": "page_limit",
        "basis": "recorded",
        "recorded": {"state": "partial", "reason": "page_limit"},
        "reviewedAt": None,
    }
    # The resources are still resources, not pages skipped at the limit.
    urls = rows(db, crawl["id"])
    assert urls["sitemap.xml"].reason == "sitemap_file" and urls["robots.txt"].reason == "robots_file"
    left = [u for u in urls.values() if u.status == "skipped" and u.reason == "page_limit"]
    assert len(left) == 1


def test_a_missing_sitemap_linked_from_a_page_is_recorded_with_its_answer(client, setup, settings, db, shop):
    """A sitemap that answered 404 is still a supporting resource: its answer is recorded, and it
    is not requested again as a page."""
    resources_site(shop)
    shop.state.sitemap_mode = "missing"
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    sitemap = rows(db, crawl["id"])["sitemap.xml"]
    assert (sitemap.status, sitemap.reason, sitemap.http_status) == ("skipped", "sitemap_file", 404)
    assert shop.state.requests.count("/sitemap.xml") == 1
