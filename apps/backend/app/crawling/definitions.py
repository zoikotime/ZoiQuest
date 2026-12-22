"""What each crawl count means, and when a crawl's coverage is complete.

Counts, all per crawl:
- discovered: addresses recorded for the crawl, whatever happened to them. Addresses on other
  sites are not recorded (links to them are counted on the page that has them).
- pages requested: page requests made, including ones that failed or were redirected. robots.txt
  and sitemap requests are not included. The page limit counts these.
- pages analysed: HTML pages fetched, read and stored successfully (status completed, no reason). An
  address that redirects is not a page: the page is recorded at the address it redirects to.
- pages stored: pages whose original bytes and extracted facts are stored. This includes pages
  whose HTML could not be read (kept so they can be processed again), so it can exceed pages analysed.
- redirects: addresses that answered with a redirect (completed, reason "redirect").
- http errors: pages that answered 4xx or 5xx. Their status is known, so they are audited.
- unread: pages whose content could not be read: timeouts, network errors, responses over the
  size limit, redirect problems, HTML that could not be extracted, or content that could not be
  stored.
- not fetched: addresses left out by a limit (depth, pages, time), cancellation or an early end.
- excluded: addresses never requested because robots.txt, the site's settings or the crawl's
  scope rule them out, or because they are not HTML; and, in a public crawl, pages whose text and
  data mining rights the site reserves (tdm_reserved: never stored or analysed, see app.crawling.tdm).
- supporting resources: links to the site's robots.txt or to a sitemap the crawl already fetched as
  such. They are recorded with the HTTP status that file answered with, never fetched again as
  pages, and never counted as not fetched.

Coverage, set when the crawl ends:
- complete: the crawl finished its queue, no limit left addresses out, nothing was left
  unrecorded, and every page requested was read or gave a known HTTP status.
- partial: at least one page was analysed but something above did not hold. The reason says what.
  A public crawl that left out pages because the site reserves their text and data mining rights
  is partial too (tdm_reserved): their links are unknown, while search engines still follow them.
- none: no page was analysed.
Coverage is never given as a percentage of the whole site: a crawl only knows the addresses it
found.

Coverage version (COVERAGE_VERSION): 2 counts supporting resources apart, and a crawl that reaches a
limit with nothing left to fetch has finished. Crawls recorded under version 1 (coverage_version
NULL) keep their recorded coverage; a review may add a value under the current version beside it.
"""

# What a crawl records beyond its address list and pages. 1: each redirect step of each address,
# which addresses the sitemaps listed and the entries they listed that were refused, and a copy of
# robots.txt. None: the crawl started before these were recorded, so they are unknown, not absent.
RECORDS_VERSION = 1
COVERAGE_VERSION = 2

LIMIT_REASONS = ("depth_limit", "page_limit", "time_limit", "cancelled", "not_reached")
UNREAD_REASONS = (
    "timeout",
    "network_error",
    "too_large",
    "redirect_limit",
    "redirect_loop",
    "refused",
    "extraction_failed",
    "storage_failed",
    "unexpected_not_modified",
)
TDM_RESERVED = "tdm_reserved"
EXCLUDED_REASONS = ("robots", "excluded", "outside_site", "site_variant", "not_html", TDM_RESERVED)
# robots.txt and sitemaps the crawl fetched as such, when a page or a sitemap also names them.
SITEMAP_FILE = "sitemap_file"
ROBOTS_FILE = "robots_file"
RESOURCE_REASONS = (SITEMAP_FILE, ROBOTS_FILE)


def summarize(rows: list[tuple[str, str | None, int]]) -> dict:
    """Counts from (status, reason, count) rows of one crawl's addresses."""
    counts = {"queued": 0, "fetching": 0, "completed": 0, "skipped": 0, "failed": 0}
    skipped: dict[str, int] = {}
    failed: dict[str, int] = {}
    analysed = redirects = 0
    for status, reason, count in rows:
        counts[status] += count
        if status == "completed":
            if reason is None:
                analysed += count
            elif reason == "redirect":
                redirects += count
        elif status == "skipped":
            skipped[reason or "other"] = skipped.get(reason or "other", 0) + count
        elif status == "failed":
            failed[reason or "other"] = failed.get(reason or "other", 0) + count
    return {
        "discovered": sum(counts.values()),
        **counts,
        "pagesAnalysed": analysed,
        "redirects": redirects,
        "httpErrors": failed.get("http_error", 0),
        "unread": sum(failed.get(r, 0) for r in UNREAD_REASONS),
        "notFetched": sum(skipped.get(r, 0) for r in LIMIT_REASONS),
        "excluded": sum(skipped.get(r, 0) for r in EXCLUDED_REASONS),
        "supportingResources": sum(skipped.get(r, 0) for r in RESOURCE_REASONS),
        "skippedByReason": skipped,
        "failedByReason": failed,
    }


def coverage(summary: dict, *, end_reason: str, discovery_limited: bool) -> tuple[str, str | None]:
    """(state, reason) for a crawl that has ended."""
    if summary["pagesAnalysed"] == 0:
        return "none", end_reason if end_reason != "finished" else "no_pages_analysed"
    if end_reason != "finished":
        return "partial", end_reason
    if discovery_limited:
        return "partial", "discovery_limit"
    for reason in LIMIT_REASONS:
        if summary["skippedByReason"].get(reason):
            return "partial", reason
    if summary["unread"]:
        return "partial", "unread_pages"
    if summary["skippedByReason"].get(TDM_RESERVED):
        return "partial", TDM_RESERVED
    return "complete", None
