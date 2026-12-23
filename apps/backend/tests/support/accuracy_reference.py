"""Independent reference for measuring the technical checks' accuracy on a real crawl.

It reads only what ZoiQuest received and recorded for each address: the stored raw HTML and
robots.txt, the status, redirect steps, timing and sitemap listing, the raw X-Robots-Tag and Link
header values, the sitemap fetch records, the link and image checks, and the render comparisons.
It never uses ZoiQuest's extracted page facts or its rule code: HTML is parsed with the standard
library, and each rule's condition is written again from its published detection text.

Two of ZoiQuest's own decisions are inputs, used as the documented exclusions they are and reviewed
separately: which pages likely need JavaScript (page.javascript_likely), and which addresses the
sitemaps listed (the sitemap files themselves are not stored). Rendered pages are not stored either,
so the six rendering rules are compared with the stored render comparisons only.

For each rule it compares the subjects it expects with the crawl's findings: agreements, candidate
false positives (reported, not expected) and candidate missed issues (expected, not reported). Each
candidate is then reviewed by hand against the raw HTML, and the review decides whether ZoiQuest or
the reference was wrong (see --review).

    python -m tests.support.accuracy_reference --crawl ID [--crawl ID ...] --out DIR [--review FILE]
    python -m tests.support.accuracy_reference --crawl ID --export-baseline DIR
    python -m tests.support.accuracy_reference --crawl ID --evidence DIR

Reports go to DIR; no page content is written to the repository.
"""

from __future__ import annotations

import argparse
import codecs
import hashlib
import json
import random
import re
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import get_session
from app.models.checks import TechnicalCheckRun, TechnicalFinding, TechnicalRuleResult
from app.models.collection import LinkCheck, PageRender
from app.models.content import ContentBlob, PageSnapshot
from app.models.crawl import Crawl, CrawlSitemap, CrawlUrl
from app.models.site import Site
from app.storage.content_store import content_store

# Language and region codes, for lang and hreflang values (ISO 639-1, ISO 3166-1, UN M49 regions,
# and the IANA registry's extra and private-use regions).
LANGUAGES = set(
    [
        "aa",
        "ab",
        "ae",
        "af",
        "ak",
        "am",
        "an",
        "ar",
        "as",
        "av",
        "ay",
        "az",
        "ba",
        "be",
        "bg",
        "bh",
        "bi",
        "bm",
        "bn",
        "bo",
        "br",
        "bs",
        "ca",
        "ce",
        "ch",
        "co",
        "cr",
        "cs",
        "cu",
        "cv",
        "cy",
        "da",
        "de",
        "dv",
        "dz",
        "ee",
        "el",
        "en",
        "eo",
        "es",
        "et",
        "eu",
        "fa",
        "ff",
        "fi",
        "fj",
        "fo",
        "fr",
        "fy",
        "ga",
        "gd",
        "gl",
        "gn",
        "gu",
        "gv",
        "ha",
        "he",
        "hi",
        "ho",
        "hr",
        "ht",
        "hu",
        "hy",
        "hz",
        "ia",
        "id",
        "ie",
        "ig",
        "ii",
        "ik",
        "io",
        "is",
        "it",
        "iu",
        "ja",
        "jv",
        "ka",
        "kg",
        "ki",
        "kj",
        "kk",
        "kl",
        "km",
        "kn",
        "ko",
        "kr",
        "ks",
        "ku",
        "kv",
        "kw",
        "ky",
        "la",
        "lb",
        "lg",
        "li",
        "ln",
        "lo",
        "lt",
        "lu",
        "lv",
        "mg",
        "mh",
        "mi",
        "mk",
        "ml",
        "mn",
        "mr",
        "ms",
        "mt",
        "my",
        "na",
        "nb",
        "nd",
        "ne",
        "ng",
        "nl",
        "nn",
        "no",
        "nr",
        "nv",
        "ny",
        "oc",
        "oj",
        "om",
        "or",
        "os",
        "pa",
        "pi",
        "pl",
        "ps",
        "pt",
        "qu",
        "rm",
        "rn",
        "ro",
        "ru",
        "rw",
        "sa",
        "sc",
        "sd",
        "se",
        "sg",
        "sh",
        "si",
        "sk",
        "sl",
        "sm",
        "sn",
        "so",
        "sq",
        "sr",
        "ss",
        "st",
        "su",
        "sv",
        "sw",
        "ta",
        "te",
        "tg",
        "th",
        "ti",
        "tk",
        "tl",
        "tn",
        "to",
        "tr",
        "ts",
        "tt",
        "tw",
        "ty",
        "ug",
        "uk",
        "ur",
        "uz",
        "ve",
        "vi",
        "vo",
        "wa",
        "wo",
        "xh",
        "yi",
        "yo",
        "za",
        "zh",
        "zu",
    ]
)
REPLACED_LANGUAGES = {"in", "iw", "ji", "jw", "mo"}
REGIONS = set(
    [
        "AD",
        "AE",
        "AF",
        "AG",
        "AI",
        "AL",
        "AM",
        "AO",
        "AQ",
        "AR",
        "AS",
        "AT",
        "AU",
        "AW",
        "AX",
        "AZ",
        "BA",
        "BB",
        "BD",
        "BE",
        "BF",
        "BG",
        "BH",
        "BI",
        "BJ",
        "BL",
        "BM",
        "BN",
        "BO",
        "BQ",
        "BR",
        "BS",
        "BT",
        "BV",
        "BW",
        "BY",
        "BZ",
        "CA",
        "CC",
        "CD",
        "CF",
        "CG",
        "CH",
        "CI",
        "CK",
        "CL",
        "CM",
        "CN",
        "CO",
        "CR",
        "CU",
        "CV",
        "CW",
        "CX",
        "CY",
        "CZ",
        "DE",
        "DJ",
        "DK",
        "DM",
        "DO",
        "DZ",
        "EC",
        "EE",
        "EG",
        "EH",
        "ER",
        "ES",
        "ET",
        "FI",
        "FJ",
        "FK",
        "FM",
        "FO",
        "FR",
        "GA",
        "GB",
        "GD",
        "GE",
        "GF",
        "GG",
        "GH",
        "GI",
        "GL",
        "GM",
        "GN",
        "GP",
        "GQ",
        "GR",
        "GS",
        "GT",
        "GU",
        "GW",
        "GY",
        "HK",
        "HM",
        "HN",
        "HR",
        "HT",
        "HU",
        "ID",
        "IE",
        "IL",
        "IM",
        "IN",
        "IO",
        "IQ",
        "IR",
        "IS",
        "IT",
        "JE",
        "JM",
        "JO",
        "JP",
        "KE",
        "KG",
        "KH",
        "KI",
        "KM",
        "KN",
        "KP",
        "KR",
        "KW",
        "KY",
        "KZ",
        "LA",
        "LB",
        "LC",
        "LI",
        "LK",
        "LR",
        "LS",
        "LT",
        "LU",
        "LV",
        "LY",
        "MA",
        "MC",
        "MD",
        "ME",
        "MF",
        "MG",
        "MH",
        "MK",
        "ML",
        "MM",
        "MN",
        "MO",
        "MP",
        "MQ",
        "MR",
        "MS",
        "MT",
        "MU",
        "MV",
        "MW",
        "MX",
        "MY",
        "MZ",
        "NA",
        "NC",
        "NE",
        "NF",
        "NG",
        "NI",
        "NL",
        "NO",
        "NP",
        "NR",
        "NU",
        "NZ",
        "OM",
        "PA",
        "PE",
        "PF",
        "PG",
        "PH",
        "PK",
        "PL",
        "PM",
        "PN",
        "PR",
        "PS",
        "PT",
        "PW",
        "PY",
        "QA",
        "RE",
        "RO",
        "RS",
        "RU",
        "RW",
        "SA",
        "SB",
        "SC",
        "SD",
        "SE",
        "SG",
        "SH",
        "SI",
        "SJ",
        "SK",
        "SL",
        "SM",
        "SN",
        "SO",
        "SR",
        "SS",
        "ST",
        "SV",
        "SX",
        "SY",
        "SZ",
        "TC",
        "TD",
        "TF",
        "TG",
        "TH",
        "TJ",
        "TK",
        "TL",
        "TM",
        "TN",
        "TO",
        "TR",
        "TT",
        "TV",
        "TW",
        "TZ",
        "UA",
        "UG",
        "UM",
        "US",
        "UY",
        "UZ",
        "VA",
        "VC",
        "VE",
        "VG",
        "VI",
        "VN",
        "VU",
        "WF",
        "WS",
        "YE",
        "YT",
        "ZA",
        "ZM",
        "ZW",
        "EU",
        "EZ",
        "UN",
        "AA",
        "ZZ",
    ]
)
REGIONS |= {f"Q{c}" for c in "MNOPQRSTUVWXYZ"} | {f"X{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
M49 = set(
    [
        "001",
        "002",
        "003",
        "005",
        "009",
        "011",
        "013",
        "014",
        "015",
        "017",
        "018",
        "019",
        "021",
        "029",
        "030",
        "034",
        "035",
        "039",
        "053",
        "054",
        "057",
        "061",
        "142",
        "143",
        "145",
        "150",
        "151",
        "154",
        "155",
        "202",
        "419",
    ]
)
TAG = re.compile(
    r"^(?P<lang>[a-z]{2,3}|[a-z]{5,8})(?:-(?P<script>[a-z]{4}))?(?:-(?P<region>[a-z]{2}|\d{3}))?"
    r"(?:-(?:[a-z\d]{5,8}|\d[a-z\d]{3}))*(?:-[a-wyz\d](?:-[a-z\d]{2,8})+)*(?:-x(?:-[a-z\d]{1,8})+)?$",
    re.IGNORECASE,
)

BOTS = ("googlebot", "bingbot")
EXCLUDED_ZONES = {"nav", "header", "footer", "aside", "form"}
SKIPPED_TEXT = {"script", "style", "noscript", "template", "svg", "head", "title"}
BLOCKS = {
    "p",
    "div",
    "li",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "td",
    "th",
    "tr",
    "table",
    "section",
    "article",
    "main",
    "blockquote",
    "pre",
    "dd",
    "dt",
    "dl",
    "figcaption",
    "figure",
    "br",
    "hr",
    "body",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "label",
    "button",
    "option",
}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SCHEMA_REQUIRED = {
    "Organization": [["name"], ["url"], ["logo"]],
    "WebSite": [["name"], ["url"]],
    "Product": [["name"], ["offers", "review", "aggregateRating"]],
    "Article": [["headline"], ["image"], ["datePublished"], ["author"]],
    "NewsArticle": [["headline"], ["image"], ["datePublished"], ["author"]],
    "BlogPosting": [["headline"], ["image"], ["datePublished"], ["author"]],
    "BreadcrumbList": [["itemListElement"]],
    "FAQPage": [["mainEntity"]],
    "LocalBusiness": [["name"], ["address"]],
    "Event": [["name"], ["startDate"], ["location"]],
}


# Addresses


def norm(url: str | None) -> str | None:
    """Scheme and host in lower case, default port dropped, empty path as /, fragment removed."""
    if not url:
        return None
    try:
        p = urlsplit(url.strip())
        host = (p.hostname or "").lower()
        port = p.port
    except ValueError:
        return None
    if p.scheme.lower() not in ("http", "https") or not host:
        return None
    netloc = host
    if port and not (
        (p.scheme.lower() == "http" and port == 80) or (p.scheme.lower() == "https" and port == 443)
    ):
        netloc = f"{host}:{port}"
    return urlunsplit((p.scheme.lower(), netloc, p.path or "/", p.query, ""))


def readable(href: str | None, base: str) -> str | None:
    """The absolute address of an href, or None when it is not a readable http(s) address."""
    if href is None:
        return None
    value = href.strip()
    if any(c.isspace() for c in value):
        return None
    try:
        absolute = urljoin(base, value)
        p = urlsplit(absolute)
        if p.scheme.lower() not in ("http", "https") or not p.hostname or p.username or p.password:
            return None
        p.port  # noqa: B018  a bad port raises
    except ValueError:
        return None
    return norm(absolute)


def host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def path_of(url: str) -> str:
    p = urlsplit(url)
    return (p.path or "/") + (f"?{p.query}" if p.query else "")


def answered_redirect(a: Address) -> bool:
    """The address answered with a redirect, followed or not (outside the site, robots.txt)."""
    return bool(a.redirects or a.chain or (a.http_status and 300 <= a.http_status < 400))


def end_status(a: Address) -> int | None:
    """Where a redirect ended: the status of its last recorded step (None when it was not requested)."""
    return a.chain[-1].get("status") if a.chain else None


def rate_limited(a: Address) -> bool:
    """The address, or the end of its redirect, answered 429: the server limited the crawl's requests,
    so the rules that judge whether an address works leave it not checked."""
    return a.http_status == 429 or (answered_redirect(a) and end_status(a) == 429)


def www_variant(a: str, b: str) -> bool:
    return a != b and (a == "www." + b or b == "www." + a)


# Robots rules, as RFC 9309 sets out


@dataclass
class Robots:
    groups: list[tuple[set[str], list[tuple[bool, str]]]] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, text: str) -> Robots:
        text = text.encode("utf-8", "replace")[: 500 * 1024].decode("utf-8", "ignore")
        robots, agents, rules, in_rules = cls(), set(), [], False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    robots.groups.append((agents, rules))
                    agents, rules, in_rules = set(), [], False
                agents.add(value.lower())
            elif key in ("allow", "disallow"):
                in_rules = True
                if agents and value:
                    rules.append((key == "allow", value))
                elif agents and key == "disallow":
                    pass  # an empty Disallow allows everything
            elif key == "sitemap":
                robots.sitemaps.append(value)
        if agents:
            robots.groups.append((agents, rules))
        return robots

    def rules_for(self, agent: str) -> list[tuple[bool, str]]:
        own = [r for agents, rules in self.groups if agent in agents for r in rules]
        if any(agent in agents for agents, _ in self.groups):
            return own
        return [r for agents, rules in self.groups if "*" in agents for r in rules]

    def deciding(self, agent: str, path: str) -> tuple[bool, str] | None:
        best = None
        for allow, pattern in self.rules_for(agent):
            longer = best is None or len(pattern) > len(best[1]) or (len(pattern) == len(best[1]) and allow)
            if longer and _matches(pattern, path):
                best = (allow, pattern)
        return best

    def blocks(self, agent: str, path: str) -> bool:
        rule = self.deciding(agent, path)
        return rule is not None and not rule[0]

    def blocks_all(self, agent: str) -> bool:
        rules = self.rules_for(agent)
        return any(not a and p in ("/", "/*") for a, p in rules) and not any(a for a, _ in rules)


