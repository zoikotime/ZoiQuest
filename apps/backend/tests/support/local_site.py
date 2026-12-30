"""ZoiQuest's local test website: fixed pages plus addresses that misbehave on purpose.

It listens on 127.0.0.1 only. Run it by hand from apps/backend with
    .venv\\Scripts\\python -m tests.support.local_site --port 18765
and set ZQ_LOCAL_TEST_SITES={"shop.zoiquest.test": 18765} so the backend may fetch it.
"""

import argparse
import gzip
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGES = Path(__file__).resolve().parents[1] / "fixtures" / "test-site"
SIGNALS_FULL = (Path(__file__).resolve().parents[1] / "fixtures" / "signals-full.html").read_text(
    encoding="utf-8"
)
ROUTES = {"/": "index.html", "/about": "about.html", "/products": "products.html"}


NOUNS = ("tree", "road", "lake", "door", "song", "cat", "boat", "hill", "cup", "bird", "farm", "kite")
ADJECTIVES = ("green", "warm", "small", "calm", "bright", "old", "soft", "quick", "kind", "tall", "wide")


def simple_text(words: int, seed: int) -> str:
    """Plain English sentences of short words, different for each seed, with exactly `words` words."""
    out: list[str] = []
    i = seed * 7
    while len(out) < words:
        noun, adjective = NOUNS[i % len(NOUNS)], ADJECTIVES[(i * 3 + seed) % len(ADJECTIVES)]
        out += f"The {noun} {i} is {adjective} today.".split()
        i += 1
    return " ".join(out[:words]).rstrip(".") + "."


def hard_text(words: int) -> str:
    """One very long sentence of long words: very difficult to read."""
    vocabulary = (
        "institutionalisation",
        "interdisciplinary",
        "notwithstanding",
        "characteristically",
        "organisational",
        "infrastructural",
        "unequivocally",
        "administratively",
    )
    return " ".join(vocabulary[i % len(vocabulary)] for i in range(words)) + "."


# The "analysis" tea shop: path -> (title, first heading, main text, links, extra head). Green tea
# and oolong are both teas; teaware and gift sets are both mostly about porcelain and do not link
# to each other; porcelain is a strong term of the story, teaware and gift pages, and no title or
# first heading names it; the kiln page's heading and text
# are about the kiln, its title is not; oolong, story, gifts, kiln and storage have one internal
# link each;
# private is noindex, print names green tea as its canonical, old redirects to green tea and
# missing is a 404.
_GREEN = (
    "Green tea leaves are steamed soon after picking, so green tea keeps a fresh grassy taste. Steep "
    "green tea in water below boiling, at a gentle temperature, for two or three minutes. A glass cup "
    "shows the pale green colour of the infusion. Good green tea can be steeped again, and each "
    "green infusion tastes a little different. "
)
_OOLONG = (
    "Oolong tea leaves are rolled and partly oxidised, so oolong sits between green and black tea. "
    "Steep oolong in water just below boiling, at a steady temperature, for three or four minutes. A "
    "small clay pot suits oolong, because the rolled leaves open slowly. Fine oolong can be "
    "steeped many times, and every oolong infusion changes. "
)
_BLACK = (
    "Black tea leaves are fully oxidised, which gives black tea its dark colour and strong flavour. "
    "Brew black tea with freshly boiled water and let it stand for four or five minutes. Many people "
    "add milk to black tea, and a sturdy mug is fine for it. Breakfast blends are usually black tea "
    "from Assam or Ceylon. "
)
_BREWING = (
    "Brewing tea well needs fresh water, the right heat and the right time. Brewing with water that "
    "is too hot makes delicate tea bitter, so let the kettle rest before brewing. Measure the leaves, "
    "warm the pot, and time each brewing with care. A brewing timer helps, because leaves left too "
    "long spoil any brewing. "
)
_STORY = (
    "Leafline began in a small pottery, where the founders made porcelain teapots by hand. Every "
    "porcelain teapot is thrown on a wheel, dried slowly and fired twice in a kiln. The clay for the "
    "porcelain comes from a quarry near the workshop, and the glaze is mixed in the same room. The "
    "workshop still makes each teapot and porcelain cup that the shop sells. "
)
_TEAWARE = (
    "Our teaware is porcelain: thin porcelain cups, porcelain pots with fine strainers, and porcelain "
    "jugs for serving. Porcelain keeps the heat steady and does not hold the flavour of earlier teas. "
    "Each porcelain piece is glazed inside and out, so it is easy to wash. "
)
_GIFTS = (
    "Gift sets pair a sampler of loose tea with porcelain cups. The larger box adds a porcelain pot, "
    "and every porcelain piece is wrapped in paper inside a wooden gift box. Gift sets can carry a "
    "printed card with your own message. "
)
_KILN = (
    "The kiln stands behind the workshop and is fired every second week. A firing in the kiln lasts "
    "two days: the kiln heats slowly, holds its heat overnight and then cools with the door shut. "
    "Opening the kiln too early cracks the glaze, so the potters wait for the kiln to cool. "
)
_STORAGE = (
    "Store tea in an airtight tin, away from light, heat and strong smells. Storage in a cool "
    "cupboard keeps delicate leaves fresh for months. Good storage matters most for delicate teas, "
    "and a tin with a tight lid is the simplest storage. "
)
_JSON_LD = (
    "<script type='application/ld+json'>"
    '{"@context": "https://schema.org", "@type": "Organization", "name": "Leafline"}</script>'
)
ANALYSIS_PAGES = {
    "/": ("Leafline tea", "Leafline tea",
          "Leafline sells loose leaf tea from small gardens, with guides to brewing and to each kind of tea.",
          [("/an/green", "Green tea"), ("/an/oolong", "Oolong"), ("/an/black", "Black tea"),
           ("/an/brewing", "Brewing"), ("/an/story", "Our story"), ("/an/teaware", "Teaware"),
           ("/an/gifts", "Gifts"), ("/an/kiln", "Visit us"), ("/an/private", "Notes"),
           ("/an/print", "Print"), ("/an/old", "Old address"), ("/an/missing", "Gone")], _JSON_LD),
    "/an/green": ("Green tea", "Green tea", _GREEN * 4, [("/", "Home"), ("/an/brewing", "Brewing")], ""),
    "/an/oolong": ("Oolong tea", "Oolong tea", _OOLONG * 4, [("/", "Home")], ""),
    "/an/black": ("Black tea", "Black tea", _BLACK * 4, [("/", "Home"), ("/an/brewing", "Brewing")], ""),
    "/an/brewing": ("Brewing guide", "Brewing guide", _BREWING * 4,
                    [("/", "Home"), ("/an/green", "Green tea"), ("/an/black", "Black tea"),
                     ("/an/storage", "Storage")], ""),
    "/an/story": ("Our story", "Our story", _STORY * 4, [("/", "Home"), ("/an/teaware", "Teaware")], ""),
    "/an/teaware": ("Teaware", "Teaware", _TEAWARE * 4, [("/", "Home")], ""),
    "/an/gifts": ("Gift sets", "Gift sets", _GIFTS * 4, [("/", "Home")], ""),
    "/an/kiln": ("Visit us", "The kiln", _KILN * 4, [("/", "Home")], ""),
    "/an/storage": ("Tea storage", "Tea storage", _STORAGE * 3, [("/", "Home")], ""),
    "/an/private": ("Private notes", "Private notes", "Notes for the team about orders and deliveries.",
                    [("/", "Home")], "<meta name='robots' content='noindex'>"),
    "/an/print": ("Green tea, printable", "Green tea, printable", "Printable notes on green tea.",
                  [("/", "Home")], "<link rel='canonical' href='/an/green'>"),
    "/an/old": None,
    "/an/missing": None,
}  # fmt: skip

