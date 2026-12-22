"""A generated 1,000-page website for measuring crawls. Synthetic test data, not a real website.

Every page says it is generated, and the site is served only on 127.0.0.1 under the name
measure.zoiquest.test. Run it from apps/backend with
    .venv\\Scripts\\python -m tests.support.measurement_site --port 18790

Shape (fixed by a seed, so every run serves the same site):
- 1,000 HTML pages: the home page, 20 category pages and 979 product pages. The home page links
  to every category, each category to its products, and each product to 6 related products, the
  categories and 3 external addresses. Every page is in /sitemap.xml.
- Sizes like a small shop: most pages 15 to 80 KB, 2% from 300 KB to 1.2 MB, and 3 pages above
  the 2 MB Markdown limit (up to 3.2 MB).
- 3 to 12 images a page, some without alt text; JSON-LD, Open Graph and canonical tags on most
  pages; 10 product pages that are empty application shells needing JavaScript.
- About half the pages send an ETag and the rest a Last-Modified date; raising `version` changes
  about 10% of the pages, for measuring a repeat crawl.
- Extra addresses that are not counted in the 1,000: 10 broken links (404), 5 redirects, 2 server
  errors (500) and one section disallowed by robots.txt.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import threading
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "measure.zoiquest.test"
CATEGORIES = 20
PRODUCTS = 979
PAGES = 1 + CATEGORIES + PRODUCTS
SEED = 20261221
LABEL = "Generated measurement page: synthetic test data, not a real website."

WORDS = tuple(
    [
        "tea",
        "leaf",
        "brew",
        "cup",
        "kettle",
        "green",
        "black",
        "oolong",
        "white",
        "herbal",
        "aroma",
        "steep",
        "water",
        "temperature",
        "minutes",
        "garden",
        "harvest",
        "spring",
        "autumn",
        "flavour",
        "smooth",
        "bright",
        "floral",
        "roasted",
        "malty",
        "fresh",
        "blend",
        "origin",
        "loose",
        "sample",
        "gift",
        "tin",
        "pouch",
        "order",
        "delivery",
        "return",
        "guide",
        "note",
        "taste",
        "colour",
        "shape",
        "grade",
        "estate",
    ]
)


def product_category(n: int) -> int:
    return n % CATEGORIES


def _rng(*key) -> random.Random:
    digest = hashlib.sha256(repr((SEED, *key)).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))  # noqa: S311 - test content, not security


def _changed(n: int, version: int) -> bool:
    """Whether product n differs at this version from version 1: about 10% of products each step."""
    return version > 1 and _rng("changed", n, version).random() < 0.10


def _size(n: int) -> int:
    """Target body size in bytes for product n."""
    if n in (101, 505, 909):
        return 2_200_000 + 500_000 * (n % 3)  # above the Markdown limit
    r = _rng("size", n).random()
    if r < 0.02:
        return 300_000 + int(_rng("big", n).random() * 900_000)
    return 15_000 + int(_rng("normal", n).random() * 65_000)


def _paragraphs(rng: random.Random, size: int) -> str:
    parts, total = [], 0
    while total < size:
        words = " ".join(rng.choice(WORDS) for _ in range(rng.randint(40, 120)))
        chunk = f"<p>{words.capitalize()}.</p>\n"
        parts.append(chunk)
        total += len(chunk)
    return "".join(parts)


def _images(rng: random.Random, origin: str, key: str) -> str:
    out = []
    for i in range(rng.randint(3, 12)):
        alt = "" if rng.random() < 0.2 else f' alt="Product photo {key}-{i}"'
        if rng.random() < 0.1:
            alt = ""  # no alt attribute at all
        size = ' width="400" height="300"' if rng.random() < 0.7 else ""
        out.append(f'<img src="{origin}/img/{key}-{i}.jpg"{alt}{size} loading="lazy">')
    return "".join(out)


def _nav(origin: str) -> str:
    links = "".join(f'<li><a href="{origin}/category/{c}">Category {c}</a></li>' for c in range(CATEGORIES))
    return f"<nav><ul>{links}</ul></nav>"


def _head(origin: str, path: str, title: str, description: str | None, rng: random.Random) -> str:
    head = f"<title>{title}</title>"
    if description:
        head += f'<meta name="description" content="{description}">'
    if rng.random() < 0.9:
        head += f'<link rel="canonical" href="{origin}{path}">'
    head += f'<meta property="og:title" content="{title}"><meta name="viewport" content="width=device-width">'
    if rng.random() < 0.8:
        head += (
            '<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Product", '
            f'"name": "{title}"}}</script>'
        )
    return head


def page(path: str, origin: str, version: int) -> tuple[int, bytes, dict[str, str]] | None:
    """(status, body, headers) for a path, or None when there is no such page."""
    if path == "/":
        rng = _rng("home")
        body = "<h1>Generated tea shop</h1>" + _nav(origin) + _paragraphs(rng, 20_000)
        return _html(
            origin, path, "Generated tea shop: home", "Synthetic measurement site.", body, rng, 0, version
        )
    if path.startswith("/category/"):
        c = _int(path.removeprefix("/category/"))
        if c is None or not 0 <= c < CATEGORIES:
            return None
        rng = _rng("category", c)
        products = "".join(
            f'<li><a href="{origin}/product/{n}">Product {n}</a></li>'
            for n in range(PRODUCTS)
            if product_category(n) == c
        )
        broken = f'<a href="{origin}/missing/{c}">Old offer</a>' if c < 10 else ""
        moved = f'<a href="{origin}/moved/{c}">Moved offer</a>' if c < 5 else ""
        failing = f'<a href="{origin}/error/{c}">Seasonal offer</a>' if c < 2 else ""
        private = f'<a href="{origin}/private/{c}">Staff page</a>' if c < 3 else ""
        body = (
            f"<h1>Category {c}</h1>{_nav(origin)}<ul>{products}</ul>{broken}{moved}{failing}{private}"
            + _paragraphs(rng, 8_000)
        )
        return _html(origin, path, f"Category {c}", f"Generated category {c}.", body, rng, 1000 + c, version)
    if path.startswith("/product/"):
        n = _int(path.removeprefix("/product/"))
        if n is None or not 0 <= n < PRODUCTS:
            return None
        rng = _rng("product", n, version if _changed(n, version) else 1)
        related = "".join(
            f'<li><a href="{origin}/product/{(n * 7 + k * 131) % PRODUCTS}">Related {k}</a></li>'
            for k in range(6)
        )
        external = "".join(
            f'<a href="https://example.{d}/teas/{n}" rel="nofollow">Review {d}</a>'
            for d in ("com", "org", "net")
        )
        if n % 98 == 7:  # 10 application shells: the content appears only with JavaScript
            body = '<div id="root"></div>' + "".join(f'<script src="/app/{i}.js"></script>' for i in range(6))
        else:
            body = (
                f"<h1>Product {n}</h1>{_nav(origin)}<ul>{related}</ul>{external}"
                + _images(rng, origin, str(n))
                + _paragraphs(rng, _size(n))
            )
        description = None if n % 9 == 0 else f"Generated product {n}."
        return _html(
            origin,
            path,
            f"Product {n}",
            description,
            body,
            rng,
            2000 + n,
            version,
            changed=_changed(n, version),
        )
    if path.startswith("/moved/"):
        c = _int(path.removeprefix("/moved/")) or 0
        return 301, b"", {"Location": f"{origin}/product/{c}"}
    if path.startswith("/error/"):
        return 500, b"<p>Generated server error.</p>", {"Content-Type": "text/html; charset=utf-8"}
    return None


def _html(origin, path, title, description, body, rng, key, version, *, changed=False):
    html = (
        f"<!doctype html><html lang='en'><head>{_head(origin, path, title, description, rng)}</head><body>"
        f"<p>{LABEL}</p>{body}</body></html>"
    ).encode()
    headers = {"Content-Type": "text/html; charset=utf-8"}
    if key % 2 == 0:
        headers["ETag"] = f'"{hashlib.sha256(html).hexdigest()[:20]}"'
    else:
        modified = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(days=version if changed else 0)
        headers["Last-Modified"] = format_datetime(modified, usegmt=True)
    return 200, html, headers


def _int(text: str) -> int | None:
    return int(text) if text.isdigit() and len(text) < 6 else None


def robots() -> bytes:
    return b"User-agent: *\nDisallow: /private/\n"


def sitemap(origin: str) -> bytes:
    paths = ["/"] + [f"/category/{c}" for c in range(CATEGORIES)] + [f"/product/{n}" for n in range(PRODUCTS)]
    entries = "".join(f"<url><loc>{origin}{p}</loc></url>" for p in paths)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
    ).encode()


class MeasurementSite:
    def __init__(self, port: int = 0) -> None:
        self.version = 1
        self.requests = 0
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:  # noqa: N802 - the http.server method name
                site.requests += 1
                origin = f"http://{HOST}:{site.port}"
                path = self.path.split("?", 1)[0]
                if path == "/robots.txt":
                    return self._send(200, robots(), {"Content-Type": "text/plain"})
                if path == "/sitemap.xml":
                    return self._send(200, sitemap(origin), {"Content-Type": "application/xml"})
                if path.startswith("/__version/"):  # set by the measurement script
                    site.version = int(path.removeprefix("/__version/") or 1)
                    return self._send(200, b"ok", {"Content-Type": "text/plain"})
                found = page(path, origin, site.version)
                if found is None:
                    return self._send(404, b"<p>Not found.</p>", {"Content-Type": "text/html; charset=utf-8"})
                status, body, headers = found
                if status == 200 and self._not_modified(headers):
                    return self._send(304, b"", {k: v for k, v in headers.items() if k != "Content-Type"})
                return self._send(status, body, headers)

            def _not_modified(self, headers: dict[str, str]) -> bool:
                etag, since = self.headers.get("If-None-Match"), self.headers.get("If-Modified-Since")
                if etag is not None:
                    return headers.get("ETag") is not None and headers["ETag"] in etag
                return since is not None and since == headers.get("Last-Modified")

            def _send(self, status: int, body: bytes, headers: dict[str, str]) -> None:
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self) -> MeasurementSite:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the generated measurement site on 127.0.0.1")
    parser.add_argument("--port", type=int, default=18790)
    args = parser.parse_args()
    site = MeasurementSite(args.port)
    print(f"Generated measurement site on http://127.0.0.1:{site.port}/ (synthetic test data)", flush=True)
    try:
        site._server.serve_forever()
    except KeyboardInterrupt:
        site.stop()


if __name__ == "__main__":
    main()
