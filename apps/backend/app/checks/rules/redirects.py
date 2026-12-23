"""Redirect rules, from what each redirecting address answered and where the crawl ended up.

Crawls record each step of a redirect (its address and status); crawls made before that recorded
only the number of steps and the final address, so a rule that needs the steps (a step from
https down to http) does not check their redirects.
"""

from collections.abc import Iterator

from app.checks.context import NOT_RECORDED, TDM_RESERVED, Address, CrawlContext, normal
from app.checks.engine import Evaluation, page_finding, rule
from app.checks.rules.common import RATE_LIMITED, pages, rate_limited, skipped_or_failed

LOOP_OR_LIMIT = ("redirect_loop", "redirect_limit")
TEMPORARY = (302, 303, 307)


def redirects(context: CrawlContext, ev: Evaluation) -> Iterator[Address]:
    """Each address that answered with a redirect; others are not applicable or not checked."""
    for address in context.addresses:
        ev.at("page", address.url)
        if address.is_redirect:
            yield address
            ev.clear()
        elif address.http_status is not None:
            ev.exclude("not_a_redirect")
        else:
            skipped_or_failed(address, ev)


def _evidence(address: Address, **extra) -> dict:
    evidence = {
        "httpStatus": address.http_status,
        "steps": address.redirects,
        "finalUrl": address.final_url,
        **extra,
    }
    if address.redirect_chain:
        evidence["chain"] = address.redirect_chain
    return evidence


def _loop_rule(reason: str, context: CrawlContext, ev: Evaluation) -> None:
    for address in redirects(context, ev):
        if address.reason == reason:
            ev.error(page_finding(address, _evidence(address, message=address.message)), home=address.is_home)
        else:
            ev.pass_()


@rule(
    id="redirect.loop",
    group="redirects",
    title="Redirect loop",
    severity="high",
    home_severity="critical",
    site_wide=False,
    why="Redirects that lead back to themselves never reach a page, for visitors or crawlers.",
    detection="Following the address's redirects came back to an address already visited.",
    fix="Change the redirects so that the address leads to one final page.",
    limits="The loop is reported for the address the crawl requested.",
)
def loop(context: CrawlContext, ev: Evaluation) -> None:
    _loop_rule("redirect_loop", context, ev)


@rule(
    id="redirect.limit",
    group="redirects",
    title="Too many redirects",
    severity="high",
    home_severity="critical",
    site_wide=False,
    why="Crawlers stop following redirects after a few steps, so the page at the end is not reached.",
    detection="The address redirected more times than the crawl follows.",
    fix="Redirect the address straight to its final page.",
    limits="The crawl's limit on redirect steps is ZoiQuest's setting; search engines use similar ones.",
)
def limit(context: CrawlContext, ev: Evaluation) -> None:
    _loop_rule("redirect_limit", context, ev)


@rule(
    id="redirect.chain",
    group="redirects",
    title="Redirect chain",
    severity="medium",
    site_wide=False,
    why="Each extra redirect step slows visitors and crawlers, and long chains may not be followed.",
    detection="The address needed more than one redirect step to reach its final page.",
    fix="Redirect the address straight to its final page, and update links to point there.",
    limits="Each step's address and status are shown where the crawl recorded them; for older crawls "
    "only the number of steps and the final address are known. Loops and redirect limits have their "
    "own rules.",
)
def chain(context: CrawlContext, ev: Evaluation) -> None:
    for address in redirects(context, ev):
        if address.reason in LOOP_OR_LIMIT:
            ev.exclude("loop_or_limit")
        elif address.redirects > 1:
            ev.error(page_finding(address, _evidence(address)))
        else:
            ev.pass_()


@rule(
    id="redirect.to_error",
    group="redirects",
    title="Redirect to an error",
    severity="high",
    home_severity="critical",
    site_wide=False,
    why="A redirect that ends in an error page sends visitors and crawlers to nothing.",
    detection="The address redirected, and the address at the end answered with a 4xx or 5xx status.",
    fix="Point the redirect at a page that works.",
    limits="The final status is recorded as an HTTP error; the crawl's message gives the details. "
    "Redirects that were not followed (outside the site, or blocked by robots.txt) are not applicable. "
    "A redirect whose last address answered 429 (too many requests) is not checked: the server "
    "limited the crawl's requests, so whether it works is not known. Crawls that did not record each "
    "step of a redirect cannot tell, and report it.",
    revised=("9",),
)
def to_error(context: CrawlContext, ev: Evaluation) -> None:
    for address in redirects(context, ev):
        if address.reason in LOOP_OR_LIMIT:
            ev.exclude("loop_or_limit")
        elif address.status == "skipped":
            ev.exclude("not_followed")
        elif address.status == "failed" and address.reason == "http_error" and rate_limited(address):
            ev.skip(RATE_LIMITED)
        elif address.status == "failed" and address.reason == "http_error":
            ev.error(page_finding(address, _evidence(address, message=address.message)), home=address.is_home)
        elif address.status == "failed":
            ev.skip("target_unreadable")  # such as a timeout at the end of the redirect
        else:
            ev.pass_()


