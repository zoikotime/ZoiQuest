"""Sitemap file rules, from the crawl's record of each sitemap it tried.

Rules about the addresses sitemaps list (refused, broken, redirected, blocked or missing entries)
are in sitemap_entries.
"""

from collections.abc import Iterator

from app.checks.context import CrawlContext, SitemapRecord
from app.checks.engine import Evaluation, resource_finding, rule, site_finding
from app.crawling.runner import ROBOTS_BLOCKED
from app.crawling.sitemaps import MAX_LOCS
from app.fetching.url_policy import UrlRefused, parse_url

NOT_READ = "sitemaps_not_read"
# The subject counted when the crawl ended before it read the sitemaps (their files are unknown).
NOT_READ_KEY = "sitemaps (not read)"


def _skip_reason(record: SitemapRecord, origin: str) -> str:
    """Why the crawl did not request a sitemap, in the order the crawl decides it."""
    try:
        target = parse_url(record.url)
    except UrlRefused:
        return "unreadable_url"
    if target.origin != origin:
        return "other_host"
    if record.message == ROBOTS_BLOCKED:
        return "blocked_by_robots"
    return "sitemap_limit"


def _evidence(record: SitemapRecord) -> dict:
    return {
        "foundIn": record.source,
        "status": record.status,
        "httpStatus": record.http_status,
        "message": record.message,
    }


def records(context: CrawlContext, ev: Evaluation) -> Iterator[SitemapRecord]:
    if not context.sitemaps_done:
        ev.at("resource", NOT_READ_KEY)
        ev.skip(NOT_READ)  # the crawl ended before it read the sitemaps
    for record in context.sitemaps:
        ev.at("resource", record.url)
        yield record
        ev.clear()


@rule(
    id="sitemap.none",
    group="sitemaps",
    title="No sitemap could be read",
    severity="medium",
    site_wide=False,
    counts="site",
    why="A sitemap lists the pages a site wants found; without one, search engines rely on links alone.",
    detection="No sitemap listed in robots.txt, or at /sitemap.xml, could be read.",
    fix="Publish a sitemap at /sitemap.xml and list it in robots.txt.",
    limits="Sitemaps on another host, or past the crawl's limit of sitemap files, are not read. A "
    "sitemap submitted only to a search engine's tools cannot be seen.",
)
def none(context: CrawlContext, ev: Evaluation) -> None:
    ev.at("site", "sitemaps")
    if not context.sitemaps_done:
        ev.skip(NOT_READ)
    elif any(r.status == "read" for r in context.sitemaps):
        ev.pass_()
    else:
        tried = [{"url": r.url, **_evidence(r)} for r in context.sitemaps][:20]
        ev.warning(site_finding("sitemaps", {"tried": tried}))


@rule(
    id="sitemap.failed",
    group="sitemaps",
    title="Sitemap could not be fetched",
    severity="medium",
    site_wide=False,
    counts="resources",
    why="Search engines cannot use a sitemap they cannot download.",
    detection="A sitemap listed in robots.txt or in a sitemap index answered with an error, timed out, or "
    "has an address that cannot be requested. A failure at /sitemap.xml, when nothing lists it, is a "
    "warning, and a 404 there is not a finding.",
    fix="Make the sitemap address answer 200 with the sitemap, or remove it from robots.txt.",
    limits="Requested once; a short outage is reported too.",
)
def failed(context: CrawlContext, ev: Evaluation) -> None:
    for record in records(context, ev):
        if record.status == "failed":
            if record.source == "default" and record.http_status == 404:
                ev.exclude("no_default_sitemap")
            elif record.source == "default":
                ev.warning(resource_finding(record.url, _evidence(record)))
            else:
                ev.error(resource_finding(record.url, _evidence(record)))
        elif record.status == "skipped":
            reason = _skip_reason(record, context.site_origin)
            if reason == "unreadable_url":
                ev.error(resource_finding(record.url, _evidence(record)))
            elif reason == "sitemap_limit":
                ev.skip(reason)
            else:
                ev.exclude(reason)
        else:
            ev.pass_()


