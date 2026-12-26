"""Canonical rules: the page's own canonical tags, the canonical in its HTTP Link header (from
extractor version 3), and the page a canonical names, as the crawl found it.

A canonical target outside the site, or one the crawl did not reach, is not checked: nothing is
known about it.
"""

from app.checks.context import CrawlContext, normal
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.rules.common import (
    RATE_LIMITED_LIMITS,
    blocked_for,
    directive_for,
    https_only,
    pages,
    robots_path,
    search_engine_rules,
    target,
    target_evidence,
    version_3,
)
from app.fetching.url_policy import parse_url


def _canonicals(page) -> list[str]:
    return list(page.signal("canonicals", []) or [])


def _header_canonicals(page) -> list[str] | None:
    """Canonicals in the page's HTTP Link header; None when the header is unknown (older extractor
    versions, or a 304 answered from a copy that did not record it)."""
    header = (page.signals or {}).get("http_link")
    if not page.extracted_by(3) or not isinstance(header, dict):
        return None
    return [c for c in header.get("canonicals") or [] if isinstance(c, str)]


@rule(
    id="canonical.missing",
    group="canonical",
    title="Missing canonical",
    severity="low",
    site_wide=False,
    why="A canonical tells search engines which address is the main one when the same page is reachable "
    "under several addresses (with parameters, for example).",
    detection='The page has no <link rel="canonical">, and no canonical in its HTTP Link header. Pages '
    "with noindex are not applicable.",
    fix='Add <link rel="canonical" href="..."> naming the page\'s main address.',
    limits="On pages read before ZoiQuest recorded the HTTP Link header, a canonical sent only in that "
    "header is not seen, so such a page may be reported. A page whose content likely needs JavaScript is "
    "not checked. A warning only.",
)
def missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(
        context, ev, skip_javascript_likely=True, exclude_noindex=True, exclude_redirecting=True
    ):
        if _canonicals(page) or _header_canonicals(page):
            ev.pass_()
        else:
            ev.warning(page_finding(address, {"canonicals": 0}))


