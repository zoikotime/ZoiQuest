"""Structured data (JSON-LD) rules.

From extractor version 3 each page records its blocks apart: valid, invalid (empty, or not JSON)
and too large to read (over 1,000,000 characters, never judged as invalid), and for each item its
types, @context and property names.

Pages read by older versions recorded only a count of invalid blocks that also included blocks
too large to read. Such a block cannot exist in a page whose HTML is at most 1,000,000 bytes (a
character is at least one byte), so there that count is exact; on larger pages the rule is not
checked. Rules that need the items do not check those pages.

Microdata and RDFa are not read.
"""

from app.checks.context import CrawlContext
from app.checks.engine import Evaluation, page_finding, rule, sample
from app.checks.rules.common import pages, version_3
from app.processing.html import JSON_LD_MAX_CHARS

MICRODATA = "Microdata and RDFa are not read."

# ZoiQuest's list of properties usually expected on common types. Each entry is satisfied by any
# one of its properties. It is not a search engine's eligibility test.
EXPECTED: dict[str, tuple[tuple[str, ...], ...]] = {
    "Organization": (("name",), ("url",), ("logo",)),
    "WebSite": (("name",), ("url",)),
    "Product": (("name",), ("offers", "review", "aggregateRating")),
    "Article": (("headline",), ("image",), ("datePublished",), ("author",)),
    "NewsArticle": (("headline",), ("image",), ("datePublished",), ("author",)),
    "BlogPosting": (("headline",), ("image",), ("datePublished",), ("author",)),
    "BreadcrumbList": (("itemListElement",),),
    "FAQPage": (("mainEntity",),),
    "LocalBusiness": (("name",), ("address",)),
    "Event": (("name",), ("startDate",), ("location",)),
}


def _json_ld(page) -> dict:
    return page.signal("json_ld", {}) or {}


def _with_blocks(context: CrawlContext, ev: Evaluation):
    for address, page in pages(context, ev):
        if not (_json_ld(page).get("blocks") or 0):
            ev.exclude("no_structured_data")
        else:
            yield address, page


