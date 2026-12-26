"""Site structure on crawls of the local test site's "structure" variant: a chain five links deep, a
redirect on the way to a page, and a page linked both with and without rel="nofollow". Click depth is
worked out from stored links, never from discovery order; the deep-page and nofollow rules use it,
and the structure API reports it with how sure it is. How sure it is on incomplete data is also shown
on synthetic sites."""

from sqlalchemy import select

from app.models import CrawlUrl
from app.structure import service as structure_service
from tests.test_checks_rules import Site, _chain, _unread
from tests.test_checks_runs import findings_of, results_of, run_of
from tests.test_crawl_resources import resources_site
from tests.test_crawls import ADMIN, OUTSIDER, client, crawl_and_run, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}
DEPTHS = {"/": 0, "/st/1": 1, "/st/n": 1, "/st/target": 1, "/st/2": 2, "/st/3": 3, "/st/4": 4, "/st/5": 5}


def structure_site(shop) -> None:
    shop.state.home_mode = "structure"
    shop.state.sitemap_mode = "missing"


def path_of(url: str) -> str:
    return "/" + url.split("/", 3)[3]


def structure_pages(client, org, crawl_id, **params) -> list[dict]:
    items, cursor = [], None
    while True:
        query = {**params, "limit": 3, **({"cursor": cursor} if cursor else {})}
        body = client.get(
            f"/v1/orgs/{org.id}/crawls/{crawl_id}/structure/pages", params=query, headers=H
        ).json()
        items += body["items"]
        cursor = body["nextCursor"]
        if cursor is None:
            return items


def test_click_depth_comes_from_followed_links_and_redirects(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["coverage"]["state"] == "complete"

    pages = {path_of(p["url"]): p for p in structure_pages(client, org, crawl["id"], sort="url")}
    assert {path: p["clickDepth"] for path, p in pages.items()} == DEPTHS
    assert {p["depthStatus"] for p in pages.values()} == {"exact"}
    # The redirect is not a click: its target is one link from the home page.
    assert pages["/st/target"]["clickDepth"] == 1
    # /st/n is linked from the home page and, with rel="nofollow", from /st/1.
    assert (pages["/st/n"]["inboundFollowed"], pages["/st/n"]["inboundNofollow"]) == (1, 1)
    assert pages["/st/1"]["outboundInternal"] == 2

    # The crawler's own shortest link path agrees with the depth worked out from stored links.
    rows = db.scalars(select(CrawlUrl).where(CrawlUrl.crawl_id == crawl["id"])).all()
    recorded = {path_of(r.url): r.link_depth for r in rows if path_of(r.url) in DEPTHS}
    assert recorded == DEPTHS

    summary = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/structure", headers=H).json()
    assert summary["certain"] is True and summary["coverage"]["basis"] == "recorded"
    assert summary["depth"]["buckets"] == [
        {"depth": 0, "pages": 1},
        {"depth": 1, "pages": 3},
        {"depth": 2, "pages": 1},
        {"depth": 3, "pages": 1},
        {"depth": 4, "pages": 1},
        {"depth": 5, "pages": 1},
    ]
    assert summary["depth"]["deeperThanLimit"] == 2 and summary["depth"]["notLinked"] == 0
    assert summary["depth"]["max"] == 5 and summary["depth"]["unknown"] == 0
    assert summary["inbound"]["pagesWithoutFollowedInbound"] == 0
    assert {s["section"]: s["pages"] for s in summary["sections"]} == {"/": 1, "/st/": 7}
    assert summary["links"]["internalNofollow"] == 1


def test_deep_pages_and_nofollow_internal_links_are_reported(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])

    deep = {path_of(f.url): f for f in findings_of(db, run.id, "links.deep_page")}
    assert sorted(deep) == ["/st/4", "/st/5"]
    assert deep["/st/4"].evidence["clickDepth"] == 4 and deep["/st/4"].evidence["limit"] == 3
    assert [path_of(u) for u in deep["/st/5"].evidence["shortestPath"]] == [
        "/",
        "/st/1",
        "/st/2",
        "/st/3",
        "/st/4",
        "/st/5",
    ]
    assert {(f.severity, f.kind) for f in deep.values()} == {("low", "warning")}
    result = results_of(db, run.id)["links.deep_page"]
    assert (result.warnings, result.passed, result.not_checked) == (2, 5, 0)
    assert result.not_applicable_reasons["home_page"] == 1

    nofollow = findings_of(db, run.id, "links.nofollow_internal")
    assert [path_of(f.url) for f in nofollow] == ["/st/n"]
    evidence = nofollow[0].evidence
    assert [path_of(u) for u in evidence["nofollowLinkedFrom"]["items"]] == ["/st/1"]
    assert evidence["nofollowLinkedFrom"]["total"] == 1 and evidence["followedLinkingPages"] == 1
    result = results_of(db, run.id)["links.nofollow_internal"]
    assert (result.warnings, result.not_checked) == (1, 0)


