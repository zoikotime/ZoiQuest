"""JavaScript rules, from the pages rendered in a browser (app.collection.rendering).

Search engines render JavaScript, often later than they read the HTML; most AI crawlers and many
other tools read the HTML only. These rules compare what the downloaded HTML holds with what the
same page holds once its scripts have run.

The home page is always rendered (unless rendering is off), and so are pages whose HTML suggests
they need JavaScript; once the home page shows that the site needs it, every page is, up to the
crawl's rendering limit. A page that was not rendered and shows no sign of needing JavaScript is
not applicable; one that shows a sign but was not rendered (the limit, or the browser) is not
checked. A crawl made with rendering off is not checked, and one made before pages were rendered
at all is not checked as not recorded. A page that sent the browser elsewhere while rendering is
compared with nothing: the navigation is refused, so the browser shows an error page of its own
rather than the page.
"""

from urllib.parse import urlsplit

from app.checks.context import NOT_RECORDED, CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.rules.common import pages
from app.collection.rendering import MORE_WORDS, SHARE

RENDERING_OFF = "rendering_off"
NOT_RENDERED = "not_rendered"
RENDER_FAILED = "render_failed"
NO_JAVASCRIPT_SIGNS = "no_javascript_signs"
ROBOTS_COPY_MISSING = "robots_copy_missing"
NAVIGATES_AWAY = "navigates_away"
RENDERED_ONLY_LINKS = 3  # links that appear only after rendering, before a page is reported

LIMITS = (
    "Pages are rendered in Microsoft Edge with images, fonts, stylesheets and frames left out, and with "
    "analytics and advertising scripts refused; content that needs those, a click, a scroll or a "
    "signed-in visitor is not seen. At most the crawl's rendering limit of pages is rendered."
)


def _rendered(context: CrawlContext, ev: Evaluation):
    """Each read page that was rendered, with its render. Every other page is counted as not
    applicable or not checked, with its reason."""
    mode = context.render_mode
    renders = context.renders() if mode not in (None, "off") else {}
    site_needs = bool((context.rendering or {}).get("siteNeedsJavaScript"))
    for address, page in pages(context, ev):
        if mode is None:  # the crawl began before pages were rendered
            ev.skip(NOT_RECORDED)
            continue
        if mode == "off":
            ev.skip(RENDERING_OFF)
            continue
        render = renders.get(address.id)
        if render is None:
            dependence = (page.signal("javascript") or {}).get("dependence")
            if site_needs or dependence in ("likely", "possible"):
                ev.skip(NOT_RENDERED)
            else:
                ev.exclude(NO_JAVASCRIPT_SIGNS)
            continue
        if render.status != "rendered" or not render.comparison:
            ev.skip(RENDER_FAILED)
            continue
        yield address, page, render


def _compared(context: CrawlContext, ev: Evaluation):
    """Each rendered page whose render stayed on it. One that navigated elsewhere is not applicable:
    to search engines it is a redirect (javascript.redirect or redirect.meta_refresh reports it), and
    what the browser held afterwards was its own error page for the refused navigation."""
    for address, page, render in _rendered(context, ev):
        if render.navigated_to:
            ev.exclude(NAVIGATES_AWAY)
            continue
        yield address, page, render


