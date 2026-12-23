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


def test_a_limited_crawl_reads_the_pages_links_reach_before_sitemap_only_addresses(
    client, setup, settings, db, shop
):
    # The sitemap lists its five sitemap-only addresses first. A crawl limited to three pages reads
    # the home page and the two pages it links to, as visitors and search engines reach the site,
    # instead of spending its pages on the sitemap's order.
    resources_site(shop)
    shop.state.sitemap_reversed = True
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=3)
    urls = rows(db, crawl["id"])
    fetched = sorted(path for path, r in urls.items() if r.fetched_at is not None and r.reason is None)
    assert fetched == ["", "res/a", "res/b"]
    for path in RESOURCE_SITEMAP_ONLY:
        row = urls[path.lstrip("/")]
        assert (row.fetched_at, row.status, row.reason) == (None, "skipped", "page_limit")
    # Link depth is how the crawler found an address. A rel="nofollow" link is a hint about the link,
    # so it still leads there; a page whose robots meta tag says nofollow has none of its links
    # followed, so it leads nowhere. Click depth, which leaves both out, is separate.
    depths = {path: urls[path.lstrip("/")].link_depth for path in RESOURCE_SITEMAP_ONLY}
    assert depths == {
        "/res/sitemap-only": None,
        "/res/nofollow-only": 2,
        "/res/from-nofollow-page": None,
        "/res/noindex-listed": None,
        "/res/canonical-elsewhere": None,
    }
    assert urls["res/a"].link_depth == urls["res/b"].link_depth == 1 and urls[""].link_depth == 0
    assert crawl["coverage"]["state"] == "partial" and crawl["coverage"]["reason"] == "page_limit"