@rule(
    id="canonical.invalid",
    group="canonical",
    title="Canonical address cannot be used",
    severity="medium",
    site_wide=False,
    why="Search engines ignore a canonical whose address they cannot use.",
    detection="A canonical's address is not an http or https address that can be read (for example, it "
    "has spaces, a user name, or another scheme).",
    fix="Use the page's full main address, such as https://example.com/page.",
    limits="Relative addresses are resolved against the page (and its <base>), as browsers do.",
)
def invalid(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        canonicals = _canonicals(page)
        if not canonicals:
            ev.exclude("no_canonical")
            continue
        bad = [c for c in canonicals if normal(c) is None]
        if bad:
            ev.error(page_finding(address, {"canonicals": sample(bad, 10)}))
        else:
            ev.pass_()


@rule(
    id="canonical.conflicting",
    group="canonical",
    title="Conflicting canonicals",
    severity="high",
    site_wide=False,
    why="When a page names several different canonicals, search engines may ignore all of them.",
    detection="The page has more than one canonical, and they name different addresses (compared in the "
    "crawler's normal form: case of the host, default ports and fragments do not count).",
    fix="Keep a single canonical.",
    limits="Canonicals that cannot be used are judged by their own rule and not compared here.",
)
def conflicting(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        canonicals = _canonicals(page)
        if not canonicals:
            ev.exclude("no_canonical")
            continue
        targets = sorted({t for t in (normal(c) for c in canonicals) if t})
        if len(targets) > 1:
            ev.error(page_finding(address, {"canonicals": sample(targets, 10)}))
        else:
            ev.pass_()


@rule(
    id="canonical.duplicate_tag",
    group="canonical",
    title="Canonical given more than once",
    severity="low",
    site_wide=False,
    why="Repeating the same canonical does no harm today, but it is easy for the copies to drift apart.",
    detection="The page has more than one canonical, all naming the same address.",
    fix="Keep a single canonical.",
    limits="A warning only. Different canonicals are judged by the conflicting-canonical rule.",
)
def duplicate_tag(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        canonicals = _canonicals(page)
        if not canonicals:
            ev.exclude("no_canonical")
            continue
        targets = {t for t in (normal(c) for c in canonicals) if t}
        if len(targets) > 1:
            ev.exclude("conflicting")
        elif len(canonicals) > 1:
            ev.warning(page_finding(address, {"canonicalTags": len(canonicals)}))
        else:
            ev.pass_()


def _first(page) -> tuple[str | None, str | None]:
    """The canonical search engines use (the first tag, else the first in the HTTP Link header from
    extractor version 3), and its normal form."""
    first = (_canonicals(page) or _header_canonicals(page) or [None])[0]
    return first, normal(first)


@rule(
    id="canonical.insecure",
    group="canonical",
    title="Canonical points to HTTP",
    severity="medium",
    site_wide=False,
    why="On an HTTPS page, a canonical to an http:// address asks search engines to show the insecure "
    "version.",
    detection="An https:// page's canonical names an http:// address.",
    fix="Point the canonical at the https:// address.",
    limits="Pages served over HTTP are not applicable.",
)
def insecure(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, applies=https_only):
        first, target = _first(page)
        if first is None:
            ev.exclude("no_canonical")
        elif target is None:
            ev.exclude("invalid_canonical")
        elif target.startswith("http://"):
            ev.error(page_finding(address, {"canonical": first}))
        else:
            ev.pass_()


@rule(
    id="canonical.other_host",
    group="canonical",
    title="Canonical points to another host",
    severity="low",
    site_wide=False,
    why="A canonical on another host (or the www or non-www form of this one) asks search engines to "
    "show that page instead of this one.",
    detection="The page's canonical names another host, or the same host with or without www. The same "
    "host under the other scheme is not counted here (http to https is the usual move; https to http "
    "has its own rule).",
    fix="If this page is the main one, point the canonical at its own address.",
    limits="It can be intended, for example for content published on several sites; a warning only.",
)
def other_host(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        first, target = _first(page)
        if first is None:
            ev.exclude("no_canonical")
            continue
        if target is None:
            ev.exclude("invalid_canonical")
            continue
        page_host, target_host = parse_url(address.url).host, parse_url(target).host
        if page_host == target_host:
            ev.pass_()
        else:
            relation = "www_variant" if _bare(page_host) == _bare(target_host) else "other_host"
            ev.warning(page_finding(address, {"canonical": first, "relation": relation}))


def _bare(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


# The page the canonical names

TARGET_LIMITS = (
    "The page's first canonical tag is used, as search engines do, else the first canonical in its HTTP "
    "Link header. A target outside the site, or one the crawl did not reach, is not checked. Targets "
    "are matched in the crawler's normal form."
)


def _targets(context: CrawlContext, ev: Evaluation):
    """Pages whose canonical names another address, with what the crawl knows about that address."""
    for address, page in pages(context, ev):
        first, key = _first(page)
        if first is None:
            ev.exclude("no_canonical")
        elif key is None:
            ev.exclude("invalid_canonical")
        elif key == address.url:
            ev.exclude("self_canonical")
        else:
            yield address, page, target(context, key)


def _not_judged(found, ev: Evaluation, *judged: str) -> bool:
    """Counts a target this rule does not judge: unknown ones as not checked, others as not
    applicable. True when it was counted."""
    if found.kind in judged:
        return False
    if found.kind == "unknown":
        ev.skip(found.reason)
    else:
        ev.exclude(f"target_{found.kind}" if found.kind in ("error", "redirect", "page") else found.reason)
    return True


@rule(
    id="canonical.target_error",
    group="canonical",
    title="Canonical points to an error page",
    severity="high",
    site_wide=False,
    why="A canonical that names a page answering with an error asks search engines to show a page that "
    "does not work; they usually ignore it.",
    detection="The page's canonical names another address on the site, and that address answered with a "
    "4xx or 5xx status.",
    fix="Point the canonical at a page that works, usually the page itself.",
    limits=RATE_LIMITED_LIMITS + " " + TARGET_LIMITS,
    revised=("9",),
)
def target_error(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, found in _targets(context, ev):
        if _not_judged(found, ev, "error", "page"):
            continue
        if found.kind == "error":
            ev.error(page_finding(address, {"canonical": target_evidence(found)}))
        else:
            ev.pass_()


@rule(
    id="canonical.target_redirect",
    group="canonical",
    title="Canonical points to a redirect",
    severity="medium",
    site_wide=False,
    why="A canonical should name the final address; one that redirects is a weaker, less reliable signal.",
    detection="The page's canonical names another address on the site, and that address answered with a "
    "redirect.",
    fix="Point the canonical at the address the redirect leads to.",
    limits=TARGET_LIMITS,
)
def target_redirect(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, found in _targets(context, ev):
        if _not_judged(found, ev, "redirect", "page"):
            continue
        if found.kind == "redirect":
            evidence = target_evidence(found)
            if found.address.redirect_chain:
                evidence["chain"] = found.address.redirect_chain
            ev.error(page_finding(address, {"canonical": evidence}))
        else:
            ev.pass_()


@rule(
    id="canonical.target_noindex",
    group="canonical",
    title="Canonical points to a page that asks not to be indexed",
    severity="high",
    site_wide=False,
    why="The canonical asks search engines to show the named page, and that page asks not to be shown: "
    "neither may appear.",
    detection="The page's canonical names another crawled page, and that page says noindex (for all "
    "crawlers, or for Googlebot or Bingbot by name).",
    fix="Point the canonical at an indexable page, or remove noindex from the named page.",
    limits=TARGET_LIMITS,
)
def target_noindex(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, found in _targets(context, ev):
        if _not_judged(found, ev, "page"):
            continue
        applies_to = directive_for(found.page, "noindex")
        if applies_to:
            ev.error(page_finding(address, {"canonical": found.url, "appliesTo": applies_to}))
        else:
            ev.pass_()


@rule(
    id="canonical.target_blocked",
    group="canonical",
    title="Canonical points to a page blocked by robots.txt",
    severity="high",
    site_wide=False,
    why="Search engines may not request the page the canonical names, so they cannot confirm it and "
    "may show neither page.",
    detection="The page's canonical names another address on the site that robots.txt blocks for "
    'Googlebot, Bingbot or the "*" group, each judged by its own group (else "*").',
    fix="Allow the canonical page in robots.txt, or point the canonical at a page that is allowed.",
    limits="Judged from the address and the stored robots.txt, so targets the crawl did not read are "
    "judged too. A canonical on another host is not checked (its robots.txt is not read). Crawls made "
    "before robots.txt was stored are not checked.",
)
def target_blocked(context: CrawlContext, ev: Evaluation) -> None:
    rules, reason = search_engine_rules(context)
    for address, page in pages(context, ev):
        first, key = _first(page)
        if first is None:
            ev.exclude("no_canonical")
            continue
        if key is None:
            ev.exclude("invalid_canonical")
            continue
        if key == address.url:
            ev.exclude("self_canonical")
            continue
        path = robots_path(context, key)
        if path is None:
            ev.skip("target_outside_site")
        elif rules is None:
            ev.skip(reason)
        else:
            blocked = blocked_for(rules, path)
            if blocked:
                ev.error(page_finding(address, {"canonical": key, "blocked": blocked}))
            else:
                ev.pass_()


@rule(
    id="canonical.chain",
    group="canonical",
    title="Canonical points to a page with another canonical",
    severity="medium",
    site_wide=False,
    why="When the named page names yet another page as its canonical, search engines have to follow a "
    "chain, and may ignore it.",
    detection="The page's canonical names another crawled page, whose own canonical names a third address.",
    fix="Point every canonical straight at the final main address.",
    limits=TARGET_LIMITS,
)
def chain(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, found in _targets(context, ev):
        if _not_judged(found, ev, "page"):
            continue
        if context.canonical_elsewhere(found.address, found.page):
            ev.error(
                page_finding(
                    address, {"canonical": found.url, "targetCanonical": found.page.canonical_in_use}
                )
            )
        else:
            ev.pass_()


@rule(
    id="canonical.header_conflict",
    group="canonical",
    title="Canonical in the HTTP header and the HTML disagree",
    severity="medium",
    site_wide=False,
    why="When the HTTP Link header and the page's HTML name different canonicals, search engines may "
    "ignore both.",
    detection='The page\'s HTTP Link header has rel="canonical", and the HTML has a canonical tag naming '
    "a different address (or the header itself names different addresses).",
    fix="Send one canonical, in the header or in the HTML, or make them name the same address.",
    limits="Pages read before ZoiQuest recorded the HTTP Link header are not checked. When a page "
    "answered 304 (not changed) and its stored copy did not record the header, it is not checked either. "
    "Addresses are compared in the crawler's normal form.",
)
def header_conflict(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        if not version_3(page, ev):
            continue
        header = _header_canonicals(page)
        if header is None:
            ev.skip("link_header_unknown")
            continue
        if not header:
            ev.exclude("no_header_canonical")
            continue
        in_header = {t for t in (normal(c) for c in header) if t}
        in_html = {t for t in (normal(c) for c in _canonicals(page)) if t}
        if len(in_header) > 1 or (in_html and in_html != in_header):
            ev.error(
                page_finding(address, {"header": sample(header, 10), "html": sample(_canonicals(page), 10)})
            )
        else:
            ev.pass_()
