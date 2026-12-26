"""Turns fetched HTML into page facts, without a browser and without network access.

Crawl4AI (Apache 2.0, by UncleCode) cleans the HTML and produces the page's Markdown.
ZoiQuest reads the page's own tags with lxml for the fields an audit needs exactly: metadata,
headings, every link and every image (Crawl4AI leaves out images it judges unimportant).
Page text is treated as data only: nothing in it is followed or executed, and JavaScript is
never run.

Missing and empty are kept apart: a field is None when the tag is absent and "" when the tag is
present but empty. `extraction` says whether the facts can be trusted: "ok", "partial" (the
facts were read but the Markdown could not be produced) or "failed" (the HTML could not be read,
so no field may be reported as missing). `markdown_status` says what happened to the Markdown:
generated, skipped_large (the page is over the size setting; measured as the most expensive step),
failed, or not_attempted.

`javascript` is an estimate, never a certainty: ZoiQuest reads the HTML the server sends and does
not run scripts, so it can only say whether the page's content seems to depend on JavaScript.

Every result carries EXTRACTOR_VERSION, so stored results can be told apart when the rules change.
Version 3 adds heading order, JSON-LD block and item detail, insecure resources on https pages and
links whose only content is images (app.processing.details). Version 4 names a link whose only
content is images by their alt text, as search engines read it, and counts microdata and RDFa items
with their types.
"""

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urljoin, urlsplit

import lxml.html

from app.core.config import get_settings
from app.core.runtime import prepare_runtime
from app.processing import details
from app.processing.details import JSON_LD_MAX_CHARS  # noqa: F401 - used by checks
from app.processing.encoding import decode_html

log = logging.getLogger("zoiquest.processing")

EXTRACTOR_VERSION = "4"
MAX_HTML_CHARS = 5_000_000
DEFAULT_PORTS = {"http": 80, "https": 443}
LINK_RELS = ("nofollow", "ugc", "sponsored")
SOCIAL_KEYS = (
    "og:title",
    "og:description",
    "og:image",
    "og:url",
    "og:type",
    "og:site_name",
    "twitter:card",
    "twitter:title",
    "twitter:description",
    "twitter:image",
)
# Meta tags addressed to crawlers: "robots" for all, or a crawler's own name (googlebot, zoiquestbot).
_ROBOTS_META_NAME = re.compile(r"^(robots|[a-z0-9_-]*bot[a-z0-9_-]*)$")
# The start of the problem recorded when some bytes could not be decoded (checks look for it).
DECODING_PROBLEM = "Some bytes are not valid "
# Element ids that client-side frameworks render into.
APP_ROOT_IDS = ("root", "app", "__next", "__nuxt", "___gatsby", "svelte", "main-app")
_APP_ROOTS_XPATH = "//*[" + " or ".join(f"@id='{i}'" for i in APP_ROOT_IDS) + "]"
JS_FEW_WORDS = 50
_WORD = re.compile(r"\w+", re.UNICODE)


@dataclass
class Link:
    url: str
    text: str
    nofollow: bool
    # internal: same scheme, host and port as the page. site_variant: the same site on http
    # instead of https (or the reverse), or with or without "www.". external: anything else.
    kind: str = "internal"
    rel: list[str] = field(default_factory=list)  # nofollow, ugc and sponsored, as given
    element: str = "a"  # a, or area for image-map links


@dataclass
class Image:
    src: str
    alt: str | None  # None when the alt attribute is missing, "" when it is empty
    has_size: bool
    srcset: bool = False  # the image, or its <picture>, offers other sizes
    loading: str | None = None  # the loading attribute, such as lazy


@dataclass
class Hreflang:
    lang: str
    url: str


@dataclass
class MetaRefresh:
    raw: str
    delay: float | None  # None when the content has no number
    url: str | None  # where it sends the visitor; None when it reloads the same page


@dataclass
class JsonLd:
    blocks: int = 0
    invalid: int = 0  # blocks that are not valid JSON (an empty block is one)
    types: list[str] = field(default_factory=list)  # @type values found, in order, without repeats
    # Since version 3: blocks too large to read (neither valid nor invalid), each block's state and
    # size, and each top-level item's types, @context and property names (see details.json_ld).
    oversized: int = 0
    states: list[dict] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)
    items_total: int = 0


