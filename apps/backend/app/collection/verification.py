"""Checks a crawl's external links and images after its pages are crawled, with Crawlee.

Crawlee runs the queue: concurrency across hosts, a delay between requests to each host
(ThrottlingRequestManager, which also backs off after a 429), retries of temporary failures, and
the run's statistics. Every request is made by the safe fetcher (public addresses only, checked
at every redirect, no cookies), in a thread, and only the status and headers are read.

Each other host's robots.txt is read first, through the same queue, and its rules for ZoiQuestBot
are obeyed: a blocked address is recorded as not checked. A host's Crawl-delay is used when it is
longer than ours. The crawled site's own images use the crawl's robots rules and are asked as its
pages are (app.crawling.runner): one request at a time, each starting the crawl's delay after the
previous one started, while other hosts are checked side by side.

A host's Retry-After (with a 429) is waited for before its next request, up to the crawl's maximum,
and a host that answers 403 or 429 several times in a row is not asked again: its remaining addresses
are recorded as not checked (app.crawling.politeness).

A link counts as broken only when the answer is definite: 404 or 410, a server error that
persists through the retries, a host that does not exist or refuses connections, a redirect loop
or an invalid certificate. 401, 403, 429 and other refusals often mean that automated requests
are turned away, not that the page is missing: they are recorded as not verifiable.
"""

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from app.core.config import Settings
from app.crawling import politeness, robots
from app.fetching.fetcher import FetchResult, SafeFetcher
from app.fetching.url_policy import Target

log = logging.getLogger(__name__)

EXTERNAL_LINK = "external_link"
IMAGE = "image"
MAX_PER_HOST = 25  # checks per other host, so one slow host cannot hold up the pass
MAX_HOST_DELAY_SECONDS = 30.0
MAX_DURATION_SECONDS = 15 * 60
PROGRESS_SECONDS = 3.0  # how often the number of addresses done is reported
KEEP_ALIVE_SECONDS = 20.0
# As the crawler takes them (app.crawling.runner): robots.txt is often served with another type.
ROBOTS_TYPES = ("text/plain", "text/html", "application/octet-stream", "")
BROKEN_STATUSES = {404, 410}
RETRY_STATUSES = {429, 500, 502, 503, 504}
CERTIFICATE = "The site's security certificate could not be verified."
HOST_REFUSED = "host_refused"
HOST_REFUSED_MESSAGE = (
    "The site refused the checks (403) or asked them to slow down (429) several times in a row, so this "
    "address was not requested."
)
UNREACHABLE = "The site could not be reached."


def _anywhere(target: Target) -> str | None:
    return None


@dataclass
class VerifyTarget:
    url: str
    kind: str  # external_link or image
    pages: int  # how many crawled pages link to it or show it


@dataclass
class Check:
    url: str
    kind: str
    host: str
    pages: int
    # ok, redirected, broken, not_verifiable or not_checked
    status: str
    reason: str | None = None
    message: str = ""
    http_status: int | None = None
    final_url: str | None = None
    redirects: int = 0
    content_type: str | None = None
    content_length: int | None = None
    elapsed_ms: int | None = None
    attempts: int = 0


@dataclass
class VerificationRun:
    checks: list[Check] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


class _Temporary(Exception):
    """A temporary failure: Crawlee retries the request."""

    def __init__(self, result: FetchResult) -> None:
        super().__init__(result.message)
        self.result = result


def classify(result: FetchResult) -> tuple[str, str | None]:
    """(status, reason) for a finished check."""
    status = result.status_code
    if result.outcome == "ok":
        return ("redirected" if len(result.hops) > 1 else "ok"), None
    if result.outcome == "http_error" and status is not None:
        if status in BROKEN_STATUSES:
            return "broken", f"http_{status}"
        if status >= 500 and status != 503:
            return "broken", "server_error"
        return "not_verifiable", f"http_{status}"
    if result.outcome in ("redirect_loop", "redirect_limit"):
        return "broken", result.outcome
    if result.outcome == "network_error":
        if result.message == CERTIFICATE:
            return "broken", "certificate"
        if result.message == UNREACHABLE:
            return "broken", "unreachable"
        return "not_verifiable", "network_error"
    if result.outcome == "timeout":
        return "not_verifiable", "timeout"
    if result.outcome == "refused":
        return "not_checked", "refused_by_policy"
    return "not_verifiable", result.outcome