# The "render" home page's script: it adds a heading, 240 words and six links, and tries to reach a
# loopback port and the cloud metadata address, which the renderer must refuse.
RENDER_SCRIPT = """
const app = document.getElementById("app");
const words = "tea leaves brewing water ".repeat(60);
const links = [1, 2, 3, 4, 5, 6].map((n) => `<a href="/js/page-${n}">Page ${n}</a>`).join(" ");
app.innerHTML = `<h2>Built by the script</h2><p>${words}</p><p>${links}</p>`;
fetch("http://127.0.0.1:5434/").catch(() => {});
fetch("http://169.254.169.254/latest/meta-data/").catch(() => {});
"""

# Pages of the "resources" site that its sitemap lists and no followed link reaches.
RESOURCE_SITEMAP_ONLY = (
    "/res/sitemap-only",
    "/res/nofollow-only",
    "/res/from-nofollow-page",
    "/res/noindex-listed",
    "/res/canonical-elsewhere",
)


@dataclass
class SiteState:
    """What the site serves for ownership proof, changed by tests."""

    well_known: str | None = None
    meta_token: str | None = None
    well_known_redirect: bool = False
    other_origin: str = ""
    # Crawl behaviour.
    origin: str = "http://shop.zoiquest.test:18765"
    # normal, missing, forbidden, error, slow, redirect_out, search_engines, or no_zoiquestbot (which
    # disallows the whole site to ZoiQuestBot only).
    robots_mode: str = "normal"
    crawl_delay: float | None = None
    sitemap_mode: str = "normal"  # normal, missing, xxe, records, resources, many
    # Lists the "resources" sitemap in reverse, its sitemap-only pages first.
    sitemap_reversed: bool = False
    pages_fail: bool = False  # every ordinary page answers 503
    # Ordinary pages answer this status instead (such as 403 or 429), the first refuse_times times
    # (None: every time), with refuse_headers (such as Retry-After), once refuse_after pages have
    # been answered normally. refused counts those answers.
    refuse_status: int | None = None
    refuse_times: int | None = None
    refuse_headers: dict[str, str] = field(default_factory=dict)
    refuse_after: int = 0
    refused: int = 0
    # What "/" serves: "normal"; "small", a page with one link to a page without links;
    # "corrections", a page linking to the extraction test pages; "signals", to the page-signal pages;
    # "redirect_other", a redirect to the other test site; "redirect_variant", to the www form;
    # "storage", to pages for stored-content cases; "conditional", to pages with validators;
    # "conditional_unexpected", to a page that answers 304 to every request; "resources", to a small
    # site that links to its own sitemap and robots.txt and has pages listed only in its sitemap;
    # "analysis", to a small tea shop whose pages have known topics, links and indexability;
    # "render", a page whose content and links a script adds (and whose script also tries to reach
    # private addresses); "verify", a page with links to the other test site and images, some missing.
    home_mode: str = "normal"
    # "records": pages for crawl records (redirect chains, Link headers, version 3 page details).
    # Version of the conditional test pages: raising it changes their content and validators.
    version: int = 1
    # Whether /rec/link-header repeats its Link header when it answers 304.
    link_on_304: bool = True
    # Whether the conditional pages repeat Last-Modified when they answer 304 (a site may leave it out).
    last_modified_on_304: bool = True
    # What /.well-known/tdmrep.json answers: "none" (404), "paths" (reserves /products/), "all"
    # (reserves every page), "error" (500), "html" (an HTML page) or "invalid" (broken JSON).
    # home_mode "tdm" links to pages that reserve their rights by header or meta tag, a page that
    # needs signing in, and a redirect into /products/.
    tdm_mode: str = "none"
    requests: list[str] = field(default_factory=list)
    headers_seen: list[dict[str, str]] = field(default_factory=list)


