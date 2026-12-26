"""JavaScript rendering with Crawl4AI and an installed browser, held to the crawler's rules.

The browser renders a page from the HTML the crawler already downloaded: its navigation is
answered with that copy, so the page is not requested twice. Every other request the page makes
is either answered through the safe fetcher (public addresses only, checked at every redirect,
with size and time limits and no cookies) or refused: images, media, fonts, stylesheets, frames,
methods other than GET, schemes other than http and https, known analytics and advertising
hosts, same-site addresses that robots.txt blocks, and anything beyond the per-page budget.

Anything that escapes interception reaches nothing: the browser's proxy is a local listener that
closes every connection, loopback addresses go through that proxy too, and WebRTC may not use
direct connections. The browser runs with its sandbox on (app.core.runtime).

One Renderer serves one crawl. It starts the browser on its first render, in a thread of its own
with its own event loop, and closes it with the crawl.
"""

import asyncio
import concurrent.futures
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.core.config import Settings
from app.fetching.fetcher import SafeFetcher
from app.fetching.url_policy import Target, UrlRefused, parse_url
from app.processing.html import ProcessedPage

log = logging.getLogger(__name__)

# Request types a page's text and links can depend on. Everything else is refused.
ALLOWED_TYPES = {"script", "xhr", "fetch"}
CORS_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-credentials",
    "access-control-expose-headers",
)
# Analytics and advertising hosts (and their subdomains): never requested by the renderer, so a
# render neither counts as a visit nor loads advertising.
TRACKER_HOSTS = (
    "google-analytics.com",
    "googletagmanager.com",
    "googlesyndication.com",
    "googleadservices.com",
    "doubleclick.net",
    "adservice.google.com",
    "facebook.net",
    "connect.facebook.net",
    "hotjar.com",
    "clarity.ms",
    "segment.com",
    "segment.io",
    "mixpanel.com",
    "scorecardresearch.com",
    "adnxs.com",
    "criteo.com",
    "taboola.com",
    "outbrain.com",
    "amazon-adsystem.com",
    "bat.bing.com",
    "ads-twitter.com",
    "analytics.twitter.com",
    "snap.licdn.com",
    "quantserve.com",
    "nr-data.net",
    "fullstory.com",
)
BROWSER_ARGS = [
    # Loopback addresses would otherwise bypass the proxy.
    "--proxy-bypass-list=<-loopback>",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-background-networking",
    "--dns-prefetch-disable",
    "--disable-sync",
    "--no-pings",
    "--disable-client-side-phishing-detection",
    "--disable-default-apps",
    "--disable-extensions",
]
MAX_RESOURCE_BYTES = 5_000_000
RESOURCE_TIMEOUT_SECONDS = 10.0
CACHE_BYTES = 40_000_000
SETTLE_MS = 5000  # how long to wait for the page's network to go quiet before reading it
WARM_UP_SECONDS = 90  # the browser's first, blank page
ROBOTS_SAMPLE = 20

# What the home page's render must show for a site to count as needing JavaScript.
MORE_WORDS = 100
MORE_LINKS = 5
SHARE = 1.5


def _anywhere(target: Target) -> str | None:
    """A rendered page may load scripts and data from any public address."""
    return None


def is_tracker(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == t or host.endswith("." + t) for t in TRACKER_HOSTS)


@dataclass
class RenderResult:
    status: str  # rendered or failed
    message: str = ""
    html: str | None = None
    navigated_to: str | None = None  # where a script or meta refresh tried to send the page
    requests_made: int = 0
    from_cache: int = 0
    bytes_loaded: int = 0
    blocked: dict[str, int] = field(default_factory=dict)  # refused requests, by reason
    robots_blocked: list[str] = field(default_factory=list)  # same-site requests robots.txt blocks
    robots_blocked_total: int = 0
    elapsed_ms: int = 0


@dataclass
class _Cached:
    status: int
    headers: dict[str, str]
    body: bytes


