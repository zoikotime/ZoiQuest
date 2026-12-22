"""Rules about the page as a whole, and exact copies across pages."""

from app.checks.context import CrawlContext
from app.checks.engine import Evaluation, Finding, page_finding, rule, sample
from app.checks.rules.common import directive_for, pages


@rule(
    id="page.javascript_likely",
    group="page",
    title="Content may need JavaScript",
    severity="medium",
    site_wide=False,
    why="Search engines render JavaScript later and not always fully, and many AI crawlers do not run "
    "it at all, so content that appears only through scripts may be missed.",
    detection="The HTML as sent has very little text and an empty application root (such as an element "
    'with id="root") or a message asking visitors to turn on JavaScript.',
    fix="Render the main content on the server, or pre-render the page.",
    limits="An estimate from the HTML; scripts are not run. Other checks on such a page are limited, "
    "and some are not checked. Pages where JavaScript is only possibly needed are not reported.",
)
def javascript_likely(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        if page.javascript == "likely":
            signal = page.signal("javascript", {})
            evidence = {"reasons": signal.get("reasons", [])[:5], "textWords": signal.get("text_words")}
            ev.warning(page_finding(address, evidence))
        else:
            ev.pass_()


@rule(
    id="page.exact_duplicate",
    group="page",
    title="Identical pages at different addresses",
    severity="medium",
    site_wide=True,
    why="The same page at several addresses splits links and signals between copies, and search engines "
    "choose one to show, which may not be the one intended.",
    detection="Two or more pages that answered 200, have no noindex and are their own canonical (or have "
    "none) have byte-for-byte identical HTML. Each group is one finding.",
    fix="Redirect the copies to one address, or give them a canonical naming it.",
    limits="Only identical HTML is compared: copies that differ in any byte (a date, a session token) are "
    "not found; near-duplicates are not judged here. Only the pages the crawl read are compared.",
)
def exact_duplicate(context: CrawlContext, ev: Evaluation) -> None:
    groups: dict[int, list] = {}
    for address, page in pages(context, ev):
        if page.http_status != 200:
            ev.exclude("not_200")
        elif directive_for(page, "noindex"):
            ev.exclude("noindex")
        elif context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif page.html_blob_id is None:
            ev.skip("html_not_stored")
        else:
            groups.setdefault(page.html_blob_id, []).append(address)
    for members in groups.values():
        if len(members) == 1:
            ev.at("page", members[0].url)
            ev.pass_()
            continue
        members.sort(key=lambda a: a.url)  # the same group in another crawl has the same first address
        ev.error(
            Finding(
                kind="",
                subject="group",
                key=f"identical_html:{members[0].url}",
                url=members[0].url,
                evidence={"pages": sample([{"url": a.url, "crawlUrlId": a.id} for a in members])},
            ),
            subjects=len(members),
            members=[a.url for a in members],
        )