@rule(
    id="redirect.temporary",
    group="redirects",
    title="Temporary redirect",
    severity="low",
    site_wide=False,
    why="A temporary redirect (302, 303, 307) tells search engines to keep the old address, so the new "
    "one may not be shown in its place.",
    detection="The address answered with 302, 303 or 307.",
    fix="If the move is permanent, use 301 or 308.",
    limits="A temporary redirect can be right, for example for a sign-in page or a language choice; "
    "it is a warning only.",
)
def temporary(context: CrawlContext, ev: Evaluation) -> None:
    for address in redirects(context, ev):
        if address.http_status in TEMPORARY:
            ev.warning(page_finding(address, _evidence(address)))
        else:
            ev.pass_()


@rule(
    id="redirect.not_followed",
    group="redirects",
    title="Redirect not followed",
    severity="low",
    site_wide=False,
    why="The redirect leads somewhere the crawl does not go, so the page at the end was not checked.",
    detection="The address redirected outside the verified site, or to an address robots.txt blocks "
    "for ZoiQuestBot.",
    fix="If the target belongs to the site, redirect within the verified address; otherwise no change "
    "may be needed.",
    limits="An address blocked for ZoiQuestBot may still be open to search engines.",
)
def not_followed(context: CrawlContext, ev: Evaluation) -> None:
    for address in redirects(context, ev):
        if address.status == "skipped" and address.reason in ("outside_site", "robots"):
            reason = "outside_site" if address.reason == "outside_site" else "blocked_by_robots"
            ev.warning(page_finding(address, _evidence(address, reason=reason)))
        elif address.status == "skipped" and address.reason == TDM_RESERVED:
            ev.skip(TDM_RESERVED)  # the site's own reservation, not a problem the redirect causes
        else:
            ev.pass_()


@rule(
    id="redirect.meta_refresh",
    group="redirects",
    title="Meta refresh redirect",
    severity="medium",
    site_wide=False,
    why='A <meta http-equiv="refresh"> that sends visitors elsewhere is a slow, unreliable redirect '
    "that search engines may not treat as one.",
    detection="The page has a meta refresh tag that names another address.",
    fix="Use an HTTP redirect (301 or 308) instead.",
    limits="A refresh that only reloads the same page is not counted.",
)
def meta_refresh(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        refresh = page.signal("meta_refresh")
        target = refresh.get("url") if refresh else None
        if target and normal(target) != address.url:
            ev.warning(
                page_finding(
                    address, {"url": target, "delaySeconds": refresh.get("delay"), "raw": refresh.get("raw")}
                )
            )
        else:
            ev.pass_()


def _downgrades(chain: list) -> list[dict]:
    steps = []
    for before, after in zip(chain, chain[1:], strict=False):
        if str(before.get("url", "")).startswith("https://") and str(after.get("url", "")).startswith(
            "http://"
        ):
            steps.append({"from": before.get("url"), "to": after.get("url"), "status": before.get("status")})
    return steps


@rule(
    id="redirect.https_downgrade",
    group="redirects",
    title="Redirect from HTTPS to HTTP",
    severity="high",
    site_wide=False,
    why="A redirect step from an https:// address to an http:// one sends visitors and crawlers to the "
    "insecure version, and can undo a move to HTTPS.",
    detection="One of the address's redirect steps goes from an https:// address to an http:// one.",
    fix="Redirect to the https:// address at every step.",
    limits="Needs the redirect steps, which crawls record from this version on; older crawls are not "
    "checked. A step the crawl did not follow (outside the site) is still shown with its address.",
)
def https_downgrade(context: CrawlContext, ev: Evaluation) -> None:
    for address in redirects(context, ev):
        if not context.recorded(1):
            ev.skip(NOT_RECORDED)
        elif not address.redirect_chain:
            ev.skip("steps_not_recorded")
        else:
            steps = _downgrades(address.redirect_chain)
            if steps:
                ev.error(page_finding(address, _evidence(address, downgrades=steps)))
            else:
                ev.pass_()
