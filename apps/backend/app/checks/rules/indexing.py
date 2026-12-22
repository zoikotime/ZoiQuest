"""Indexing and crawl access rules: robots directives on pages, robots.txt, and the site's scheme.

Directives are read for all crawlers (meta name="robots" and X-Robots-Tag lines without a crawler
name) and for Googlebot and Bingbot by name. Whether robots.txt blocks search engines is judged from
the copy of robots.txt the crawl stored, for Googlebot, Bingbot and the "*" group separately (each
crawler gets its own group, else "*"); crawls made before the copy was kept are not checked.
"""

from app.checks.context import EXCLUDED, CrawlContext, Page, normal
from app.checks.engine import Evaluation, page_finding, resource_finding, rule, sample, site_finding
from app.checks.rules.common import (
    SEARCH_ENGINES,
    alternates,
    blocked_for,
    directive_for,
    only_whole_site_blocks,
    pages,
    robots_path,
    search_engine_rules,
    whole_site_block,
)


def _evidence(page: Page, applies_to: list[str]) -> dict:
    meta = page.signal("robots_meta", {})
    return {
        "appliesTo": applies_to,
        "metaTags": {name: meta[name] for name in ("robots", "googlebot", "bingbot") if name in meta},
        "xRobotsTag": page.signal("x_robots_tag"),
    }


