"""HTTP status rules: what each address answered when the crawl requested it.

For an address that redirects, the status is the address's own (the redirect); where the redirect
leads is judged by the redirect rules.
"""

from app.checks.context import CrawlContext
from app.checks.engine import Evaluation, page_finding, rule
from app.checks.rules.common import answered, pages, skipped_or_failed

SLOW_MS = 3_000
LARGE_HTML_BYTES = 2_000_000
RATE_LIMITED = "rate_limited"


def _evidence(address, **extra) -> dict:
    return {
        "httpStatus": address.http_status,
        "fetchedAt": address.fetched_at.isoformat() if address.fetched_at else None,
        "foundThrough": address.source,
        **extra,
    }


@rule(
    id="http.server_error",
    group="http",
    title="Server error",
    severity="high",
    home_severity="critical",
    site_wide=False,
    why="A page that answers with a 5xx status cannot be read by visitors or search engines. If it "
    "lasts, search engines may drop the page from their results.",
    detection="The address answered with a status from 500 to 599 when the crawl requested it.",
    fix="Find the cause in the server's error logs, then request the page again.",
    limits="Each address is requested once, so a short outage is reported too; the time of the request "
    "is shown. Addresses the crawl did not request are not checked. An address reached through a "
    "redirect is judged by the redirect rules.",
)
def server_error(context: CrawlContext, ev: Evaluation) -> None:
    for address in answered(context, ev):
        if address.http_status >= 500:
            ev.error(page_finding(address, _evidence(address)), home=address.is_home)
        else:
            ev.pass_()


@rule(
    id="http.client_error",
    group="http",
    title="Page not found or refused",
    severity="high",
    home_severity="critical",
    site_wide=False,
    why="An address that answers 4xx shows visitors and search engines an error instead of a page, "
    "and links to it lead nowhere.",
    detection="The address answered with a status from 400 to 499, other than 429. 401 and 403 are "
    "warnings, because a page may be meant for signed-in visitors only.",
    fix="Restore the page, redirect the address to the right page, or remove the links to it.",
    limits="429 (too many requests) is not a finding here: the page could not be judged, so it is not "
    "checked. Where the address was found is shown; the pages linking to it are listed by the "
    "broken-link rule.",
)
def client_error(context: CrawlContext, ev: Evaluation) -> None:
    for address in answered(context, ev):
        status = address.http_status
        if status == 429:
            ev.skip(RATE_LIMITED)
        elif status in (401, 403):
            ev.warning(page_finding(address, _evidence(address)), home=address.is_home)
        elif 400 <= status < 500:
            ev.error(page_finding(address, _evidence(address)), home=address.is_home)
        else:
            ev.pass_()


@rule(
    id="http.rate_limited",
    group="http",
    title="Asked to slow down",
    severity="medium",
    site_wide=False,
    why="A 429 answer means the server limited requests. Search engines that meet it may crawl the "
    "site less, and the page itself could not be checked.",
    detection="The address answered 429 (too many requests). The crawl waits longer after each one.",
    fix="Check the server's rate limits for well-behaved crawlers, then crawl again.",
    limits="The limit may depend on the time and on how fast the crawl went; it is a warning only.",
)
def rate_limited(context: CrawlContext, ev: Evaluation) -> None:
    for address in answered(context, ev):
        if address.http_status == 429:
            ev.warning(page_finding(address, _evidence(address)))
        else:
            ev.pass_()


@rule(
    id="http.unreachable",
    group="http",
    title="No answer",
    severity="medium",
    site_wide=False,
    why="An address that times out or drops the connection cannot be read by visitors or crawlers.",
    detection="The request timed out or the connection failed before any HTTP answer.",
    fix="Check the server's load and network for that address, then crawl again.",
    limits="Each address is requested once, so a short problem is reported too; it is a warning only. "
    "Addresses that ZoiQuest's own address checks refused are not checked.",
)
def unreachable(context: CrawlContext, ev: Evaluation) -> None:
    for address in context.addresses:
        ev.at("page", address.url)
        if address.http_status is not None:
            ev.pass_()
        elif address.status == "failed" and address.reason in ("timeout", "network_error"):
            ev.warning(page_finding(address, {"outcome": address.reason, "message": address.message}))
        else:
            skipped_or_failed(address, ev)


@rule(
    id="http.too_large",
    group="http",
    title="Response too large to read",
    severity="low",
    site_wide=False,
    why="A response over the size limit could not be read, so nothing on the page was checked.",
    detection="The response was larger than the crawl's page size limit.",
    fix="Make the page smaller, or check whether the address serves a file instead of a page.",
    limits="The limit is ZoiQuest's, not a search engine's.",
)
def too_large(context: CrawlContext, ev: Evaluation) -> None:
    for address in context.addresses:
        ev.at("page", address.url)
        if address.reason == "too_large":
            ev.warning(page_finding(address, {"message": address.message}))
        elif address.http_status is not None:
            ev.pass_()
        else:
            skipped_or_failed(address, ev)


@rule(
    id="http.slow",
    group="http",
    title="Slow response",
    severity="low",
    site_wide=False,
    why="Slow pages are crawled less and frustrate visitors.",
    detection=f"The whole request, redirects included, took longer than {SLOW_MS:,} ms.",
    fix="Look at server response times and caching for the page.",
    limits="Measured once, from this computer, with the crawl's own pacing; it is a warning only and is "
    "not a Core Web Vitals measurement.",
)
def slow(context: CrawlContext, ev: Evaluation) -> None:
    for address in answered(context, ev):
        if address.elapsed_ms is None:
            ev.skip("not_measured")
        elif address.elapsed_ms > SLOW_MS:
            ev.warning(page_finding(address, {"elapsedMs": address.elapsed_ms, "thresholdMs": SLOW_MS}))
        else:
            ev.pass_()


@rule(
    id="http.large_html",
    group="http",
    title="Very large HTML",
    severity="low",
    site_wide=False,
    why="Very large HTML is slow to download and may be cut off by crawlers.",
    detection=f"The page's HTML is larger than {LARGE_HTML_BYTES:,} bytes, as received.",
    fix="Move inline data, styles and scripts out of the HTML, or split the page.",
    limits="Images, scripts and styles loaded separately are not counted.",
)
def large_html(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        if page.raw_bytes > LARGE_HTML_BYTES:
            ev.warning(page_finding(address, {"bytes": page.raw_bytes, "thresholdBytes": LARGE_HTML_BYTES}))
        else:
            ev.pass_()