@dataclass
class JavaScriptSignal:
    # likely, possible or unlikely that the page's content needs JavaScript to appear. An estimate.
    dependence: str = "unlikely"
    reasons: list[str] = field(default_factory=list)
    scripts: int = 0
    text_words: int = 0


@dataclass
class ProcessedPage:
    url: str
    title: str | None
    description: str | None
    canonical: str | None
    robots: str | None
    language: str | None
    viewport: str | None
    headings: dict[str, list[str]] = field(default_factory=dict)
    internal_links: list[Link] = field(default_factory=list)
    external_links: list[Link] = field(default_factory=list)
    site_variant_links: list[Link] = field(default_factory=list)
    images: list[Image] = field(default_factory=list)
    word_count: int = 0
    markdown: str = ""
    processed_by: str = "crawl4ai"
    extraction: str = "ok"  # ok, partial or failed
    markdown_status: str = "not_attempted"
    extractor_version: str = EXTRACTOR_VERSION
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # facts about processing that are not problems
    # How often each head tag appears: more than one title, description or canonical is an issue.
    title_count: int = 0
    description_count: int = 0
    canonicals: list[str] = field(default_factory=list)
    base_url: str | None = None  # from <base href>, when the page sets one
    encoding: str | None = None
    encoding_source: str | None = None
    robots_meta: dict[str, list[str]] = field(default_factory=dict)  # meta name -> contents
    hreflang: list[Hreflang] = field(default_factory=list)
    meta_refresh: MetaRefresh | None = None
    social: dict[str, str] = field(default_factory=dict)  # Open Graph and Twitter card tags
    json_ld: JsonLd = field(default_factory=JsonLd)
    javascript: JavaScriptSignal = field(default_factory=JavaScriptSignal)
    # Since version 3 (see app.processing.details).
    heading_order: dict = field(default_factory=lambda: {"levels": [], "total": 0})
    insecure_resources: dict | None = None  # None on an http page
    image_links: dict = field(default_factory=lambda: details.image_links_empty())
    # Since version 4: microdata and RDFa items and their types (see details.structured_data).
    structured_data: dict = field(default_factory=lambda: details.structured_data_empty())
    # The contents of <meta name="tdm-reservation"> tags (TDMRep), read by public crawls before the
    # page is stored; not stored itself.
    tdm_reservation: list[str] = field(default_factory=list)


def _crawl4ai():
    """Imports Crawl4AI only after its folders are pointed at D: and browsers are disabled."""
    prepare_runtime(get_settings())
    from crawl4ai.content_scraping_strategy import LXMLWebScrapingStrategy
    from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator

    return LXMLWebScrapingStrategy, DefaultMarkdownGenerator


def _text(value: str | None) -> str | None:
    if value is None:
        return None
    return " ".join(value.split())


def _bare_host(host: str | None) -> str:
    host = (host or "").lower()
    return host[4:] if host.startswith("www.") else host


def _origin(url: str) -> tuple[str, str, int | None]:
    """Scheme, lowercase host and port (the scheme's default when none is written).
    Raises ValueError when the address has an unreadable port."""
    parts = urlsplit(url)
    return parts.scheme, (parts.hostname or "").lower(), parts.port or DEFAULT_PORTS.get(parts.scheme)


@lru_cache(maxsize=64)
def _page_origin(url: str) -> tuple[str, str, int | None]:
    return _origin(url)


def link_kind(page_url: str, link_url: str) -> str:
    """internal, site_variant or external. Raises ValueError when link_url has an unreadable port."""
    page, link = _page_origin(page_url), _origin(link_url)
    if link == page:
        return "internal"
    scheme, host, port = link
    if scheme in DEFAULT_PORTS and _bare_host(host) == _bare_host(page[1]):
        both_default = port == DEFAULT_PORTS[scheme] and page[2] == DEFAULT_PORTS.get(page[0])
        if both_default or port == page[2]:
            return "site_variant"
    return "external"


