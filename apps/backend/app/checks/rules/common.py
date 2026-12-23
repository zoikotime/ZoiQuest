"""Helpers shared by rule modules: walking a crawl's pages or answered requests while counting
every other address once, grouping pages by a value, robots.txt rules for search engines, sitemap
entries, and the state of an address another page names."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from app.checks.context import (
    BLOCKED_BY_ROBOTS,
    EXCLUDED,
    FETCH_FAILED_REASON,
    JAVASCRIPT_LIKELY,
    NOT_CRAWLED,
    NOT_RECORDED,
    OLDER_EXTRACTOR,
    REFUSED_BY_POLICY,
    TDM_RESERVED,
    Address,
    CrawlContext,
    Page,
    normal,
    refresh_target,
)
from app.checks.engine import Evaluation, Finding, sample, short
from app.crawling import robots
from app.crawling.definitions import LIMIT_REASONS
from app.fetching.url_policy import UrlRefused, parse_url

# The crawlers whose robots directives (meta tags and X-Robots-Tag) are judged.
DIRECTIVE_AGENTS = (("robots", "all crawlers"), ("googlebot", "Googlebot"), ("bingbot", "Bingbot"))

# The crawlers whose robots.txt rules are judged: each gets its own group, else the "*" group.
SEARCH_ENGINES = (("googlebot", "Googlebot"), ("bingbot", "Bingbot"), ("*", "Other crawlers (*)"))
META_REFRESH_REDIRECT = "meta_refresh_redirect"
# 429 (too many requests): the server limited the crawl's requests, so whether the address works is
# not known. Rules that judge whether an address works leave it not checked, for this reason.
RATE_LIMITED = "rate_limited"
RATE_LIMITED_LIMITS = (
    "An address that answered 429 (too many requests) is not checked: the server limited the "
    "crawl's requests, so whether the address works is not known."
)
ROBOTS_COPY_MISSING = {
    "not_recorded": NOT_RECORDED,
    "not_stored": "robots_copy_not_stored",
    "unreadable": "robots_copy_unreadable",
}


def pages(
    context: CrawlContext,
    ev: Evaluation,
    *,
    skip_javascript_likely: bool = False,
    exclude_noindex: bool = False,
    exclude_redirecting: bool = False,
    applies: Callable[[Address], str | None] | None = None,
) -> Iterator[tuple[Address, Page]]:
    """Each page that was read, with its stored facts. Every other address is counted as not
    checked or not applicable, with its reason, before the rule sees the pages.

    skip_javascript_likely: a page whose content likely needs JavaScript is not checked, because a
    script may change what the rule looks at.
    exclude_noindex: a page that asks not to be indexed (for all crawlers) does not apply.
    exclude_redirecting: a page that a meta refresh sends elsewhere at once does not apply: search
    engines treat it as a redirect (reported by redirect.meta_refresh), not as a page people read.
    applies: gives a reason when the rule cannot apply to an address whatever its content (for
    example, a rule about https pages and an http address), so the address is not applicable even
    when it was not read.
    """
    for address in context.addresses:
        ev.at("page", address.url)
        reason = applies(address) if applies else None
        if reason:
            ev.exclude(reason)
            continue
        classified = context.classify(address)
        if classified.kind != "page":
            ev.classified(classified.kind, classified.reason)
            continue
        page = classified.page
        if exclude_noindex and "noindex" in page.directives():
            ev.exclude("noindex")
        elif exclude_redirecting and refresh_target(address, page):
            ev.exclude(META_REFRESH_REDIRECT)
        elif skip_javascript_likely and page.javascript == "likely":
            ev.skip(JAVASCRIPT_LIKELY)
        else:
            yield address, page
        ev.clear()  # a count after the rule's own step for this page is not about it


def answered(context: CrawlContext, ev: Evaluation) -> Iterator[Address]:
    """Each address that answered the crawl's request with an HTTP status. The others are counted:
    never requested (limits, robots.txt), no answer (timeouts), or not applicable (outside the
    crawl's scope)."""
    for address in context.addresses:
        ev.at("page", address.url)
        if address.http_status is not None:
            yield address
            ev.clear()
            continue
        skipped_or_failed(address, ev)


def skipped_or_failed(address: Address, ev: Evaluation) -> None:
    """Counts an address that got no HTTP answer."""
    if address.status == "skipped" and address.reason == "robots":
        ev.skip(BLOCKED_BY_ROBOTS)
    elif address.status == "skipped" and address.reason == TDM_RESERVED:
        ev.skip(TDM_RESERVED)
    elif address.status == "skipped" and address.reason in (*EXCLUDED, "not_html"):
        ev.exclude("excluded")
    elif address.status == "failed" and address.reason == "refused":
        ev.skip(REFUSED_BY_POLICY)
    elif address.status == "failed":
        ev.skip(FETCH_FAILED_REASON)
    elif address.status in ("queued", "fetching") or address.reason in LIMIT_REASONS:
        ev.skip(NOT_CRAWLED)
    else:
        ev.exclude(address.reason or "skipped")


def duplicates(
    context: CrawlContext,
    ev: Evaluation,
    *,
    value: Callable[[Page], str | None],
    label: str,
    missing_reason: str,
    warning: bool = False,
) -> None:
    """Groups the pages that can appear in search results by a value, ignoring case and repeated
    spaces. Every eligible page of the crawl is compared, in one pass. One finding per group of two
    or more pages; each page in a group counts as an error, each unique one as passed.

    Eligible: HTML pages that answered 200, without noindex, whose canonical names the page itself
    or is absent, and that no meta refresh sends elsewhere at once. A page whose content likely needs
    JavaScript is not checked.
    """
    groups: dict[str, list[tuple[Address, Page]]] = {}
    for address, page in pages(context, ev, exclude_redirecting=True):
        text = value(page)
        if page.http_status != 200:
            ev.exclude("not_200")
        elif not text:
            ev.exclude(missing_reason)
        elif "noindex" in page.directives():
            ev.exclude("noindex")
        elif context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif page.javascript == "likely":
            ev.skip(JAVASCRIPT_LIKELY)
        else:
            groups.setdefault(" ".join(text.split()).casefold(), []).append((address, page))
    for key, members in groups.items():
        if len(members) == 1:
            ev.at("page", members[0][0].url)
            ev.pass_()
            continue
        first, page = members[0]
        report = ev.warning if warning else ev.error
        report(
            Finding(
                kind="",
                subject="group",
                key=f"{label}:{key}",
                url=first.url,
                evidence={
                    label: short(value(page)),
                    "pages": sample([{"url": a.url, "crawlUrlId": a.id} for a, _ in members]),
                },
            ),
            subjects=len(members),
            members=[a.url for a, _ in members],
        )


def https_only(address: Address) -> str | None:
    """For rules about https pages: an http address is not applicable."""
    return None if address.url.startswith("https://") else "page_not_https"


def version_3(page: Page, ev: Evaluation) -> bool:
    """True when the page was read by extractor version 3; otherwise counts it as not checked."""
    if page.extracted_by(3):
        return True
    ev.skip(OLDER_EXTRACTOR)
    return False


# robots.txt for search engines


def search_engine_rules(context: CrawlContext) -> tuple[dict[str, robots.RobotsRules] | None, str | None]:
    """The robots.txt rules for each crawler in SEARCH_ENGINES, or None and the reason they are
    unknown. A robots.txt that answered 4xx means no rules (everything allowed), as RFC 9309 sets
    out; an unreachable one, or a copy that was not kept, leaves them unknown."""
    status = context.robots_status
    if status in (None, "not_fetched"):
        return None, "robots_not_read"
    if status == "unreachable":
        return None, "robots_unreachable"
    if status == "none":
        return {agent: robots.allow_all() for agent, _ in SEARCH_ENGINES}, None
    copy = context.robots_copy()
    if copy.state != "stored":
        return None, ROBOTS_COPY_MISSING.get(copy.state, "robots_copy_unreadable")
    return {agent: context.robots_for(agent) for agent, _ in SEARCH_ENGINES}, None


def robots_path(context: CrawlContext, url: str | None) -> str | None:
    """The path robots.txt rules are matched against, or None when the address is not on the
    site's own origin (another robots.txt applies there) or cannot be read."""
    if not url:
        return None
    try:
        target = parse_url(url.split("#", 1)[0])
    except UrlRefused:
        return None
    return target.path if target.origin == context.site_origin else None


def blocked_for(rules: dict[str, robots.RobotsRules], path: str) -> list[dict]:
    """The crawlers robots.txt blocks from the path, with the group that applied and its rule."""
    found = []
    for agent, label in SEARCH_ENGINES:
        deciding = rules[agent].deciding(path)
        if deciding is not None and not deciding.allow:
            found.append(
                {"crawler": label, "group": rules[agent].group, "rule": "Disallow: " + deciding.pattern}
            )
    return found


def whole_site_block(rules: robots.RobotsRules) -> robots.Rule | None:
    """The rule that blocks every address, when the group has one and no Allow rule at all."""
    if any(r.allow for r in rules.rules):
        return None
    return next((r for r in rules.rules if r.pattern.rstrip("*") in ("", "/")), None)


def only_whole_site_blocks(rules: dict[str, robots.RobotsRules], blocked: list[dict]) -> bool:
    """True when every crawler blocked from an address is blocked from the whole site. The
    whole-site rule reports that once, so the address itself adds no finding."""
    agents = {label: agent for agent, label in SEARCH_ENGINES}
    return bool(blocked) and all(whole_site_block(rules[agents[b["crawler"]]]) is not None for b in blocked)


# Sitemap entries


def sitemap_entries(context: CrawlContext, ev: Evaluation) -> Iterator[Address]:
    """Each address a sitemap listed. Others are not applicable; in a crawl that did not record
    sitemap membership, every address is not checked."""
    for address in context.addresses:
        ev.at("page", address.url)
        if address.in_sitemap is None:
            ev.skip(NOT_RECORDED)
        elif address.in_sitemap:
            yield address
            ev.clear()
        else:
            ev.exclude("not_in_sitemap")


# An address another page names (a canonical or hreflang target, a link target)


@dataclass(frozen=True)
class Target:
    """What the crawl knows about an address a page names.

    kind: page (read, with its facts), redirect (answered with a redirect), error (answered 4xx or
    5xx), unknown (nothing can be said; reason says why) or other (not an HTML page, or outside the
    crawl's scope; reason says which)."""

    kind: str
    url: str | None
    reason: str | None = None
    address: Address | None = None
    page: Page | None = None


def rate_limited(address: Address) -> bool:
    """The address, or the end of its redirect, answered 429 (too many requests). Where a redirect
    ended is known from the steps the crawl recorded."""
    if address.http_status == 429:
        return True
    chain = address.redirect_chain or []
    return address.is_redirect and bool(chain) and chain[-1].get("status") == 429


def target(context: CrawlContext, url: str | None) -> Target:
    key = normal(url)
    if key is None:
        return Target("other", None, "unreadable_address")
    address = context.address_at(key)
    if address is None:
        if robots_path(context, key) is None:
            return Target("unknown", key, "target_outside_site")
        return Target("unknown", key, "target_not_crawled")
    if address.is_redirect:
        return Target("redirect", key, address=address)
    if rate_limited(address):
        return Target("unknown", key, RATE_LIMITED, address=address)
    if address.http_status is not None and address.http_status >= 400:
        return Target("error", key, address=address)
    classified = context.classify(address)
    if classified.kind == "page":
        return Target("page", key, address=address, page=classified.page)
    if classified.kind == "not_checked":
        return Target("unknown", key, classified.reason, address=address)
    return Target("other", key, classified.reason, address=address)


def target_evidence(found: Target) -> dict:
    address = found.address
    return {
        "url": found.url,
        "httpStatus": address.http_status if address else None,
        "finalUrl": address.final_url if address else None,
    }


def alternates(page: Page) -> tuple[list[dict], bool]:
    """The page's hreflang entries (its <link> tags, plus its HTTP Link header from extractor
    version 3), and whether the header is known. It is unknown for older extractor versions, and
    after a 304 answered from a copy that did not record it: then only the tags are known."""
    entries = [e for e in (page.signal("hreflang", []) or []) if isinstance(e, dict)]
    header = (page.signals or {}).get("http_link")
    if not page.extracted_by(3) or not isinstance(header, dict):
        return entries, False
    return entries + [e for e in header.get("hreflang") or [] if isinstance(e, dict)], True


def directive_for(page: Page, directive: str) -> list[str]:
    """The crawlers (all, Googlebot, Bingbot) a robots directive such as noindex applies to."""
    return [label for agent, label in DIRECTIVE_AGENTS if directive in page.directives(agent)]
