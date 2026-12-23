"""The collectors around ZoiQuest's crawler: Crawl4AI renders pages that may need JavaScript, in a
browser whose every request goes through the safe fetcher, and Crawlee checks external links and
images once the pages are crawled. What they record feeds the JavaScript, link and image rules."""

import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import LinkCheck, PageRender
from tests.conftest import OTHER
from tests.test_crawls import ADMIN, client, crawl_and_run, make_runner, rows, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}
EDGE = (
    Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
    Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
)
HAS_EDGE = any(p.exists() for p in EDGE) or shutil.which("msedge") is not None


def path_of(url: str) -> str:
    return url.split("/", 3)[3]


def findings(client, org, crawl_id, rule) -> list[dict]:
    base = f"/v1/orgs/{org.id}/crawls/{crawl_id}/checks/findings"
    items = client.get(base, params={"rule": rule}, headers=H).json()["items"]
    return [client.get(f"{base}/{f['id']}", headers=H).json() for f in items]


@pytest.mark.skipif(not HAS_EDGE, reason="rendering needs Microsoft Edge, which is not installed here")
def test_rendering_finds_what_javascript_adds_and_refuses_private_addresses(
    client, setup, settings, db, shop
):
    shop.state.home_mode = "render"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    runner = make_runner(settings, render_mode="auto", render_max_pages=2)
    crawl = crawl_and_run(client, org, site, settings, runner=runner, maxPages=10)
    assert crawl["status"] == "completed", crawl
    rendering = crawl["rendering"]
    assert (rendering["engine"], rendering["siteNeedsJavaScript"], rendering["pagesRendered"]) == (
        "crawl4ai",
        True,
        2,
    )
    home = db.scalar(
        select(PageRender).where(PageRender.crawl_id == crawl["id"], PageRender.reason == "home_page")
    )
    assert (home.status, home.needs_javascript) == ("rendered", True)
    comparison = home.comparison
    assert comparison["renderedOnlyLinks"] == 6
    assert comparison["rendered"]["words"] - comparison["raw"]["words"] >= 200
    assert comparison["rendered"]["h1"] == "Shell"
    # Every request of the page went through the safe fetcher: its script loaded, and the script's
    # requests to a loopback port and to the cloud metadata address were refused.
    assert home.requests["made"] == 3 and home.requests["refused"] == {"refused": 2}
    assert "/js/app.js" in shop.state.requests

    # The links that only rendering showed are crawled as well.
    urls = rows(db, crawl["id"])
    assert {p for p, r in urls.items() if r.source == "rendered_link"} == {
        f"js/page-{n}" for n in range(1, 7)
    }
    assert "/js/page-1" in shop.state.requests

    content = findings(client, org, crawl["id"], "javascript.content_after_rendering")
    assert [path_of(f["url"]) for f in content] == [""]
    assert content[0]["evidence"]["wordsAfterRendering"] - content[0]["evidence"]["wordsInHtml"] >= 200
    links = findings(client, org, crawl["id"], "javascript.links_after_rendering")
    assert [path_of(f["url"]) for f in links] == [""] and links[0]["evidence"]["linksOnlyAfterRendering"] == 6


def test_link_and_image_checks_find_broken_links_and_large_images(
    client, setup, settings, db, shop, other_origin
):
    shop.state.home_mode = "verify"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    runner = make_runner(
        settings,
        verify_enabled=True,
        verify_host_delay_ms=500,
        verify_max_requests=20,
        verify_timeout_seconds=5,
    )
    crawl = crawl_and_run(client, org, site, settings, runner=runner)
    verification = crawl["verification"]
    assert (verification["status"], verification["engine"], verification["targets"]) == (
        "completed",
        "crawlee",
        5,
    )
    checks = {
        (c.kind, path_of(c.url)): (c.status, c.http_status)
        for c in db.scalars(select(LinkCheck).where(LinkCheck.crawl_id == crawl["id"]))
    }
    assert checks == {
        ("external_link", ""): ("ok", 200),
        ("external_link", "no-such-page"): ("broken", 404),
        ("image", "image.png"): ("ok", 200),
        ("image", "missing.png"): ("broken", 404),
        ("image", "large.png"): ("ok", 200),
    }
    # The other site's robots.txt is read before any of its addresses is asked for.
    assert OTHER.state.requests[0] == "/robots.txt" and OTHER.state.requests.count("/robots.txt") == 1

    [broken] = findings(client, org, crawl["id"], "links.broken_external")
    assert path_of(broken["url"]) == "" and broken["kind"] == "error"
    assert [(path_of(b["url"]), b["status"]) for b in broken["evidence"]["brokenLinks"]["items"]] == [
        ("no-such-page", 404)
    ]
    [image] = findings(client, org, crawl["id"], "images.broken")
    assert [path_of(b["url"]) for b in image["evidence"]["brokenImages"]["items"]] == ["missing.png"]
    [large] = findings(client, org, crawl["id"], "images.large_file")
    assert large["kind"] == "warning" and "large.png" in str(large["evidence"])