def process_page(
    url: str, body: bytes, http_charset: str | None, *, markdown_max_bytes: int | None = None
) -> ProcessedPage:
    """Decodes the response bytes as a browser would, then processes the page."""
    decoded = decode_html(body, http_charset)
    page = process_html(url, decoded.text, markdown_max_bytes=markdown_max_bytes, size_bytes=len(body))
    page.encoding, page.encoding_source = decoded.encoding, decoded.source
    if decoded.had_errors:
        page.problems.append(f"{DECODING_PROBLEM}{decoded.encoding} and were replaced.")
    return page


def process_html(
    url: str, html: str, *, markdown_max_bytes: int | None = None, size_bytes: int | None = None
) -> ProcessedPage:
    """Reads one page. size_bytes is the response size (characters are counted when it is not given)."""
    page = ProcessedPage(
        url=url, title=None, description=None, canonical=None, robots=None, language=None, viewport=None
    )
    if len(html) > MAX_HTML_CHARS:
        html = html[:MAX_HTML_CHARS]
        page.problems.append("Only the first 5,000,000 characters were read.")
    if not html.strip():
        page.problems.append("The page is empty.")
        return page

    try:
        doc = lxml.html.document_fromstring(html)
    except (lxml.etree.ParserError, ValueError) as exc:
        page.extraction = "failed"
        page.problems.append(f"The HTML could not be read: {exc}"[:300])
        return page

    base = next(iter(doc.xpath("//base[@href]/@href")), None)
    if base:
        resolved = urljoin(url, base.strip())
        if urlsplit(resolved).scheme in DEFAULT_PORTS:
            page.base_url = resolved
    base_url = page.base_url or url

    _read_head(doc, page, base_url)
    _read_links(doc, page, url, base_url)
    _read_images(doc, page, base_url)
    page.json_ld = JsonLd(**details.json_ld(doc))
    page.javascript = _javascript_signal(doc)
    page.heading_order = details.heading_order(doc)
    page.insecure_resources = details.insecure_resources(doc, url, base_url)
    page.image_links = details.image_links(doc, base_url)
    page.structured_data = details.structured_data(doc)

    for level in range(1, 7):
        found = [_text(h.text_content()) or "" for h in doc.iter(f"h{level}")]
        if found:
            page.headings[f"h{level}"] = found
    for bad in doc.xpath("//script | //style | //noscript | //template"):
        bad.drop_tree()
    body = doc.find("body")
    page.word_count = len(_WORD.findall(body.text_content() if body is not None else ""))
    page.javascript.text_words = page.word_count
    _judge_javascript(page.javascript)

    size = size_bytes if size_bytes is not None else len(html)
    if markdown_max_bytes is not None and size > markdown_max_bytes:
        page.markdown_status = "skipped_large"
        page.notes.append(
            f"Markdown was not generated: the page is {size:,} bytes, "
            f"over the {markdown_max_bytes:,}-byte setting."
        )
        return page
    try:
        scraper_cls, markdown_cls = _crawl4ai()
        scraped = scraper_cls().scrap(base_url, html)
        markdown = markdown_cls().generate_markdown(scraped.cleaned_html, base_url=base_url, citations=False)
        page.markdown = markdown.raw_markdown.strip()
        page.markdown_status = "generated"
    except Exception as exc:  # a failure here must not lose the facts already read
        log.warning("Markdown could not be produced for %s: %s", url, type(exc).__name__)
        page.extraction = "partial"
        page.markdown_status = "failed"
        page.problems.append("The page's Markdown could not be produced.")
    return page


# Head