@rule(
    id="javascript.content_after_rendering",
    group="javascript",
    title="Content that appears only after JavaScript runs",
    severity="medium",
    site_wide=False,
    why="Crawlers that read only the HTML, including most AI crawlers, see little of the page; search "
    "engines see the rest only after rendering it, which can be delayed.",
    detection=f"Rendering adds at least {MORE_WORDS} words of main text, and the rendered page has at least "
    f"{SHARE:g} times the words of the downloaded HTML.",
    fix="Put the page's main content in the HTML the server sends (server-side rendering, static "
    "generation or hydration of server-rendered markup), not only in the browser.",
    limits=LIMITS,
)
def content_after_rendering(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, render in _compared(context, ev):
        raw, rendered = render.comparison["raw"], render.comparison["rendered"]
        if rendered["words"] - raw["words"] >= MORE_WORDS and rendered["words"] >= raw["words"] * SHARE:
            evidence = {
                "wordsInHtml": raw["words"],
                "wordsAfterRendering": rendered["words"],
                "textOnlyAfterRendering": render.comparison.get("renderedOnlyTextSample", []),
            }
            ev.error(page_finding(address, evidence))
        else:
            ev.pass_()


@rule(
    id="javascript.links_after_rendering",
    group="javascript",
    title="Internal links that appear only after JavaScript runs",
    severity="medium",
    site_wide=False,
    why="Crawlers that read only the HTML cannot follow these links, so the pages they lead to may be "
    "found late or not at all.",
    detection=f"The rendered page has at least {RENDERED_ONLY_LINKS} links to pages of the site that the "
    "downloaded HTML does not have.",
    fix="Render navigation and important links as ordinary <a href> links in the HTML the server sends.",
    limits=LIMITS,
)
def links_after_rendering(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, render in _compared(context, ev):
        comparison = render.comparison
        count = comparison.get("renderedOnlyLinks") or 0
        if count >= RENDERED_ONLY_LINKS:
            evidence = {
                "linksInHtml": comparison["raw"]["internalLinks"],
                "linksAfterRendering": comparison["rendered"]["internalLinks"],
                "linksOnlyAfterRendering": count,
                "examples": comparison.get("renderedOnlyLinkSample", [])[:10],
            }
            ev.error(page_finding(address, evidence))
        else:
            ev.pass_()


def _changed(context: CrawlContext, ev: Evaluation, names: tuple[str, ...], kind: str) -> None:
    for address, _page, render in _compared(context, ev):
        changed = {k: v for k, v in (render.comparison.get("changed") or {}).items() if k in names}
        if changed:
            (ev.error if kind == "error" else ev.warning)(page_finding(address, {"changed": changed}))
        else:
            ev.pass_()


@rule(
    id="javascript.indexing_tags_changed",
    group="javascript",
    title="Canonical or robots tag changed by JavaScript",
    severity="high",
    site_wide=False,
    why="Crawlers that read the HTML follow one instruction and those that render follow another: a "
    "page can be indexed under the wrong address, or kept out of the index, depending on who reads it.",
    detection="The canonical link or the robots meta tag of the rendered page differs from the downloaded "
    "HTML's, including one added or removed by a script.",
    fix="Send the final canonical and robots tags in the HTML, and do not change them with scripts.",
    limits=LIMITS,
)
def indexing_tags_changed(context: CrawlContext, ev: Evaluation) -> None:
    _changed(context, ev, ("canonical", "robots"), "error")


@rule(
    id="javascript.metadata_changed",
    group="javascript",
    title="Title, description or main heading changed by JavaScript",
    severity="low",
    site_wide=False,
    why="Crawlers that read only the HTML show and judge the page by the original title, description and "
    "heading, which may not be the ones visitors see.",
    detection="The title, the meta description or the first <h1> of the rendered page differs from the "
    "downloaded HTML's.",
    fix="Send the final title, description and main heading in the HTML.",
    limits=LIMITS,
)
def metadata_changed(context: CrawlContext, ev: Evaluation) -> None:
    _changed(context, ev, ("title", "description", "h1"), "warning")


@rule(
    id="javascript.redirect",
    group="javascript",
    title="Pages that a script sends elsewhere",
    severity="low",
    site_wide=False,
    why="A redirect made by a script is slower than an HTTP redirect, and crawlers that do not run "
    "JavaScript never follow it.",
    detection="While rendering, the page navigated to another address on its own, and its HTML has no "
    "meta refresh (reported by its own rule).",
    fix="Use an HTTP redirect (301 or 308 for a permanent move) instead.",
    limits=LIMITS,
)
def script_redirect(context: CrawlContext, ev: Evaluation) -> None:
    for address, page, render in _rendered(context, ev):
        if page.signal("meta_refresh"):
            ev.exclude("meta_refresh")
        elif render.navigated_to:
            ev.warning(page_finding(address, {"navigatesTo": render.navigated_to}))
        else:
            ev.pass_()


@rule(
    id="javascript.scripts_blocked_by_robots",
    group="javascript",
    title="Scripts or data that robots.txt blocks from Googlebot",
    severity="medium",
    site_wide=False,
    why="Google renders pages with the resources robots.txt lets it fetch; blocked scripts or data can "
    "leave the rendered page incomplete in Google's eyes.",
    detection="While rendering, the page requested scripts or data from the site at addresses that "
    "robots.txt disallows for Googlebot.",
    fix="Allow Googlebot to fetch the scripts and data the page needs to render, in robots.txt.",
    limits=LIMITS + " Requests to other sites are not judged. A page that requested many blocked "
    "addresses is judged by the first 20.",
)
def scripts_blocked_by_robots(context: CrawlContext, ev: Evaluation) -> None:
    google = None
    for address, _page, render in _rendered(context, ev):
        if not render.robots_blocked:
            ev.pass_()
            continue
        if google is None:
            google = context.robots_for("googlebot")
            if google is None:
                ev.skip(ROBOTS_COPY_MISSING)
                continue
        blocked = []
        for url in render.robots_blocked:
            parts = urlsplit(url)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            if not google.allows(path):
                blocked.append(url)
        if blocked:
            evidence = {"blocked": sample(blocked, 20), "blockedRequests": render.robots_blocked_total}
            ev.error(page_finding(address, evidence))
        else:
            ev.pass_()