class LocalSite:
    def __init__(self, port: int = 0) -> None:
        self.state = SiteState()
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep test output quiet
                pass

            def _send(
                self,
                status: int,
                body: bytes = b"",
                content_type: str = "text/html; charset=utf-8",
                headers: dict[str, str] | None = None,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def _redirect(self, location: str, status: int = 302) -> None:
                self._send(status, headers={"Location": location})

            def _page(
                self, title: str, body: str, head: str = "", headers: dict[str, str] | None = None
            ) -> None:
                html = (
                    f"<!doctype html><html lang='en'><head><title>{title}</title>{head}</head><body>"
                    f"<p>Local test website. Fictional content for automated tests.</p>{body}</body></html>"
                )
                self._send(200, html.encode("utf-8"), headers=headers)

            def _correction_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                """Pages for extraction cases: encodings, empty and repeated tags, <base>, site variants."""
                o = state.origin
                www = o.replace("://", "://www.", 1)
                if path == "/" and state.home_mode == "redirect_other":
                    self._redirect(state.other_origin + "/", 301)
                elif path == "/" and state.home_mode == "redirect_variant":
                    self._redirect(www + "/", 301)
                elif path == "/" and state.home_mode == "small":
                    self._page("Small site", "<a href='/queued-target'>The only other page</a>")
                elif path == "/" and state.home_mode == "corrections":
                    links = "".join(
                        f"<a href='{p}'>{p}</a>"
                        for p in (
                            "/enc/meta-1252",
                            "/enc/bom",
                            "/enc/http-wins",
                            "/enc/none-1252",
                            "/empty-tags",
                            "/repeated-tags",
                            "/base/",
                            "/variants",
                            "/unreadable",
                            "/move-to-new",
                            "/redirect-to-queued",
                            "/queued-target",
                        )
                    )
                    self._page("Corrections home", links)
                elif path == "/enc/meta-1252":
                    body = (
                        "<html><head><meta charset='windows-1252'><title>Caf\u00e9 cr\u00e8me</title></head>"
                        "<body><p>Fictional test page \u2013 encoded as Windows-1252.</p></body></html>"
                    )
                    self._send(200, body.encode("cp1252"), "text/html")
                elif path == "/enc/bom":
                    body = (
                        "<html><head><title>Na\u00efve r\u00e9sum\u00e9</title></head><body>BOM</body></html>"
                    )
                    self._send(200, b"\xef\xbb\xbf" + body.encode("utf-8"), "text/html")
                elif path == "/enc/http-wins":
                    body = (
                        "<html><head><meta charset='iso-8859-1'><title>\u00dcber</title></head>"
                        "<body>x</body></html>"
                    )
                    self._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
                elif path == "/enc/none-1252":
                    body = "<html><head><title>Se\u00f1or</title></head><body>no label</body></html>"
                    self._send(200, body.encode("cp1252"), "text/html")
                elif path == "/empty-tags":
                    self._send(
                        200,
                        b"<html><head><title></title><meta name='description' content=''></head>"
                        b"<body><p>Empty title and description.</p></body></html>",
                    )
                elif path == "/repeated-tags":
                    self._send(
                        200,
                        (
                            "<html><head><title>First title</title><title>Second title</title>"
                            "<meta name='description' content='One'><meta name='description' content='Two'>"
                            f"<link rel='canonical' href='{o}/repeated-tags'>"
                            f"<link rel='canonical' href='{o}/other-canonical'></head>"
                            "<body><svg><title>Icon title</title></svg><p>Repeated tags.</p></body></html>"
                        ).encode(),
                    )
                elif path == "/base/":
                    self._send(
                        200,
                        b"<html><head><base href='/base-target/'><title>Base</title></head>"
                        b"<body><a href='leaf'>Leaf</a><img src='leaf.jpg' alt='Leaf'></body></html>",
                    )
                elif path == "/variants":
                    self._page(
                        "Variants",
                        f"<a href='{www}/about'>www</a>"
                        f"<a href='{o.replace('http://', 'https://', 1)}/about'>https</a>"
                        "<a href='/queued-target'>same</a><a href='https://example.org/'>external</a>",
                    )
                elif path == "/base-target/leaf":
                    self._page("Leaf", "<p>Reached through a relative link and a base address.</p>")
                elif path == "/unreadable":
                    self._send(200, b"<!-- only a comment -->")
                elif path == "/move-to-new":
                    self._redirect("/new-home", 301)
                elif path == "/new-home":
                    self._page("New home", "<p>The page moved here.</p>")
                elif path == "/redirect-to-queued":
                    self._redirect("/queued-target", 302)
                elif path == "/queued-target":
                    self._page("Queued target", "<p>Reached first through a redirect.</p>")
                else:
                    return False
                return True

            def _conditional_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                """Pages with ETag and Last-Modified validators that answer 304 when unchanged."""
                pages = (
                    "etag",
                    "lastmod",
                    "both",
                    "none",
                    "invalid",
                    "future",
                    "weak",
                    "nofollow-header",
                )
                if path == "/" and state.home_mode == "conditional":
                    self._page("Conditional home", "".join(f"<a href='/cond/{p}'>{p}</a>" for p in pages))
                    return True
                if path == "/" and state.home_mode == "conditional_unexpected":
                    self._page("Misbehaving home", "<a href='/cond/always-304'>always 304</a>")
                    return True
                if path == "/cond/redirect":
                    self._redirect("/cond/etag", 302)
                    return True
                if not path.startswith("/cond/"):
                    return False
                name = path.removeprefix("/cond/")
                v = state.version
                etag = {"etag": f'"etag-v{v}"', "both": f'"both-v{v}"', "weak": f'W/"weak-v{v}"'}.get(name)
                if name == "nofollow-header":
                    etag = f'"nofollow-v{v}"'
                modified = None
                if name in ("lastmod", "both"):
                    modified = datetime(2026, 1, v, 12, 0, tzinfo=UTC)
                headers: dict[str, str] = {}
                if etag:
                    headers["ETag"] = etag
                if modified:
                    headers["Last-Modified"] = format_datetime(modified, usegmt=True)
                if name == "invalid":
                    headers = {"ETag": "unquoted-etag", "Last-Modified": "yesterday"}
                if name == "future":
                    headers = {"Last-Modified": "Sun, 01 Jan 2090 00:00:00 GMT"}
                asked_etag = self.headers.get("If-None-Match")
                asked_since = self.headers.get("If-Modified-Since")
                unchanged = False
                if etag and asked_etag is not None:
                    unchanged = asked_etag.removeprefix("W/") == etag.removeprefix("W/")
                elif modified and asked_since:
                    unchanged = parsedate_to_datetime(asked_since) >= modified
                if name == "always-304":
                    unchanged = True
                if unchanged:
                    if not state.last_modified_on_304:
                        headers.pop("Last-Modified", None)
                    self._send(304, headers=headers)
                    return True
                body_links = "<a href='/cond/child'>child</a>"
                if name == "nofollow-header":
                    headers["X-Robots-Tag"] = "zoiquestbot: nofollow"
                    body_links = "<a href='/cond/hidden'>hidden</a>"
                if name in ("child", "hidden"):
                    body_links = ""
                self._page(
                    f"Conditional {name} v{v}", f"<p>Version {v} of {name}.</p>{body_links}", headers=headers
                )
                return True

            def _storage_route(self, path: str) -> bool:
                """Pages for stored-content cases: NUL characters, many links and images."""
                if path == "/" and state.home_mode == "storage":
                    self._page(
                        "Storage home", "<a href='/storage/nul'>nul</a><a href='/storage/many'>many</a>"
                    )
                elif path == "/storage/nul":
                    self._send(
                        200,
                        b"<html><head><title>Null\x00title</title>"
                        b"<meta name='description' content='a\x00b'></head>"
                        b"<body><p>Fictional page with NUL characters.</p>"
                        b"<a href='/storage/x\x00y'>link\x00text</a>"
                        b"<img src='/i.png' alt='alt\x00text'></body></html>",
                    )
                elif path == "/storage/many":
                    links = "".join(f"<a href='https://example.org/{i}'>Ref {i}</a>" for i in range(30))
                    images = "".join(f"<img src='/img/{i}.png' alt='Image {i}'>" for i in range(12))
                    self._page("Many links", links + images)
                else:
                    return False
                return True

            def _signals_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                """Pages for page signals: structured data, robots directives by crawler, JavaScript."""
                if path == "/" and state.home_mode == "signals":
                    links = "".join(
                        f"<a href='/signals/{p}'>{p}</a>"
                        for p in (
                            "full",
                            "js-shell",
                            "js-rendered-on-server",
                            "bot-nofollow",
                            "googlebot-nofollow",
                            "header-ours",
                            "header-other",
                            "large",
                        )
                    )
                    self._page("Signals home", links)
                    return True
                if not path.startswith("/signals/"):
                    return False
                name = path.removeprefix("/signals/")
                if name == "full":
                    self._send(200, SIGNALS_FULL.encode())
                elif name == "js-shell":
                    self._send(
                        200,
                        b"<html><head><title>App</title><script src='/app.js'></script>"
                        b"<script src='/vendor.js'></script></head><body><div id='root'></div>"
                        b"<noscript>You need to enable JavaScript to run this app.</noscript></body></html>",
                    )
                elif name == "js-rendered-on-server":
                    words = " ".join(f"word{i}" for i in range(120))
                    self._send(
                        200,
                        f"<html><head><title>Server rendered</title><script src='/app.js'></script></head>"
                        f"<body><div id='__next'><p>{words}</p></div></body></html>".encode(),
                    )
                elif name == "bot-nofollow":
                    self._page(
                        "Ours",
                        "<a href='/signals/not-followed-1'>x</a>",
                        "<meta name='zoiquestbot' content='nofollow'>",
                    )
                elif name == "googlebot-nofollow":
                    self._page(
                        "Google only",
                        "<a href='/signals/followed-1'>x</a>",
                        "<meta name='googlebot' content='nofollow'>",
                    )
                elif name in ("header-ours", "header-other"):
                    target = "not-followed-2" if name == "header-ours" else "followed-2"
                    body = (
                        f"<html><head><title>{name}</title></head>"
                        f"<body><a href='/signals/{target}'>x</a></body></html>"
                    )
                    lines = (
                        ["zoiquestbot: nofollow"]
                        if name == "header-ours"
                        else ["googlebot: nofollow", "noarchive"]
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body.encode())))
                    for line in lines:
                        self.send_header("X-Robots-Tag", line)
                    self.end_headers()
                    self.wfile.write(body.encode())
                elif name == "large":
                    filler = "".join(f"<p>Synthetic paragraph {i} for the size test.</p>" for i in range(400))
                    self._page("Large", filler)
                elif name in (
                    "area-target",
                    "followed-1",
                    "followed-2",
                    "not-followed-1",
                    "not-followed-2",
                    "target",
                ):
                    self._page(name, f"<p>{name}</p>")
                else:
                    return False
                return True

            def _records_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                """Pages for crawl records: a two-step redirect chain, a redirect out of the site, a
                Link header (also on a 304), and a page with version 3 details."""
                o = state.origin
                if path == "/" and state.home_mode == "records":
                    links = "".join(
                        f"<a href='{p}'>{p}</a>"
                        for p in (
                            "/rec/chain-start",
                            "/rec/to-outside",
                            "/rec/link-header",
                            "/rec/details",
                            "/rec/linked",
                        )
                    )
                    self._page("Records home", links)
                elif path == "/rec/chain-start":
                    self._redirect("/rec/chain-mid", 301)
                elif path == "/rec/chain-mid":
                    self._redirect("/rec/chain-end", 302)
                elif path == "/rec/to-outside":
                    self._redirect(state.other_origin + "/", 302)
                elif path == "/rec/link-header":
                    etag = f'"link-v{state.version}"'
                    link = (
                        f'<{o}/rec/canonical-target>; rel="canonical", '
                        '</rec/de>; rel="alternate"; hreflang="de"'
                    )
                    if self.headers.get("If-None-Match") == etag:
                        self._send(
                            304, headers={"ETag": etag, **({"Link": link} if state.link_on_304 else {})}
                        )
                    else:
                        self._page(
                            "Link header",
                            "<p>Canonical in the header.</p>",
                            headers={"ETag": etag, "Link": link},
                        )
                elif path == "/rec/details":
                    self._page(
                        "Details",
                        "<h1>Details</h1><h3>Skipped a level</h3><h2>Back</h2>"
                        '<script type=\'application/ld+json\'>{"@context": "https://schema.org", '
                        '"@type": "Product", "name": "Sencha"}</script>'
                        "<script type='application/ld+json'>{not json</script>"
                        "<a href='/rec/linked'><img src='/img/arrow.png' alt=''></a>"
                        "<a href='/rec/linked'><img src='/img/named.png' alt='Linked page'></a>",
                    )
                elif path in ("/rec/chain-end", "/rec/linked", "/rec/listed-only"):
                    self._page(path.rsplit("/", 1)[1], "<h1>A page</h1>")
                else:
                    return False
                return True

            def _content_route(self, path: str) -> bool:
                """Pages for the content rules, with a shared navigation and footer: a long simple
                page, two near-copies, a thin page, a hard-to-read page and a French page."""
                nav = (
                    "<nav><a href='/'>Home</a><a href='/ct/long'>Long</a><a href='/ct/copy-a'>A</a>"
                    "<a href='/ct/copy-b'>B</a><a href='/ct/thin'>Thin</a><a href='/ct/hard'>Hard</a>"
                    "<a href='/ct/fr'>FR</a></nav>"
                    "<footer><p>Fernway test footer, the same on every page.</p></footer>"
                )
                if path == "/" and state.home_mode == "content":
                    self._page("Content home", f"{nav}<h1>Home</h1><p>{simple_text(160, 1)}</p>")
                elif path == "/ct/long":
                    self._page("Long", f"{nav}<h1>Long</h1><p>{simple_text(200, 2)}</p>")
                elif path in ("/ct/copy-a", "/ct/copy-b"):
                    text = simple_text(120, 3)
                    if path.endswith("b"):
                        text = text.rsplit(" ", 1)[0] + " changed."
                    self._page(path, f"{nav}<h1>Copy</h1><p>{text}</p>")
                elif path == "/ct/thin":
                    self._page("Thin", f"{nav}<h1>Thin</h1><p>{simple_text(20, 4)}</p>")
                elif path == "/ct/hard":
                    self._page("Hard", f"{nav}<h1>Hard</h1><p>{hard_text(160)}</p>")
                elif path == "/ct/fr":
                    html = (
                        f"<!doctype html><html lang='fr'><head><title>FR</title></head><body>{nav}"
                        f"<h1>Bonjour</h1><p>{simple_text(160, 5)}</p></body></html>"
                    )
                    self._send(200, html.encode("utf-8"))
                else:
                    return False
                return True

            def _analysis_route(self, path: str) -> bool:
                """A small tea shop for the analysis: pages whose topics, links and indexability are
                known (see ANALYSIS_PAGES)."""
                if path not in ANALYSIS_PAGES or (path == "/" and state.home_mode != "analysis"):
                    return False
                if path == "/an/old":
                    self._redirect("/an/green", 301)
                elif path == "/an/missing":
                    self._send(404, b"<html><body>Not found</body></html>")
                else:
                    title, h1, text, links, head = ANALYSIS_PAGES[path]
                    anchors = "".join(f"<a href='{href}'>{label}</a> " for href, label in links)
                    self._page(title, f"<nav><a href='/'>Leafline home</a></nav><h1>{h1}</h1><p>{text}</p>"
                               f"<p>{anchors}</p>", head)  # fmt: skip
                return True

            def _collection_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                """Pages for rendering with JavaScript and for the link and image checks."""
                if path == "/" and state.home_mode == "render":
                    self._page(
                        "Shell", "<h1>Shell</h1><div id='app'></div><script src='/js/app.js'></script>"
                    )
                elif path == "/js/app.js":
                    self._send(200, RENDER_SCRIPT.encode(), "application/javascript")
                elif path.startswith("/js/page-"):
                    self._page(path, "<h1>Rendered link target</h1><a href='/'>Home</a>")
                elif path == "/" and state.home_mode == "verify":
                    o = state.other_origin
                    self._page(
                        "Links and images",
                        f"<h1>Links and images</h1><a href='{o}/'>Other site</a> "
                        f"<a href='{o}/no-such-page'>Gone</a>"
                        "<img src='/image.png' alt='Small'><img src='/missing.png' alt='Missing'>"
                        "<img src='/large.png' alt='Large'>",
                    )
                elif path == "/missing.png":
                    self._send(404, b"Not found", "text/plain")
                elif path == "/large.png":
                    self._send(200, b"\x89PNG\r\n" + b"0" * 320_000, "image/png")
                else:
                    return False
                return True

            def _structure_route(self, path: str) -> bool:
                """A small site for click depth: a chain five links deep, a redirect on the way to
                a page, and a page linked both with and without rel="nofollow"."""
                if path == "/" and state.home_mode == "structure":
                    self._page(
                        "Structure home",
                        "<h1>Home</h1><a href='/st/1'>One</a><a href='/st/hop'>Hop</a><a href='/st/n'>N</a>",
                    )
                elif path == "/st/1":
                    self._page(
                        "One", "<h1>One</h1><a href='/st/2'>Two</a><a rel='nofollow' href='/st/n'>N</a>"
                    )
                elif path in ("/st/2", "/st/3", "/st/4"):
                    following = int(path[-1]) + 1
                    self._page(path, f"<h1>Level</h1><a href='/st/{following}'>Next</a><a href='/'>Home</a>")
                elif path == "/st/5":
                    self._page("Five", "<h1>Five</h1><a href='/st/1'>One</a>")
                elif path == "/st/hop":
                    self._redirect("/st/target", 301)
                elif path in ("/st/target", "/st/n"):
                    self._page(path, "<h1>Leaf</h1><a href='/'>Home</a>")
                else:
                    return False
                return True

            def _tdm_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                if path == "/.well-known/tdmrep.json":
                    rules = {
                        "paths": [
                            {
                                "location": "/products/*",
                                "tdm-reservation": 1,
                                "tdm-policy": "https://rights.zoiquest.test/policy.json",
                            },
                            {"location": "/", "tdm-reservation": 0},
                        ],
                        "all": [{"location": "/", "tdm-reservation": 1}],
                    }
                    if state.tdm_mode in rules:
                        self._send(200, json.dumps(rules[state.tdm_mode]).encode(), "application/json")
                    elif state.tdm_mode == "error":
                        self._send(500, b"Server error", "text/plain")
                    elif state.tdm_mode == "html":
                        self._page("Not found", "<h1>Nothing here</h1>")
                    elif state.tdm_mode == "invalid":
                        self._send(200, b'[{"location": "/", ', "application/json")
                    else:
                        self._send(404, b"Not found", "text/plain")
                    return True
                if path == "/" and state.home_mode == "tdm":
                    self._page(
                        "Rights home",
                        "<h1>Home</h1><a href='/tdm/header'>Header</a><a href='/tdm/meta'>Meta</a>"
                        "<a href='/tdm/open'>Open</a><a href='/tdm/login'>Members</a>"
                        "<a href='/tdm/to-products'>Teas</a><a href='/products/green'>Green tea</a>",
                    )
                elif path == "/tdm/header":
                    self._page(
                        "Reserved by header",
                        "<h1>Header</h1><a href='/tdm/behind-header'>Behind</a>",
                        headers={"tdm-reservation": "1"},
                    )
                elif path == "/tdm/meta":
                    self._page(
                        "Reserved by meta",
                        "<h1>Meta</h1><a href='/tdm/behind-meta'>Behind</a>",
                        head="<meta name='tdm-reservation' content='1'>",
                    )
                elif path == "/tdm/open":
                    self._page("Open", "<h1>Open</h1><a href='/'>Home</a>", headers={"tdm-reservation": "0"})
                elif path == "/tdm/login":
                    self._send(
                        401,
                        b"<html><body>Sign in <a href='/tdm/members-only'>Members</a></body></html>",
                        headers={"WWW-Authenticate": 'Basic realm="members"'},
                    )
                elif path == "/tdm/to-products":
                    self._redirect("/products/black", 301)
                elif path.startswith("/tdm/"):
                    self._page(path, "<h1>Leaf</h1>")
                else:
                    return False
                return True

            def _resources_route(self, path: str) -> bool:
                """A small site whose pages link to its sitemap and robots.txt, with pages that only
                its sitemap lists: one no page links to, one linked only with rel="nofollow", one
                linked only from a page that asks crawlers not to follow its links, one that asks
                not to be indexed, and one whose canonical is another page."""
                o = state.origin
                if path == "/sitemap.xml" and state.sitemap_mode == "resources":
                    locs = ["/", "/res/a", "/res/b", *RESOURCE_SITEMAP_ONLY]
                    if state.sitemap_reversed:
                        locs.reverse()
                    urls = "".join(f"<url><loc>{o}{u}</loc></url>" for u in locs)
                    xml = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
                    self._send(200, xml.encode(), "application/xml")
                    return True
                if path == "/" and state.home_mode == "resources":
                    self._page(
                        "Resources home",
                        "<h1>Home</h1><a href='/res/a'>A</a><a href='/res/b'>B</a>"
                        "<footer><a href='/sitemap.xml'>Sitemap</a> "
                        "<a href='/robots.txt'>Robots</a></footer>",
                    )
                    return True
                if path == "/res/a":
                    self._page(
                        "Page A",
                        "<h1>A</h1><a href='/'>Home</a><a rel='nofollow' href='/res/nofollow-only'>N</a>"
                        "<a href='/sitemap.xml'>Sitemap</a>",
                    )
                    return True
                if path == "/res/b":
                    self._page(
                        "Page B",
                        "<h1>B</h1><a href='/'>Home</a><a href='/res/from-nofollow-page'>F</a>",
                        "<meta name='robots' content='nofollow'>",
                    )
                    return True
                if path == "/res/noindex-listed":
                    noindex = "<meta name='robots' content='noindex'>"
                    self._page("Listed, noindex", "<h1>Noindex</h1>", noindex)
                    return True
                if path == "/res/canonical-elsewhere":
                    self._page("Copy", "<h1>Copy</h1>", f"<link rel='canonical' href='{o}/res/a'>")
                    return True
                if path in ("/res/sitemap-only", "/res/nofollow-only", "/res/from-nofollow-page"):
                    self._page("Listed", "<h1>Listed</h1>")
                    return True
                return False

            def _crawl_route(self, path: str) -> bool:  # noqa: C901 - one branch per test address
                o = state.origin
                if path == "/robots.txt":
                    mode = state.robots_mode
                    if mode == "search_engines":
                        text = (
                            "User-agent: *\nDisallow: /private/\n\n"
                            "User-agent: Googlebot\nDisallow: /no-google/\n\n"
                            "User-agent: Bingbot\nUser-agent: Slurp\nDisallow: /\n\n"
                            f"Sitemap: {o}/sitemap.xml\n"
                        )
                        self._send(200, text.encode(), "text/plain; charset=utf-8")
                    elif mode == "missing":
                        self._send(404, b"Not found", "text/plain")
                    elif mode == "forbidden":
                        self._send(403, b"Forbidden", "text/plain")
                    elif mode == "error":
                        self._send(500, b"Server error", "text/plain")
                    elif mode == "slow":
                        time.sleep(3)
                        self._send(200, b"User-agent: *\nDisallow:\n", "text/plain")
                    elif mode == "redirect_out":
                        self._redirect(state.other_origin + "/robots.txt", 301)
                    elif mode == "no_zoiquestbot":
                        text = "User-agent: *\nAllow: /\n\nUser-agent: ZoiQuestBot\nDisallow: /\n"
                        self._send(200, text.encode(), "text/plain; charset=utf-8")
                    else:
                        delay = f"Crawl-delay: {state.crawl_delay}\n" if state.crawl_delay is not None else ""
                        text = (
                            "# Local test website\n"
                            "User-agent: *\nDisallow: /\n\n"
                            "User-agent: ZoiQuestBot\nAllow: /\nDisallow: /private/\nDisallow: /*.pdf$\n"
                            f"{delay}\nSitemap: {o}/sitemap.xml\n"
                        )
                        self._send(200, text.encode(), "text/plain; charset=utf-8")
                    return True
                if state.pages_fail and not path.startswith(("/sitemap", "/.well-known")):
                    self._send(503, b"<html><body>Unavailable</body></html>")
                    return True
                if state.refuse_status is not None and not path.startswith(("/sitemap", "/.well-known")):
                    if state.refuse_after > 0:
                        state.refuse_after -= 1  # answered normally, below
                    elif state.refuse_times is None or state.refused < state.refuse_times:
                        state.refused += 1
                        self._send(
                            state.refuse_status,
                            b"<html><body>Refused</body></html>",
                            headers=state.refuse_headers,
                        )
                        return True
                if path == "/sitemap.xml":
                    if state.sitemap_mode == "missing":
                        self._send(404, b"Not found")
                    elif state.sitemap_mode == "records":
                        locs = [
                            f"{o}/",
                            f"{o}/rec/listed-only",
                            f"{o}/rec/chain-start",
                            "https://elsewhere.example/page",
                            "ftp://shop.zoiquest.test/file",
                            f"{o}/a page with spaces",
                        ]
                        urls = "".join(f"<url><loc>{u}</loc></url>" for u in locs)
                        xml = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
                        self._send(200, xml.encode(), "application/xml")
                    elif state.sitemap_mode == "many":
                        # A large sitemap: 300 addresses of the site, never linked or requested.
                        urls = "".join(f"<url><loc>{o}/many/{n}</loc></url>" for n in range(300))
                        xml = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
                        self._send(200, xml.encode(), "application/xml")
                    elif state.sitemap_mode == "xxe":
                        xml = (
                            '<?xml version="1.0"?><!DOCTYPE urlset [<!ENTITY xxe SYSTEM "file:///C:/Windows/win.ini">'
                            '<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
                            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                            f"<url><loc>{o}/about&xxe;</loc></url><url><loc>{o}/&b;</loc></url></urlset>"
                        )
                        self._send(200, xml.encode(), "application/xml")
                    else:
                        children = [
                            f"{o}/sitemaps/pages.xml",
                            f"{o}/sitemaps/products.xml.gz",
                            f"{o}/sitemaps/broken.xml",
                            f"{o}/sitemaps/missing.xml",
                            f"{state.other_origin}/sitemaps/theirs.xml",
                            f"{o}/sitemap.xml",
                        ]
                        entries = "".join(f"<sitemap><loc>{c}</loc></sitemap>" for c in children)
                        xml = f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</sitemapindex>'
                        self._send(200, xml.encode(), "application/xml")
                    return True
                if path == "/sitemaps/pages.xml":
                    locs = [
                        f"{o}/",
                        f"{o}/about",
                        f"{o}/hidden-landing",
                        f"{o}/private/in-sitemap",
                        "https://example.org/elsewhere",
                    ]
                    urls = "".join(f"<url><loc>{u}</loc></url>" for u in locs)
                    xml = f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
                    self._send(200, xml.encode(), "text/xml")
                    return True
                if path == "/sitemaps/products.xml.gz":
                    xml = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{o}/products/sencha</loc></url></urlset>'
                    self._send(200, gzip.compress(xml.encode()), "application/x-gzip")
                    return True
                if path == "/sitemaps/broken.xml":
                    self._send(200, b"<urlset><url><loc>unclosed", "application/xml")
                    return True
                if path.startswith("/products/"):
                    name = path.rsplit("/", 1)[1].title()
                    self._page(f"{name} tea", f"<h1>{name}</h1><a href='/products'>All teas</a>")
                    return True
                if path == "/hidden-landing":
                    self._page("Winter sale", "<h1>Winter sale</h1><p>Only listed in the sitemap.</p>")
                    return True
                if path.startswith("/archive/"):
                    n = int(path.rsplit("/", 1)[1])
                    self._page(f"Archive {n}", f"<h1>Archive {n}</h1><a href='/archive/{n + 1}'>Older</a>")
                    return True
                if path.startswith("/private/"):
                    self._page("Private", "<h1>Private</h1>")
                    return True
                if path == "/files/catalogue.pdf":
                    self._send(200, b"%PDF-1.4", "application/pdf")
                    return True
                if path == "/nofollow-page":
                    self._page(
                        "Do not follow",
                        "<h1>No follow</h1><a href='/should-not-follow'>x</a>",
                        "<meta name='robots' content='noindex, nofollow'>",
                    )
                    return True
                if path == "/redirect-to-about":
                    self._redirect("/about", 301)
                    return True
                if path == "/redirect-to-private":
                    self._redirect("/private/secret")
                    return True
                return False

            def do_GET(self) -> None:  # noqa: C901 - one branch per test address
                path = self.path
                state.requests.append(path)
                state.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
                if (
                    self._correction_route(path)
                    or self._signals_route(path)
                    or self._storage_route(path)
                    or self._conditional_route(path)
                    or self._records_route(path)
                    or self._resources_route(path)
                    or self._structure_route(path)
                    or self._content_route(path)
                    or self._analysis_route(path)
                    or self._collection_route(path)
                    or self._tdm_route(path)
                    or self._crawl_route(path)
                ):
                    return
                port = self.server.server_address[1]
                if path == "/.well-known/zoiquest-site-verification.txt":
                    if state.well_known_redirect:
                        return self._redirect("/verification.txt", 301)
                    if state.well_known is None:
                        return self._send(404, b"Not found")
                    return self._send(200, state.well_known.encode(), "text/plain; charset=utf-8")
                if path in ROUTES:
                    html = (PAGES / ROUTES[path]).read_text(encoding="utf-8")
                    if path == "/" and state.meta_token:
                        tag = f'<meta name="zoiquest-site-verification" content="{state.meta_token}">'
                        html = html.replace("<!--VERIFICATION-->", tag)
                    return self._send(200, html.encode("utf-8"))
                if path == "/redirect-once":
                    return self._redirect("/about", 301)
                if path.startswith("/redirect-chain/"):
                    n = int(path.rsplit("/", 1)[1])
                    return self._redirect(f"/redirect-chain/{n - 1}" if n > 1 else "/about")
                if path == "/loop-a":
                    return self._redirect("/loop-b")
                if path == "/loop-b":
                    return self._redirect("/loop-a")
                if path == "/to-other-site":
                    return self._redirect(state.other_origin + "/")
                if path == "/to-loopback-ip":
                    return self._redirect(f"http://127.0.0.1:{port}/")
                if path == "/to-metadata":
                    return self._redirect("http://169.254.169.254/latest/meta-data/")
                if path == "/to-file":
                    return self._redirect("file:///C:/Windows/win.ini")
                if path == "/huge":
                    return self._send(200, b"<html><body>" + b"a" * 6_000_000 + b"</body></html>")
                if path == "/gzip-bomb":
                    body = gzip.compress(b"<html><body>" + b"0" * 50_000_000, compresslevel=9)
                    return self._send(200, body, headers={"Content-Encoding": "gzip"})
                if path == "/slow":
                    time.sleep(3)
                    return self._send(200, b"<html><body>late</body></html>")
                if path == "/image.png":
                    return self._send(200, b"\x89PNG\r\n", "image/png")
                if path.startswith("/slow-image/"):
                    time.sleep(0.3)
                    return self._send(200, b"\x89PNG\r\n", "image/png")
                if path == "/error":
                    return self._send(500, b"<html><body>Server error</body></html>")
                if path == "/set-cookie":
                    return self._send(302, headers={"Location": "/echo", "Set-Cookie": "session=abc; Path=/"})
                if path == "/echo":
                    return self._send(200, b"<html><head><title>Echo</title></head><body>echo</body></html>")
                if path == "/admin/secret":
                    return self._send(200, b"<html><body>admin</body></html>")
                return self._send(404, b"<html><body>Not found</body></html>")

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self) -> "LocalSite":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ZoiQuest's local test website on 127.0.0.1")
    parser.add_argument("--port", type=int, default=18765)
    args = parser.parse_args()
    site = LocalSite(args.port)
    print(f"Local test website on http://127.0.0.1:{site.port}/ (press Ctrl+C to stop)")
    try:
        site._server.serve_forever()
    except KeyboardInterrupt:
        site.stop()


if __name__ == "__main__":
    main()