@rule(
    id="schema.invalid_json",
    group="structured_data",
    title="Structured data that is not valid JSON",
    severity="medium",
    site_wide=False,
    why="A JSON-LD block that cannot be read is ignored by search engines and AI tools.",
    detection='A <script type="application/ld+json"> block is empty or is not valid JSON.',
    fix="Correct the block; a JSON validator shows where it breaks.",
    limits="Blocks too large to read are never called invalid; they have their own rule. On pages read "
    f"by older extractor versions that are over {JSON_LD_MAX_CHARS:,} bytes, this rule is not checked. "
    + MICRODATA,
)
def invalid_json(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in _with_blocks(context, ev):
        json_ld = _json_ld(page)
        blocks, invalid = json_ld.get("blocks", 0), json_ld.get("invalid", 0)
        if invalid == 0:
            ev.pass_()
        elif not page.extracted_by(3) and page.raw_bytes > JSON_LD_MAX_CHARS:
            ev.skip("block_may_be_too_large")
        else:
            states = [s for s in json_ld.get("states") or [] if s.get("state") in ("invalid", "empty")]
            evidence = {"blocks": blocks, "invalidBlocks": invalid}
            if states:
                evidence["states"] = states[:20]
            ev.error(page_finding(address, evidence))


@rule(
    id="schema.over_limits",
    group="structured_data",
    title="Structured data too large to read",
    severity="low",
    site_wide=False,
    why="A very large JSON-LD block is slow to process, and tools may stop reading it.",
    detection=f"A JSON-LD block has more than {JSON_LD_MAX_CHARS:,} characters. It was not read, so "
    "whether it is valid is not known.",
    fix="Split the data into smaller blocks, or leave out what search engines do not use.",
    limits="The limit is ZoiQuest's; search engines' own limits are not published. Pages read by older "
    "extractor versions are not checked. " + MICRODATA,
)
def over_limits(context: CrawlContext, ev: Evaluation) -> None:
    for address, page in _with_blocks(context, ev):
        if not version_3(page, ev):
            continue
        oversized = _json_ld(page).get("oversized") or 0
        if oversized:
            ev.warning(page_finding(address, {"blocks": _json_ld(page)["blocks"], "tooLarge": oversized}))
        else:
            ev.pass_()


def _items(context: CrawlContext, ev: Evaluation):
    """Pages with readable JSON-LD items (extractor version 3), with their recorded items and
    whether every item was recorded (the first 50 a page are)."""
    for address, page in _with_blocks(context, ev):
        if not version_3(page, ev):
            continue
        json_ld = _json_ld(page)
        items = [i for i in json_ld.get("items") or [] if isinstance(i, dict)]
        if not items:
            ev.exclude("no_readable_items")
            continue
        yield address, items, (json_ld.get("items_total") or 0) <= len(items)


def _item_label(item: dict) -> dict:
    return {"block": item.get("block"), "types": (item.get("types") or [])[:5]}


@rule(
    id="schema.missing_context",
    group="structured_data",
    title="Structured data without @context",
    severity="low",
    site_wide=False,
    why="Without @context (usually https://schema.org), the item's types and properties have no agreed "
    "meaning, and search engines may ignore it.",
    detection="A JSON-LD item has no @context, on itself or on the block that holds it.",
    fix='Add "@context": "https://schema.org" to the block.',
    limits="Whether the @context names schema.org is not judged. The first 50 items of a page are "
    "read; a page with more where none was missing is not checked. Pages read by older extractor "
    "versions are not checked. " + MICRODATA,
)
def missing_context(context: CrawlContext, ev: Evaluation) -> None:
    for address, items, complete in _items(context, ev):
        missing = [_item_label(i) for i in items if not (i.get("context") or {}).get("kind")]
        if missing:
            ev.warning(page_finding(address, {"items": sample(missing, 20)}))
        elif not complete:
            ev.skip("items_truncated")
        else:
            ev.pass_()


@rule(
    id="schema.missing_type",
    group="structured_data",
    title="Structured data without @type",
    severity="low",
    site_wide=False,
    why="Without @type, search engines cannot tell what the item describes.",
    detection="A top-level JSON-LD item (or an item of its @graph) has no @type.",
    fix='Add the item\'s type, such as "@type": "Organization".',
    limits="Nested items are not judged. The first 50 items of a page are read; a page with more where "
    "none was missing is not checked. Pages read by older extractor versions are not checked. " + MICRODATA,
)
def missing_type(context: CrawlContext, ev: Evaluation) -> None:
    for address, items, complete in _items(context, ev):
        missing = [
            {"block": i.get("block"), "properties": (i.get("properties") or [])[:10]}
            for i in items
            if not i.get("types")
        ]
        if missing:
            ev.warning(page_finding(address, {"items": sample(missing, 20)}))
        elif not complete:
            ev.skip("items_truncated")
        else:
            ev.pass_()


@rule(
    id="schema.incomplete",
    group="structured_data",
    title="Structured data missing expected properties",
    severity="low",
    site_wide=False,
    why="Items of common types without the properties usually expected give search engines and AI tools "
    "less to use, and may not be eligible for rich results.",
    detection="An item of a common type lacks a property on ZoiQuest's list: Organization (name, url, "
    "logo), WebSite (name, url), Product (name, and offers, review or aggregateRating), Article, "
    "NewsArticle and BlogPosting (headline, image, datePublished, author), BreadcrumbList "
    "(itemListElement), FAQPage (mainEntity), LocalBusiness (name, address), Event (name, startDate, "
    "location).",
    fix="Add the missing properties, with values that match the page.",
    limits="ZoiQuest's list, not a search engine's eligibility test; the values are not judged, and more "
    "specific types (such as Restaurant) are not matched. An item with more than 40 properties is "
    "judged only on the first 40 by name, so one lacking an expected property there is not checked. "
    "Pages read by older extractor versions are not checked. " + MICRODATA,
)
def incomplete(context: CrawlContext, ev: Evaluation) -> None:
    for address, items, complete in _items(context, ev):
        missing, unsure, judged = [], False, 0
        for item in items:
            properties = set(item.get("properties") or [])
            all_read = (item.get("properties_total") or 0) <= len(properties)
            for type_name in item.get("types") or []:
                expected = EXPECTED.get(type_name)
                if not expected:
                    continue
                judged += 1
                lacking = [" or ".join(choice) for choice in expected if not properties.intersection(choice)]
                if lacking and all_read:
                    missing.append({**_item_label(item), "type": type_name, "missing": lacking})
                elif lacking:
                    unsure = True
        if missing:
            ev.warning(page_finding(address, {"items": sample(missing, 20)}))
        elif unsure or not complete:
            ev.skip("items_truncated")
        elif judged == 0:
            ev.exclude("no_common_type")
        else:
            ev.pass_()
