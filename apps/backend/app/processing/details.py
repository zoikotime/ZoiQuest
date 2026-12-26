"""Page facts added in extractor version 3, read from the parsed HTML and the HTTP headers.

- Heading order: the level of each heading in page order, so skipped levels can be judged.
- The HTTP Link header: canonical and hreflang given by the server rather than in the HTML.
- Structured data: each JSON-LD block's state (valid, invalid, empty or too large to read) and
  each item's types, @context and property names.
- Insecure resources: scripts, stylesheets and frames an https page loads over http.
- Image links: links whose only content is images, and those of them with no accessible name.

Nothing is fetched: addresses are resolved against the page, never requested. Lists are capped,
with their totals kept, so one unusual page cannot make the stored facts large.
"""

import json
import re
from contextlib import suppress
from urllib.parse import urljoin, urlsplit

HEADING_ORDER_MAX = 1_000
LINK_HEADER_MAX_CHARS = 8_000
LINK_HEADER_MAX_ENTRIES = 100
JSON_LD_MAX_CHARS = 1_000_000
JSON_LD_MAX_NODES = 10_000
JSON_LD_MAX_TYPES = 50
JSON_LD_MAX_ITEMS = 50
JSON_LD_MAX_BLOCKS = 20  # block states kept; the counts cover every block
JSON_LD_MAX_PROPERTIES = 40
RESOURCES_MAX = 50
IMAGE_LINKS_MAX = 20
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")


def _short(value: str | None, limit: int = 300) -> str | None:
    return None if value is None else value[:limit]


# Heading order


def heading_order(doc) -> dict:
    """{"levels": [1, 2, 2, 4, ...], "total": n}: heading levels in page order, capped."""
    levels = [int(h.tag[1]) for h in doc.iter(*_HEADINGS)]
    return {"levels": levels[:HEADING_ORDER_MAX], "total": len(levels)}


# The HTTP Link header (RFC 8288)


def _split_outside(value: str, separator: str) -> list[str]:
    """Splits on `separator` outside <...> and "..." (a comma inside an address or a quoted
    parameter does not end an entry)."""
    parts, current, in_angle, in_quote, escaped = [], [], False, False, False
    for char in value:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\" and in_quote:
            current.append(char)
            escaped = True
            continue
        if char == '"' and not in_angle:
            in_quote = not in_quote
        elif char == "<" and not in_quote:
            in_angle = True
        elif char == ">" and not in_quote:
            in_angle = False
        if char == separator and not in_angle and not in_quote:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return parts


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return re.sub(r"\\(.)", r"\1", value[1:-1])
    return value


def link_header(raw: str | None, base_url: str) -> dict:
    """Canonical and hreflang entries of a Link header, resolved against the page's address.

    {"canonicals": [...], "hreflang": [{"lang", "url"}], "entries": n, "unreadable": n,
     "raw": the header as received (shortened)}. A missing header gives empty lists.
    """
    found: dict = {"canonicals": [], "hreflang": [], "entries": 0, "unreadable": 0, "raw": None}
    if not raw:
        return found
    found["raw"] = raw[:LINK_HEADER_MAX_CHARS]
    entries = [e for e in _split_outside(raw[:LINK_HEADER_MAX_CHARS], ",") if e.strip()]
    found["entries"] = len(entries)
    for entry in entries[:LINK_HEADER_MAX_ENTRIES]:
        pieces = _split_outside(entry, ";")
        target = pieces[0].strip()
        if not (target.startswith("<") and target.endswith(">")):
            found["unreadable"] += 1
            continue
        params: dict[str, str] = {}
        for piece in pieces[1:]:
            name, sep, value = piece.partition("=")
            name = name.strip().lower()
            if name and name not in params:  # the first occurrence of a parameter counts
                params[name] = _unquote(value) if sep else ""
        url = urljoin(base_url, target[1:-1].strip())
        rels = params.get("rel", "").lower().split()
        if "canonical" in rels:
            found["canonicals"].append(url)
        if "alternate" in rels and params.get("hreflang"):
            found["hreflang"].append({"lang": params["hreflang"].strip(), "url": url})
    return found


