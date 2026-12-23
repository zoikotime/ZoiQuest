"""Heading rules, from the headings stored for each page and, from extractor version 3, their
order on the page (pages read by older versions are not checked for skipped levels)."""

from app.checks.context import JAVASCRIPT_LIKELY, CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, sample, short
from app.checks.rules.common import pages, version_3

LIMITS = (
    "The HTML as the server sent it is read; scripts are not run, and CSS is not applied, so a hidden "
    "heading still counts. A page whose content likely needs JavaScript is not checked."
)


def _h1(page) -> list[str]:
    return list((page.signal("headings", {}) or {}).get("h1") or [])


@rule(
    id="headings.h1_missing",
    group="headings",
    title="Missing H1",
    severity="medium",
    site_wide=False,
    why="The H1 is the page's main heading. It tells visitors, assistive tools and search engines what "
    "the page is about.",
    detection="The page has no <h1> element. Where the page may need JavaScript, this is a warning.",
    fix="Add one <h1> that names the page's subject.",
    limits=LIMITS,
)
def h1_missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, exclude_redirecting=True):
        if page.javascript == "likely":
            ev.skip(JAVASCRIPT_LIKELY)
        elif not _h1(page):
            finding = page_finding(address, {"h1Elements": 0, "javascript": page.javascript})
            (ev.warning if page.javascript == "possible" else ev.error)(finding)
        else:
            ev.pass_()


@rule(
    id="headings.h1_empty",
    group="headings",
    title="H1 without text",
    severity="medium",
    site_wide=False,
    why="An H1 with no text names nothing.",
    detection="Every <h1> on the page is empty or holds only spaces.",
    fix="Put the page's main heading text in the H1.",
    limits="An H1 that holds only an image counts as empty here, even when the image has alt text, so "
    "this is a warning. " + LIMITS,
)
def h1_empty(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True, exclude_redirecting=True):
        h1 = _h1(page)
        if not h1:
            ev.exclude("no_h1")
        elif not any(text.strip() for text in h1):
            ev.warning(page_finding(address, {"h1Elements": len(h1)}))
        else:
            ev.pass_()


@rule(
    id="headings.h1_multiple",
    group="headings",
    title="More than one H1",
    severity="low",
    site_wide=False,
    why="Several H1s make the page's main subject less clear.",
    detection="The page has more than one <h1> element.",
    fix="Keep one H1 for the page's subject and use H2 and below for sections.",
    limits="HTML allows several H1s, so this is a warning only. " + LIMITS,
)
def h1_multiple(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True, exclude_redirecting=True):
        h1 = _h1(page)
        if not h1:
            ev.exclude("no_h1")
        elif len(h1) > 1:
            ev.warning(page_finding(address, {"h1": sample([short(t, 120) for t in h1], 10)}))
        else:
            ev.pass_()


@rule(
    id="headings.skipped_level",
    group="headings",
    title="Heading level skipped",
    severity="low",
    site_wide=False,
    why="Headings form the page's outline. Jumping from an H2 straight to an H4 leaves a gap that "
    "screen reader users notice, and makes the structure less clear.",
    detection="In page order, a heading is more than one level below the heading before it (such as an "
    "H2 followed by an H4). Going back up any number of levels is fine.",
    fix="Use the next level down (H2, then H3), and change the look with CSS instead.",
    limits="The first 1,000 headings of a page are read in order; a page with more where none was skipped "
    "is not checked. A page that starts below H1 is not counted here: the missing H1 has its own rule. "
    + LIMITS,
)
def skipped_level(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True, exclude_redirecting=True):
        if not version_3(page, ev):
            continue
        order = page.signal("heading_order", {}) or {}
        levels = [level for level in order.get("levels") or [] if isinstance(level, int)]
        if not levels:
            ev.exclude("no_headings")
            continue
        jumps = [
            {"position": n + 1, "from": f"h{before}", "to": f"h{after}"}
            for n, (before, after) in enumerate(zip(levels, levels[1:], strict=False))
            if after > before + 1
        ]
        if jumps:
            ev.warning(page_finding(address, {"skips": sample(jumps, 20), "headings": order.get("total")}))
        elif (order.get("total") or 0) > len(levels):
            ev.skip("headings_truncated")
        else:
            ev.pass_()
