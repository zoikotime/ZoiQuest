"""Title, description, language, viewport, encoding and social tag rules, from each page's stored
head tags."""

import re

from app.checks.context import JAVASCRIPT_LIKELY, CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, short
from app.checks.languages import check_tag
from app.checks.rules.common import duplicates, pages
from app.processing.html import DECODING_PROBLEM

TITLE_MIN, TITLE_MAX = 10, 60
DESCRIPTION_MIN, DESCRIPTION_MAX = 50, 160
STORED_LANGUAGE_CHARS = 40  # the stored html lang value is cut at this length
SCRIPTS_MAY_CHANGE = (
    "The HTML as the server sent it is read; scripts are not run. A page whose content likely needs "
    "JavaScript is not checked, because a script may change it."
)


# Titles


@rule(
    id="meta.title_missing",
    group="metadata",
    title="Missing title",
    severity="high",
    site_wide=False,
    why="The title is the main label of a page in search results and AI answers. Without one, search "
    "engines make one up.",
    detection="The page's HTML has no <title> element (titles inside SVG images do not count). An empty "
    "title is a separate rule.",
    fix="Add a <title> that describes the page in a few words.",
    limits="The HTML as the server sent it is read; scripts are not run. A page whose content likely "
    "needs JavaScript is not checked, and one where that is possible gets a warning, because a script "
    "may set the title.",
)
def title_missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, exclude_redirecting=True):
        if page.javascript == "likely":
            ev.skip(JAVASCRIPT_LIKELY)
        elif page.title_count == 0:
            finding = page_finding(address, {"titleElements": 0, "javascript": page.javascript})
            (ev.warning if page.javascript == "possible" else ev.error)(finding)
        else:
            ev.pass_()


@rule(
    id="meta.title_empty",
    group="metadata",
    title="Empty title",
    severity="high",
    site_wide=False,
    why="An empty title gives search engines and AI answers no label for the page.",
    detection="The page has a <title> element with no text, or only spaces.",
    fix="Write a title that describes the page.",
    limits=SCRIPTS_MAY_CHANGE,
)
def title_empty(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True, exclude_redirecting=True):
        if page.title_count == 0:
            ev.exclude("no_title")
        elif not page.title:
            ev.error(page_finding(address, {"titleElements": page.title_count}))
        else:
            ev.pass_()