def is_temporary(result: FetchResult) -> bool:
    if result.outcome in ("timeout",):
        return True
    if result.outcome == "network_error" and result.message not in (CERTIFICATE, UNREACHABLE):
        return True
    return result.outcome == "http_error" and (result.status_code or 0) in RETRY_STATUSES


def _retry_after(result: FetchResult, cap_seconds: float) -> timedelta | None:
    seconds = politeness.retry_after_seconds((result.headers or {}).get("retry-after"))
    if seconds is None:
        return None
    return timedelta(seconds=min(seconds, cap_seconds))


def _longer_host_delay(throttler, url: str, seconds: float) -> None:
    """Makes a host's interval longer, such as to its robots.txt Crawl-delay, from now on.

    Crawlee keeps the first interval set for a host and ignores later ones, and the host's interval is
    set before its robots.txt is read, so the longer one is written to the host's throttle state
    (crawlee is pinned to one version, and the tests check that the Crawl-delay is kept).
    """
    throttler.set_crawl_delay(url, seconds)
    state = throttler._get_domain_state(url)
    wanted = timedelta(seconds=seconds)
    if state is not None and (state.crawl_delay is None or state.crawl_delay < wanted):
        state.crawl_delay = wanted
        # The robots.txt request was just made: the next request waits the whole interval.
        state.apply_crawl_delay(datetime.now(UTC))


def _hold_host(throttler, url: str) -> None:
    """Gives the host no other request while this one is under way (Crawlee spaces a host's requests
    from their start, so a slow answer would otherwise overlap the next request)."""
    state = throttler._get_domain_state(url)
    if state is not None:
        state.crawl_delay_until = datetime.now(UTC) + timedelta(hours=1)


def _release_host(throttler, url: str) -> None:
    """The host may be given its next request now."""
    state = throttler._get_domain_state(url)
    if state is not None:
        state.crawl_delay_until = datetime.now(UTC)


async def _close_queues(throttler) -> None:
    """Crawlee keeps request queues for the whole process, found again by name and storage class,
    not per run. A queue left open would be reused by the next pass in this worker with this pass's
    requests recorded as handled, so that pass would skip the same addresses (a re-crawl's images,
    another crawl's links to the same site). Dropping the queues ends them with the pass."""
    try:
        await throttler.drop()
    except Exception:
        log.warning("The link checks' request queues could not be closed", exc_info=True)