# Structured data (JSON-LD)


def _context_of(value) -> dict:
    if value is None:
        return {"kind": None, "value": None}
    if isinstance(value, str):
        return {"kind": "string", "value": _short(value.strip(), 200)}
    return {"kind": "list" if isinstance(value, list) else "object", "value": None}


def _types_of(node: dict) -> list[str]:
    value = node.get("@type")
    values = value if isinstance(value, list) else [value]
    return [t.strip() for t in values if isinstance(t, str) and t.strip()]


def _top_items(data):
    """The block's items: its object, the elements of its list, or the items of its @graph.
    Yields (item, @context in effect)."""
    for node in data if isinstance(data, list) else [data]:
        if not isinstance(node, dict):
            continue
        context = node.get("@context")
        graph = node.get("@graph")
        if isinstance(graph, list) and "@type" not in node:
            for item in graph:
                if isinstance(item, dict):
                    yield item, item.get("@context", context)
        else:
            yield node, context


def _collect_types(data, types: list[str]) -> None:
    """Walks the JSON-LD (including @graph and nested items) for @type values, with a node limit."""
    stack, seen = [data], 0
    while stack and seen < JSON_LD_MAX_NODES and len(types) < JSON_LD_MAX_TYPES:
        node = stack.pop()
        seen += 1
        if isinstance(node, dict):
            for t in _types_of(node):
                if t not in types:
                    types.append(t)
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


def json_ld(doc) -> dict:
    """Every <script type="application/ld+json"> block.

    blocks: all blocks; invalid: blocks that are not valid JSON (an empty block is one);
    oversized: blocks over JSON_LD_MAX_CHARS, which are not read and are neither valid nor invalid;
    states: the first blocks' state and size; types: @type values anywhere, in order;
    items: the top-level items with their types, @context and property names.
    """
    result: dict = {
        "blocks": 0,
        "invalid": 0,
        "oversized": 0,
        "types": [],
        "states": [],
        "items": [],
        "items_total": 0,
    }
    for script in doc.xpath("//script[@type]"):
        if (script.get("type") or "").strip().lower() != "application/ld+json":
            continue
        result["blocks"] += 1
        text = (script.text or "").strip()
        state = "valid"
        data = None
        if len(text) > JSON_LD_MAX_CHARS:
            state = "oversized"
            result["oversized"] += 1
        elif not text:
            state = "empty"
            result["invalid"] += 1
        else:
            try:
                data = json.loads(text)
            except (ValueError, RecursionError):
                state = "invalid"
                result["invalid"] += 1
        if len(result["states"]) < JSON_LD_MAX_BLOCKS:
            result["states"].append({"state": state, "chars": len(text)})
        if state != "valid":
            continue
        _collect_types(data, result["types"])
        for item, context in _top_items(data):
            result["items_total"] += 1
            if len(result["items"]) >= JSON_LD_MAX_ITEMS:
                continue
            properties = sorted(k for k in item if isinstance(k, str) and not k.startswith("@"))
            result["items"].append(
                {
                    "block": result["blocks"],
                    "types": _types_of(item)[:10],
                    "context": _context_of(context),
                    "properties": properties[:JSON_LD_MAX_PROPERTIES],
                    "properties_total": len(properties),
                }
            )
    return result


# Insecure resources


def _resources(doc):
    """(kind, address as written) of each script, stylesheet and frame that loads something."""
    for script in doc.xpath("//script[@src]"):
        yield "script", script.get("src")
    for link in doc.xpath("//link[@rel][@href]"):
        if "stylesheet" in (link.get("rel") or "").lower().split():
            yield "stylesheet", link.get("href")
    for frame in doc.xpath("//iframe[@src] | //frame[@src]"):
        yield "iframe", frame.get("src")


