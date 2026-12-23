"""Rules about the addresses sitemaps list, from what the crawl recorded: whether each address was
listed in a sitemap, and the entries it refused (unreadable, or outside the site).

Crawls made before this was recorded are not checked. An address listed in a sitemap that the
crawl did not reach (a limit, robots.txt for ZoiQuestBot, a failure) is not checked by the rules
that need its answer or its content.
"""

from app.checks.context import NOT_RECORDED, CrawlContext
from app.checks.engine import Evaluation, page_finding, resource_finding, rule, sample
from app.checks.rules.common import (
    RATE_LIMITED,
    RATE_LIMITED_LIMITS,
    blocked_for,
    directive_for,
    only_whole_site_blocks,
    robots_path,
    search_engine_rules,
    sitemap_entries,
    skipped_or_failed,
)
from app.checks.rules.sitemaps import NOT_READ, NOT_READ_KEY, _skip_reason
from app.crawling.sitemaps import MAX_LOCS

LISTED = "Addresses are compared in the crawler's normal form (fragments removed, host in lower case)."


@rule(
    id="sitemap.entry_invalid",
    group="sitemaps",
    title="Sitemap lists addresses that cannot be used",
    severity="medium",
    site_wide=False,
    counts="resources",
    why="Search engines ignore sitemap entries they cannot read, and entries for another host, so those "
    "pages are not submitted.",
    detection="The sitemap lists an address that cannot be read (spaces, another scheme, an unreadable "
    "host) or that is outside the verified site (another host, or the other form of this one).",
    fix="List only the site's own full addresses, such as https://example.com/page.",
    limits="The first 100 refused entries of each sitemap are shown, with the total. Sitemaps that were "
    "not read, and crawls made before refused entries were recorded, are not checked.",
)
def entry_invalid(context: CrawlContext, ev: Evaluation) -> None:
    if not context.sitemaps_done:
        ev.at("resource", NOT_READ_KEY)
        ev.skip(NOT_READ)
    for record in context.sitemaps:
        ev.at("resource", record.url)
        if record.status != "read":
            reason = _skip_reason(record, context.site_origin) if record.status == "skipped" else "not_read"
            ev.exclude(reason if reason in ("other_host", "unreadable_url") else "not_read")
        elif record.rejected is None:
            ev.skip(NOT_RECORDED)
        elif record.rejected:
            entries = record.rejected_entries or []
            ev.error(
                resource_finding(record.url, {"refused": {"items": entries[:50], "total": record.rejected}})
            )
        else:
            ev.pass_()


@rule(
    id="sitemap.entry_error",
    group="sitemaps",
    title="Sitemap lists pages that answer with an error",
    severity="high",
    site_wide=False,
    why="A sitemap should list only working pages; error pages in it waste crawling and suggest the "
    "sitemap is out of date.",
    detection="An address listed in a sitemap answered with a 4xx or 5xx status.",
    fix="Remove the address from the sitemap, or make the page work again.",
    limits="Each address is requested once. A listed address that redirects has its own rule. "
    + RATE_LIMITED_LIMITS
    + " "
    + LISTED,
    revised=("9",),
)
def entry_error(context: CrawlContext, ev: Evaluation) -> None:
    for address in sitemap_entries(context, ev):
        if address.http_status is None:
            skipped_or_failed(address, ev)
        elif address.is_redirect:
            ev.exclude("redirect")
        elif address.http_status == 429:
            ev.skip(RATE_LIMITED)
        elif address.http_status >= 400:
            ev.error(page_finding(address, {"httpStatus": address.http_status, "message": address.message}))
        else:
            ev.pass_()


@rule(
    id="sitemap.entry_redirect",
    group="sitemaps",
    title="Sitemap lists addresses that redirect",
    severity="medium",
    site_wide=False,
    why="A sitemap should list each page's final address; a redirecting entry makes crawlers take an "
    "extra step and may not be indexed in its place.",
    detection="An address listed in a sitemap answered with a redirect (301, 302, 303, 307 or 308).",
    fix="List the address the redirect leads to instead.",
    limits=LISTED,
)
def entry_redirect(context: CrawlContext, ev: Evaluation) -> None:
    for address in sitemap_entries(context, ev):
        if address.http_status is None:
            skipped_or_failed(address, ev)
        elif address.is_redirect:
            evidence = {"httpStatus": address.http_status, "finalUrl": address.final_url}
            if address.redirect_chain:
                evidence["chain"] = address.redirect_chain
            ev.error(page_finding(address, evidence))
        else:
            ev.pass_()