class Verifier:
    def __init__(
        self,
        settings: Settings,
        fetcher: SafeFetcher,
        site_origin: str,
        site_rules: robots.RobotsRules,
        site_delay_seconds: float,
        keep_alive: Callable[[], None] | None = None,
        progress: Callable[[int], None] | None = None,
    ) -> None:
        self.s = settings
        self.fetcher = fetcher
        self.site_origin = site_origin.lower()
        self.site_host = urlsplit(self.site_origin).hostname or ""
        self.site_rules = site_rules
        self.site_delay = site_delay_seconds
        self.keep_alive = keep_alive
        self.progress = progress
        self._local = threading.local()
        self._clients: list = []
        self._lock = threading.Lock()
        self._stopped: BaseException | None = None

    def _is_site_host(self, url: str) -> bool:
        """An address on the crawled site's host, whatever its scheme or port (Crawlee spaces requests
        by host name)."""
        return (urlsplit(url).hostname or "") == self.site_host

    # Requests (in worker threads)

    def _client(self):
        client = getattr(self._local, "client", None)
        if client is None:
            client = self.fetcher.open_client()
            self._local.client = client
            with self._lock:
                self._clients.append(client)
        return client

    def _check(self, url: str) -> FetchResult:
        return self.fetcher.fetch(
            url,
            _anywhere,
            accept=None,
            read_body=False,
            timeout_seconds=self.s.verify_timeout_seconds,
            client=self._client(),
        )

    def _robots(self, origin: str) -> FetchResult:
        return self.fetcher.fetch(
            origin + "/robots.txt",
            _anywhere,
            accept=ROBOTS_TYPES,
            max_bytes=robots.MAX_BYTES,
            timeout_seconds=self.s.verify_timeout_seconds,
            client=self._client(),
        )

    # The pass

    def run(self, targets: list[VerifyTarget]) -> VerificationRun:
        """Checks the targets; blocks until done. Raises what keep_alive raised (a cancelled crawl)."""
        started = time.monotonic()
        try:
            run = asyncio.run(self._run(targets))
        finally:
            with self._lock:
                for client in self._clients:
                    with suppress(Exception):
                        client.close()
                self._clients.clear()
        if self._stopped is not None:
            raise self._stopped
        run.summary["durationSeconds"] = round(time.monotonic() - started, 1)
        return run

    async def _run(self, targets: list[VerifyTarget]) -> VerificationRun:
        from crawlee import ConcurrencySettings, Request
        from crawlee._service_locator import ServiceLocator
        from crawlee.configuration import Configuration
        from crawlee.crawlers import BasicCrawler
        from crawlee.events import LocalEventManager
        from crawlee.request_loaders import ThrottlingRequestManager
        from crawlee.storage_clients import MemoryStorageClient
        from crawlee.storages import RequestQueue

        logging.getLogger("crawlee").setLevel(logging.WARNING)
        logging.getLogger("crawlee._service_locator").setLevel(logging.ERROR)
        results: dict[tuple[str, str], Check] = {}
        refusals: dict[str, politeness.RefusalCount] = {}
        by_origin: dict[str, list[VerifyTarget]] = {}
        for target in targets:
            parts = urlsplit(target.url)
            origin = f"{parts.scheme}://{parts.netloc}".lower()
            by_origin.setdefault(origin, []).append(target)

        def record(
            target: VerifyTarget, status: str, reason: str | None, message: str = "", result=None, attempts=0
        ):
            check = Check(
                url=target.url,
                kind=target.kind,
                host=(urlsplit(target.url).hostname or "").lower(),
                pages=target.pages,
                status=status,
                reason=reason,
                message=message[:300],
                attempts=attempts,
            )
            if result is not None:
                check.http_status = result.hops[0].status if result.hops else result.status_code
                check.final_url = result.final_url if result.final_url != target.url else None
                check.redirects = max(len(result.hops) - 1, 0)
                check.content_type = result.content_type
                length = (result.headers or {}).get("content-length", "")
                check.content_length = int(length) if length.isdigit() else None
                check.elapsed_ms = result.elapsed_ms
                check.message = (message or result.message)[:300]
            results[(target.kind, target.url)] = check

        queued: list = []
        own: list[VerifyTarget] = []
        for origin, items in by_origin.items():
            if origin == self.site_origin:
                own = items
                continue
            if len(items) > MAX_PER_HOST:
                for target in items[MAX_PER_HOST:]:
                    record(
                        target,
                        "not_checked",
                        "host_limit",
                        f"Only {MAX_PER_HOST} addresses per other site are checked.",
                    )
                by_origin[origin] = items = items[:MAX_PER_HOST]
            queued.append(
                Request.from_url(
                    origin + "/robots.txt",
                    label="robots",
                    unique_key=f"robots:{origin}",
                    user_data={"origin": origin},
                )
            )
        for target in own:
            path = urlsplit(target.url)
            if not self.site_rules.allows((path.path or "/") + (f"?{path.query}" if path.query else "")):
                record(
                    target,
                    "not_checked",
                    "robots",
                    "The site's robots.txt does not let the crawler request it.",
                )
            else:
                queued.append(self._request(Request, target))

        configuration = Configuration(purge_on_start=True, max_used_memory_ratio=0.9)
        storage = MemoryStorageClient()
        events = LocalEventManager()
        locator = ServiceLocator(configuration=configuration, event_manager=events, storage_client=storage)
        hosts = sorted({urlsplit(r.url).hostname for r in queued if urlsplit(r.url).hostname})
        inner = await RequestQueue.open(storage_client=storage, configuration=configuration)
        retry_cap = float(self.s.crawl_retry_after_max_seconds)
        throttler = ThrottlingRequestManager(
            inner,
            domains=hosts,
            request_manager_opener=RequestQueue.open,
            service_locator=locator,
            base_delay=timedelta(seconds=2),
            # A site's Retry-After is honoured up to the crawl's maximum (Crawlee caps it here).
            max_delay=timedelta(seconds=max(MAX_HOST_DELAY_SECONDS, retry_cap)),
            max_domain_stall=timedelta(seconds=MAX_DURATION_SECONDS),
        )
        base_delay = self.s.verify_host_delay_ms / 1000
        for host in hosts:
            # The site's own host: the crawl's delay, which already respects its robots.txt
            # Crawl-delay (one request at a time, below). Other hosts: ours, or their Crawl-delay
            # once read (below).
            delay = self.site_delay if host == self.site_host else base_delay
            throttler.set_crawl_delay(f"https://{host}/", delay)

        crawler = BasicCrawler(
            request_manager=throttler,
            storage_client=storage,
            configuration=configuration,
            event_manager=events,
            concurrency_settings=ConcurrencySettings(
                min_concurrency=1,
                max_concurrency=self.s.verify_concurrency,
                desired_concurrency=min(4, self.s.verify_concurrency),
            ),
            max_request_retries=2,
            # A check of the site's own host also waits out the crawl's delay (one_at_a_time, below).
            request_handler_timeout=timedelta(
                seconds=self.s.verify_timeout_seconds * 2 + 10 + self.site_delay
            ),
            configure_logging=False,
            use_session_pool=False,
            retry_on_blocked=False,
            keep_alive=False,
        )
        targets_by_key = {(t.kind, t.url): t for t in targets}

        @asynccontextmanager
        async def one_at_a_time(url: str):
            """A request to the crawled site's host is the only one under way there, and the next
            starts the crawl's delay after it started, as its pages do. The slot waits out the rest
            of the delay itself: Crawlee would look at the host again only at its next round, up to
            half a second later."""
            if not self._is_site_host(url):
                yield
                return
            _hold_host(throttler, url)
            started = time.monotonic()
            try:
                yield
            finally:
                try:
                    rest = self.site_delay - (time.monotonic() - started)
                    if rest > 0:
                        await asyncio.sleep(rest)
                finally:
                    _release_host(throttler, url)

        @crawler.router.default_handler
        async def handle(context) -> None:
            request = context.request
            if request.label == "robots":
                origin = request.user_data["origin"]
                async with one_at_a_time(origin + "/robots.txt"):
                    result = await asyncio.to_thread(self._robots, origin)
                status = result.status_code or 0
                items = by_origin.get(origin, [])
                if result.ok:
                    rules = robots.parse(result.text())
                elif result.outcome == "http_error" and 400 <= status < 500 and status != 429:
                    rules = robots.allow_all()
                elif result.outcome == "refused":
                    for target in items:
                        record(target, "not_checked", "refused_by_policy", result.message)
                    return
                else:
                    for target in items:
                        record(
                            target,
                            "not_checked",
                            "robots_unreachable",
                            "The site's robots.txt could not be read, so its addresses were not requested.",
                        )
                    return
                if rules.crawl_delay is not None:
                    if rules.crawl_delay > MAX_HOST_DELAY_SECONDS:
                        for target in items:
                            record(
                                target,
                                "not_checked",
                                "crawl_delay",
                                "The site's robots.txt asks for a longer delay than the checks allow.",
                            )
                        return
                    _longer_host_delay(throttler, origin + "/", max(rules.crawl_delay, base_delay))
                allowed = []
                for target in items:
                    parts = urlsplit(target.url)
                    if rules.allows((parts.path or "/") + (f"?{parts.query}" if parts.query else "")):
                        allowed.append(self._request(Request, target))
                    else:
                        record(
                            target,
                            "not_checked",
                            "robots",
                            "The site's robots.txt does not let the crawler request it.",
                        )
                if allowed:
                    await context.add_requests(allowed)
                return
            target = targets_by_key[(request.user_data["kind"], request.user_data["url"])]
            host = (urlsplit(target.url).hostname or "").lower()
            count = refusals.setdefault(host, politeness.RefusalCount(self.s.crawl_max_consecutive_refusals))
            if count.count >= count.limit:
                record(target, "not_checked", HOST_REFUSED, HOST_REFUSED_MESSAGE)
                return
            async with one_at_a_time(target.url):
                result = await asyncio.to_thread(self._check, target.url)
            count.answer(result.status_code)
            if is_temporary(result):
                if result.status_code == 429:
                    throttler.record_domain_delay(target.url, retry_after=_retry_after(result, retry_cap))
                raise _Temporary(result)
            status, reason = classify(result)
            record(target, status, reason, result=result, attempts=request.retry_count + 1)

        @crawler.failed_request_handler
        async def failed(context, error) -> None:
            request = context.request
            if request.label == "robots":
                origin = request.user_data["origin"]
                for target in by_origin.get(origin, []):
                    record(
                        target,
                        "not_checked",
                        "robots_unreachable",
                        "The site's robots.txt could not be read.",
                    )
                return
            target = targets_by_key[(request.user_data["kind"], request.user_data["url"])]
            if isinstance(error, _Temporary):
                status, reason = classify(error.result)
                record(target, status, reason, result=error.result, attempts=request.retry_count + 1)
            else:
                record(
                    target, "not_verifiable", "check_failed", f"The check failed ({type(error).__name__})."
                )

        async def beat() -> None:
            alive_at = time.monotonic()
            while True:
                await asyncio.sleep(PROGRESS_SECONDS)
                if self.progress is not None:
                    try:
                        self.progress(len(results))
                    except Exception:  # progress is shown to people, never a reason to stop
                        log.warning("The progress of the link and image checks was not saved", exc_info=True)
                if self.keep_alive is None or time.monotonic() - alive_at < KEEP_ALIVE_SECONDS:
                    continue
                alive_at = time.monotonic()
                try:
                    self.keep_alive()
                except BaseException as exc:  # cancelled, or the lease was lost
                    self._stopped = exc
                    crawler.stop("The crawl was stopped.")
                    return

        heart = asyncio.create_task(beat())
        timed_out = False
        run_started = time.monotonic()
        try:
            stats = await asyncio.wait_for(crawler.run(queued), timeout=MAX_DURATION_SECONDS)
        except TimeoutError:
            timed_out = True
            crawler.stop("Time limit.")
            stats = None
        finally:
            heart.cancel()
            with suppress(BaseException):
                await heart
            await _close_queues(throttler)
        # Crawlee can end its run quietly when cancelled at the time limit, and wait_for then returns
        # instead of raising, so the clock decides whether the limit was reached.
        timed_out = timed_out or time.monotonic() - run_started >= MAX_DURATION_SECONDS
        for target in targets:
            if (target.kind, target.url) not in results:
                reason = "time_limit" if timed_out else "not_reached"
                record(target, "not_checked", reason, "The checks stopped before reaching it.")

        checks = list(results.values())
        summary = {"engine": "crawlee", "targets": len(targets)}
        for kind in (EXTERNAL_LINK, IMAGE):
            counts: dict[str, int] = {}
            for check in checks:
                if check.kind == kind:
                    counts[check.status] = counts.get(check.status, 0) + 1
            summary[kind] = counts
        summary["hosts"] = len(hosts)
        if stats is not None:
            data = asdict(stats) if hasattr(stats, "__dataclass_fields__") else dict(stats)
            summary["statistics"] = {
                k: (v.total_seconds() if isinstance(v, timedelta) else v)
                for k, v in data.items()
                if isinstance(v, (int, float, timedelta, dict))
            }
        summary["timedOut"] = timed_out
        return VerificationRun(checks=checks, summary=summary)

    @staticmethod
    def _request(request_class, target: VerifyTarget):
        return request_class.from_url(
            target.url,
            unique_key=f"{target.kind}:{target.url}",
            user_data={"kind": target.kind, "url": target.url},
        )