def test_a_partial_crawl_never_reports_depth_it_cannot_confirm(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=4)
    assert crawl["coverage"]["state"] == "partial"
    run = run_of(db, crawl["id"])
    assert findings_of(db, run.id, "links.deep_page") == []
    result = results_of(db, run.id)["links.deep_page"]
    # Depths found are upper bounds: a page within the limit passes, nothing deeper is judged.
    assert result.warnings == 0 and result.passed >= 1
    summary = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/structure", headers=H).json()
    assert summary["certain"] is False
    assert summary["depth"]["deeperThanLimit"] is None and summary["depth"]["notLinked"] is None
    assert summary["inbound"]["pagesWithoutFollowedInbound"] is None
    # The nearest address not read, /st/2, is two clicks away: no unseen link can bring a page closer
    # than that, so the depths of the pages read (0 and 1) are exact, and only they are.
    assert summary["depth"]["exactUpTo"] == 2
    statuses = {
        path_of(p["url"]): (p["clickDepth"], p["depthStatus"])
        for p in structure_pages(client, org, crawl["id"])
    }
    assert statuses == {
        "/": (0, "exact"),
        "/st/1": (1, "exact"),
        "/st/n": (1, "exact"),
        "/st/target": (1, "exact"),
    }
    # No page that was found is ever given depth 0 except the home page.
    zero = [p for p in structure_pages(client, org, crawl["id"]) if p["clickDepth"] == 0]
    assert [path_of(p["url"]) for p in zero] == ["/"]


def test_pages_only_nofollow_links_reach_are_not_linked(client, setup, settings, db, shop):
    """On the resources site, /res/nofollow-only is linked only with rel="nofollow" and
    /res/from-nofollow-page only from a page whose robots meta tag says nofollow."""
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    pages = {path_of(p["url"]): p for p in structure_pages(client, org, crawl["id"])}
    for path in ("/res/nofollow-only", "/res/from-nofollow-page"):
        assert pages[path]["clickDepth"] is None and pages[path]["depthStatus"] == "not_linked"
        assert (pages[path]["inboundFollowed"], pages[path]["inboundNofollow"]) == (0, 1)
    assert pages["/res/sitemap-only"]["inboundNofollow"] == 0
    run = run_of(db, crawl["id"])
    found = sorted(path_of(f.url) for f in findings_of(db, run.id, "links.nofollow_internal"))
    # The page linked from the nofollow page is reported by the indexing rules, not as a nofollow link.
    assert found == ["/res/nofollow-only"]
    filtered = structure_pages(client, org, crawl["id"], depthStatus="not_linked", inboundMax=0)
    assert "/res/sitemap-only" in {path_of(p["url"]) for p in filtered}