class _PageSession:
    """The requests of one page's render."""

    def __init__(
        self,
        renderer: "Renderer",
        url: str,
        body: bytes,
        content_type: str,
        allowed: Callable[[str], bool],
        site_origin: str,
    ) -> None:
        self.r = renderer
        self.url = url
        self.body = body
        self.content_type = content_type
        self.allowed = allowed
        self.site_origin = site_origin
        self.page = None
        self.document_served = False
        self.result = RenderResult(status="failed")

    def refuse(self, reason: str) -> None:
        self.result.blocked[reason] = self.result.blocked.get(reason, 0) + 1

    async def handle(self, route, request) -> None:
        try:
            await self._handle(route, request)
        except Exception as exc:  # a request must never stay open
            log.debug("Render request %s failed: %s", request.url, type(exc).__name__)
            with suppress(Exception):
                await route.abort("failed")

    async def _handle(self, route, request) -> None:
        url = request.url
        if request.is_navigation_request():
            main = self.page is not None and request.frame == self.page.main_frame
            if main and not self.document_served:
                # The page itself: answered with the copy the crawler downloaded.
                self.document_served = True
                await route.fulfill(status=200, headers={"content-type": self.content_type}, body=self.body)
                return
            if main:
                self.result.navigated_to = self.result.navigated_to or url
                self.refuse("navigation")
            else:
                self.refuse("frame")
            await route.abort("blockedbyclient")
            return
        if request.method != "GET":
            self.refuse("method")
            await route.abort("blockedbyclient")
            return
        kind = request.resource_type
        if kind not in ALLOWED_TYPES:
            self.refuse(kind if kind in ("image", "media", "font", "stylesheet") else "other")
            await route.abort("blockedbyclient")
            return
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            self.refuse("scheme")
            await route.abort("blockedbyclient")
            return
        if is_tracker(parts.hostname):
            self.refuse("tracker")
            await route.abort("blockedbyclient")
            return
        if f"{parts.scheme}://{parts.netloc}".lower() == self.site_origin.lower():
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            if not self.allowed(path):
                self.result.robots_blocked_total += 1
                if len(self.result.robots_blocked) < ROBOTS_SAMPLE:
                    self.result.robots_blocked.append(url)
                self.refuse("robots")
                await route.abort("blockedbyclient")
                return
        cached = self.r.cache_get(url)
        if cached is not None:
            self.result.from_cache += 1
            await route.fulfill(status=cached.status, headers=cached.headers, body=cached.body)
            return
        s = self.r.settings
        if (
            self.result.requests_made >= s.render_max_subrequests
            or self.result.bytes_loaded >= s.render_max_bytes
        ):
            self.refuse("budget")
            await route.abort("blockedbyclient")
            return
        self.result.requests_made += 1
        limit = min(MAX_RESOURCE_BYTES, s.render_max_bytes - self.result.bytes_loaded)
        loop = asyncio.get_running_loop()
        fetched = await loop.run_in_executor(self.r.executor, self.r.fetch, url, limit)
        if fetched.ok:
            body = fetched.body or b""
            self.result.bytes_loaded += len(body)
            headers = {"content-type": fetched.headers.get("content-type", "application/octet-stream")}
            headers.update({k: fetched.headers[k] for k in CORS_HEADERS if k in fetched.headers})
            status = fetched.status_code or 200
            if kind == "script":
                self.r.cache_put(url, _Cached(status, headers, body))
            await route.fulfill(status=status, headers=headers, body=body)
        elif fetched.outcome == "http_error" and fetched.status_code:
            # The page sees the real status, as a visitor's browser would.
            await route.fulfill(status=fetched.status_code, headers={"content-type": "text/plain"}, body=b"")
        else:
            self.refuse(fetched.outcome)
            await route.abort("failed")