@rule(
    id="sitemap.entry_blocked",
    group="sitemaps",
    title="Sitemap lists pages blocked by robots.txt",
    severity="high",
    site_wide=False,
    why="Listing a page in the sitemap asks search engines to crawl it, while robots.txt forbids it: "
    "the two signals contradict each other.",
    detection="An address listed in a sitemap is blocked by robots.txt for Googlebot, Bingbot or the "
    '"*" group, each judged by its own group (else "*"), as RFC 9309 sets out. The crawler and rule '
    "are named.",
    fix="Remove the address from the sitemap, or allow it in robots.txt.",
    limits="Judged from the address and the stored robots.txt, so entries the crawl did not read are "
    "judged too. Other crawlers' groups are not judged. Crawls made before robots.txt was stored are "
    "not checked. An entry blocked only by rules that block the whole site is left out: the whole-site "
    "rule reports that once. " + LISTED,
)
def entry_blocked(context: CrawlContext, ev: Evaluation) -> None:
    rules, reason = search_engine_rules(context)
    for address in sitemap_entries(context, ev):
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
                ev.error(page_finding(address, {"blocked": blocked}))


def _entry_pages(context: CrawlContext, ev: Evaluation):
    """Listed addresses that were read as HTML pages; others are counted with their reason."""
    for address in sitemap_entries(context, ev):
        classified = context.classify(address)
        if classified.kind == "page":
            yield address, classified.page
        else:
            ev.classified(classified.kind, classified.reason)


@rule(
    id="sitemap.entry_noindex",
    group="sitemaps",
    title="Sitemap lists pages that ask not to be indexed",
    severity="high",
    site_wide=False,
    why="A sitemap asks search engines to index its pages, while noindex asks them not to: the signals "
    "contradict each other.",
    detection="An address listed in a sitemap says noindex in its robots meta tags or X-Robots-Tag "
    "header, for all crawlers or for Googlebot or Bingbot by name.",
    fix="Remove the page from the sitemap, or remove noindex if it should be indexed.",
    limits=LISTED,
)
def entry_noindex(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in _entry_pages(context, ev):
        applies_to = directive_for(page, "noindex")
        if applies_to:
            ev.error(page_finding(address, {"appliesTo": applies_to}))
        else:
            ev.pass_()


@rule(
    id="sitemap.entry_not_canonical",
    group="sitemaps",
    title="Sitemap lists pages whose canonical is another page",
    severity="medium",
    site_wide=False,
    why="A sitemap should list the main address of each page; an entry whose canonical names another "
    "address submits a copy instead.",
    detection="An address listed in a sitemap has a canonical that names another address.",
    fix="List the canonical address in the sitemap instead.",
    limits="The first canonical of the page is used, as search engines do; one that cannot be read is "
    "ignored. " + LISTED,
)
def entry_not_canonical(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in _entry_pages(context, ev):
        if context.canonical_elsewhere(address, page):
            ev.error(page_finding(address, {"canonical": page.canonical_in_use}))
        else:
            ev.pass_()


def _sitemaps_complete(context: CrawlContext) -> str | None:
    """None when every sitemap was read in full; otherwise why the list of entries is incomplete."""
    if not context.recorded(1):
        return NOT_RECORDED
    if not context.sitemaps_done:
        return NOT_READ
    if not any(r.status == "read" for r in context.sitemaps):
        return "no_sitemap"
    for record in context.sitemaps:
        if record.status == "failed" and not (record.source == "default" and record.http_status == 404):
            return "sitemap_unavailable"
        if record.status == "invalid":
            return "sitemap_unavailable"
        if record.status == "skipped" and _skip_reason(record, context.site_origin) != "unreadable_url":
            return "sitemap_not_read"
        if record.status == "read" and record.entries >= MAX_LOCS and record.message:
            return "sitemap_truncated"
        if record.not_recorded:
            return "sitemap_entries_not_recorded"
    return None


@rule(
    id="sitemap.page_missing",
    group="sitemaps",
    title="Page not in any sitemap",
    severity="low",
    site_wide=False,
    why="A sitemap tells search engines which pages the site wants found; a page missing from it relies "
    "on links alone.",
    detection="A page that answered 200, has no noindex and is its own canonical (or has none) is not "
    "listed in any sitemap the crawl read.",
    fix="Add the page to the sitemap, or check whether it should be public.",
    limits="Checked only when every sitemap was read in full: if a sitemap could not be fetched, was "
    "invalid, was not read (another host, a limit) or listed more addresses than the crawl recorded, "
    "pages are not checked. Pages whose content likely needs JavaScript are judged too, from their "
    "address. A warning only.",
)
def page_missing(context: CrawlContext, ev: Evaluation) -> None:
    incomplete = _sitemaps_complete(context)
    for address in context.addresses:
        ev.at("page", address.url)
        classified = context.classify(address)
        if classified.kind != "page":
            ev.classified(classified.kind, classified.reason)
            continue
        page = classified.page
        if page.http_status != 200:
            ev.exclude("not_200")
        elif directive_for(page, "noindex"):
            ev.exclude("noindex")
        elif context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif incomplete == "no_sitemap":
            ev.exclude("no_sitemap")  # reported once by the rule for sites without a sitemap
        elif incomplete:
            ev.skip(incomplete)
        elif address.in_sitemap:
            ev.pass_()
        else:
            read = [r.url for r in context.sitemaps if r.status == "read"]
            ev.warning(
                page_finding(address, {"foundThrough": address.source, "sitemapsRead": sample(read, 10)})
            )