@rule(
    id="sitemap.invalid",
    group="sitemaps",
    title="Sitemap is not valid",
    severity="high",
    site_wide=False,
    counts="resources",
    why="A file that is not a valid sitemap is ignored, so its pages are not submitted.",
    detection="The sitemap was downloaded but is not a sitemap: not XML (or a list of addresses), not a "
    "urlset or sitemap index, or a damaged gzip file.",
    fix="Generate the sitemap again and check it with a sitemap validator.",
    limits="Only the parts the crawl reads are checked: the addresses listed, not every optional field.",
)
def invalid(context: CrawlContext, ev: Evaluation) -> None:
    for record in records(context, ev):
        if record.status == "invalid":
            ev.error(resource_finding(record.url, _evidence(record)))
        elif record.status == "read":
            ev.pass_()
        elif record.status == "failed":
            ev.skip("sitemap_unavailable")
        else:
            reason = _skip_reason(record, context.site_origin)
            (ev.skip if reason == "sitemap_limit" else ev.exclude)(reason)


@rule(
    id="sitemap.not_in_robots",
    group="sitemaps",
    title="Sitemap not listed in robots.txt",
    severity="low",
    site_wide=False,
    counts="site",
    why="Listing the sitemap in robots.txt lets every crawler find it, not only those it was submitted to.",
    detection="A sitemap was read at /sitemap.xml, but robots.txt lists no sitemap.",
    fix='Add a line such as "Sitemap: https://example.com/sitemap.xml" to robots.txt.',
    limits="A warning only. Sites without robots.txt are covered by the robots.txt rule.",
)
def not_in_robots(context: CrawlContext, ev: Evaluation) -> None:
    ev.at("site", "sitemaps")
    if context.robots_status in (None, "not_fetched", "unreachable"):
        ev.skip("robots_not_read")
    elif not context.sitemaps_done:
        ev.skip(NOT_READ)
    elif context.robots_status == "none":
        ev.exclude("no_robots_txt")
    elif any(r.source == "robots" for r in context.sitemaps):
        ev.pass_()
    else:
        found = [r.url for r in context.sitemaps if r.source == "default" and r.status == "read"]
        if found:
            ev.warning(site_finding("sitemaps", {"sitemap": found[0]}, url=found[0]))
        else:
            ev.exclude("no_sitemap")


@rule(
    id="sitemap.truncated",
    group="sitemaps",
    title="Sitemap has too many addresses",
    severity="low",
    site_wide=False,
    counts="resources",
    why=f"A sitemap may list at most {MAX_LOCS:,} addresses; search engines ignore the rest.",
    detection=f"The sitemap lists more than {MAX_LOCS:,} addresses; only the first {MAX_LOCS:,} were read.",
    fix="Split it into several sitemaps listed in a sitemap index.",
    limits="The size limit of 50 MB is not checked separately.",
)
def truncated(context: CrawlContext, ev: Evaluation) -> None:
    for record in records(context, ev):
        if record.status != "read":
            ev.exclude("not_read")
        elif record.entries >= MAX_LOCS and record.message:
            ev.warning(resource_finding(record.url, {**_evidence(record), "entriesRead": record.entries}))
        else:
            ev.pass_()


@rule(
    id="sitemap.other_host",
    group="sitemaps",
    title="Sitemap on another host",
    severity="low",
    site_wide=False,
    counts="resources",
    why="Search engines accept a sitemap on another host only when that host is verified with them, so "
    "it may be ignored.",
    detection="robots.txt or a sitemap index names a sitemap on another host. It was not read.",
    fix="Host the sitemap on the site itself, or make sure the other host is verified with the search "
    "engines.",
    limits="Whether the search engines accept it cannot be seen from here; a warning only.",
)
def other_host(context: CrawlContext, ev: Evaluation) -> None:
    for record in records(context, ev):
        reason = _skip_reason(record, context.site_origin) if record.status == "skipped" else None
        if reason == "other_host":
            ev.warning(resource_finding(record.url, _evidence(record)))
        elif reason == "unreadable_url":
            ev.exclude(reason)  # reported by the rule for sitemaps that could not be fetched
        else:
            ev.pass_()