class Renderer:
    def __init__(self, settings: Settings, fetcher: SafeFetcher) -> None:
        self.settings = settings
        self.fetcher = fetcher
        self.executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="render-fetch"
        )
        self._local = threading.local()
        self._clients: list = []
        self._clients_lock = threading.Lock()
        self._cache: OrderedDict[str, _Cached] = OrderedDict()
        self._cache_bytes = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._crawler = None
        self._run_config = None
        self._blackhole = None
        self._session: _PageSession | None = None
        self._lock: asyncio.Lock | None = None
        self.failed: str | None = None  # why the browser could not start; no render is tried again
        self.browser_version: str | None = None

    # Requests (in the executor's threads)

    def fetch(self, url: str, max_bytes: int):
        client = getattr(self._local, "client", None)
        if client is None:
            client = self.fetcher.open_client()
            self._local.client = client
            with self._clients_lock:
                self._clients.append(client)
        return self.fetcher.fetch(
            url,
            _anywhere,
            accept=None,
            max_bytes=max_bytes,
            timeout_seconds=RESOURCE_TIMEOUT_SECONDS,
            client=client,
            keep_headers=CORS_HEADERS,
        )

    def cache_get(self, url: str) -> _Cached | None:
        cached = self._cache.get(url)
        if cached is not None:
            self._cache.move_to_end(url)
        return cached

    def cache_put(self, url: str, cached: _Cached) -> None:
        if len(cached.body) > CACHE_BYTES // 4 or url in self._cache:
            return
        self._cache[url] = cached
        self._cache_bytes += len(cached.body)
        while self._cache_bytes > CACHE_BYTES and self._cache:
            _, old = self._cache.popitem(last=False)
            self._cache_bytes -= len(old.body)

    # The browser (in the renderer's own thread)

    def _ensure_started(self) -> bool:
        if self.failed is not None:
            return False
        if self._loop is not None:
            return True
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="renderer", daemon=True)
        self._thread.start()
        try:
            asyncio.run_coroutine_threadsafe(self._start(), self._loop).result(timeout=90 + WARM_UP_SECONDS)
        except Exception as exc:
            self.failed = f"The browser could not start ({type(exc).__name__}: {str(exc)[:150]})."
            log.warning("Renderer: %s", self.failed)
            return False
        return True

    async def _start(self) -> None:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
        from crawl4ai.content_scraping_strategy import LXMLWebScrapingStrategy

        async def close_at_once(reader, writer) -> None:
            writer.close()

        self._lock = asyncio.Lock()
        self._blackhole = await asyncio.start_server(close_at_once, "127.0.0.1", 0)
        port = self._blackhole.sockets[0].getsockname()[1]
        s = self.settings
        config = BrowserConfig(
            browser_type="chromium",
            chrome_channel=s.render_browser_channel,
            channel=s.render_browser_channel,
            headless=True,
            proxy_config={"server": f"http://127.0.0.1:{port}"},
            user_agent=s.user_agent,
            viewport_width=1366,
            viewport_height=900,
            accept_downloads=False,
            ignore_https_errors=False,
            java_script_enabled=True,
            verbose=False,
            extra_args=list(BROWSER_ARGS),
        )
        self._crawler = AsyncWebCrawler(config=config)
        await self._crawler.start()
        strategy = self._crawler.crawler_strategy
        strategy.set_hook("on_page_context_created", self._on_page)
        strategy.set_hook("before_retrieve_html", self._settle)
        self._run_config = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS,
            wait_until="load",
            page_timeout=int(s.render_timeout_seconds * 1000),
            delay_before_return_html=0.2,
            check_robots_txt=False,
            max_retries=0,
            magic=False,
            simulate_user=False,
            override_navigator=False,
            remove_overlay_elements=False,
            process_iframes=False,
            screenshot=False,
            pdf=False,
            verbose=False,
            log_console=False,
            scan_full_page=False,
            wait_for_images=False,
            scraping_strategy=LXMLWebScrapingStrategy(),
        )
        with suppress(Exception):
            browser = self._crawler.crawler_strategy.browser_manager.browser
            self.browser_version = f"{s.render_browser_channel} {browser.version}"
        # A fresh browser's first page pays a one-time start-up cost (25 to 50 seconds measured on a
        # cold machine) that would otherwise use up the first real page's time budget. A blank page
        # from memory takes it instead: no request leaves the browser (requests are refused while no
        # page is being rendered).
        started = time.monotonic()
        with suppress(Exception):
            await asyncio.wait_for(
                self._crawler.arun(url="raw:<html><body></body></html>", config=self._run_config.clone()),
                timeout=WARM_UP_SECONDS,
            )
        log.info("Renderer: browser ready in %.1f s after its warm-up", time.monotonic() - started)

    async def _on_page(self, page, context=None, **kwargs):
        session = self._session
        if session is None:  # never: renders hold the lock
            await page.route("**/*", lambda route: route.abort("blockedbyclient"))
            return page
        session.page = page
        await page.route("**/*", session.handle)

        async def close_socket(ws) -> None:
            await ws.close()

        with suppress(Exception):
            await page.route_web_socket("**/*", close_socket)
        return page

    async def _settle(self, page, context=None, **kwargs):
        with suppress(Exception):
            await page.wait_for_load_state("networkidle", timeout=SETTLE_MS)
        return page

    async def _render(self, session: _PageSession) -> RenderResult:
        async with self._lock:
            self._session = session
            started = time.monotonic()
            try:
                crawled = await self._crawler.arun(url=session.url, config=self._run_config.clone())
                result = crawled[0] if isinstance(crawled, list) else crawled
                if getattr(result, "success", False) and result.html:
                    session.result.status, session.result.html = "rendered", result.html
                    session.result.message = "Rendered."
                else:
                    message = (
                        getattr(result, "error_message", "") or "The page could not be rendered."
                    ).strip()
                    session.result.message = message.splitlines()[0][:300]
            except Exception as exc:
                session.result.message = f"The page could not be rendered ({type(exc).__name__})."
            finally:
                self._session = None
                session.result.elapsed_ms = int((time.monotonic() - started) * 1000)
            return session.result

    # The crawl's side

    def render(
        self,
        url: str,
        body: bytes,
        content_type: str,
        charset: str | None,
        allowed: Callable[[str], bool],
        site_origin: str,
    ) -> RenderResult:
        """Renders one page that answered 200, from its downloaded copy. allowed(path) says
        whether robots.txt lets the crawler request a same-site path."""
        if not self._ensure_started():
            return RenderResult(status="failed", message=self.failed or "The browser could not start.")
        header = content_type or "text/html"
        if charset:
            header += f"; charset={charset}"
        session = _PageSession(self, url, body, header, allowed, site_origin)
        future = asyncio.run_coroutine_threadsafe(self._render(session), self._loop)
        try:
            return future.result(timeout=self.settings.render_timeout_seconds + SETTLE_MS / 1000 + 20)
        except concurrent.futures.TimeoutError:
            future.cancel()
            session.result.message = "Rendering took too long."
            return session.result

    def close(self) -> None:
        if self._loop is not None:
            loop = self._loop

            async def stop() -> None:
                if self._crawler is not None:
                    with suppress(Exception):
                        await self._crawler.close()
                if self._blackhole is not None:
                    self._blackhole.close()

            with suppress(Exception):
                asyncio.run_coroutine_threadsafe(stop(), loop).result(timeout=30)
            loop.call_soon_threadsafe(loop.stop)
            if self._thread is not None:
                self._thread.join(timeout=10)
            with suppress(Exception):
                loop.close()
            self._loop = None
        self.executor.shutdown(wait=False, cancel_futures=True)
        with self._clients_lock:
            for client in self._clients:
                with suppress(Exception):
                    client.close()
            self._clients.clear()


