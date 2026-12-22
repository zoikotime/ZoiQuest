"""Page signals during a crawl: robots directives by crawler name, image-map links and the
Markdown size setting. Local test website only."""

from tests.test_crawls import client, crawl_and_run, make_runner, rows, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls


def signals_site(shop) -> None:
    shop.state.home_mode = "signals"
    shop.state.sitemap_mode = "missing"


def test_nofollow_applies_only_when_addressed_to_zoiquestbot(client, setup, settings, db, shop):
    signals_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    # Addressed to ZoiQuestBot by meta tag or by X-Robots-Tag: links are not followed.
    for page in ("signals/bot-nofollow", "signals/header-ours"):
        assert urls[page].message == "The page asks crawlers not to follow its links (nofollow)."
    assert "signals/not-followed-1" not in urls and "signals/not-followed-2" not in urls
    assert "/signals/not-followed-1" not in shop.state.requests
    # Addressed to another crawler, including on a separate header line: links are followed.
    assert urls["signals/followed-1"].status == "completed"
    assert urls["signals/followed-2"].status == "completed"


def test_image_map_links_are_crawled(client, setup, settings, db, shop):
    signals_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    urls = rows(db, crawl["id"])
    assert urls["signals/area-target"].status == "completed"
    assert urls["signals/area-target"].discovered_from_id == urls["signals/full"].id


def test_large_pages_are_recorded_without_markdown(client, setup, settings, db, shop):
    signals_site(shop)
    org, site = setup
    runner = make_runner(settings, markdown_max_html_bytes=10_000)
    crawl = crawl_and_run(client, org, site, settings, runner=runner)
    large = rows(db, crawl["id"])["signals/large"]
    assert (large.status, large.reason, large.title) == ("completed", None, "Large")
    assert "Markdown was not generated" in large.message
    # Not a failure: coverage is unaffected.
    assert crawl["coverage"]["state"] == "complete"