def _read_head(doc, page: ProcessedPage, base_url: str) -> None:
    # SVG has its own <title> elements; only the document's titles count.
    titles = doc.xpath("//title[not(ancestor::svg)]")
    page.title_count = len(titles)
    if titles:
        page.title = _text(titles[0].text_content())

    named: dict[str, list] = {}
    for meta in doc.iter("meta"):
        name = (meta.get("name") or "").strip().lower()
        if name:
            named.setdefault(name, []).append(meta)
        prop = (meta.get("property") or name).strip().lower()
        if prop in SOCIAL_KEYS and prop not in page.social and meta.get("content") is not None:
            page.social[prop] = _text(meta.get("content")) or ""
        if (meta.get("http-equiv") or "").strip().lower() == "refresh" and page.meta_refresh is None:
            page.meta_refresh = _meta_refresh(meta.get("content") or "", base_url)

    descriptions = named.get("description", [])
    page.description_count = len(descriptions)
    if descriptions:
        page.description = _text(descriptions[0].get("content") or "")
    for name, metas in named.items():
        if _ROBOTS_META_NAME.match(name):
            page.robots_meta[name] = [_text(m.get("content") or "") or "" for m in metas]
    page.robots = page.robots_meta["robots"][0] if "robots" in page.robots_meta else None
    page.tdm_reservation = [m.get("content") or "" for m in named.get("tdm-reservation", [])]
    viewport = named.get("viewport")
    page.viewport = _text(viewport[0].get("content") or "") if viewport else None
    page.language = _text(next(iter(doc.xpath("/html/@lang")), None))

    for element in doc.xpath("//link[@rel]"):
        rels = (element.get("rel") or "").lower().split()
        href = element.get("href")
        if href is None:
            continue
        if "canonical" in rels:
            page.canonicals.append(urljoin(base_url, href.strip()))
        if "alternate" in rels and element.get("hreflang"):
            page.hreflang.append(Hreflang(element.get("hreflang").strip(), urljoin(base_url, href.strip())))
    page.canonical = page.canonicals[0] if page.canonicals else None


def _meta_refresh(content: str, base_url: str) -> MetaRefresh:
    """Reads 'N', 'N; url=address' and the common variations of a refresh tag."""
    raw = content.strip()
    match = re.match(r"^\s*(\d+(?:\.\d+)?)?\s*[;,]?\s*(.*)$", raw, re.DOTALL)
    delay = float(match.group(1)) if match and match.group(1) else None
    rest = (match.group(2) if match else raw).strip()
    rest = re.sub(r"^url\s*=\s*", "", rest, flags=re.IGNORECASE).strip().strip("'\"").strip()
    return MetaRefresh(raw=raw[:500], delay=delay, url=urljoin(base_url, rest) if rest else None)


# Links and images