def test_inbound_links_name_the_linking_pages(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    pages = {path_of(p["url"]): p for p in structure_pages(client, org, crawl["id"])}
    url = f"/v1/orgs/{org.id}/crawls/{crawl['id']}/structure/pages/{pages['/st/n']['pageId']}/inbound"
    first = client.get(url, params={"limit": 1}, headers=H).json()
    assert first["total"] == 2 and len(first["items"]) == 1 and first["nextCursor"]
    second = client.get(url, params={"limit": 1, "cursor": first["nextCursor"]}, headers=H).json()
    links = first["items"] + second["items"]
    assert second["nextCursor"] is None
    assert sorted((path_of(i["fromUrl"]), i["nofollow"], i["text"]) for i in links) == [
        ("/", False, "N"),
        ("/st/1", True, "N"),
    ]

    # One page's place in the structure, with its title, and the address filter of the list.
    base = f"/v1/orgs/{org.id}/crawls/{crawl['id']}/structure/pages"
    one = client.get(f"{base}/{pages['/st/1']['pageId']}", headers=H).json()
    assert (one["title"], one["clickDepth"], one["depthStatus"]) == ("One", 1, "exact")
    assert one == pages["/st/1"]
    found = structure_pages(client, org, crawl["id"], urlContains="/ST/T")
    assert [path_of(p["url"]) for p in found] == ["/st/target"]


def test_structure_is_limited_to_the_organization(client, setup, settings, db, shop):
    structure_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    page = structure_pages(client, org, crawl["id"])[0]["pageId"]
    base = f"/v1/orgs/{org.id}/crawls/{crawl['id']}/structure"
    for path in (base, f"{base}/pages", f"{base}/pages/{page}", f"{base}/pages/{page}/inbound"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"X-ZoiQuest-Test-User": OUTSIDER}).status_code == 404
        assert client.get(path, headers=H).status_code == 200
    assert client.get(f"{base}/pages/999999999/inbound", headers=H).status_code == 404
    assert client.get(f"{base}/pages/999999999", headers=H).status_code == 404
    assert client.get(f"{base}/pages", params={"cursor": "x"}, headers=H).status_code == 422


def depth_view(site) -> tuple[dict, int | None]:
    """{path: (depth, status)} for the synthetic site's pages, and the depth up to which all are exact."""
    view = structure_service._build(site.context())
    return {path_of(n.url): (n.depth, n.depth_status) for n in view.pages}, view.depth_exact_up_to


def chain_site(coverage: str = "partial"):
    """home, /a, /b, /c and /d, each linking the next: depths 0 to 4, plus the site's other pages."""
    site = Site(coverage=coverage, coverage_reason="page_limit" if coverage == "partial" else None)
    _chain(site)
    return site


CHAIN = ("/", "/a", "/b", "/c", "/d")


def test_a_depth_no_larger_than_the_nearest_unread_address_is_exact():
    """An unread address may redirect, so a page may be as close as it; none can be closer."""
    site = chain_site()
    _unread(site, "/x", "skipped", "page_limit")
    site.link(site.url("/x"), site.find("/a"))  # /x is two clicks from home
    depths, up_to = depth_view(site)
    assert up_to == 2
    assert [depths[p] for p in CHAIN] == [
        (0, "exact"),
        (1, "exact"),
        (2, "exact"),
        (3, "at_most"),
        (4, "at_most"),
    ]


def test_a_page_whose_links_were_cut_off_bounds_exact_depths_one_click_further():
    site = chain_site(coverage="complete")
    site.set_page("/a", links_total=900, links_stored=5)  # its other links are at least two clicks away
    depths, up_to = depth_view(site)
    assert up_to == 2
    assert [depths[p][1] for p in CHAIN] == ["exact", "exact", "exact", "at_most", "at_most"]


def test_unread_addresses_no_followed_link_reaches_leave_every_depth_exact():
    """An address found only in a sitemap and not read cannot shorten any path from the home page."""
    site = chain_site()
    _unread(site, "/y", "skipped", "page_limit")
    depths, up_to = depth_view(site)
    assert up_to is None
    assert {status for _, status in depths.values()} == {"exact"}
    assert [depths[p][0] for p in CHAIN] == [0, 1, 2, 3, 4]


def test_a_link_to_an_address_the_crawl_did_not_record_bounds_exact_depths():
    """A link whose address the crawl did not record (beyond its discovery limit) leads somewhere
    unknown: what it links to is at least one click further."""
    site = chain_site()
    site.link(site.url("/never-recorded"), site.find("/b"))  # /b is two clicks from home
    depths, up_to = depth_view(site)
    assert up_to == 3
    assert [depths[p][1] for p in CHAIN] == ["exact", "exact", "exact", "exact", "at_most"]


def test_addresses_crawlers_may_not_read_are_dead_ends_as_on_a_complete_crawl():
    """Blocked by robots.txt or outside the site, an address's links are not followed by crawlers."""
    site = chain_site()
    _unread(site, "/private", "skipped", "robots")
    site.link(site.url("/private"), site.find("/"))
    depths, up_to = depth_view(site)
    assert up_to is None and {status for _, status in depths.values()} == {"exact"}


def test_complete_data_keeps_every_depth_exact():
    depths, up_to = depth_view(chain_site(coverage="complete"))
    assert up_to is None and {status for _, status in depths.values()} == {"exact"}
