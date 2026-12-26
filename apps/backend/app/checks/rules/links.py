"""Link rules: links to the other form of the site (from each page alone), internal links to
addresses that answered with an error or a redirect (across pages: one finding per linked address,
naming the pages that link to it), pages that only a sitemap leads to, pages far from the home page
and internal links marked nofollow (the last three across the whole site).

Links are compared in the crawler's normal form, so /page and /page#part are the same address.
"""

from app.checks.context import NOT_RECORDED, PAGES_REMOVED, REDIRECT_FAILED, Address, CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.rules.common import (
    RATE_LIMITED,
    RATE_LIMITED_LIMITS,
    directive_for,
    pages,
    rate_limited,
    skipped_or_failed,
)
from app.structure.graph import links_cut_off

COVERAGE_INCOMPLETE = "coverage_incomplete"
# More followed links than this from the home page makes a page deep: the common guidance is that
# important pages are at most three clicks away. A constant, so a rule set always judges the same way.
DEEP_PAGE_CLICKS = 3


@rule(
    id="links.site_variant",
    group="links",
    title="Links to another form of the site",
    severity="low",
    site_wide=False,
    why="Links to the http or https, or www or non-www, form of the site send visitors and crawlers "
    "through an extra redirect, or to a copy of the site.",
    detection="The page links to the same site under the other scheme or with or without www.",
    fix="Link to the site's own address form.",
    limits="Where those links lead is not checked: only the site's own address is crawled. Only the first "
    "5,000 links of a page are stored.",
)
def site_variant(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        found = context.site_variant_links(page)
        if found:
            ev.warning(page_finding(address, {"links": sample(found, 20)}))
        elif page.links_stored < page.links_total:
            ev.skip("links_truncated")
        else:
            ev.pass_()


# The crawl stores the links of each page's HTML and, for a page it rendered, those only scripts add.
SCRIPT_LINKS = "Links that only scripts add are read only on the pages rendered in a browser. "
LINKED_LIMITS = (
    "The first 5,000 links in a page's HTML are read. "
    + SCRIPT_LINKS
    + "Up to 50 linking pages are named, with the total. Links to other sites have their own check."
)


def _linked(context: CrawlContext, ev: Evaluation):
    """Each address that a stored page links to, with the linking pages. An address the crawl found
    through a link that no stored page shows (cut off at 5,000 links, or on a page not stored) is
    linked, but its linking pages are unknown. When the crawl's pages were removed, links are unknown."""
    if context.pages_removed:
        for address in context.addresses:
            ev.at("page", address.url)
            ev.skip(PAGES_REMOVED)
        return
    links = context.internal_links()
    for address in context.addresses:
        ev.at("page", address.url)
        sources = links.get(address.url)
        if sources is None and address.source != "link":
            ev.exclude("not_linked")
        else:
            yield address, sources
            ev.clear()


def _evidence(by_id: dict[int, str], address: Address, sources) -> dict:
    evidence = {"httpStatus": address.http_status, "finalUrl": address.final_url}
    if sources is None:
        evidence["linkedFrom"] = {"items": [], "total": None}  # found through a link not stored
    else:
        evidence["linkedFrom"] = {
            "items": [by_id[i] for i in sources.first if i in by_id],
            "total": sources.pages,
        }
    if address.redirect_chain:
        evidence["chain"] = address.redirect_chain
    return evidence


@rule(
    id="links.broken_internal",
    group="links",
    title="Broken internal links",
    severity="high",
    site_wide=False,
    why="Links to pages that do not work lead visitors and crawlers nowhere, and waste crawling.",
    detection="Pages of the site link to an address on the site that answered with a 4xx or 5xx status, "
    "or that redirects to one.",
    fix="Update the links to point at working pages, or restore the missing pages.",
    limits="Each address is requested once, so a passing failure is reported too. "
    + RATE_LIMITED_LIMITS
    + " "
    + LINKED_LIMITS,
    revised=("9",),
)
def broken_internal(context: CrawlContext, ev: Evaluation) -> None:
    by_id = {a.id: a.url for a in context.addresses}
    for address, sources in _linked(context, ev):
        if address.http_status is None:
            skipped_or_failed(address, ev)
        elif rate_limited(address):
            ev.skip(RATE_LIMITED)
        elif address.http_status >= 400 or (address.status == "failed" and address.reason == "http_error"):
            ev.error(page_finding(address, _evidence(by_id, address, sources)))
        elif address.is_redirect and address.status == "failed" and address.reason in REDIRECT_FAILED:
            ev.exclude("redirect_loop_or_limit")  # reported by the redirect rules
        elif address.is_redirect and address.status == "failed":
            ev.skip("redirect_target_unreadable")
        elif address.is_redirect and address.status == "skipped":
            ev.skip("redirect_not_followed")  # where it ends is unknown
        else:
            ev.pass_()


@rule(
    id="links.to_redirect",
    group="links",
    title="Internal links to redirects",
    severity="low",
    site_wide=False,
    why="Each link to a redirect costs visitors and crawlers an extra request.",
    detection="Pages of the site link to an address on the site that answered with a redirect.",
    fix="Link straight to the address the redirect leads to.",
    limits="A redirect that ends in an error is reported as a broken link instead. One whose end "
    "answered 429 (too many requests) is reported here: it is not judged broken, and it is a redirect. "
    + LINKED_LIMITS,
    revised=("9",),
)
def to_redirect(context: CrawlContext, ev: Evaluation) -> None:
    by_id = {a.id: a.url for a in context.addresses}
    for address, sources in _linked(context, ev):
        if address.http_status is None:
            skipped_or_failed(address, ev)
        elif not address.is_redirect:
            ev.pass_()
        elif address.status == "failed" and address.reason == "http_error" and not rate_limited(address):
            ev.exclude("broken")  # reported as a broken link
        else:
            ev.warning(page_finding(address, _evidence(by_id, address, sources)))


@rule(
    id="links.sitemap_only",
    group="links",
    title="Page reachable only through the sitemap",
    severity="low",
    site_wide=True,
    why="Search engines can find a page a sitemap lists, but with no link from the site's own pages it "
    "gets no internal context or link signals, and crawlers and AI agents that do not read sitemaps "
    "never reach it.",
    detection="An HTML page that answered 200, is listed in a sitemap, does not ask not to be indexed and "
    "is its own canonical, and that no other stored page of the crawl links to with a followed link. "
    'Links with rel="nofollow", links on pages whose robots meta tag or X-Robots-Tag header says '
    "nofollow, and a page's links to itself do not count. A link to an address that redirects to the "
    "page counts.",
    fix="Link to the page from related pages or from the site's navigation.",
    limits="Checked only when the crawl's coverage is complete, because a page the crawl did not reach "
    "could link to it. Links beyond the first 5,000 of a page are not seen. "
    + SCRIPT_LINKS
    + "The home page is not judged.",
    revised=("3",),
)
def sitemap_only(context: CrawlContext, ev: Evaluation) -> None:
    def applies(address: Address) -> str | None:
        if address.is_home:
            return "home_page"
        if address.in_sitemap is False:
            return "not_in_sitemap"
        return None

    links = context.followed_links()
    by_id = {a.id: a for a in context.addresses}
    # Addresses that redirect to a page lead to it too: their inbound links count for the page.
    redirects_to: dict[str, list[str]] = {}
    for a in context.addresses:
        if a.is_redirect and a.final_url:
            redirects_to.setdefault(a.final_url, []).append(a.url)
    nofollow_pages = {a_id for a_id, page in context.pages.items() if directive_for(page, "nofollow")}
    truncated = any(page.links_stored < page.links_total for page in context.pages.values())
    for address, page in pages(context, ev, exclude_noindex=True, applies=applies):
        if address.in_sitemap is None:
            ev.skip(NOT_RECORDED)
        elif context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif not context.coverage_complete:
            ev.skip(COVERAGE_INCOMPLETE)
        elif truncated:
            ev.skip("links_truncated")
        else:
            _judge_sitemap_only(address, links, redirects_to, nofollow_pages, by_id, len(context.pages), ev)


def _judge_sitemap_only(address, links, redirects_to, nofollow_pages, by_id, pages_checked, ev) -> None:
    followed, unlisted, nofollow = set(), False, set()
    for url in (address.url, *redirects_to.get(address.url, ())):
        sources = links.get(url)
        if sources is None:
            continue
        for source in sources.followed_first:
            (nofollow if source in nofollow_pages else followed).add(source)
        if sources.followed > len(sources.followed_first):
            unlisted = True  # more linking pages than are listed: some are not known
        nofollow.update(sources.nofollow_first)
    followed.discard(address.id)
    nofollow.discard(address.id)
    if followed:
        ev.pass_()
    elif unlisted:
        ev.skip("link_sources_not_listed")
    else:
        urls = sorted(by_id[i].url for i in nofollow - followed if i in by_id)
        ev.warning(
            page_finding(
                address,
                {
                    "inSitemap": True,
                    "followedLinks": 0,
                    "nofollowLinkedFrom": sample(urls, 20),
                    "linkingPagesChecked": pages_checked,
                },
            )
        )


@rule(
    id="links.deep_page",
    group="links",
    title="Page far from the home page",
    severity="low",
    site_wide=True,
    why="Pages many clicks from the home page are found and recrawled less often by search engines and "
    "AI crawlers, and visitors rarely reach them.",
    detection=f"An HTML page that answered 200, does not ask not to be indexed and is its own canonical, "
    f"whose click depth is more than {DEEP_PAGE_CLICKS}. Click depth is the fewest followed internal "
    'links from the home page, worked out from the links the crawl stored: links with rel="nofollow" and '
    "links on pages whose robots meta tag or X-Robots-Tag header says nofollow do not count, and a "
    "redirect is not a click. The crawler's discovery order is never used.",
    fix="Link to the page from pages closer to the home page, such as section pages or the navigation.",
    limits="A page within the limit passes on any crawl. A deeper page is judged only when the crawl's "
    "coverage is complete and no page's links were cut off, because a link the crawl did not see could "
    "give a shorter path. "
    + SCRIPT_LINKS
    + "A page no followed link reaches is not judged here: the sitemap-only rule covers it. The home "
    "page is not judged.",
)
def deep_page(context: CrawlContext, ev: Evaluation) -> None:
    depths = context.click_depths()
    by_id = {a.id: a for a in context.addresses}
    cut_off = links_cut_off(context)

    def applies(address: Address) -> str | None:
        return "home_page" if address.is_home else None

    for address, page in pages(context, ev, exclude_noindex=True, applies=applies):
        depth = depths.depth.get(address.id)
        if context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif depth is not None and depth <= DEEP_PAGE_CLICKS:
            ev.pass_()
        elif not context.coverage_complete:
            ev.skip(COVERAGE_INCOMPLETE)
        elif cut_off:
            ev.skip("links_truncated")
        elif depth is None:
            ev.exclude("not_linked")
        else:
            ev.warning(
                page_finding(
                    address,
                    {
                        "clickDepth": depth,
                        "limit": DEEP_PAGE_CLICKS,
                        "shortestPath": depths.path(address.id, by_id),
                    },
                )
            )


@rule(
    id="links.nofollow_internal",
    group="links",
    title="Internal links marked nofollow",
    severity="low",
    site_wide=True,
    why='rel="nofollow" on a link to one of the site\'s own indexable pages tells search engines not to '
    "follow it, so the page gets less internal context and crawlers may reach it less often. It is "
    "rarely intended for the site's own pages.",
    detection="An HTML page that answered 200, does not ask not to be indexed and is its own canonical, "
    'that other stored pages of the crawl link to with rel="nofollow". The linking pages are named.',
    fix='Remove rel="nofollow" from links to the site\'s own pages, unless the page should not be '
    "crawled, in which case use noindex or robots.txt instead.",
    limits="A page with no such link passes only when the crawl's coverage is complete and no page's "
    "links were cut off, because an unseen page could hold one. Pages whose whole robots meta tag says "
    "nofollow are reported by the indexing rules, not here. Up to 20 linking pages are named, with the "
    "total.",
)
def nofollow_internal(context: CrawlContext, ev: Evaluation) -> None:
    links = context.followed_links()
    by_id = {a.id: a.url for a in context.addresses}
    cut_off = links_cut_off(context)
    for address, page in pages(context, ev, exclude_noindex=True):
        sources = links.get(address.url)
        linking = [i for i in (sources.nofollow_first if sources else ()) if i != address.id]
        total = (sources.nofollow if sources else 0) - (
            1 if sources and address.id in sources.nofollow_first else 0
        )
        if context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif total > 0:
            ev.warning(
                page_finding(
                    address,
                    {
                        "nofollowLinkedFrom": {
                            "items": sorted(by_id[i] for i in linking if i in by_id)[:20],
                            "total": total,
                        },
                        "followedLinkingPages": sources.followed if sources else 0,
                    },
                )
            )
        elif not context.coverage_complete:
            ev.skip(COVERAGE_INCOMPLETE)
        elif cut_off:
            ev.skip("links_truncated")
        else:
            ev.pass_()