def _read_links(doc, page: ProcessedPage, url: str, base_url: str) -> None:
    unreadable = 0
    for a in doc.xpath("//a[@href] | //area[@href]"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue
        try:
            absolute = urljoin(base_url, href)
            kind = link_kind(url, absolute)
        except ValueError:  # an address that cannot be read, such as a port above 65535
            unreadable += 1
            continue
        rels = (a.get("rel") or "").lower().split()
        text = a.text_content() if a.tag == "a" else (a.get("alt") or "")
        if a.tag == "a" and not _text(text):
            # A link whose only content is images is named by their alt text, as search engines read it.
            text = " ".join(img.get("alt") or "" for img in a.iter("img"))
        link = Link(
            url=absolute,
            text=_text(text) or "",
            nofollow="nofollow" in rels,
            kind=kind,
            rel=[r for r in LINK_RELS if r in rels],
            element=a.tag,
        )
        {"internal": page.internal_links, "site_variant": page.site_variant_links}.get(
            kind, page.external_links
        ).append(link)
    if unreadable:
        noun = "link has an address" if unreadable == 1 else "links have addresses"
        page.notes.append(
            f"{unreadable} {noun} that cannot be read and {'was' if unreadable == 1 else 'were'} skipped."
        )


def _read_images(doc, page: ProcessedPage, base_url: str) -> None:
    # Images inside a <picture> that offers <source srcset> alternatives. lxml parses HTML by HTML4
    # rules and may nest the <img> inside a <source>, so every <img> within the <picture> counts.
    # The set holds the elements themselves, which keeps lxml returning the same objects below.
    in_picture_with_sources: set = set()
    for picture in doc.iter("picture"):
        if picture.xpath(".//source[@srcset]"):
            in_picture_with_sources.update(picture.iter("img"))
    for img in doc.iter("img"):
        src = (img.get("src") or img.get("data-src") or "").strip()
        own_srcset = bool((img.get("srcset") or img.get("data-srcset") or "").strip())
        page.images.append(
            Image(
                src=urljoin(base_url, src) if src else "",
                alt=img.get("alt"),
                has_size=bool(img.get("width") and img.get("height")),
                srcset=own_srcset or img in in_picture_with_sources,
                loading=(img.get("loading") or "").strip().lower() or None,
            )
        )


# JavaScript dependence (an estimate)


def _javascript_signal(doc) -> JavaScriptSignal:
    """Reads the script and app-root evidence before scripts are removed for the word count."""
    signal = JavaScriptSignal()
    signal.scripts = sum(
        1
        for s in doc.iter("script")
        if (s.get("type") or "text/javascript").strip().lower()
        in ("", "text/javascript", "module", "application/javascript")
    )
    roots = {root.get("id"): root for root in reversed(doc.xpath(_APP_ROOTS_XPATH))}
    for element_id in APP_ROOT_IDS:
        root = roots.get(element_id)
        if (
            root is not None
            and not (root.text_content() or "").strip()
            and not root.xpath(".//img | .//svg | .//video")
        ):
            signal.reasons.append(
                f"An empty application root (id='{element_id}') waits for scripts to fill it."
            )
    for noscript in doc.iter("noscript"):
        if "javascript" in (noscript.text_content() or "").lower():
            signal.reasons.append("A <noscript> message asks visitors to turn on JavaScript.")
            break
    return signal


def _judge_javascript(signal: JavaScriptSignal) -> None:
    few_words = signal.text_words < JS_FEW_WORDS
    if few_words and signal.reasons:
        signal.dependence = "likely"
    elif few_words and signal.scripts:
        signal.dependence = "possible"
        words = "word" if signal.text_words == 1 else "words"
        scripts = "script" if signal.scripts == 1 else "scripts"
        signal.reasons.append(f"Only {signal.text_words} {words} of text, and {signal.scripts} {scripts}.")
    else:
        signal.dependence = "unlikely"
        signal.reasons = []


# robots directives


def robots_directives(page: ProcessedPage, x_robots_tag: str | None, agent: str = "zoiquestbot") -> set[str]:
    """The directives that apply to `agent`: from <meta name="robots">, <meta name="{agent}">,
    and X-Robots-Tag values for all crawlers or for `agent` ("googlebot: noindex" applies to
    googlebot only). "none" means noindex and nofollow."""
    return directives_from(page.robots_meta, x_robots_tag, agent)


def directives_from(robots_meta: dict[str, list[str]], x_robots_tag: str | None, agent: str) -> set[str]:
    """robots_directives, from the stored robots meta tags (meta name -> contents) and header."""
    agent = agent.lower()
    found: list[str] = []
    for name in ("robots", agent):
        for content in robots_meta.get(name, []):
            found.extend(content.split(","))
    found.extend(_x_robots_for(x_robots_tag or "", agent))
    directives = {d.strip().lower() for d in found if d.strip()}
    if "none" in directives:
        directives |= {"noindex", "nofollow"}
    return directives


_VALUED_DIRECTIVES = ("max-snippet", "max-image-preview", "max-video-preview", "unavailable_after")


def _x_robots_for(header: str, agent: str) -> list[str]:
    """Directives in X-Robots-Tag lines (one per header) that apply to all crawlers or to `agent`.

    Within a line, a crawler name ("googlebot: noindex, nofollow") applies to the directives after
    it, until another name. A new line starts again for all crawlers.
    """
    result: list[str] = []
    for line in header.splitlines():
        current: str | None = None  # None: applies to all crawlers
        for part in line.split(","):
            token = part.strip()
            if not token:
                continue
            head, sep, rest = token.partition(":")
            if sep and head.strip().lower() not in _VALUED_DIRECTIVES:
                current = head.strip().lower()
                token = rest.strip()
                if not token:
                    continue
            if current is None or current == agent:
                result.append(token)
    return result