def _matches(pattern: str, path: str) -> bool:
    """Whether a robots.txt pattern matches a path: "*" is any characters, a final "$" anchors the
    end, else a prefix match. Matched piece by piece from the left, in linear time."""
    anchored = pattern.endswith("$")
    pieces = (pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(pieces[0]):
        return False
    if len(pieces) == 1:
        return path == pieces[0] if anchored else True
    position = len(pieces[0])
    for piece in pieces[1:-1]:
        found = path.find(piece, position)
        if found < 0:
            return False
        position = found + len(piece)
    last = pieces[-1]
    if anchored:
        return path.endswith(last) and len(path) - len(last) >= position
    return path.find(last, position) >= 0


def crawler_agents() -> tuple[str, ...]:
    return ("googlebot", "bingbot", "*")


# HTML, parsed with the standard library


@dataclass
class Anchor:
    href: str | None
    rel: set[str]
    attrs: dict
    text: str = ""
    images: list[dict] = field(default_factory=list)
    other_media: bool = False


class Doc(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang: str | None = None
        self.has_html_lang = False
        self.titles: list[str] = []
        self.metas: list[dict] = []
        self.links: list[dict] = []
        self.anchors: list[Anchor] = []
        self.images: list[dict] = []
        self.headings: list[tuple[int, str, bool]] = []
        self.scripts: list[dict] = []
        self.frames: list[str | None] = []
        self.base: str | None = None
        self.blocks: list[str] = []
        self._svg = 0
        self._title: list[str] | None = None
        self._heading: list | None = None
        self._anchor: Anchor | None = None
        self._script: dict | None = None
        self._picture: list[dict] | None = None
        self._zones = 0
        self._skip = 0
        self._block: list[str] = []
        self._stack: list[str] = []

    def _flush(self) -> None:
        text = " ".join("".join(self._block).split())
        if text:
            self.blocks.append(text)
        self._block = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag == "html" and "lang" in a and not self.has_html_lang:
            self.has_html_lang, self.lang = True, a["lang"]
        if tag == "svg":
            self._svg += 1
        if tag == "title" and self._svg == 0:
            self._title = []
        if tag == "meta":
            self.metas.append(a)
        if tag == "link":
            self.links.append(a)
        if tag == "base" and self.base is None and "href" in a:
            self.base = a["href"]
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self._svg == 0:
            self._heading = [int(tag[1]), [], False]
        if tag == "img":
            image = dict(a)
            image["_picture_sources"] = [s.get("srcset") for s in self._picture or []]
            self.images.append(image)
            if self._anchor is not None:
                self._anchor.images.append(a)
            if self._heading is not None:
                self._heading[2] = True
        if tag == "source" and self._picture is not None:
            self._picture.append(a)
        if tag == "picture":
            self._picture = []
        if tag == "a":
            self._anchor = Anchor(a.get("href"), set((a.get("rel") or "").lower().split()), a)
        if tag in ("svg", "object", "input", "select", "textarea", "button", "embed") and self._anchor:
            self._anchor.other_media = True
        if tag == "script":
            self._script = dict(a)
            self._script["_text"] = []
        if tag in ("iframe", "frame"):
            self.frames.append(a.get("src"))
        if tag in BLOCKS:
            self._flush()
        if tag in EXCLUDED_ZONES:
            self._zones += 1
        if tag in SKIPPED_TEXT:
            self._skip += 1
        if tag not in VOID:
            self._stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title" and self._title is not None:
            self.titles.append("".join(self._title))
            self._title = None
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and self._heading is not None:
            level, text, image = self._heading
            self.headings.append((level, " ".join("".join(text).split()), image))
            self._heading = None
        if tag == "a" and self._anchor is not None:
            self._anchor.text = " ".join(self._anchor.text.split())
            self.anchors.append(self._anchor)
            self._anchor = None
        if tag == "script" and self._script is not None:
            self._script["_text"] = "".join(self._script["_text"])
            self.scripts.append(self._script)
            self._script = None
        if tag == "picture":
            self._picture = None
        if tag == "svg" and self._svg:
            self._svg -= 1
        if tag in BLOCKS:
            self._flush()
        if tag in EXCLUDED_ZONES and self._zones:
            self._zones -= 1
        if tag in SKIPPED_TEXT and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._title is not None:
            self._title.append(data)
        if self._heading is not None:
            self._heading[1].append(data)
        if self._anchor is not None:
            self._anchor.text += data
        if self._script is not None:
            self._script["_text"].append(data)
        if not self._zones and not self._skip:
            self._block.append(data)

    def close(self):
        super().close()
        if self._anchor is not None:
            self.anchors.append(self._anchor)
        if self._title is not None:
            self.titles.append("".join(self._title))
        self._flush()


# Loading a crawl


@dataclass
class Address:
    id: int
    url: str
    status: str
    reason: str | None
    message: str | None
    http_status: int | None
    final_url: str | None
    redirects: int
    chain: list | None
    in_sitemap: bool | None
    elapsed_ms: int | None
    source: str
    page: Page | None = None


@dataclass
class Page:
    address: Address
    raw: bytes
    html: str
    http_charset: str | None
    x_robots: list[str]
    link_header: str | None
    doc: Doc
    base: str = ""

    @property
    def url(self) -> str:
        return self.address.url


@dataclass
class Crawled:
    crawl: Crawl
    site: Site
    addresses: dict[str, Address]
    pages: dict[str, Page]
    robots: Robots | None
    robots_status: int | None
    sitemaps: list[CrawlSitemap]
    link_checks: dict[str, LinkCheck]
    renders: dict[str, PageRender]
    findings: list[TechnicalFinding]
    rule_results: dict[str, TechnicalRuleResult]
    run: TechnicalCheckRun


def decode(raw: bytes, http_charset: str | None) -> tuple[str, str]:
    """The text and the encoding browsers would use: byte-order mark, header, then the page."""
    for bom, name in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if raw.startswith(bom):
            return raw[len(bom) :].decode(name, "replace"), name
    chosen = _label(http_charset)
    if chosen is None:
        head = raw[:1024].decode("ascii", "ignore")
        found = re.search(r"""<meta[^>]+charset\s*=\s*["']?\s*([\w-]+)""", head, re.IGNORECASE)
        chosen = _label(found.group(1)) if found else None
    chosen = chosen or "utf-8"
    return raw.decode(chosen, "replace"), chosen


def _label(name: str | None) -> str | None:
    if not name:
        return None
    name = name.strip().lower()
    if name in ("iso-8859-1", "latin1", "latin-1", "ascii", "us-ascii", "windows-1252"):
        return "cp1252"
    try:
        return codecs.lookup(name).name
    except LookupError:
        return None


def load(crawl_id: str) -> Crawled:
    session = next(get_session())
    settings = get_settings()
    store = content_store(settings)
    crawl = session.get(Crawl, uuid.UUID(crawl_id))
    site = session.get(Site, crawl.site_id)
    run = session.scalars(
        select(TechnicalCheckRun)
        .where(TechnicalCheckRun.crawl_id == crawl.id, TechnicalCheckRun.status == "completed")
        .order_by(TechnicalCheckRun.id.desc())
    ).first()
    addresses: dict[str, Address] = {}
    for row in session.scalars(select(CrawlUrl).where(CrawlUrl.crawl_id == crawl.id)):
        a = Address(
            row.id,
            norm(row.url) or row.url,
            row.status,
            row.reason,
            row.message,
            row.http_status,
            norm(row.final_url),
            row.redirects,
            row.redirect_chain,
            row.in_sitemap,
            row.elapsed_ms,
            row.source,
        )
        addresses[a.url] = a
    by_id = {a.id: a for a in addresses.values()}
    pages: dict[str, Page] = {}
    for snap in session.scalars(select(PageSnapshot).where(PageSnapshot.crawl_id == crawl.id)):
        a = by_id.get(snap.crawl_url_id)
        if a is None:
            continue
        blob = session.get(ContentBlob, snap.html_blob_id)
        raw = store.get(crawl.mode, crawl.organization_id, blob.sha256)
        text, _ = decode(raw, snap.http_charset)
        doc = Doc()
        doc.feed(text)
        doc.close()
        signals = snap.signals or {}
        xr = signals.get("x_robots_tag")
        x_robots = [xr] if isinstance(xr, str) else list(xr or [])
        link_header = (signals.get("http_link") or {}).get("raw")
        page = Page(a, raw, text, snap.http_charset, x_robots, link_header, doc)
        page.base = urljoin(a.url, doc.base.strip()) if doc.base else a.url
        a.page = page
        if (snap.http_status or a.http_status) == 200:
            pages[a.url] = page
    robots = None
    if crawl.robots_blob_id:
        blob = session.get(ContentBlob, crawl.robots_blob_id)
        robots = Robots.parse(
            store.get(crawl.mode, crawl.organization_id, blob.sha256).decode("utf-8", "replace")
        )
    sitemaps = list(session.scalars(select(CrawlSitemap).where(CrawlSitemap.crawl_id == crawl.id)))
    checks = {
        norm(c.url) or c.url: c
        for c in session.scalars(select(LinkCheck).where(LinkCheck.crawl_id == crawl.id))
    }
    renders = {}
    for r in session.scalars(select(PageRender).where(PageRender.crawl_id == crawl.id)):
        renders[norm(r.url) or r.url] = r
    findings = (
        list(session.scalars(select(TechnicalFinding).where(TechnicalFinding.run_id == run.id)))
        if run
        else []
    )
    results = (
        {
            r.rule_id: r
            for r in session.scalars(select(TechnicalRuleResult).where(TechnicalRuleResult.run_id == run.id))
        }
        if run
        else {}
    )
    return Crawled(
        crawl,
        site,
        addresses,
        pages,
        robots,
        crawl.robots_http_status,
        sitemaps,
        checks,
        renders,
        findings,
        results,
        run,
    )


# Page facts, from the parsed HTML


def directives(page: Page) -> set[str]:
    """Robots directives for all crawlers or for Googlebot or Bingbot, from meta tags and headers."""
    found: set[str] = set()
    for m in page.doc.metas:
        if (m.get("name") or "").strip().lower() in ("robots", *BOTS):
            found |= {t.strip().lower() for t in (m.get("content") or "").split(",")}
    for value in page.x_robots:
        agent = None
        for part in value.split(","):
            match = re.match(r"^\s*([a-z0-9_-]+)\s*:\s*(.*)$", part, re.IGNORECASE)
            if match and match.group(1).lower() not in (
                "unavailable_after",
                "max-snippet",
                "max-image-preview",
                "max-video-preview",
            ):
                agent, part = match.group(1).lower(), match.group(2)
            if agent is None or agent in BOTS:
                found.add(part.strip().lower())
    if "none" in found:
        found |= {"noindex", "nofollow"}
    return found


def noindex(page: Page) -> bool:
    return "noindex" in directives(page)


def nofollow(page: Page) -> bool:
    return "nofollow" in directives(page)


def link_header(page: Page) -> list[tuple[str, dict]]:
    """(address, parameters) of each entry of the HTTP Link header."""
    out = []
    for entry in re.findall(r"<([^>]*)>([^,<]*)", page.link_header or ""):
        params = {}
        for k, v in re.findall(r';\s*([\w-]+)\s*=\s*"?([^";]*)"?', entry[1]):
            params[k.lower()] = v
        out.append((entry[0], params))
    return out


def canonical_tags(page: Page) -> list[str | None]:
    return [
        readable(link.get("href"), page.base)
        for link in page.doc.links
        if "canonical" in (link.get("rel") or "").lower().split() and "href" in link
    ]


def header_canonicals(page: Page) -> list[str | None]:
    return [
        readable(u, page.url) for u, p in link_header(page) if "canonical" in p.get("rel", "").lower().split()
    ]


def first_canonical(page: Page) -> str | None:
    for target in canonical_tags(page):
        if target:
            return target
    for target in header_canonicals(page):
        if target:
            return target
    return None


def self_canonical(page: Page) -> bool:
    target = first_canonical(page)
    return target is None or target == page.url


def hreflang_tags(page: Page) -> list[tuple[str, str | None, str]]:
    return [
        (link.get("hreflang", "").strip(), readable(link.get("href"), page.base), link.get("href") or "")
        for link in page.doc.links
        if "alternate" in (link.get("rel") or "").lower().split() and "hreflang" in link
    ]


def hreflang_all(page: Page) -> list[tuple[str, str | None]]:
    tags = [(code, url) for code, url, _ in hreflang_tags(page)]
    header = [(p.get("hreflang", ""), readable(u, page.url)) for u, p in link_header(page) if "hreflang" in p]
    return tags + header


def meta_named(page: Page, name: str) -> list[dict]:
    return [m for m in page.doc.metas if (m.get("name") or "").strip().lower() == name]


def meta_property(page: Page, name: str) -> list[dict]:
    return [
        m
        for m in page.doc.metas
        if name in ((m.get("property") or "").strip().lower(), (m.get("name") or "").strip().lower())
    ]


def refresh(page: Page) -> tuple[float, str | None] | None:
    for m in page.doc.metas:
        if (m.get("http-equiv") or "").strip().lower() == "refresh":
            content = m.get("content") or ""
            match = re.match(
                r"\s*([\d.]+)?\s*[;,]?\s*(?:url\s*=\s*)?['\"]?([^'\"]*)['\"]?\s*$", content, re.IGNORECASE
            )
            if not match:
                continue
            delay = float(match.group(1)) if match.group(1) else 0.0
            target = match.group(2).strip() or None
            return delay, readable(target, page.base) if target else None
    return None


def refresh_redirect(page: Page) -> bool:
    found = refresh(page)
    return bool(found and found[0] == 0 and found[1] and found[1] != page.url)


def collapse(text: str) -> str:
    return " ".join(text.split())


def tag_state(value: str) -> str:
    """valid, replaced, three_letter, unknown or malformed, for a language tag."""
    match = TAG.match(value)
    if not match:
        return "malformed"
    lang = match.group("lang").lower()
    region = match.group("region")
    if len(lang) == 3:
        return "three_letter"
    if len(lang) != 2:
        return "unknown"
    if lang in REPLACED_LANGUAGES:
        return "replaced"
    if lang not in LANGUAGES:
        return "unknown"
    if region and not (region.upper() in REGIONS or region in M49):
        return "unknown"
    return "valid"


def internal(url: str, site: Site) -> bool:
    return host(url) == site.host.lower()


def links_of(page: Page) -> list[tuple[str, set[str], Anchor]]:
    out = []
    for anchor in page.doc.anchors:
        if anchor.href is None:
            continue
        target = readable(anchor.href, page.base)
        if target:
            out.append((target.split("#")[0], anchor.rel, anchor))
    return out


# Main text, as the content rules describe it


def main_texts(pages: dict[str, Page]) -> dict[str, list[str]]:
    counts: dict[str, int] = defaultdict(int)
    for page in pages.values():
        for block in set(page.doc.blocks):
            counts[block] += 1
    read = len(pages)
    template = {b for b, n in counts.items() if n >= 3 and n >= read / 2}
    out = {}
    for url, page in pages.items():
        words: list[str] = []
        for block in page.doc.blocks:
            if block not in template:
                words.extend(block.split())
        kept, read = [], 0  # up to the 10,000th word as counted (see counted)
        for w in words:
            if read == 10_000:
                break
            kept.append(w)
            read += any(ch.isalnum() for ch in w)
        out[url] = kept
    return out


def counted(words: list[str]) -> int:
    """Words as word processors count them: runs between spaces that hold a letter or digit."""
    return sum(1 for w in words if any(ch.isalnum() for ch in w))


def running_text(page: Page, template: set[str]) -> list[str]:
    blocks = [b for b in page.doc.blocks if b not in template]
    return [b for b in blocks if len(b.split()) >= 8 and re.search(r"[.!?][\"')\]]?$", b)]


def syllables(word: str) -> int:
    word = re.sub(r"[^a-z]", "", word.lower())
    if not word:
        return 0
    groups = re.findall(r"[aeiouy]+", word)
    count = len(groups)
    if word.endswith("e") and not word.endswith(("le", "ee")) and count > 1:
        count -= 1
    return max(count, 1)


def flesch(text: str) -> float | None:
    sentences = [s for s in re.split(r"[.!?]+", text) if s.strip()]
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    if not sentences or not words:
        return None
    return (
        206.835
        - 1.015 * (len(words) / len(sentences))
        - 84.6 * (sum(syllables(w) for w in words) / len(words))
    )


def shingles(words: list[str]) -> set[tuple[str, ...]]:
    lowered = [w.lower() for w in words]
    return {tuple(lowered[i : i + 5]) for i in range(max(len(lowered) - 4, 0))}


# The reference rules


@dataclass
class Expected:
    subjects: set = field(default_factory=set)
    checked: int = 0
    note: str = ""
    limited: bool = False  # verified for consistency with stored data only


def reference(c: Crawled) -> dict[str, Expected]:  # noqa: C901, PLR0912, PLR0915
    out: dict[str, Expected] = defaultdict(Expected)
    site = c.site
    pages = c.pages
    jsl = {norm(f.url) for f in c.findings if f.rule_id == "page.javascript_likely"}

    def rule(rule_id: str) -> Expected:
        return out[rule_id]

    content = {u: p for u, p in pages.items() if u not in jsl and not refresh_redirect(p)}
    indexable = {u: p for u, p in content.items() if not noindex(p) and self_canonical(p)}

    # Titles and descriptions
    for url, page in pages.items():
        titles = page.doc.titles
        descriptions = meta_named(page, "description")
        rule("meta.title_multiple").checked += 1
        if len(titles) > 1:
            rule("meta.title_multiple").subjects.add(url)
        rule("meta.description_multiple").checked += 1
        if len(descriptions) > 1:
            rule("meta.description_multiple").subjects.add(url)
        if url not in content:
            continue
        rule("meta.title_missing").checked += 1
        if not titles:
            rule("meta.title_missing").subjects.add(url)
        else:
            rule("meta.title_empty").checked += 1
            first = collapse(titles[0])
            if not first:
                rule("meta.title_empty").subjects.add(url)
            else:
                rule("meta.title_length").checked += 1
                if len(first) < 10 or len(first) > 60:
                    rule("meta.title_length").subjects.add(url)
        if not noindex(page):
            rule("meta.description_missing").checked += 1
            if not descriptions:
                rule("meta.description_missing").subjects.add(url)
            else:
                rule("meta.description_empty").checked += 1
                text = collapse(descriptions[0].get("content") or "")
                if not text:
                    rule("meta.description_empty").subjects.add(url)
                else:
                    rule("meta.description_length").checked += 1
                    if len(text) < 50 or len(text) > 160:
                        rule("meta.description_length").subjects.add(url)
        rule("meta.lang_missing").checked += 1
        if not page.doc.has_html_lang:
            rule("meta.lang_missing").subjects.add(url)
        rule("meta.viewport_missing").checked += 1
        viewports = meta_named(page, "viewport")
        if not viewports:
            rule("meta.viewport_missing").subjects.add(url)
        rule("meta.social_missing").checked += 1
        if not meta_property(page, "og:title") or not meta_property(page, "og:image"):
            rule("meta.social_missing").subjects.add(url)
        # Headings
        levels = [h[0] for h in page.doc.headings]
        h1s = [h for h in page.doc.headings if h[0] == 1]
        rule("headings.h1_missing").checked += 1
        if not h1s:
            rule("headings.h1_missing").subjects.add(url)
        else:
            rule("headings.h1_empty").checked += 1
            if all(not text for _, text, _ in h1s):
                rule("headings.h1_empty").subjects.add(url)
            rule("headings.h1_multiple").checked += 1
            if len(h1s) > 1:
                rule("headings.h1_multiple").subjects.add(url)
        rule("headings.skipped_level").checked += 1
        if any(b > a + 1 for a, b in zip(levels[:1000], levels[1:1000], strict=False)):
            rule("headings.skipped_level").subjects.add(url)
        # Canonical missing
        if not noindex(page):
            rule("canonical.missing").checked += 1
            if not canonical_tags(page) and not header_canonicals(page):
                rule("canonical.missing").subjects.add(url)

    for url, page in pages.items():
        lang = page.doc.lang
        if lang is not None and len(lang) <= 40:
            state = tag_state(lang.strip())
            if state != "three_letter":
                rule("meta.lang_invalid").checked += 1
                if state != "valid":
                    rule("meta.lang_invalid").subjects.add(url)
        for v in meta_named(page, "viewport")[:1]:
            rule("meta.viewport_invalid").checked += 1
            parts = dict(
                (k.strip().lower(), val.strip())
                for k, _, val in (p.partition("=") for p in re.split(r"[,;]", v.get("content") or ""))
            )
            width = parts.get("width")
            if ("width" not in parts and "initial-scale" not in parts) or (
                width and re.fullmatch(r"\d+(px)?", width)
            ):
                rule("meta.viewport_invalid").subjects.add(url)
        rule("meta.encoding_problem").checked += 1
        _, encoding = decode(page.raw, page.http_charset)
        start = 3 if page.raw.startswith(codecs.BOM_UTF8) else 0
        try:
            page.raw[start:].decode(encoding, "strict")
        except (UnicodeDecodeError, LookupError):
            rule("meta.encoding_problem").subjects.add(url)

    def groups(values: dict[str, str]) -> set[frozenset[str]]:
        by: dict[str, set[str]] = defaultdict(set)
        for url, value in values.items():
            by[value].add(url)
        return {frozenset(g) for g in by.values() if len(g) > 1}

    titles = {
        u: collapse(p.doc.titles[0]).casefold()
        for u, p in indexable.items()
        if p.doc.titles and collapse(p.doc.titles[0])
    }
    rule("meta.title_duplicate").checked = len(titles)
    rule("meta.title_duplicate").subjects = groups(titles)
    descriptions = {}
    for u, p in indexable.items():
        d = meta_named(p, "description")
        if d and collapse(d[0].get("content") or ""):
            descriptions[u] = collapse(d[0].get("content") or "").casefold()
    rule("meta.description_duplicate").checked = len(descriptions)
    rule("meta.description_duplicate").subjects = groups(descriptions)

    # Canonical
    for url, page in pages.items():
        tags = [
            link
            for link in page.doc.links
            if "canonical" in (link.get("rel") or "").lower().split() and "href" in link
        ]
        resolved = canonical_tags(page)
        header = header_canonicals(page)
        if tags or header:
            rule("canonical.invalid").checked += 1
            if any(t is None for t in resolved + header):
                rule("canonical.invalid").subjects.add(url)
        valid = [t for t in resolved if t]
        if len(valid) > 1:
            rule("canonical.conflicting").checked += 1
            rule("canonical.duplicate_tag").checked += 1
            if len(set(valid)) > 1:
                rule("canonical.conflicting").subjects.add(url)
            else:
                rule("canonical.duplicate_tag").subjects.add(url)
        target = first_canonical(page)
        if target is None:
            continue
        if page.url.startswith("https://"):
            rule("canonical.insecure").checked += 1
            if any(t.startswith("http://") for t in valid + [h for h in header if h]):
                rule("canonical.insecure").subjects.add(url)
        rule("canonical.other_host").checked += 1
        if host(target) != host(page.url):
            rule("canonical.other_host").subjects.add(url)
        if [h for h in header if h]:
            rule("canonical.header_conflict").checked += 1
            hs = {h for h in header if h}
            if len(hs) > 1 or (valid and any(v not in hs for v in valid)):
                rule("canonical.header_conflict").subjects.add(url)
        if target == url or not internal(target, site):
            continue
        if c.robots is not None:
            rule("canonical.target_blocked").checked += 1
            if any(c.robots.blocks(agent, path_of(target)) for agent in crawler_agents()):
                rule("canonical.target_blocked").subjects.add(url)
        record = c.addresses.get(target)
        if record is None or record.status in ("queued", "skipped") and record.http_status is None:
            continue
        busy = record.http_status == 429  # a redirect's own status is a 3xx
        for rid in ("canonical.target_error", "canonical.target_redirect"):
            if not busy:
                rule(rid).checked += 1
        if answered_redirect(record):
            rule("canonical.target_redirect").subjects.add(url)
        elif record.http_status and record.http_status >= 400 and not busy:
            rule("canonical.target_error").subjects.add(url)
        target_page = pages.get(target)
        if target_page is not None:
            rule("canonical.target_noindex").checked += 1
            if noindex(target_page):
                rule("canonical.target_noindex").subjects.add(url)
            rule("canonical.chain").checked += 1
            third = first_canonical(target_page)
            if third and third != target:
                rule("canonical.chain").subjects.add(url)

    # Indexing
    named: dict[str, set[str]] = defaultdict(set)
    for url, page in pages.items():
        rule("index.noindex").checked += 1
        rule("index.nofollow_page").checked += 1
        if noindex(page):
            rule("index.noindex").subjects.add(url)
        if nofollow(page):
            rule("index.nofollow_page").subjects.add(url)
        target = first_canonical(page)
        if target and target != url:
            named[target].add(url)
        for _, alt in hreflang_all(page):
            if alt and alt != url:
                named[alt].add(url)
    for url, page in pages.items():
        rule("index.noindex_conflict").checked += 1
        if noindex(page) and named.get(url):
            rule("index.noindex_conflict").subjects.add(url)
    robots_url = f"{site.origin.rstrip('/')}/robots.txt"
    status = c.robots_status
    rule("index.robots_unreachable").checked = rule("index.robots_missing").checked = 1
    if status is None or status >= 500 or status == 429:
        if c.crawl.robots_status not in ("ok", "fetched", "found", "none", "missing"):
            rule("index.robots_unreachable").subjects.add(robots_url)
    elif 400 <= status < 500:
        rule("index.robots_missing").subjects.add(robots_url)
    rule("index.site_http").checked = 1
    if site.origin.startswith("http://"):
        rule("index.site_http").subjects.add("site")
    if c.robots is not None:
        whole = {agent for agent in crawler_agents() if c.robots.blocks_all(agent)}
        rule("index.robots_disallow_all").checked = 1
        if whole:
            rule("index.robots_disallow_all").subjects.add(robots_url)
        rule("index.robots_home_blocked").checked = 1
        if any(c.robots.blocks(a, "/") for a in crawler_agents() if a not in whole):
            rule("index.robots_home_blocked").subjects.add(robots_url)
        home = norm(site.origin + "/")
        for url in c.addresses:
            if url == home or not internal(url, site):
                continue
            rule("index.robots_blocked_linked").checked += 1
            if any(c.robots.blocks(a, path_of(url)) for a in crawler_agents() if a not in whole):
                rule("index.robots_blocked_linked").subjects.add(url)

    # Hreflang
    for url, page in pages.items():
        tags = hreflang_tags(page)
        if not tags:
            continue
        codes = [code for code, _, _ in tags]
        states = [tag_state(code) for code in codes if code.lower() != "x-default"]
        if any(s != "three_letter" for s in states) or not states:
            rule("hreflang.invalid_code").checked += 1
            if any(s not in ("valid", "three_letter") for s in states):
                rule("hreflang.invalid_code").subjects.add(url)
        rule("hreflang.invalid_url").checked += 1
        if any(target is None for _, target, _ in tags):
            rule("hreflang.invalid_url").subjects.add(url)
        rule("hreflang.duplicate_code").checked += 1
        by_code: dict[str, set] = defaultdict(set)
        for code, target, _ in tags:
            if target:
                by_code[code.lower()].add(target)
        if any(len(v) > 1 for v in by_code.values()):
            rule("hreflang.duplicate_code").subjects.add(url)
        rule("hreflang.missing_self").checked += 1
        if not any(target == url for _, target, _ in tags):
            rule("hreflang.missing_self").subjects.add(url)
        languages = {code.lower() for code in codes if code.lower() != "x-default"}
        if len(languages) >= 2:
            rule("hreflang.missing_x_default").checked += 1
            if "x-default" not in {code.lower() for code in codes}:
                rule("hreflang.missing_x_default").subjects.add(url)
        rule("hreflang.on_non_canonical").checked += 1
        if not self_canonical(page):
            rule("hreflang.on_non_canonical").subjects.add(url)
        own = [code for code, target, _ in tags if target == url and code.lower() != "x-default"]
        if own and page.doc.lang:
            rule("hreflang.lang_mismatch").checked += 1
            if own[0].split("-")[0].lower() != page.doc.lang.strip().split("-")[0].lower():
                rule("hreflang.lang_mismatch").subjects.add(url)
    for url, page in pages.items():
        for _code, alt in hreflang_all(page):
            if not alt or alt == url:
                continue
            record = c.addresses.get(alt)
            if (
                internal(alt, site)
                and record is not None
                and record.http_status
                and record.http_status != 429
            ):
                rule("hreflang.target_error").checked += 1
                if not answered_redirect(record) and record.http_status >= 400:
                    rule("hreflang.target_error").subjects.add(url)
            other = pages.get(alt)
            if other is None:
                continue
            rule("hreflang.missing_return").checked += 1
            if not any(back == url for _, back in hreflang_all(other)):
                rule("hreflang.missing_return").subjects.add(url)
            rule("hreflang.target_noindex").checked += 1
            if noindex(other):
                rule("hreflang.target_noindex").subjects.add(url)
            rule("hreflang.target_not_canonical").checked += 1
            alt_canonical = next((t for t in canonical_tags(other) if t), None)
            if alt_canonical and alt_canonical != alt:
                rule("hreflang.target_not_canonical").subjects.add(url)

    # HTTP and redirects
    home = norm(site.origin + "/")
    for url, a in c.addresses.items():
        if a.http_status is None and a.status in ("queued", "skipped"):
            continue
        for rid in (
            "http.server_error",
            "http.client_error",
            "http.rate_limited",
            "http.unreachable",
            "http.slow",
        ):
            rule(rid).checked += 1
        if not answered_redirect(a) and a.http_status:
            if 500 <= a.http_status < 600:
                rule("http.server_error").subjects.add(url)
            elif 400 <= a.http_status < 500 and a.http_status != 429:
                rule("http.client_error").subjects.add(url)
        if a.http_status == 429:
            rule("http.rate_limited").subjects.add(url)
        if a.status == "failed" and a.http_status is None and a.reason not in ("too_large",):
            rule("http.unreachable").subjects.add(url)
        if a.reason == "too_large":
            rule("http.too_large").subjects.add(url)
        if (a.elapsed_ms or 0) > 3000:
            rule("http.slow").subjects.add(url)
        if a.redirects or a.chain:
            chain = a.chain or []
            for rid in ("redirect.chain", "redirect.temporary", "redirect.https_downgrade"):
                rule(rid).checked += 1
            end = end_status(a)
            if end != 429:
                rule("redirect.to_error").checked += 1
            if a.reason in ("redirect_loop", "loop"):
                rule("redirect.loop").subjects.add(url)
            elif a.reason in ("redirect_limit", "too_many_redirects"):
                rule("redirect.limit").subjects.add(url)
            elif a.redirects > 1:
                rule("redirect.chain").subjects.add(url)
            if chain and chain[0].get("status") in (302, 303, 307):
                rule("redirect.temporary").subjects.add(url)
            if end is not None and end >= 400 and end != 429:
                rule("redirect.to_error").subjects.add(url)
            steps = [s.get("url") for s in chain]
            if any(
                x and y and x.startswith("https://") and y.startswith("http://")
                for x, y in zip(steps, steps[1:], strict=False)
            ):
                rule("redirect.https_downgrade").subjects.add(url)
            if a.reason in ("outside_site", "robots", "redirect_outside_site", "redirect_robots"):
                rule("redirect.not_followed").subjects.add(url)
    for url, page in pages.items():
        rule("http.large_html").checked += 1
        if len(page.raw) > 2_000_000:
            rule("http.large_html").subjects.add(url)
        rule("redirect.meta_refresh").checked += 1
        found = refresh(page)
        if found and found[1] and found[1] != url:
            rule("redirect.meta_refresh").subjects.add(url)

    # Images
    for url, page in pages.items():
        images = page.doc.images[:2000]
        if not images:
            continue
        https = url.startswith("https://")
        for rid in ("images.alt_missing", "images.no_src", "images.missing_size"):
            rule(rid).checked += 1

        def addressed(img: dict) -> bool:
            return bool(
                (img.get("src") or "").strip()
                or (img.get("data-src") or "").strip()
                or (img.get("srcset") or "").strip()
                or (img.get("data-srcset") or "").strip()
                or any((s or "").strip() for s in img.get("_picture_sources", []))
            )

        # Rule set 9: an image without an address is left to images.no_src.
        if any("alt" not in img and addressed(img) for img in images):
            rule("images.alt_missing").subjects.add(url)
        if any(not addressed(img) for img in images):
            rule("images.no_src").subjects.add(url)
        if any("width" not in img or "height" not in img for img in images):
            rule("images.missing_size").subjects.add(url)
        if https:
            rule("images.insecure").checked += 1
            addresses = []
            for img in images:
                addresses.append(img.get("src") or "")
                addresses += [part.strip().split(" ")[0] for part in (img.get("srcset") or "").split(",")]
            if any(urljoin(page.base, a.strip()).startswith("http://") for a in addresses if a.strip()):
                rule("images.insecure").subjects.add(url)
        checked_images = 0
        for img in images:
            target = readable(img.get("src"), page.base)
            check = c.link_checks.get(target) if target else None
            if check is not None and check.kind == "image" and check.status in ("ok", "broken", "redirected"):
                checked_images += 1
                if check.status == "broken":
                    rule("images.broken").subjects.add(url)
                if (check.content_length or 0) >= 300 * 1000:
                    rule("images.large_file").subjects.add(url)
        if checked_images:
            rule("images.broken").checked += 1
            rule("images.large_file").checked += 1
    for url, page in pages.items():
        judged = [
            a
            for a in page.doc.anchors
            if a.href is not None and a.images and not a.text and not a.other_media
        ]
        if not judged:
            continue
        rule("images.linked_no_name").checked += 1
        for a in judged:
            named_link = any(
                (a.attrs.get(k) or "").strip() for k in ("aria-label", "aria-labelledby", "title")
            )
            named_image = any(
                (img.get(k) or "").strip()
                for img in a.images
                for k in ("alt", "aria-label", "aria-labelledby", "title")
            )
            if not named_link and not named_image:
                rule("images.linked_no_name").subjects.add(url)
                break

    # Mixed content
    for url, page in pages.items():
        if not url.startswith("https://"):
            continue
        rule("resources.mixed_content").checked += 1
        files = [s.get("src") for s in page.doc.scripts if s.get("src")]
        files += [
            link.get("href")
            for link in page.doc.links
            if "stylesheet" in (link.get("rel") or "").lower().split()
        ]
        files += [f for f in page.doc.frames if f]
        if any(urljoin(page.base, f.strip()).startswith("http://") for f in files if f and f.strip()):
            rule("resources.mixed_content").subjects.add(url)

    # Links
    inbound: dict[str, set[str]] = defaultdict(set)
    nofollow_in: dict[str, set[str]] = defaultdict(set)
    linked_targets: dict[str, set[str]] = defaultdict(set)
    graph: dict[str, set[str]] = defaultdict(set)
    redirects_to = {u: a.final_url for u, a in c.addresses.items() if a.redirects and a.final_url}
    for url, page in pages.items():
        followed_page = not nofollow(page)
        variant = False
        broken_external = False
        external_checked = False
        for target, rel, _ in links_of(page):
            t_host = host(target)
            if t_host == site.host.lower():
                if urlsplit(target).scheme != urlsplit(site.origin).scheme:
                    variant = True
                    continue
                linked_targets[target].add(url)
                if target == url:
                    continue
                if "nofollow" in rel:
                    nofollow_in[target].add(url)
                elif followed_page:
                    final = redirects_to.get(target, target)
                    inbound[final].add(url)
                    graph[url].add(final)
            else:
                if www_variant(t_host, site.host.lower()):
                    variant = True
                check = c.link_checks.get(target)
                if (
                    check is not None
                    and check.kind == "external_link"
                    and check.status in ("ok", "broken", "redirected")
                ):
                    external_checked = True
                    if check.status == "broken":
                        broken_external = True
        rule("links.site_variant").checked += 1
        if variant:
            rule("links.site_variant").subjects.add(url)
        if external_checked:
            rule("links.broken_external").checked += 1
            if broken_external:
                rule("links.broken_external").subjects.add(url)
    for target in linked_targets:
        record = c.addresses.get(target)
        if record is None or record.http_status is None:
            continue
        busy = rate_limited(record)
        if not busy:
            rule("links.broken_internal").checked += 1
        rule("links.to_redirect").checked += 1
        end = end_status(record) if answered_redirect(record) else None
        if busy and answered_redirect(record):
            rule("links.to_redirect").subjects.add(target)  # not judged broken; it is a redirect
        elif busy:
            pass
        elif record.http_status >= 400 or (end is not None and end >= 400):
            rule("links.broken_internal").subjects.add(target)
        elif answered_redirect(record):
            rule("links.to_redirect").subjects.add(target)
    complete = c.crawl.coverage == "complete" or c.crawl.reviewed_coverage == "complete"
    for url in indexable:
        if url == home:
            continue
        if nofollow_in.get(url):
            rule("links.nofollow_internal").subjects.add(url)
        if complete:
            rule("links.nofollow_internal").checked += 1
            if c.addresses[url].in_sitemap:
                rule("links.sitemap_only").checked += 1
                if not (inbound.get(url, set()) - {url}):
                    rule("links.sitemap_only").subjects.add(url)
    if not complete:
        rule("links.sitemap_only").note = rule("links.deep_page").note = "coverage not complete: not checked"
    depth = {home: 0} if home in pages else {}
    frontier = [home] if home in pages else []
    while frontier:
        nxt = []
        for u in frontier:
            for v in graph.get(u, ()):
                if v not in depth:
                    depth[v] = depth[u] + 1
                    nxt.append(v)
        frontier = nxt
    for url in indexable:
        if url in depth:
            rule("links.deep_page").checked += 1
            if depth[url] > 3 and complete:
                rule("links.deep_page").subjects.add(url)

    # Structured data
    for url, page in pages.items():
        blocks = [
            s
            for s in page.doc.scripts
            if (s.get("type") or "").split(";")[0].strip().lower() == "application/ld+json"
        ]
        if not blocks:
            continue
        for rid in (
            "schema.invalid_json",
            "schema.over_limits",
            "schema.missing_context",
            "schema.missing_type",
            "schema.incomplete",
        ):
            rule(rid).checked += 1
        items_checked = 0
        for block in blocks:
            text = block["_text"]
            if len(text) > 1_000_000:
                rule("schema.over_limits").subjects.add(url)
                continue
            if not text.strip():
                rule("schema.invalid_json").subjects.add(url)
                continue
            try:
                data = json.loads(text)
            except ValueError:
                rule("schema.invalid_json").subjects.add(url)
                continue
            tops = data if isinstance(data, list) else [data]
            for top in tops:
                if not isinstance(top, dict):
                    continue
                block_context = "@context" in top
                members = (
                    [top]
                    if "@graph" not in top
                    else [g for g in top.get("@graph") or [] if isinstance(g, dict)]
                )
                if "@graph" in top and ("@type" in top):
                    members.insert(0, top)
                for item in members:
                    items_checked += 1
                    if items_checked > 50:
                        break
                    if "@context" not in item and not block_context:
                        rule("schema.missing_context").subjects.add(url)
                    if "@type" not in item:
                        rule("schema.missing_type").subjects.add(url)
                    types = item.get("@type")
                    types = types if isinstance(types, list) else [types]
                    for t in types:
                        for needed in SCHEMA_REQUIRED.get(str(t), []):
                            if not any(k in item for k in needed):
                                rule("schema.incomplete").subjects.add(url)

    # Sitemaps
    read_states = ("read", "ok", "fetched", "parsed")
    read = [s for s in c.sitemaps if s.status in read_states]
    rule("sitemap.none").checked = 1
    if not read:
        rule("sitemap.none").subjects.add("site")
    for s in c.sitemaps:
        rule("sitemap.failed").checked += 1
        if s.status == "failed" and not (s.source == "default" and s.http_status == 404):
            rule("sitemap.failed").subjects.add(norm(s.url) or s.url)
        if s.status == "invalid":
            rule("sitemap.invalid").subjects.add(norm(s.url) or s.url)
        if s.entries > 50_000:
            rule("sitemap.truncated").subjects.add(norm(s.url) or s.url)
        if s.status == "skipped" and "another site" in (s.message or ""):
            rule("sitemap.other_host").subjects.add(norm(s.url) or s.url)
        if s.rejected:
            rule("sitemap.entry_invalid").subjects.add(norm(s.url) or s.url)
    rule("sitemap.not_in_robots").checked = 1
    if (
        c.robots is not None
        and not c.robots.sitemaps
        and any(s.source == "default" and s.status in read_states for s in c.sitemaps)
    ):
        rule("sitemap.not_in_robots").subjects.add("site")
    listed = {u: a for u, a in c.addresses.items() if a.in_sitemap}
    for url, a in listed.items():
        if a.http_status is not None:
            if a.http_status != 429:
                rule("sitemap.entry_error").checked += 1
            rule("sitemap.entry_redirect").checked += 1
            if answered_redirect(a):
                rule("sitemap.entry_redirect").subjects.add(url)
            elif a.http_status >= 400 and a.http_status != 429:
                rule("sitemap.entry_error").subjects.add(url)
        if c.robots is not None:
            rule("sitemap.entry_blocked").checked += 1
            if any(
                c.robots.blocks(agent, path_of(url))
                for agent in crawler_agents()
                if not c.robots.blocks_all(agent)
            ):
                rule("sitemap.entry_blocked").subjects.add(url)
        page = pages.get(url)
        if page is not None:
            rule("sitemap.entry_noindex").checked += 1
            if noindex(page):
                rule("sitemap.entry_noindex").subjects.add(url)
            rule("sitemap.entry_not_canonical").checked += 1
            target = next((t for t in canonical_tags(page) if t), None) or next(
                (t for t in header_canonicals(page) if t), None
            )
            if target and target != url:
                rule("sitemap.entry_not_canonical").subjects.add(url)
    all_read = bool(read) and all(
        s.status in read_states and not (s.not_recorded or 0)
        for s in c.sitemaps
        if not (s.source == "default" and s.http_status == 404)
    )
    for url, page in pages.items():
        if all_read and not noindex(page) and self_canonical(page):
            rule("sitemap.page_missing").checked += 1
            if not c.addresses[url].in_sitemap:
                rule("sitemap.page_missing").subjects.add(url)
    if not all_read:
        rule("sitemap.page_missing").note = "not every sitemap read in full: not checked"

    # Identical and near-duplicate pages, thin and hard-to-read pages
    by_hash: dict[str, set[str]] = defaultdict(set)
    for url, page in pages.items():
        if not noindex(page) and self_canonical(page):
            by_hash[hashlib.sha256(page.raw).hexdigest()].add(url)
    rule("page.exact_duplicate").checked = sum(len(g) for g in by_hash.values())
    rule("page.exact_duplicate").subjects = {frozenset(g) for g in by_hash.values() if len(g) > 1}
    identical = {u for g in rule("page.exact_duplicate").subjects for u in g}
    texts = main_texts(pages)
    counts: dict[str, int] = defaultdict(int)
    for page in pages.values():
        for block in set(page.doc.blocks):
            counts[block] += 1
    template = {b for b, n in counts.items() if n >= 3 and n >= len(pages) / 2}
    eligible = [u for u in indexable if u not in jsl]
    for url in eligible:
        rule("content.thin").checked += 1
        if counted(texts[url]) < 150:
            rule("content.thin").subjects.add(url)
        page = pages[url]
        if (page.doc.lang or "").strip().lower().startswith("en"):
            running = running_text(page, template)
            words = sum(len(b.split()) for b in running)
            if words >= 100:
                rule("content.readability").checked += 1
                score = flesch(" ".join(running))
                if score is not None and score < 30:
                    rule("content.readability").subjects.add(url)
    candidates = [u for u in eligible if counted(texts[u]) >= 50 and u not in identical]
    sets = {u: shingles(texts[u]) for u in candidates}
    parent = {u: u for u in candidates}

    def find(u):
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u

    for i, u in enumerate(candidates):
        for v in candidates[i + 1 :]:
            a, b = sets[u], sets[v]
            if a and b and len(a & b) / len(a | b) >= 0.9:
                parent[find(u)] = find(v)
    clusters: dict[str, set[str]] = defaultdict(set)
    for u in candidates:
        clusters[find(u)].add(u)
    rule("content.near_duplicate").checked = len(candidates)
    rule("content.near_duplicate").subjects = {frozenset(g) for g in clusters.values() if len(g) > 1}

    # Rendering, compared with the stored render comparisons only
    for url, r in c.renders.items():
        if r.status != "rendered" or r.comparison is None:
            continue
        if r.navigated_to:
            rule("javascript.redirect").checked += 1
            page = pages.get(url)
            if page is not None and not refresh(page):
                rule("javascript.redirect").subjects.add(url)
            continue
        raw, rendered = r.comparison.get("raw") or {}, r.comparison.get("rendered") or {}
        for rid in (
            "javascript.content_after_rendering",
            "javascript.links_after_rendering",
            "javascript.indexing_tags_changed",
            "javascript.metadata_changed",
        ):
            rule(rid).checked += 1
            rule(rid).limited = True
        rw, rr = raw.get("words") or 0, rendered.get("words") or 0
        if rr - rw >= 100 and rr >= 1.5 * rw:
            rule("javascript.content_after_rendering").subjects.add(url)
        if (r.comparison.get("renderedOnlyLinks") or 0) >= 3:
            rule("javascript.links_after_rendering").subjects.add(url)
        if raw.get("canonical") != rendered.get("canonical") or raw.get("robots") != rendered.get("robots"):
            rule("javascript.indexing_tags_changed").subjects.add(url)
        if any(raw.get(k) != rendered.get(k) for k in ("title", "description", "h1")):
            rule("javascript.metadata_changed").subjects.add(url)
        rule("javascript.scripts_blocked_by_robots").checked += 1
        if c.robots is not None and any(
            c.robots.blocks("googlebot", path_of(u)) for u in (r.robots_blocked or [])[:20]
        ):
            rule("javascript.scripts_blocked_by_robots").subjects.add(url)
    for rid in ("javascript.redirect", "javascript.scripts_blocked_by_robots", "page.javascript_likely"):
        rule(rid).limited = True
    rule("page.javascript_likely").subjects = set(jsl)
    rule("page.javascript_likely").checked = len(pages)
    rule("page.javascript_likely").note = "ZoiQuest's own judgement, reviewed by hand"
    return out


# ZoiQuest's side, and the comparison


def reported(c: Crawled) -> dict[str, set]:
    out: dict[str, set] = defaultdict(set)
    for f in c.findings:
        if f.subject == "group":
            members = frozenset(norm(i["url"]) for i in (f.evidence.get("pages") or {}).get("items", []))
            out[f.rule_id].add(members)
        elif f.subject == "site":
            out[f.rule_id].add("site")
        else:
            out[f.rule_id].add(norm(f.url) or f.url)
    return out


def compare(c: Crawled) -> dict:
    expected = reference(c)
    found = reported(c)
    import app.checks.rules  # noqa: F401, PLC0415
    from app.checks.engine import RULES  # noqa: PLC0415  the rule list only, for ids and severities

    rows = {}
    for rule_id, definition in RULES.items():
        e = expected.get(rule_id, Expected())
        z = found.get(rule_id, set())
        rr = c.rule_results.get(rule_id)
        agree = z & e.subjects
        rows[rule_id] = {
            "severity": definition.severity,
            "state": rr.state if rr else None,
            "zoiquest": {
                "subjects": rr.subjects if rr else None,
                "passed": rr.passed if rr else None,
                "findings": len(z),
                "notChecked": rr.not_checked if rr else None,
                "notApplicable": rr.not_applicable if rr else None,
                "notCheckedReasons": rr.not_checked_reasons if rr else None,
                "checked": (rr.errors + rr.warnings + rr.passed) if rr else None,
            },
            "reference": {
                "checked": e.checked,
                "expected": len(e.subjects),
                "note": e.note,
                "limited": e.limited,
            },
            "agree": sorted(map(_key, agree)),
            "candidateFalsePositives": sorted(map(_key, z - e.subjects)),
            "candidateMisses": sorted(map(_key, e.subjects - z)),
        }
    return {
        "crawl": str(c.crawl.id),
        "site": c.site.origin,
        "ruleset": c.run.ruleset_version if c.run else None,
        "coverage": c.crawl.reviewed_coverage or c.crawl.coverage,
        "pagesRead": len(c.pages),
        "addresses": len(c.addresses),
        "rules": rows,
    }


# Evidence review: does each finding's evidence name the right address, element and value?


def _squash(value) -> str:
    return " ".join((value or "").split())


def _addressed(image: dict) -> bool:
    return bool(
        image.get("src")
        or image.get("data-src")
        or image.get("srcset")
        or image.get("data-srcset")
        or any(image.get("_picture_sources") or [])
    )


def _image_urls(page: Page, images: list[dict]) -> set[str]:
    urls = set()
    for image in images:
        for key in ("src", "data-src"):
            if image.get(key):
                urls.add(readable(image[key], page.base or page.url))
        for key in ("srcset", "data-srcset"):
            for part in (image.get(key) or "").split(","):
                if part.split():
                    urls.add(readable(part.split()[0], page.base or page.url))
    return urls


def _items(evidence: dict, key: str) -> list:
    value = evidence.get(key)
    if isinstance(value, dict):
        return value.get("items") or []
    return value or []


def _blocked_rules(c: Crawled) -> set[tuple[str, str]]:
    """(agent, "Disallow: pattern") for each rule of robots.txt."""
    out = set()
    for agents, rules in c.robots.groups if c.robots else []:
        for allow, pattern in rules:
            for agent in agents:
                out.add((agent, f"{'Allow' if allow else 'Disallow'}: {pattern}"))
    return out


def check_evidence(c: Crawled, f, mains: dict[str, list[str]]) -> tuple[bool | None, str]:
    """True when the evidence matches the stored response, False when it does not, None when this
    review cannot tell (with the reason)."""
    ev, rid = f.evidence or {}, f.rule_id
    page = c.pages.get(f.url) if f.url else None
    record = c.addresses.get(f.url) if f.url else None
    if not ev:
        return False, "no evidence"
    if f.subject == "page" and record is None:
        return False, "the address is not one the crawl recorded"
    needs_page = not rid.startswith(
        (
            "http.rate_limited",
            "links.to_redirect",
            "redirect.",
            "sitemap.entry_redirect",
            "index.robots_blocked_linked",
            "sitemap.entry_blocked",
        )
    )
    if f.subject == "page" and needs_page and page is None:
        return None, "the page is not stored"
    if rid == "meta.title_length":
        title = _squash(page.doc.titles[0]) if page.doc.titles else ""
        return ev.get("title") == title and ev.get("characters") == len(
            title
        ), f"{ev.get('characters')} vs {len(title)}"
    if rid == "meta.description_length":
        tags = meta_named(page, "description")
        text = _squash(tags[0].get("content")) if tags else ""
        same = ev.get("description") == text or (ev.get("description") or "\0").rstrip("…") in text
        return same and ev.get("characters") == len(text), f"{ev.get('characters')} vs {len(text)}"
    if rid in ("meta.description_missing", "meta.description_empty", "meta.description_multiple"):
        tags = meta_named(page, "description")
        ok = ev.get("descriptionTags") == len(tags)
        if rid == "meta.description_empty":
            ok = ok and all(not _squash(t.get("content")) for t in tags)
        return ok, f"{ev.get('descriptionTags')} vs {len(tags)}"
    if rid in ("headings.h1_missing", "headings.h1_empty", "headings.h1_multiple"):
        h1 = [(text, image) for level, text, image in page.doc.headings if level == 1]
        if rid == "headings.h1_multiple":
            listed = _items(ev, "h1")
            total = (ev.get("h1") or {}).get("total")
            return total == len(h1) and listed == [t for t, _ in h1][: len(listed)], f"{total} vs {len(h1)}"
        ok = ev.get("h1Elements") == len(h1)
        if rid == "headings.h1_empty":
            ok = ok and any(not t and not image for t, image in h1)
        return ok, f"{ev.get('h1Elements')} vs {len(h1)}"
    if rid == "headings.skipped_level":
        levels = [level for level, _, _ in page.doc.headings]
        skips = [(a, b) for a, b in zip(levels, levels[1:], strict=False) if b > a + 1]
        listed = [(int(s["from"][1]), int(s["to"][1])) for s in _items(ev, "skips")]
        total = (ev.get("skips") or {}).get("total")
        ok = total == len(skips) and all(s in skips for s in listed) and ev.get("headings") == len(levels)
        return ok, f"skips {total} vs {len(skips)}, headings {ev.get('headings')} vs {len(levels)}"
    if rid in ("content.thin", "content.readability"):
        words = counted(mains.get(f.url, []))
        return ev.get("mainTextWords") == words, f"{ev.get('mainTextWords')} vs {words}"
    if rid == "hreflang.duplicate_code":
        tags = hreflang_all(page)
        ok = all(
            sorted({u for code_, u in tags if code_.lower() == code.lower()}) == sorted(urls)
            for code, urls in (ev.get("codes") or {}).items()
        )
        return ok, json.dumps(ev.get("codes"))[:120]
    if rid == "hreflang.missing_self":
        tags = hreflang_all(page)
        return ev.get("hreflangTags") == len(tags) and all(
            u != page.url for _, u in tags
        ), f"{ev.get('hreflangTags')} vs {len(tags)}"
    if rid == "hreflang.missing_x_default":
        codes = sorted({code.lower() for code, _ in hreflang_all(page)})
        return sorted(
            ev.get("languages") or []
        ) == codes and "x-default" not in codes, f"{len(ev.get('languages') or [])} vs {len(codes)}"
    if rid in ("hreflang.on_non_canonical", "sitemap.entry_not_canonical"):
        target = first_canonical(page)
        return ev.get("canonical") == target and target != page.url, f"{ev.get('canonical')} vs {target}"
    if rid == "http.large_html":
        return ev.get("bytes") == len(page.raw), f"{ev.get('bytes')} vs {len(page.raw)}"
    if rid == "http.rate_limited":
        return ev.get(
            "httpStatus"
        ) == record.http_status == 429, f"{ev.get('httpStatus')} vs {record.http_status}"
    if rid in ("images.alt_missing", "images.missing_size", "images.no_src"):
        images = page.doc.images
        if rid == "images.no_src":
            expected = [i for i in images if not _addressed(i)]
            total = (ev.get("images") or {}).get("total")
            if any(item is not None for item in _items(ev, "images")):
                return False, "an image with an address is listed"
            return total == len(
                expected
            ), f"{total} vs {len(expected)}; the images are listed without anything to find them by"
        if rid == "images.alt_missing":
            expected = [i for i in images if "alt" not in i and _addressed(i)]
        else:
            expected = [i for i in images if _addressed(i) and not (i.get("width") and i.get("height"))]
        allowed = _image_urls(page, expected)
        listed = [u for u in _items(ev, "images") if u is not None]
        wrong = [u for u in listed if u not in allowed]
        return not wrong, f"{len(listed)} listed, {len(wrong)} not matching: {wrong[:2]}"
    if rid == "images.linked_no_name":
        hrefs = {readable(a.href, page.base or page.url) for a in page.doc.anchors if a.href}
        listed = [i.get("href") for i in _items(ev, "links")]
        return all(h in hrefs for h in listed), f"{len(listed)} links"
    if rid == "images.large_file":
        wrong = []
        for item in _items(ev, "largeImages"):
            check = c.link_checks.get(item.get("url"))
            if check is None or check.content_length != item.get("bytes"):
                wrong.append(item.get("url"))
        return not wrong, f"{len(_items(ev, 'largeImages'))} images, {len(wrong)} not matching"
    if rid in ("index.noindex", "index.nofollow_page"):
        contents = {
            _squash(m.get("content")).lower()
            for m in page.doc.metas
            if (m.get("name") or "").strip().lower() in ("robots", "googlebot", "bingbot")
        }
        listed = [_squash(v).lower() for values in (ev.get("metaTags") or {}).values() for v in values]
        holds = noindex(page) if rid == "index.noindex" else nofollow(page)
        return holds and all(v in contents for v in listed), f"{listed}"
    if rid in ("index.robots_blocked_linked", "sitemap.entry_blocked"):
        rules = _blocked_rules(c)
        wrong = [b for b in ev.get("blocked") or [] if (b.get("group"), b.get("rule")) not in rules]
        return not wrong, f"{len(ev.get('blocked') or [])} rules, {len(wrong)} not in robots.txt"
    if rid == "links.broken_external":
        wrong = []
        for item in _items(ev, "brokenLinks"):
            check = c.link_checks.get(item.get("url"))
            if check is None or check.http_status != item.get("status"):
                wrong.append(item.get("url"))
        return not wrong, f"{len(_items(ev, 'brokenLinks'))} links, {len(wrong)} not matching"
    if rid == "links.site_variant":
        hrefs = {readable(a.href, page.base or page.url) for a in page.doc.anchors if a.href}
        listed = _items(ev, "links")
        return all(u in hrefs for u in listed), f"{len(listed)} links"
    if rid in ("links.to_redirect", "redirect.temporary", "sitemap.entry_redirect"):
        return ev.get(
            "chain"
        ) == record.chain, f"{len(ev.get('chain') or [])} steps vs {len(record.chain or [])}"
    if rid in ("meta.title_duplicate", "meta.description_duplicate", "content.near_duplicate"):
        members = [i.get("url") if isinstance(i, dict) else i for i in _items(ev, "pages")]
        stored = [c.pages.get(m) for m in members]
        if any(p is None for p in stored):
            return False, "a member page is not stored"
        if rid == "content.near_duplicate":
            return (
                None,
                f"{len(members)} stored pages; the group is matched by the reference comparison, "
                "its similarity is not",
            )
        if rid == "meta.title_duplicate":
            values = {_squash(p.doc.titles[0]) if p.doc.titles else "" for p in stored}
        else:
            values = {_squash((meta_named(p, "description") or [{}])[0].get("content")) for p in stored}
        return len(values) == 1, f"{len(members)} pages, {len(values)} distinct values"
    if rid == "meta.social_missing":
        return all(not meta_property(page, tag) for tag in ev.get("missing") or []), f"{ev.get('missing')}"
    if rid in ("schema.missing_type", "schema.missing_context"):
        blocks = [
            s for s in page.doc.scripts if (s.get("type") or "").strip().lower() == "application/ld+json"
        ]
        wrong = []
        for item in _items(ev, "items"):
            index = item.get("block")
            try:
                data = json.loads(blocks[index - 1]["_text"]) if index and index <= len(blocks) else None
            except ValueError:
                data = None
            key = "@type" if rid == "schema.missing_type" else "@context"
            if not isinstance(data, dict) or key in data:
                wrong.append(index)
        return not wrong, f"{len(_items(ev, 'items'))} blocks, {len(wrong)} not matching (block {wrong[:3]})"
    if rid == "sitemap.entry_invalid":
        refused = _items(ev, "refused")
        wrong = [
            i
            for i in refused
            if i.get("reason") == "outside_site" and host(i.get("url") or "") == c.site.host
        ]
        return not wrong, f"{len(refused)} entries listed"
    if rid == "sitemap.not_in_robots":
        listed = {s.strip() for s in (c.robots.sitemaps if c.robots else [])}
        return ev.get("sitemap") not in listed, f"{ev.get('sitemap')} vs robots.txt lists {len(listed)}"
    if rid == "sitemap.entry_noindex":
        return noindex(page), "noindex" if noindex(page) else "not noindex"
    if rid.startswith("javascript."):
        render = c.renders.get(f.url)
        if render is None:
            return False, "no stored render comparison"
        if rid == "javascript.metadata_changed" and "h1" in (ev.get("changed") or {}):
            h1 = [t for level, t, _ in page.doc.headings if level == 1]
            raw = (ev["changed"]["h1"] or {}).get("html")
            return raw == (h1[0] if h1 else None), f"html h1 {raw!r} vs {h1[:1]}"
        if rid == "javascript.links_after_rendering":
            hrefs = {readable(a.href, page.base or page.url) for a in page.doc.anchors if a.href}
            listed = ev.get("examples") or []
            in_html = [u for u in listed if u in hrefs]
            return not in_html, f"{len(listed)} examples, {len(in_html)} already in the HTML"
        if rid == "javascript.scripts_blocked_by_robots":
            listed = _items(ev, "blocked")
            free = [u for u in listed if not any(c.robots.blocks(a, path_of(u)) for a in crawler_agents())]
            return bool(
                c.robots
            ) and not free, f"{len(listed)} scripts, {len(free)} not blocked by robots.txt"
        return None, "checked against the stored render comparison only"
    return None, "no evidence check for this rule"


def evidence_review(c: Crawled, per_rule: int = 5) -> dict:
    """Up to per_rule findings of each rule, chosen with a fixed seed, checked against the stored
    responses."""
    mains = main_texts(c.pages)
    by_rule: dict[str, list] = defaultdict(list)
    for f in c.findings:
        by_rule[f.rule_id].append(f)
    out = {}
    for rule_id, found in sorted(by_rule.items()):
        found = sorted(found, key=lambda f: (f.url or "", f.fingerprint))
        sample = random.Random(f"{c.site.origin}|{rule_id}").sample(found, min(per_rule, len(found)))  # noqa: S311
        rows = []
        for f in sample:
            ok, detail = check_evidence(c, f, mains)
            rows.append({"url": f.url, "subject": f.subject, "ok": ok, "detail": detail})
        out[rule_id] = {
            "findings": len(found),
            "reviewed": len(rows),
            "matching": sum(r["ok"] is True for r in rows),
            "notMatching": sum(r["ok"] is False for r in rows),
            "cannotTell": sum(r["ok"] is None for r in rows),
            "rows": rows,
        }
    return out


def _key(value) -> str:
    return " | ".join(sorted(value)) if isinstance(value, frozenset) else str(value)


def export_baseline(c: Crawled) -> dict:
    """The complete check run as stored: every rule result and every finding with its evidence."""
    return {
        "crawl": str(c.crawl.id),
        "site": c.site.origin,
        "run": {"id": c.run.id, "ruleset": c.run.ruleset_version, "status": c.run.status},
        "ruleResults": {
            k: {
                "state": r.state,
                "severity": r.severity,
                "subjects": r.subjects,
                "passed": r.passed,
                "errors": r.errors,
                "warnings": r.warnings,
                "notChecked": r.not_checked,
                "notApplicable": r.not_applicable,
                "findings": r.findings,
                "notCheckedReasons": r.not_checked_reasons,
                "notApplicableReasons": r.not_applicable_reasons,
                "note": r.note,
            }
            for k, r in sorted(c.rule_results.items())
        },
        "findings": [
            {
                "rule": f.rule_id,
                "severity": f.severity,
                "kind": f.kind,
                "subject": f.subject,
                "url": f.url,
                "fingerprint": f.fingerprint,
                "evidence": f.evidence,
            }
            for f in sorted(c.findings, key=lambda f: (f.rule_id, f.url or "", f.fingerprint))
        ],
    }


def summarize(folder: Path, review_file: Path | None) -> dict:
    """Per rule and per site: true and false positives, misses, precision and recall, after the review.

    The review lists a verdict for each candidate: reference_error (ZoiQuest was right), false_positive,
    missed, or borderline (an estimate on either side of a threshold; left out of the figures). It can
    also overrule an agreement, where both followed the same wrong reading (false_positive or
    borderline on an agreed key), and add a miss that neither reported (missed, on any other key)."""
    verdicts: dict[tuple[str, str, str], dict] = {}
    if review_file and review_file.exists():
        for item in json.loads(review_file.read_text(encoding="utf-8")):
            verdicts[(item["site"], item["rule"], item["key"])] = item
    per_rule: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    per_site: dict[str, dict] = {}
    unreviewed = []
    for path in sorted(folder.glob("*.reference.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        site = data["site"]
        totals = defaultdict(int)
        for rule_id, row in data["rules"].items():
            tp, fp, fn, borderline = len(row["agree"]), 0, 0, 0
            for key in row["agree"]:
                v = verdicts.get((site, rule_id, key), {}).get("verdict")
                if v == "false_positive":
                    tp, fp = tp - 1, fp + 1
                elif v == "borderline":
                    tp, borderline = tp - 1, borderline + 1
            seen = set(row["agree"]) | set(row["candidateFalsePositives"]) | set(row["candidateMisses"])
            fn += sum(
                1
                for (s, rid, key), item in verdicts.items()
                if s == site and rid == rule_id and key not in seen and item["verdict"] == "missed"
            )
            for kind, keys in (("fp", row["candidateFalsePositives"]), ("fn", row["candidateMisses"])):
                for key in keys:
                    verdict = verdicts.get((site, rule_id, key))
                    if verdict is None:
                        unreviewed.append((site, rule_id, kind, key))
                        continue
                    v = verdict["verdict"]
                    if v == "reference_error":
                        tp += kind == "fp"
                    elif v == "false_positive":
                        fp += 1
                    elif v == "missed":
                        fn += 1
                    elif v == "borderline":
                        borderline += 1
            r = per_rule[rule_id]
            checked = row["zoiquest"]["checked"] or 0
            r["checked"] += checked
            r["tp"] += tp
            r["fp"] += fp
            r["fn"] += fn
            r["borderline"] += borderline
            state = row["state"]
            if tp + fp + fn:
                r["sitesExercised"] += 1
            elif state in ("incomplete", "not_checked") or not checked:
                r["sitesIncomplete"] += 1
            else:
                r["sitesNotExercised"] += 1
            r["severity"] = row["severity"]
            for k, v in (("tp", tp), ("fp", fp), ("fn", fn), ("borderline", borderline)):
                totals[k] += v
        totals["pagesRead"] = data["pagesRead"]
        per_site[site] = dict(totals)
    for r in per_rule.values():
        r["exercised"] = (
            "exercised"
            if r["sitesExercised"]
            else ("not exercised" if r["sitesNotExercised"] else "incomplete")
        )
        r["precision"] = round(r["tp"] / (r["tp"] + r["fp"]), 4) if r["tp"] + r["fp"] else None
        r["recall"] = round(r["tp"] / (r["tp"] + r["fn"]), 4) if r["tp"] + r["fn"] else None
    tp = sum(r["tp"] for r in per_rule.values())
    fp = sum(r["fp"] for r in per_rule.values())
    fn = sum(r["fn"] for r in per_rule.values())
    for s in per_site.values():
        s["precision"] = round(s["tp"] / (s["tp"] + s["fp"]), 4) if s["tp"] + s["fp"] else None
        s["recall"] = round(s["tp"] / (s["tp"] + s["fn"]), 4) if s["tp"] + s["fn"] else None
    return {
        "overall": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
            "rulesExercised": sum(r["exercised"] == "exercised" for r in per_rule.values()),
            "rules": len(per_rule),
        },
        "perSite": per_site,
        "perRule": {k: dict(v) for k, v in sorted(per_rule.items())},
        "unreviewed": unreviewed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--crawl", action="append", default=[])
    parser.add_argument("--out")
    parser.add_argument("--export-baseline")
    parser.add_argument("--summarize", help="a folder of *.reference.json files")
    parser.add_argument("--review", help="the review decisions (JSON)")
    parser.add_argument("--evidence", help="a folder for the evidence review of up to 5 findings per rule")
    args = parser.parse_args(argv)
    if args.summarize:
        result = summarize(Path(args.summarize), Path(args.review) if args.review else None)
        path = Path(args.summarize) / "summary.json"
        path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result["overall"]), f"unreviewed {len(result['unreviewed'])}", "->", path)
    for crawl_id in args.crawl:
        c = load(crawl_id)
        name = c.site.host.replace(":", "_")
        if args.export_baseline:
            target = Path(args.export_baseline)
            target.mkdir(parents=True, exist_ok=True)
            path = target / f"{name}.json"
            path.write_text(
                json.dumps(export_baseline(c), indent=1, ensure_ascii=False, default=str), encoding="utf-8"
            )
            print(f"{c.site.origin}: rule set {c.run.ruleset_version}, {len(c.findings)} findings -> {path}")
        if args.evidence:
            target = Path(args.evidence)
            target.mkdir(parents=True, exist_ok=True)
            result = evidence_review(c)
            path = target / f"{name}.evidence.json"
            path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
            counts = {
                k: sum(r[k] for r in result.values())
                for k in ("reviewed", "matching", "notMatching", "cannotTell")
            }
            print(f"{c.site.origin}: evidence {counts} -> {path}")
        if args.out:
            target = Path(args.out)
            target.mkdir(parents=True, exist_ok=True)
            result = compare(c)
            path = target / f"{name}.reference.json"
            path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
            fp = sum(len(r["candidateFalsePositives"]) for r in result["rules"].values())
            fn = sum(len(r["candidateMisses"]) for r in result["rules"].values())
            ok = sum(len(r["agree"]) for r in result["rules"].values())
            print(
                f"{c.site.origin}: {len(c.pages)} pages, agree {ok}, candidate false positives {fp}, "
                f"candidate misses {fn} -> {path}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