# Deciding what to render, and what rendering changed


def first_render_reason(page: ProcessedPage, is_home: bool, mode: str, site_needs_js: bool) -> str | None:
    """Why this page should be rendered, or None. The budget is the caller's to check."""
    if mode == "off":
        return None
    if mode == "all":
        return "all_pages"
    if is_home:
        return "home_page"
    if site_needs_js:
        return "site_needs_javascript"
    if page.javascript.dependence in ("likely", "possible"):
        return "looks_javascript_dependent"
    return None


def _first(values) -> str | None:
    for value in values or []:
        if value:
            return value
    return None


def facts(page: ProcessedPage) -> dict:
    return {
        "words": page.word_count,
        "internalLinks": len({link.url for link in page.internal_links}),
        "externalLinks": len({link.url for link in page.external_links}),
        "title": page.title,
        "description": page.description,
        "canonical": page.canonical,
        "robots": page.robots,
        "h1": _first(page.headings.get("h1")),
        "headings": sum(len(v) for v in page.headings.values()),
        # JSON-LD blocks and microdata and RDFa items, so data only scripts add is seen.
        "structuredData": page.json_ld.blocks
        + page.structured_data["microdata"]
        + page.structured_data["rdfa"],
    }


def _paragraphs(markdown: str) -> list[str]:
    return [p.strip() for p in markdown.split("\n\n") if len(p.strip()) > 40]


def compare(raw: ProcessedPage, rendered: ProcessedPage) -> dict:
    """What the rendered page has that the downloaded HTML lacks."""
    raw_links = {link.url for link in raw.internal_links}
    rendered_only = sorted({link.url for link in rendered.internal_links} - raw_links)
    raw_text = raw.markdown or ""
    added_text = [p for p in _paragraphs(rendered.markdown or "") if p not in raw_text]
    changed = {}
    for name in ("title", "description", "canonical", "robots", "h1"):
        before, after = facts(raw)[name], facts(rendered)[name]
        if (before or None) != (after or None):
            changed[name] = {"html": before, "rendered": after}
    return {
        "raw": facts(raw),
        "rendered": facts(rendered),
        "renderedOnlyLinks": len(rendered_only),
        "renderedOnlyLinkSample": rendered_only[:20],
        "renderedOnlyTextSample": [p[:300] for p in added_text[:3]],
        "changed": changed,
        "_renderedOnlyLinks": rendered_only,  # all of them, for the crawl queue; not stored
    }


def needs_javascript(comparison: dict) -> bool:
    """Whether a render shows the page's content or links depend on JavaScript."""
    raw, rendered = comparison["raw"], comparison["rendered"]
    more_words = rendered["words"] - raw["words"]
    more_links = rendered["internalLinks"] - raw["internalLinks"]
    words = more_words >= MORE_WORDS and rendered["words"] >= raw["words"] * SHARE
    links = more_links >= MORE_LINKS and rendered["internalLinks"] >= raw["internalLinks"] * SHARE
    return words or links


def safe_url(url: str) -> str | None:
    try:
        return parse_url(url).url
    except UrlRefused:
        return None