def insecure_resources(doc, page_url: str, base_url: str) -> dict | None:
    """On an https page: the scripts, stylesheets and frames it loads over http. None on an http
    page, where the question does not arise. {"checked": n, "items": [{"kind", "url"}], "total": n}"""
    if urlsplit(page_url).scheme != "https":
        return None
    checked, items, total = 0, [], 0
    # With an https base, only an address written with http: can load over http: relative and
    # scheme-relative ones inherit https. An http <base> makes relative addresses http too.
    secure_base = urlsplit(base_url).scheme == "https"
    for kind, src in _resources(doc):
        src = (src or "").strip()
        if not src or src[:5].lower() in ("data:", "blob:") or src[:6].lower() == "about:":
            continue
        if src[:11].lower() == "javascript:":
            continue
        checked += 1
        if secure_base and src[:5].lower() != "http:":
            continue
        if src[:7].lower() == "http://":
            absolute = src  # already absolute: nothing to resolve
        else:
            try:
                absolute = urljoin(base_url, src)
            except ValueError:
                continue
        if absolute[:7].lower() == "http://":
            total += 1
            if len(items) < RESOURCES_MAX:
                items.append({"kind": kind, "url": absolute})
    return {"checked": checked, "items": items, "total": total}


# Links whose only content is images


_NAMING = ("aria-label", "aria-labelledby", "title")
# Content that may give a link a name this reader cannot judge, such as an SVG with a <title>.
_UNJUDGED = "svg", "object", "canvas", "embed", "input", "math", "video", "audio", "iframe"


def _has(element, attribute: str) -> bool:
    return bool((element.get(attribute) or "").strip())


# Structured data other than JSON-LD


def structured_data_empty() -> dict:
    return {"microdata": 0, "rdfa": 0, "types": []}


def _type_name(value: str) -> str:
    """schema.org/Product, schema:Product or Product: the type's own name."""
    return value.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]


def structured_data(doc) -> dict:
    """Microdata and RDFa items: the top-level ones (an item that is another item's property is part
    of it), and their types, in order without repeats. Only whether they are there and of what types
    is read; their properties are not validated. Open Graph tags are not RDFa items: they have no
    typeof."""
    found = structured_data_empty()
    types: list[str] = found["types"]

    def add(values: str | None) -> None:
        for value in (values or "").split():
            name = _type_name(value)
            if name and name not in types and len(types) < 20:
                types.append(name)

    for item in doc.xpath("//*[@itemscope and not(@itemprop)]"):
        found["microdata"] += 1
        add(item.get("itemtype"))
    for item in doc.xpath("//*[@typeof and not(ancestor::*[@typeof])]"):
        found["rdfa"] += 1
        add(item.get("typeof"))
    return found


def image_links_empty() -> dict:
    return {"total": 0, "unjudged": 0, "unnamed": [], "unnamed_total": 0}


def image_links(doc, base_url: str) -> dict:
    """Links whose only content is one or more images: how many, and those with no accessible
    name (no text, no aria-label, aria-labelledby or title on the link, and no image with alt
    text, aria-label, aria-labelledby or title).

    Links hidden from assistive technology (aria-hidden="true") are left out. Links containing
    SVG, objects or form controls are counted as not judged, because those may carry a name.
    {"total": n, "unjudged": n, "unnamed": [{"href", "images"}], "unnamed_total": n}
    """
    found = image_links_empty()
    for link in doc.xpath("//a[@href][.//img]"):
        if (link.get("aria-hidden") or "").strip().lower() == "true":
            continue
        if (link.text_content() or "").strip():
            continue  # the link has text: not image-only
        if any(True for _ in link.iter(*_UNJUDGED)):
            found["unjudged"] += 1
            continue
        found["total"] += 1
        images = list(link.iter("img"))
        named = any(_has(link, a) for a in _NAMING) or any(
            _has(img, a) for img in images for a in ("alt", *_NAMING)
        )
        if named:
            continue
        found["unnamed_total"] += 1
        if len(found["unnamed"]) < IMAGE_LINKS_MAX:
            href = (link.get("href") or "").strip()
            with suppress(ValueError):
                href = urljoin(base_url, href)
            srcs = []
            for img in images[:5]:
                src = (img.get("src") or "").strip()
                try:
                    srcs.append(urljoin(base_url, src) if src else None)
                except ValueError:
                    srcs.append(src)
            found["unnamed"].append({"href": _short(href, 2048), "images": srcs})
    return found