@rule(
    id="meta.title_multiple",
    group="metadata",
    title="More than one title",
    severity="medium",
    site_wide=False,
    why="With several <title> elements, search engines choose one, which may not be the intended one.",
    detection="The page's HTML has more than one <title> element outside SVG images.",
    fix="Keep one <title> in the page's head.",
    limits="The HTML as the server sent it is read.",
)
def title_multiple(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        if page.title_count == 0:
            ev.exclude("no_title")
        elif page.title_count > 1:
            ev.error(
                page_finding(address, {"titleElements": page.title_count, "firstTitle": short(page.title)})
            )
        else:
            ev.pass_()


@rule(
    id="meta.title_length",
    group="metadata",
    title="Title too short or too long",
    severity="low",
    site_wide=False,
    why="Very short titles say little about the page; long ones are cut off in search results.",
    detection=f"The title has fewer than {TITLE_MIN} or more than {TITLE_MAX} characters, after repeated "
    "spaces are removed.",
    fix=f"Aim for a title of about {TITLE_MIN} to {TITLE_MAX} characters that says what the page is about.",
    limits="Search engines cut titles by their width on screen, not by characters, so this is a warning "
    "only. " + SCRIPTS_MAY_CHANGE,
)
def title_length(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True, exclude_redirecting=True):
        if not page.title:
            ev.exclude("no_title")
            continue
        length = len(page.title)
        if length < TITLE_MIN or length > TITLE_MAX:
            evidence = {"title": short(page.title), "characters": length, "range": [TITLE_MIN, TITLE_MAX]}
            ev.warning(page_finding(address, evidence))
        else:
            ev.pass_()


@rule(
    id="meta.title_duplicate",
    group="metadata",
    title="Duplicate title",
    severity="medium",
    site_wide=True,
    why="When several pages share a title, search engines and AI answers cannot tell them apart, and "
    "may show the wrong one.",
    detection="Two or more pages have the same title, ignoring case and repeated spaces. Only pages that "
    "can appear in search results are compared: HTML pages that answered 200, without noindex, whose "
    "canonical names the page itself or is absent. Every such page in the crawl is compared.",
    fix="Give each page a title that says what is different about it.",
    limits="Pages the crawl did not reach cannot be compared, so on a partial crawl the result covers "
    "only the pages read. A page whose content likely needs JavaScript is not checked, because a "
    "script may set its title.",
)
def title_duplicate(context: CrawlContext, ev: Evaluation) -> None:
    duplicates(context, ev, value=lambda page: page.title, label="title", missing_reason="no_title")


# Descriptions


@rule(
    id="meta.description_missing",
    group="metadata",
    title="Missing meta description",
    severity="low",
    site_wide=False,
    why="The meta description is often used as the summary under a page in search results.",
    detection='The page has no <meta name="description"> tag. Pages with noindex are not applicable.',
    fix="Add a description of one or two sentences that summarizes the page.",
    limits="Search engines write their own summary when there is none, and often even when there is, so "
    "this is a warning only. " + SCRIPTS_MAY_CHANGE,
)
def description_missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(
        context, ev, skip_javascript_likely=True, exclude_noindex=True, exclude_redirecting=True
    ):
        if page.description_count == 0:
            ev.warning(page_finding(address, {"descriptionTags": 0}))
        else:
            ev.pass_()


@rule(
    id="meta.description_empty",
    group="metadata",
    title="Empty meta description",
    severity="low",
    site_wide=False,
    why="An empty description gives search engines nothing to show.",
    detection='The page has a <meta name="description"> tag with no text. Pages with noindex are not '
    "applicable.",
    fix="Write the description, or remove the empty tag.",
    limits="A warning only. " + SCRIPTS_MAY_CHANGE,
)
def description_empty(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(
        context, ev, skip_javascript_likely=True, exclude_noindex=True, exclude_redirecting=True
    ):
        if page.description_count == 0:
            ev.exclude("no_description")
        elif not page.description:
            ev.warning(page_finding(address, {"descriptionTags": page.description_count}))
        else:
            ev.pass_()


@rule(
    id="meta.description_multiple",
    group="metadata",
    title="More than one meta description",
    severity="low",
    site_wide=False,
    why="With several description tags, search engines choose one, which may not be the intended one.",
    detection='The page has more than one <meta name="description"> tag.',
    fix="Keep one description tag.",
    limits="The HTML as the server sent it is read.",
)
def description_multiple(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        if page.description_count == 0:
            ev.exclude("no_description")
        elif page.description_count > 1:
            ev.error(page_finding(address, {"descriptionTags": page.description_count}))
        else:
            ev.pass_()


@rule(
    id="meta.description_length",
    group="metadata",
    title="Meta description too short or too long",
    severity="low",
    site_wide=False,
    why="A very short description says little; a long one is cut off in search results.",
    detection=f"The description has fewer than {DESCRIPTION_MIN} or more than {DESCRIPTION_MAX} "
    "characters. Pages with noindex are not applicable.",
    fix=f"Aim for about {DESCRIPTION_MIN} to {DESCRIPTION_MAX} characters.",
    limits="Search engines cut descriptions by width on screen and by device, so this is a warning only. "
    + SCRIPTS_MAY_CHANGE,
)
def description_length(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(
        context, ev, skip_javascript_likely=True, exclude_noindex=True, exclude_redirecting=True
    ):
        if not page.description:
            ev.exclude("no_description")
            continue
        length = len(page.description)
        if length < DESCRIPTION_MIN or length > DESCRIPTION_MAX:
            evidence = {
                "description": short(page.description),
                "characters": length,
                "range": [DESCRIPTION_MIN, DESCRIPTION_MAX],
            }
            ev.warning(page_finding(address, evidence))
        else:
            ev.pass_()


@rule(
    id="meta.description_duplicate",
    group="metadata",
    title="Duplicate meta description",
    severity="low",
    site_wide=True,
    why="When pages share a description, their summaries in search results look the same.",
    detection="Two or more pages have the same description, ignoring case and repeated spaces. Only "
    "pages that can appear in search results are compared, as for duplicate titles. Every such page in "
    "the crawl is compared.",
    fix="Write a description for each page that says what is different about it.",
    limits="A warning only. Pages the crawl did not reach cannot be compared, so on a partial crawl the "
    "result covers only the pages read.",
)
def description_duplicate(context: CrawlContext, ev: Evaluation) -> None:
    duplicates(
        context,
        ev,
        value=lambda page: page.description,
        label="description",
        missing_reason="no_description",
        warning=True,
    )


# Language


@rule(
    id="meta.lang_missing",
    group="metadata",
    title="Missing page language",
    severity="low",
    site_wide=False,
    why="The lang attribute tells browsers, screen readers and translation tools which language the "
    "page is in.",
    detection="The <html> element has no lang attribute.",
    fix='Add the language, such as <html lang="en">.',
    limits="Search engines mostly work out the language from the text; this matters most for "
    "accessibility. A warning only.",
)
def lang_missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, exclude_redirecting=True):
        if page.language is None:
            ev.warning(page_finding(address, {"lang": None}))
        else:
            ev.pass_()


@rule(
    id="meta.lang_invalid",
    group="metadata",
    title="Invalid page language",
    severity="low",
    site_wide=False,
    why="A language tag that is not valid cannot be understood by browsers and assistive tools.",
    detection="The lang attribute is not a well-formed language tag, or uses a language or region code "
    "that does not exist (such as en-UK, where the region code is GB). Codes replaced long ago (such as "
    "iw for Hebrew) are warnings.",
    fix="Use a valid tag, such as en, en-GB or pt-BR.",
    limits="Three-letter language codes cannot be confirmed here and are not checked. Values longer "
    f"than {STORED_LANGUAGE_CHARS} characters were shortened when stored and are not checked.",
)
def lang_invalid(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        if page.language is None:
            ev.exclude("no_lang")
            continue
        if len(page.language) >= STORED_LANGUAGE_CHARS:
            ev.skip("value_shortened")
            continue
        verdict = check_tag(page.language)
        evidence = {"lang": page.language, "problem": verdict.reason}
        if verdict.state == "invalid":
            ev.error(page_finding(address, evidence))
        elif verdict.state == "deprecated":
            ev.warning(page_finding(address, evidence))
        elif verdict.state == "unverified":
            ev.skip("unverified_code")
        else:
            ev.pass_()


# Viewport, encoding, social tags


def _viewport(content: str) -> dict[str, str]:
    pairs = {}
    for part in re.split(r"[,;]", content):
        key, _, value = part.partition("=")
        if key.strip():
            pairs[key.strip().lower()] = value.strip().lower()
    return pairs


@rule(
    id="meta.viewport_missing",
    group="metadata",
    title="Missing viewport",
    severity="medium",
    site_wide=False,
    why='Without <meta name="viewport">, phones show the page as a shrunken desktop page. Search engines '
    "index the mobile version of pages.",
    detection='The page has no <meta name="viewport"> tag.',
    fix='Add <meta name="viewport" content="width=device-width, initial-scale=1">.',
    limits="The HTML as the server sent it is read.",
)
def viewport_missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, exclude_redirecting=True):
        if page.signal("viewport") is None:
            ev.error(page_finding(address, {"viewport": None}))
        else:
            ev.pass_()


@rule(
    id="meta.viewport_invalid",
    group="metadata",
    title="Viewport does not fit the screen",
    severity="low",
    site_wide=False,
    why="A viewport without width=device-width or an initial scale, or with a fixed width, does not adapt "
    "to the screen.",
    detection="The viewport tag sets neither width nor initial-scale, or sets a fixed width in pixels.",
    fix='Use content="width=device-width, initial-scale=1".',
    limits="Whether the page's layout itself adapts is not checked; it is a warning only.",
)
def viewport_invalid(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        content = page.signal("viewport")
        if content is None:
            ev.exclude("no_viewport")
            continue
        values = _viewport(content)
        width = values.get("width")
        if (width is None and "initial-scale" not in values) or (
            width is not None and width != "device-width"
        ):
            ev.warning(page_finding(address, {"viewport": short(content)}))
        else:
            ev.pass_()


@rule(
    id="meta.encoding_problem",
    group="metadata",
    title="Text could not be decoded",
    severity="medium",
    site_wide=False,
    why="Bytes that do not match the page's character encoding show as broken characters, for "
    "visitors and search engines.",
    detection="Some of the page's bytes are not valid in the encoding it declares (or that browsers "
    "would use), and were replaced when it was read.",
    fix="Save the page in the encoding it declares, preferably UTF-8, and declare it in the "
    "Content-Type header or a <meta charset> tag.",
    limits="The encoding is chosen as browsers choose it: byte-order mark, then the HTTP header, then "
    "the page's own declaration.",
)
def encoding_problem(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev):
        problems = [p for p in page.signal("problems", []) if p.startswith(DECODING_PROBLEM)]
        if problems:
            ev.error(page_finding(address, {"problem": short(problems[0])}))
        else:
            ev.pass_()


@rule(
    id="meta.social_missing",
    group="metadata",
    title="Missing Open Graph title or image",
    severity="low",
    site_wide=False,
    why="Open Graph tags decide the title and picture shown when the page is shared, and some AI tools "
    "read them.",
    detection="The page has no og:title or no og:image meta tag.",
    fix="Add og:title and og:image (and ideally og:description).",
    limits="These tags do not affect search rankings; a warning only. " + SCRIPTS_MAY_CHANGE,
)
def social_missing(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in pages(context, ev, skip_javascript_likely=True, exclude_redirecting=True):
        social = page.signal("social", {})
        missing = [key for key in ("og:title", "og:image") if not social.get(key)]
        if missing:
            ev.warning(page_finding(address, {"missing": missing}))
        else:
            ev.pass_()