@rule(
    id="index.noindex",
    group="indexing",
    title="Page asks not to be indexed",
    severity="low",
    home_severity="critical",
    site_wide=False,
    why="This page asks not to be indexed. Check that this is intended: a noindex directive keeps the "
    "page out of search results and of the answers built on them.",
    detection="The page's robots meta tags or X-Robots-Tag header say noindex (or none), for all "
    "crawlers or for Googlebot or Bingbot by name. On the home page this is an error; elsewhere it is a "
    "low warning, because it is often intended.",
    fix="If the page should appear in search results, remove the directive.",
    limits="Directives for other crawlers are not judged. ZoiQuest cannot know whether noindex is "
    "intended. Contradicting signals are judged by other rules: a sitemap listing the page "
    "(sitemap.entry_noindex) and other pages naming it (index.noindex_conflict).",
    revised=("3",),
)
def noindex(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        applies_to = directive_for(page, "noindex")
        if not applies_to:
            ev.pass_()
        elif address.is_home:
            ev.error(page_finding(address, _evidence(page, applies_to)), home=True)
        else:
            ev.warning(page_finding(address, _evidence(page, applies_to)))


@rule(
    id="index.nofollow_page",
    group="indexing",
    title="Page asks crawlers not to follow its links",
    severity="low",
    site_wide=False,
    why="With nofollow on the whole page, crawlers do not follow any of its links, so pages reached only "
    "through it may not be found.",
    detection="The page's robots meta tags or X-Robots-Tag header say nofollow (or none), for all "
    "crawlers or for Googlebot or Bingbot by name.",
    fix="If the page's links should be followed, remove the directive.",
    limits="It may be intended; it is a warning only. ZoiQuestBot follows the directive too, so pages "
    "reached only through this page were not crawled.",
)
def nofollow_page(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        applies_to = directive_for(page, "nofollow")
        if applies_to:
            ev.warning(page_finding(address, _evidence(page, applies_to)))
        else:
            ev.pass_()


def _robots(context: CrawlContext, ev: Evaluation, finding_for) -> None:
    ev.at("resource", context.robots_url)
    status = context.robots_status
    if status in (None, "not_fetched"):
        ev.skip("robots_not_read")
        return
    report = finding_for(status)
    if report is None:
        ev.pass_()
    else:
        kind, evidence = report
        finding = resource_finding(context.robots_url, {"httpStatus": context.robots_http_status, **evidence})
        (ev.error if kind == "error" else ev.warning)(finding)


@rule(
    id="index.robots_unreachable",
    group="indexing",
    title="robots.txt could not be read",
    severity="critical",
    site_wide=False,
    counts="resources",
    why="When robots.txt answers with a server error or times out, search engines may stop crawling the "
    "whole site until it can be read.",
    detection="The request for /robots.txt got a 5xx status, a 429, a timeout or another failure. The "
    "crawl stopped, as robots rules require.",
    fix="Make /robots.txt answer 200 with the rules, or 404 if there are none.",
    limits="Requested once; a short outage is reported too.",
)
def robots_unreachable(context: CrawlContext, ev: Evaluation) -> None:
    _robots(context, ev, lambda status: ("error", {}) if status == "unreachable" else None)


@rule(
    id="index.robots_missing",
    group="indexing",
    title="No robots.txt",
    severity="low",
    site_wide=False,
    counts="resources",
    why="Without robots.txt every crawler may crawl everything, and there is no place to list sitemaps.",
    detection="The request for /robots.txt answered with a 4xx status.",
    fix="If any part of the site should not be crawled, or to list the sitemaps, add a robots.txt.",
    limits="Having no robots.txt is allowed and may be intended; it is a warning only.",
)
def robots_missing(context: CrawlContext, ev: Evaluation) -> None:
    ev.at("resource", context.robots_url)
    if context.robots_status == "unreachable":
        ev.skip("robots_unreachable")  # whether a file exists is unknown
        return
    _robots(context, ev, lambda status: ("warning", {}) if status == "none" else None)


@rule(
    id="index.site_http",
    group="indexing",
    title="Site uses HTTP",
    severity="medium",
    site_wide=False,
    counts="site",
    why="Pages served over plain HTTP are marked as not secure by browsers, and search engines prefer HTTPS.",
    detection="The verified address of the site starts with http://.",
    fix="Serve the site over HTTPS and redirect HTTP addresses to it.",
    limits="Whether the HTTPS form of the site exists is not checked: only the verified address is crawled.",
)
def site_http(context: CrawlContext, ev: Evaluation) -> None:
    ev.at("site", "site")
    if not context.site_origin:
        ev.skip("site_unknown")
    elif context.site_origin.startswith("http://"):
        ev.warning(site_finding("site", {"origin": context.site_origin}, url=context.site_origin))
    else:
        ev.pass_()


# robots.txt for search engines

ROBOTS_LIMITS = (
    'Googlebot, Bingbot and the "*" group are judged separately, as RFC 9309 sets out: a crawler '
    'follows its own group, else "*"; the longest matching rule wins, and Allow wins a tie. Other '
    "crawlers' groups are not judged. Rules past the first 500 KiB of the file are ignored, as by "
    "Google. Crawls made before robots.txt was stored are not checked."
)


def _search_engines(context: CrawlContext, ev: Evaluation):
    ev.at("resource", context.robots_url)
    rules, reason = search_engine_rules(context)
    if rules is None:
        ev.skip(reason)
    return rules


@rule(
    id="index.robots_disallow_all",
    group="indexing",
    title="robots.txt blocks the whole site for search engines",
    severity="critical",
    site_wide=False,
    counts="resources",
    why="A crawler that may not request any address cannot show the site's pages in search results, "
    "or in the AI answers built on them.",
    detection='For Googlebot, Bingbot or the "*" group, robots.txt has a Disallow rule for every '
    "address (Disallow: / or /*) and no Allow rule.",
    fix="Remove the Disallow rule, or limit it to the parts of the site that should not be crawled.",
    limits=ROBOTS_LIMITS + " A group that allows a few addresses (with Allow rules) is judged by the "
    "home page rule instead.",
)
def robots_disallow_all(context: CrawlContext, ev: Evaluation) -> None:
    rules = _search_engines(context, ev)
    if rules is None:
        return
    blocked = []
    for agent, label in SEARCH_ENGINES:
        found = whole_site_block(rules[agent])
        if found is not None:
            blocked.append(
                {"crawler": label, "group": rules[agent].group, "rule": "Disallow: " + found.pattern}
            )
    if blocked:
        ev.error(resource_finding(context.robots_url, {"blocked": blocked}))
    else:
        ev.pass_()


@rule(
    id="index.robots_home_blocked",
    group="indexing",
    title="robots.txt blocks the home page for search engines",
    severity="critical",
    site_wide=False,
    counts="resources",
    why="The home page is usually the site's most important page and the start of its links; if search "
    "engines may not request it, it cannot appear in results.",
    detection='For Googlebot, Bingbot or the "*" group, the robots.txt rule that decides the address '
    "/ is a Disallow rule. A file that blocks the whole site is reported by its own rule.",
    fix="Allow the home page, for example with Allow: /$ or by narrowing the Disallow rule.",
    limits=ROBOTS_LIMITS,
)
def robots_home_blocked(context: CrawlContext, ev: Evaluation) -> None:
    rules = _search_engines(context, ev)
    if rules is None:
        return
    if any(whole_site_block(rules[agent]) for agent, _ in SEARCH_ENGINES):
        ev.exclude("whole_site_blocked")
        return
    blocked = blocked_for(rules, "/")
    if blocked:
        ev.error(resource_finding(context.robots_url, {"blocked": blocked}))
    else:
        ev.pass_()


@rule(
    id="index.robots_blocked_linked",
    group="indexing",
    title="Page blocked for search engines by robots.txt",
    severity="low",
    site_wide=False,
    why="Search engines may not request a page robots.txt blocks for them, so its content cannot be "
    "shown, even though the site links to it or lists it.",
    detection="The address was found by the crawl (through a link, a sitemap or a redirect), and the "
    'robots.txt rule that decides it is a Disallow rule for Googlebot, Bingbot or the "*" group. The '
    "crawler and the rule are named.",
    fix="If the page should appear in search results, allow it in robots.txt.",
    limits="Blocking is often intended (account or basket pages, for example), so this is a warning. "
    "The address is judged from its own address and the rules, so addresses the crawl did not read are "
    "judged too. The home page has its own rule. An address blocked only by rules that block the whole "
    "site is left out: the whole-site rule reports that once. " + ROBOTS_LIMITS,
)
def robots_blocked_linked(context: CrawlContext, ev: Evaluation) -> None:
    rules, reason = search_engine_rules(context)
    for address in context.addresses:
        ev.at("page", address.url)
        if address.status == "skipped" and address.reason in (*EXCLUDED, "not_html"):
            ev.exclude("excluded")
            continue
        if address.is_home:
            ev.exclude("home_page")  # judged by the home page rule
            continue
        path = robots_path(context, address.url)
        if path is None:
            ev.exclude("outside_site")
        elif rules is None:
            ev.skip(reason)
        else:
            blocked = blocked_for(rules, path)
            if not blocked:
                ev.pass_()
            elif only_whole_site_blocks(rules, blocked):
                ev.exclude("whole_site_blocked")  # reported once by index.robots_disallow_all
            else:
                ev.warning(page_finding(address, {"blocked": blocked, "foundThrough": address.source}))


# noindex pages that other signals still name


def _references(context: CrawlContext) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """For each address: the stored pages that name it as their canonical, and as an hreflang
    alternate (other than themselves)."""
    canonical_from: dict[str, list[str]] = {}
    hreflang_from: dict[str, list[str]] = {}
    for address in context.addresses:
        page = context.pages.get(address.id)
        if page is None or context.classify(address).kind != "page":
            continue
        target = normal(page.canonical_in_use)
        if target and target != address.url:
            canonical_from.setdefault(target, []).append(address.url)
        entries, _ = alternates(page)
        for named in {normal(e.get("url")) for e in entries} - {None, address.url}:
            hreflang_from.setdefault(named, []).append(address.url)
    return canonical_from, hreflang_from


@rule(
    id="index.noindex_conflict",
    group="indexing",
    title="Page asks not to be indexed, but other pages name it",
    severity="high",
    site_wide=True,
    why="A page with noindex that another page names as its canonical or as an hreflang alternate "
    "sends search engines contradicting signals.",
    detection="The page says noindex (for all crawlers, or for Googlebot or Bingbot by name), and another "
    "crawled page names it as its canonical or as an hreflang alternate. Whether a sitemap lists it is "
    "shown, but judged by sitemap.entry_noindex, so the same problem is not reported twice.",
    fix="If the page should be indexed, remove noindex; if not, point the canonicals and hreflang tags "
    "at an indexable page.",
    limits="Only the pages the crawl read are compared, so on a partial crawl other pages may name it too.",
    revised=("3",),
)
def noindex_conflict(context: CrawlContext, ev: Evaluation) -> None:
    canonical_from, hreflang_from = _references(context)
    for address, page in pages(context, ev):
        applies_to = directive_for(page, "noindex")
        if not applies_to:
            ev.pass_()
            continue
        named = {
            "inSitemap": address.in_sitemap,
            "canonicalOf": sample(canonical_from.get(address.url, []), 20),
            "hreflangOf": sample(hreflang_from.get(address.url, []), 20),
        }
        if named["canonicalOf"]["total"] or named["hreflangOf"]["total"]:
            ev.error(page_finding(address, {"appliesTo": applies_to, **named}))
        else:
            ev.pass_()
