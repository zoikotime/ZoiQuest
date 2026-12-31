"""Runs one crawl of a verified site, one request at a time.

Order: check the site may be fetched, read robots.txt, read sitemaps, then work through the
address queue breadth first (lowest depth first). Every request goes through the safe fetcher,
which checks each address and redirect step against the site and robots.txt before connecting.
Requests are spaced by the crawl's delay, or by robots.txt's Crawl-delay when that is longer.

The crawl stops at its page, depth, discovery and time limits, when cancelled, when its
permission lapses, after repeated failures, or when the site refuses it (403) or asks it to slow
down (429) several times in a row. A 429 or 503 doubles the delay, and its Retry-After is waited for
before the next request, up to a maximum (app.crawling.politeness).

A worker holds the crawl through a lease it renews before every page and before every wait; if the
worker stops, another one resumes from the stored queue. The time limit counts time spent crawling,
not time spent waiting for a worker.

When the crawl ends it records its coverage (see app.crawling.definitions): a crawl stopped by a
limit, or with pages that could not be read, is never recorded as complete.

A public crawl (Public Website Analysis) also reads the site's TDMRep file after robots.txt and
records its decision to go ahead in the audit log: the policy version, purpose, source grant, opt-out
check, robots.txt and TDMRep results, user agent, limits and delay. Pages whose text and data mining
rights are reserved are never stored or analysed (app.crawling.tdm). It stops before its next page
when the site's owner opts out, or when public analysis is switched off for the site.

Each page read is stored: its original bytes and Markdown go to the content store, and a snapshot
with its links and images goes to the database, in one savepoint so a failure leaves no partial
rows. Before every page the crawl checks free disk space and the storage budgets; when either runs
out it pauses (status paused, with the reason) and keeps its queue, and an admin can resume it.
"""

import dataclasses
import gc
import hashlib
import logging
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import NoReturn
from urllib.parse import urljoin

import httpx
from sqlalchemy import String, any_, cast, delete, event, exists, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import audit
from app.collection import rendering as js
from app.collection import verification
from app.core import memory
from app.core.config import Settings
from app.crawling import definitions, politeness, robots, sitemaps, tdm
from app.crawling.review import Resource, supporting_resources
from app.crawling.robots import RobotsRules
from app.fetching.fetcher import REDIRECT_STATUSES, FetchResult, SafeFetcher, ScopeCheck
from app.fetching.url_policy import Target, UrlRefused, parse_url
from app.fetching.validators import Validators, http_date, read_validators, valid_etag
from app.models import (
    ContentBlob,
    Crawl,
    CrawlSitemap,
    CrawlUrl,
    LinkCheck,
    PageImage,
    PageLink,
    PageRender,
    PageSnapshot,
    Site,
    SiteUrl,
    SourceGrant,
)
from app.models.crawl import PAUSE_REASONS
from app.processing import details
from app.processing.html import EXTRACTOR_VERSION, ProcessedPage, process_page, robots_directives
from app.sites import public
from app.sites.service import OUTSIDE_SITE, fetch_problem, site_scope
from app.storage import accounting
from app.storage.content_store import (
    GB,
    BlobRef,
    ContentStore,
    StorageError,
    StorageRefused,
    Stored,
    content_store,
)

log = logging.getLogger("zoiquest.crawl")

ROBOTS_BLOCKED = "Blocked by robots.txt."
TDM_RESERVED_MESSAGE = (
    "The site reserves its text and data mining rights for this page (TDMRep), so it was not stored "
    "or analysed."
)
SITEMAP_REJECTS_KEPT = 100  # refused sitemap entries kept per sitemap; the count covers all
SITEMAP_UPDATE_BATCH = 5_000
REDIRECT_CHAIN_MAX = 50  # far above the redirect limit; a guard only
ROBOTS_TYPES = ("text/plain", "text/html", "application/octet-stream", "")
SLOW_DOWN = {429, 503}
SITE_REFUSED = "site_refused"  # the crawl's end reason after repeated 403 and 429 answers
UNREACHABLE = {"timeout", "network_error"}
# Fetch outcomes that are recorded as skipped rather than failed.
SKIP_OUTCOMES = {"wrong_content_type": "not_html"}
RESOURCE_MESSAGES = {
    definitions.SITEMAP_FILE: "Read as one of this crawl's sitemaps; not fetched again as a page.",
    definitions.ROBOTS_FILE: (
        "The site's robots.txt, read at the start of the crawl; not fetched again as a page."
    ),
}
SITE_VARIANT = (
    "A link to the http or https, or www or non-www, form of the site. Only the verified address is crawled."
)


def now() -> datetime:
    return datetime.now(UTC)


def url_key(target: Target) -> tuple[str, str]:
    """The normalized address used to find duplicates, and its hash."""
    return target.url, hashlib.sha256(target.url.encode("utf-8")).hexdigest()


class CrawlStopped(Exception):
    def __init__(self, status: str, reason: str, message: str) -> None:
        super().__init__(message)
        self.status, self.reason, self.message = status, reason, message


class LeaseLost(Exception):
    """Another worker took the crawl over; stop without changing it."""


class CrawlPaused(Exception):
    """No room to store more content: pause, keep the queue, and wait for an admin to resume."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason, self.message = reason, message


class CrawlRunner:
    def __init__(
        self,
        settings: Settings,
        fetcher: SafeFetcher,
        sessions: sessionmaker[Session],
        worker_id: str,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        store: ContentStore | None = None,
    ) -> None:
        self.settings = settings
        self.fetcher = fetcher
        self.sessions = sessions
        self.worker_id = worker_id
        self.sleep = sleep
        self.clock = clock
        self._store = store
        # Called between two pages, once a page is committed: it wakes the crawl's live results
        # (app.checks.live), and returns when the crawl may go on (app.crawling.sharing). It must not
        # raise, and when it takes long, it must renew this worker's hold on the crawl.
        self.on_page_stored: Callable[[], None] | None = None

    @property
    def store(self) -> ContentStore:
        if self._store is None:
            self._store = content_store(self.settings)
        return self._store

    # Entry point

    def run(self, crawl_id) -> str:
        with self.sessions() as session, self.fetcher.open_client() as client:
            crawl = session.get(Crawl, crawl_id)
            site = session.get(Site, crawl.site_id)
            job = _Job(self, session, client, crawl, site)
            try:
                try:
                    job.execute()
                except CrawlStopped as stop:
                    if stop.status != "completed":
                        raise
                    job.close_renderer()
                    job.verify()
                    raise
            except LeaseLost:
                session.rollback()
                log.info("Crawl %s was taken over by another worker", crawl_id)
                return "lease_lost"
            except CrawlStopped as stop:
                job.finish(stop.status, stop.reason, stop.message)
            except CrawlPaused as paused:
                job.pause(paused.reason, paused.message)
            except Exception:
                log.exception("Crawl %s failed unexpectedly", crawl_id)
                session.rollback()
                crawl = session.get(Crawl, crawl_id)
                job.crawl = crawl
                job.finish("failed", "error", "The crawl stopped because of an unexpected error.")
            finally:
                job.close_renderer()
            return job.crawl.status


class _Job:
    def __init__(self, runner: CrawlRunner, session: Session, client: httpx.Client, crawl: Crawl, site: Site):
        self.r = runner
        self.s = runner.settings
        self.session = session
        self.client = client
        self.crawl = crawl
        self.site = site
        self.rules: RobotsRules = robots.allow_all()
        self.delay = crawl.delay_ms / 1000
        self.next_request_at = 0.0
        self.consecutive_failures = 0
        self.refusals = politeness.RefusalCount(self.s.crawl_max_consecutive_refusals)
        self.last_beat = runner.clock()
        self.disk_warned = False
        self.memory_warned = False
        # robots.txt and the sitemaps fetched as such, by address: links to them are not pages.
        self.resources: dict[str, Resource] = {}
        self.tdm: tdm.TdmRules = tdm.not_applicable()
        self.public = crawl.mode == "public"
        # JavaScript rendering (app.collection.rendering): one browser for the crawl, started on the
        # first render. A crawl begun before rendering existed (render_mode None) never renders.
        self.renderer: js.Renderer | None = None
        summary = crawl.rendering or {}
        self.site_needs_js = bool(summary.get("siteNeedsJavaScript"))
        self.rendered = int(summary.get("pagesRendered", 0))
        self.last_snapshot_id: int | None = None
        # The addresses this crawl has recorded (their url_hash), read from the table on first use
        # and kept current, so a link to one of them costs no statement: most links of a page lead
        # to addresses already recorded (its menus). Read again after any rollback, which can undo
        # recorded addresses.
        self._recorded_hashes: set[str] | None = None
        event.listen(session, "after_soft_rollback", self._forget_recorded)

    def _forget_recorded(self, session: Session, previous_transaction) -> None:
        self._recorded_hashes = None

    def _recorded(self) -> set[str]:
        if self._recorded_hashes is None:
            self._recorded_hashes = set(
                self.session.scalars(select(CrawlUrl.url_hash).where(CrawlUrl.crawl_id == self.crawl.id))
            )
        return self._recorded_hashes

    # Main sequence

    def execute(self) -> None:
        if self.crawl.status == "cancelling":
            started = self.crawl.started_at is not None
            raise CrawlStopped(
                "cancelled",
                "cancelled",
                "Cancelled by a user." if started else "Cancelled before it started.",
            )
        self._check_permission()
        if self.crawl.started_at is None:
            self.crawl.started_at = now()
            # Set on the first start only: a crawl begun before these were recorded stays None.
            self.crawl.records_version = definitions.RECORDS_VERSION
            self.crawl.render_mode = self.s.render_mode
        self.crawl.status = "running"
        self.crawl.phase = "crawling"
        # Pages that were being fetched when a previous worker stopped go back in the queue.
        self.session.execute(
            update(CrawlUrl)
            .where(CrawlUrl.crawl_id == self.crawl.id, CrawlUrl.status == "fetching")
            .values(status="queued")
        )
        self.session.commit()

        self._read_robots()
        if self.public:
            self._read_tdm()
        if not self.session.scalar(select(func.count()).where(CrawlUrl.crawl_id == self.crawl.id)):
            self.enqueue(self.site.origin + "/", depth=0, source="seed", parent=None, link_depth=0)
            self.session.commit()
        if not self.crawl.sitemaps_done:
            self._read_sitemaps()
        # Also on resume: the sitemaps were read by an earlier run of the crawl.
        self.resources.update(supporting_resources(self.session, self.crawl, self.site.origin))
        self._settle_resources()
        self._crawl_pages()

    def _crawl_pages(self) -> None:
        time_limit = self.s.crawl_max_duration_minutes * 60
        while True:
            self._heartbeat()
            # An empty queue is checked before the limits: a crawl that used exactly its page limit
            # and has nothing left has finished, not stopped at the limit.
            if not self._queue_has_work():
                self._finished_queue()
            if self.crawl.active_seconds >= time_limit:
                raise CrawlStopped("completed", "time_limit", "Stopped at the time limit.")
            if self.crawl.pages_requested >= self.crawl.max_pages:
                raise CrawlStopped("completed", "page_limit", "Stopped at the page limit.")
            self._check_storage()
            self._check_memory()
            row = self.session.scalar(
                select(CrawlUrl)
                .where(CrawlUrl.crawl_id == self.crawl.id, CrawlUrl.status == "queued")
                .order_by(*QUEUE_ORDER)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                self._finished_queue()
            row.status = "fetching"
            self.session.commit()
            self._fetch_page(row)
            self._update_counters()
            self.session.commit()
            if self.r.on_page_stored is not None:
                self.r.on_page_stored()

    def _queue_has_work(self) -> bool:
        return self.session.scalar(
            select(
                exists().where(
                    CrawlUrl.crawl_id == self.crawl.id, CrawlUrl.status.in_(("queued", "fetching"))
                )
            )
        )

    def _finished_queue(self) -> NoReturn:
        message = "Every address found was handled."
        if self.crawl.discovery_limited:
            message += " Some addresses were not recorded because the discovery limit was reached."
        raise CrawlStopped("completed", "finished", message)

    # Permission, lease and cancellation

    def _check_permission(self) -> None:
        self.session.refresh(self.site)
        problem = fetch_problem(self.session, self.site)
        if problem is not None and problem[0] == "opted_out":
            raise CrawlStopped("cancelled", "opted_out", problem[1])
        if problem is not None:
            raise CrawlStopped("failed", "not_authorized", problem[1])
        if self.public:
            gate = public.gate_problem(self.s, self.site.host)
            if gate is not None:
                raise CrawlStopped("cancelled", "public_analysis_off", gate.message)

    def _heartbeat(self) -> None:
        """Renews the lease, adds the time spent since the last renewal and reads cancellation.

        Raises LeaseLost if another worker owns the crawl.
        """
        beat = self.r.clock()
        elapsed = max(beat - self.last_beat, 0.0)
        row = self.session.execute(
            update(Crawl)
            .where(Crawl.id == self.crawl.id, Crawl.lease_owner == self.r.worker_id)
            .values(
                lease_expires_at=now() + timedelta(seconds=self.s.crawl_lease_seconds),
                active_seconds=Crawl.active_seconds + elapsed,
            )
            .returning(Crawl.status)
        ).first()
        if row is None:
            self.session.rollback()
            raise LeaseLost()
        self.last_beat = beat
        if row.status == "cancelling":
            raise CrawlStopped("cancelled", "cancelled", "Cancelled by a user.")
        self._check_permission()
        # Commit last and change nothing afterwards: no transaction or row lock may stay open while
        # the worker waits, or a user's cancel request would wait behind it.
        self.session.commit()

    # Requests

    def _wait_turn(self) -> None:
        if self.next_request_at - self.r.clock() > 0:
            # Renew before waiting, so a long Crawl-delay cannot outlast the lease.
            self._heartbeat()
            wait = self.next_request_at - self.r.clock()
            if wait > 0:
                self.r.sleep(wait)

    def _request(self, url: str, scope: ScopeCheck, **options) -> FetchResult:
        self._wait_turn()
        # One request at a time, each starting the delay after the previous one started, as a
        # robots.txt Crawl-delay is usually read: the time the site takes to answer counts towards it.
        started = self.r.clock()
        try:
            return self.r.fetcher.fetch(url, scope, client=self.client, **options)
        finally:
            self.next_request_at = started + self.delay

    def _exact_origin(self, target: Target) -> str | None:
        return None if target.origin == self.site.origin else OUTSIDE_SITE

    def _page_scope(self, target: Target) -> str | None:
        reason = site_scope(self.site)(target)
        if reason is not None:
            return reason
        if not self.rules.allows(target.path):
            return ROBOTS_BLOCKED
        return TDM_RESERVED_MESSAGE if self.tdm.reserves(target.path) else None

    # robots.txt

    def _read_robots(self) -> None:
        result = self._request(
            self.site.origin + "/robots.txt",
            self._exact_origin,
            accept=ROBOTS_TYPES,
            max_bytes=robots.MAX_BYTES,
            timeout_seconds=self.crawl.page_timeout_seconds,
        )
        self.crawl.robots_http_status = result.status_code
        status = result.status_code or 0
        if result.status_code is not None:
            robots_url = parse_url(self.site.origin + "/robots.txt").url
            self.resources[robots_url] = Resource(definitions.ROBOTS_FILE, result.status_code)
        if result.ok:
            self.rules = robots.parse(result.text())
            self.crawl.robots_status = "found"
            self._keep_robots_copy(result.body or b"")
        elif result.outcome == "http_error" and 400 <= status < 500 and status != 429:
            self.rules = robots.allow_all()
            self.crawl.robots_status = "none"
        else:
            self.crawl.robots_status = "unreachable"
            self.crawl.robots_rules = {"problem": result.message}
            if self.public:
                self._record_decision(False, "robots_unreachable")
            self.session.commit()
            raise CrawlStopped(
                "failed",
                "robots_unreachable",
                f"robots.txt could not be read ({result.message}). "
                "Nothing was crawled, as robots rules require.",
            )
        self.crawl.robots_rules = self.rules.summary()
        if self.rules.crawl_delay is not None:
            self.delay = max(self.delay, min(self.rules.crawl_delay, self.s.crawl_max_delay_ms / 1000))
            # The robots.txt request itself was spaced by the crawl's own delay; the next one waits
            # the Crawl-delay too.
            self.next_request_at = self.r.clock() + self.delay
        self.session.commit()

    # TDMRep (public crawls)

    def _read_tdm(self) -> None:
        """Reads /.well-known/tdmrep.json, like robots.txt a file about the whole site, and records
        the decision to go ahead or stop. A file that cannot be read stops the crawl, as robots.txt
        does; one that reserves every page stops it with nothing fetched."""
        result = self._request(
            self.site.origin + tdm.PATH,
            self._exact_origin,
            accept=tdm.TYPES,
            max_bytes=tdm.MAX_BYTES,
            timeout_seconds=self.crawl.page_timeout_seconds,
        )
        self.tdm = tdm.from_fetch(result)
        if self.tdm.status in ("unreachable", "invalid"):
            self._record_decision(False, f"tdm_{self.tdm.status}")
            self.session.commit()
            raise CrawlStopped(
                "failed",
                f"tdm_{self.tdm.status}",
                f"The site's TDMRep file ({tdm.PATH}) could not be read ({self.tdm.message}). Nothing "
                "was crawled, because a reservation of the site's text and data mining rights cannot be "
                "ruled out.",
            )
        if self.tdm.reserves_everything():
            self._record_decision(False, definitions.TDM_RESERVED)
            self.session.commit()
            raise CrawlStopped(
                "completed",
                definitions.TDM_RESERVED,
                "The site reserves its text and data mining rights for all its pages (TDMRep), so none "
                "was requested.",
            )
        self._record_decision(True, None)
        self.session.commit()

    def _record_decision(self, allowed: bool, reason: str | None) -> None:
        """The record of why this public crawl went ahead or stopped, written each time it starts or
        resumes. A crawl that went ahead is recorded as succeeded, one that stopped as refused."""
        grant_id = self.site.source_grant_id
        grant = self.session.get(SourceGrant, grant_id) if grant_id else None
        audit.record(
            self.session,
            action="public_crawl.decision",
            outcome="succeeded" if allowed else "refused",
            organization_id=self.crawl.organization_id,
            actor_user_id=None,
            target_type="crawl",
            target_id=self.crawl.id,
            detail={
                "decision": "allowed" if allowed else "stopped",
                "reason": reason,
                "policy_version": self.s.public_policy_version,
                "scope": "local_test_site" if public.is_test_site(self.s, self.site.host) else "public_sites",
                "purpose": self.site.public_purpose,
                "source_grant_id": str(grant.id) if grant else None,
                "source_grant_expires_at": grant.expires_at.isoformat() if grant else None,
                "opt_out_checked_at": now().isoformat(),
                "opted_out": False,  # checked before every page; an opted-out site never gets here
                "robots": {
                    "status": self.crawl.robots_status,
                    "http_status": self.crawl.robots_http_status,
                    "group": self.rules.group,
                },
                "tdm": self.tdm.summary(),
                "user_agent": self.s.user_agent,
                "max_pages": self.crawl.max_pages,
                "max_depth": self.crawl.max_depth,
                "delay_ms": self.crawl.delay_ms,
                "effective_delay_ms": round(self.delay * 1000),
            },
        )

    def _keep_robots_copy(self, body: bytes) -> None:
        """Stores robots.txt as received, in the organization's content store, so its rules for
        other crawlers (such as search engines) can be read later. It is small (at most robots.MAX_BYTES
        are read) and is kept with the crawl's summary. A failure to store it never stops the crawl:
        the copy is then missing, and checks that need it say so."""
        mode, org = self.crawl.mode, self.crawl.organization_id
        self.crawl.robots_blob_id = None
        try:
            used = accounting.lock_usage(self.session, org, mode)
            ref = self.r.store.put(mode, org, body[: robots.MAX_BYTES], used=used)
        except (StorageError, OSError) as exc:  # includes a budget or disk-space refusal
            log.warning("Crawl %s: robots.txt could not be stored: %s", self.crawl.id, type(exc).__name__)
            return
        try:
            with self.session.begin_nested():  # a failure undoes only this record
                self.crawl.robots_blob_id = accounting.record_blob(self.session, org, mode, ref)
        except SQLAlchemyError as exc:
            self.crawl.robots_blob_id = None
            log.warning("Crawl %s: robots.txt could not be recorded: %s", self.crawl.id, type(exc).__name__)

    # Sitemaps

    def _read_sitemaps(self) -> None:
        pending: list[tuple[str, str]] = [
            (urljoin(self.site.origin + "/", u), "robots") for u in self.rules.sitemaps
        ]
        pending.append((self.site.origin + "/sitemap.xml", "default"))
        seen: set[str] = set()
        read = 0
        while pending:
            url, source = pending.pop(0)
            try:
                target = parse_url(url)
            except UrlRefused as exc:
                self._record_sitemap(url, source, "skipped", message=exc.message)
                continue
            if target.url in seen:
                continue
            seen.add(target.url)
            if target.origin != self.site.origin:
                self._record_sitemap(target.url, source, "skipped", message="The sitemap is on another site.")
                continue
            if read >= self.s.crawl_max_sitemaps:
                self._record_sitemap(target.url, source, "skipped", message="The sitemap limit was reached.")
                continue
            if source == "default" and not self.rules.allows(target.path):
                self._record_sitemap(target.url, source, "skipped", message=ROBOTS_BLOCKED)
                continue
            read += 1
            self._heartbeat()
            result = self._request(
                target.url,
                self._exact_origin,
                accept=sitemaps.SITEMAP_TYPES,
                timeout_seconds=self.crawl.page_timeout_seconds,
            )
            if not result.ok:
                message = result.message
                if source == "default" and result.status_code == 404:
                    message = "There is no sitemap at the usual address."
                self._record_sitemap(target.url, source, "failed", http=result.status_code, message=message)
                continue
            parsed = sitemaps.read(result.body or b"", result.content_type, self.s.max_response_bytes)
            if parsed.kind == "invalid":
                self._record_sitemap(
                    target.url, source, "invalid", http=result.status_code, message=parsed.problem
                )
                continue
            added, entries = 0, SitemapEntries()
            if parsed.kind == "index":
                pending.extend((loc, "index") for loc in parsed.locations)
            else:
                added, entries = self._sitemap_entries(parsed.locations)
            message = "Only the first 50,000 entries were read." if parsed.truncated else None
            self._record_sitemap(
                target.url,
                source,
                "read",
                kind=parsed.kind,
                http=result.status_code,
                entries=len(parsed.locations),
                added=added,
                message=message,
                rejected=entries.rejected,
                rejected_entries=entries.rejected_entries,
                not_recorded=entries.not_recorded,
            )
        self.crawl.sitemaps_done = True
        self._update_counters()
        self.session.commit()

    def _sitemap_entries(self, locations: list[str]) -> tuple[int, "SitemapEntries"]:
        """Queues a sitemap's addresses and records which addresses of the crawl it lists, including
        ones already found another way (such as the home page). Entries outside the site, or whose
        address cannot be read, are refused and recorded (the first ones, with the count); entries
        left unrecorded by the discovery limit are counted."""
        added, entries, digests = 0, SitemapEntries(), set()
        scope = site_scope(self.site)
        for loc in locations:
            try:
                target = parse_url(loc.split("#", 1)[0])
            except UrlRefused as exc:
                entries.refuse(loc, "unreadable", exc.message)
                continue
            if scope(target) == OUTSIDE_SITE:
                entries.refuse(target.url, "outside_site", OUTSIDE_SITE)
                continue
            added += self.enqueue(target.url, depth=1, source="sitemap", parent=None, link_depth=None)
            digests.add(url_key(target)[1])
        listed = 0
        ordered = sorted(digests)
        for start in range(0, len(ordered), SITEMAP_UPDATE_BATCH):
            batch = ordered[start : start + SITEMAP_UPDATE_BATCH]
            listed += self.session.execute(
                update(CrawlUrl)
                .where(CrawlUrl.crawl_id == self.crawl.id, CrawlUrl.url_hash.in_(batch))
                .values(in_sitemap=True)
            ).rowcount
        entries.not_recorded = len(digests) - listed  # the discovery limit left them out
        return added, entries

    def _record_sitemap(
        self,
        url,
        source,
        status,
        *,
        kind=None,
        http=None,
        entries=0,
        added=0,
        message=None,
        rejected=0,
        rejected_entries=None,
        not_recorded=0,
    ):
        if http is not None:
            self.resources[url] = Resource(definitions.SITEMAP_FILE, http)
        self.session.execute(
            insert(CrawlSitemap)
            .values(
                crawl_id=self.crawl.id,
                url=url[:2048],
                source=source,
                status=status,
                kind=kind,
                http_status=http,
                entries=entries,
                added=added,
                message=(message or None) and message[:300],
                rejected=rejected,
                rejected_entries=rejected_entries or [],
                not_recorded=not_recorded,
            )
            .on_conflict_do_nothing(index_elements=["crawl_id", "url"])
        )
        self.session.commit()

    def _settle_resources(self) -> None:
        """Addresses queued before the file they name was read as a sitemap (a sitemap listing
        another one read later) are recorded as that file, never fetched as pages."""
        for url, resource in self.resources.items():
            self.session.execute(
                update(CrawlUrl)
                .where(
                    CrawlUrl.crawl_id == self.crawl.id,
                    CrawlUrl.url_hash == hashlib.sha256(url.encode("utf-8")).hexdigest(),
                    CrawlUrl.status == "queued",
                )
                .values(
                    status="skipped",
                    reason=resource.kind,
                    message=RESOURCE_MESSAGES[resource.kind],
                    http_status=resource.http_status,
                )
            )
        self._update_counters()
        self.session.commit()

    # Queue

    def enqueue(
        self, url: str, *, depth: int, source: str, parent: int | None, link_depth: int | None
    ) -> int:
        """Records an address once per crawl. Returns 1 if it was new and queued, else 0."""
        try:
            target = parse_url(url.split("#", 1)[0])
        except UrlRefused:
            return 0
        reason = site_scope(self.site)(target)
        if reason == OUTSIDE_SITE:
            return 0  # other sites are never recorded or fetched
        resource = self.resources.get(target.url)
        if resource is not None:
            # Already fetched as robots.txt or a sitemap: recorded with that answer, never a page.
            kind = resource.kind
            return self._insert(
                target, depth, source, parent, link_depth, "skipped", kind, RESOURCE_MESSAGES[kind],
                http_status=resource.http_status,
            )  # fmt: skip
        status, skip, message = "queued", None, None
        if reason is not None:
            status, skip, message = "skipped", "excluded", reason
        elif not self.rules.allows(target.path):
            status, skip, message = "skipped", "robots", ROBOTS_BLOCKED
        elif self.tdm.reserves(target.path):
            status, skip, message = "skipped", definitions.TDM_RESERVED, TDM_RESERVED_MESSAGE
        elif depth > self.crawl.max_depth:
            status, skip, message = "skipped", "depth_limit", "Deeper than the crawl's depth limit."
        return self._insert(target, depth, source, parent, link_depth, status, skip, message)

    def record_site_variant(self, url: str, *, depth: int, parent: int, link_depth: int | None) -> None:
        """Records a link to another form of the site (http/https, www) as skipped, so it is visible."""
        try:
            target = parse_url(url.split("#", 1)[0])
        except UrlRefused:
            return
        self._insert(target, depth, "link", parent, link_depth, "skipped", "site_variant", SITE_VARIANT)

    def _insert(
        self, target, depth, source, parent, link_depth, status, skip, message, http_status=None
    ) -> int:
        if self.crawl.discovered >= self.s.crawl_max_discovered:
            self.crawl.discovery_limited = True
            return 0
        key, digest = url_key(target)
        recorded = self._recorded()
        if digest in recorded:
            return 0  # already recorded: the insert would change nothing
        # The crawl's count is written with the next statement outside this block (once per page
        # or sitemap), not before every address: an autoflush here rewrote the crawl's row once for
        # each address recorded, thousands of times for a large sitemap.
        with self.session.no_autoflush:
            inserted = self.session.execute(
                insert(CrawlUrl)
                .values(
                    crawl_id=self.crawl.id,
                    organization_id=self.crawl.organization_id,
                    url=key,
                    url_hash=digest,
                    depth=depth,
                    link_depth=link_depth,
                    source=source,
                    discovered_from_id=parent,
                    status=status,
                    reason=skip,
                    message=message,
                    http_status=http_status,
                )
                .on_conflict_do_nothing(index_elements=["crawl_id", "url_hash"])
                .returning(CrawlUrl.id)
            ).first()
        recorded.add(digest)  # inserted now, or recorded before this job
        if inserted is None:
            return 0
        self.crawl.discovered += 1
        return 1 if status == "queued" else 0

    def _shorten_link_depths(self, urls: list[str], link_depth: int) -> None:
        """Lowers link_depth for addresses first found another way (a sitemap, or a longer path)."""
        digests = []
        for url in urls:
            try:
                digests.append(url_key(parse_url(url.split("#", 1)[0]))[1])
            except UrlRefused:
                continue
        if not digests:
            return
        self.session.execute(
            update(CrawlUrl)
            .where(
                CrawlUrl.crawl_id == self.crawl.id,
                CrawlUrl.url_hash.in_(digests),
                or_(CrawlUrl.link_depth.is_(None), CrawlUrl.link_depth > link_depth),
            )
            .values(link_depth=link_depth)
        )

    # One page

    def _fetch_page(self, row: CrawlUrl) -> None:
        previous = self._previous_snapshot(row.url)
        validators = Validators(previous.etag, previous.last_modified) if previous else Validators()
        result = self._request_page(row, validators.request_headers() if validators else None)
        note = None
        if result.outcome == "not_modified":
            result, note = self._use_stored_copy(row, result, previous)
        row.fetched_at = now()
        # The address's own answer: for a redirect, the redirect status, not the final page's.
        row.http_status = result.hops[0].status if result.hops else result.status_code
        row.final_url = result.final_url if result.final_url != row.url else None
        row.redirects = max(len(result.hops) - 1, 0)
        row.redirect_chain = redirect_chain(result)
        row.content_type = result.content_type
        row.bytes = result.body_bytes or None
        row.elapsed_ms = result.elapsed_ms

        if result.status_code in SLOW_DOWN:
            self.delay = min(max(self.delay * 2, 1.0), self.s.crawl_max_delay_ms / 1000)
            # The longer delay applies from the very next request; a Retry-After may ask for more.
            self.next_request_at = max(self.next_request_at, self.r.clock() + self.delay)
            self._honour_retry_after(result)
        refused = self.refusals.answer(result.status_code)
        if result.outcome in UNREACHABLE or (result.status_code or 0) >= 500:
            self.consecutive_failures += 1
        else:
            self.consecutive_failures = 0

        if row.source == "seed" and result.outcome == "out_of_scope" and result.message == OUTSIDE_SITE:
            # The home page itself lives elsewhere: crawling on would only report an empty site.
            row.status, row.reason = "skipped", "outside_site"
            row.message = f"The home page redirects to {result.final_url}."[:300]
            self.session.commit()
            raise CrawlStopped(
                "failed",
                "home_redirects_elsewhere",
                f"The home page redirects to {result.final_url}, outside the verified site. "
                "Register and verify that address to crawl it."[:500],
            )

        if result.ok:
            row.message = note
            self._process(row, result)
        elif result.outcome == "out_of_scope" and result.message == TDM_RESERVED_MESSAGE:
            row.status, row.reason = "skipped", definitions.TDM_RESERVED
            row.message = (
                "A redirect led to a page whose text and data mining rights the site reserves (TDMRep)."
                if result.hops
                else TDM_RESERVED_MESSAGE
            )
        elif result.outcome == "out_of_scope":
            row.status = "skipped"
            row.reason = "robots" if result.message == ROBOTS_BLOCKED else "outside_site"
            row.message = (
                "A redirect led to an address blocked by robots.txt."
                if row.reason == "robots"
                else "A redirect led outside the verified site."
            )
        elif result.outcome in SKIP_OUTCOMES:
            row.status, row.reason, row.message = (
                "skipped",
                SKIP_OUTCOMES[result.outcome],
                result.message[:300],
            )
        else:
            row.status, row.reason, row.message = "failed", result.outcome, result.message[:300]

        if self.consecutive_failures >= self.s.crawl_max_consecutive_failures:
            self.session.commit()
            raise CrawlStopped(
                "failed",
                "site_unreachable",
                f"Stopped after {self.consecutive_failures} failed requests in a row.",
            )
        if refused:
            self.session.commit()
            raise CrawlStopped(
                "failed",
                SITE_REFUSED,
                f"Stopped after {self.refusals.count} answers in a row that refused the crawler (403) or "
                "asked it to slow down (429). The pages read before them are analysed.",
            )

    def _honour_retry_after(self, result: FetchResult) -> None:
        """A 429 or 503 with Retry-After: the next request waits as long as it asks, up to the
        maximum. Requests are one at a time, so this is the site's next request."""
        wait = politeness.retry_after_seconds(result.headers.get("retry-after"))
        if wait:
            wait = min(wait, float(self.s.crawl_retry_after_max_seconds))
            self.next_request_at = max(self.next_request_at, self.r.clock() + wait)

    def _process(self, row: CrawlUrl, result: FetchResult) -> None:
        page_row = row
        if row.final_url:
            page_row = self._record_redirect(row, result)
            if page_row is None:
                return

        page: ProcessedPage | None
        try:
            page = process_page(
                result.final_url,
                result.body or b"",
                result.charset,
                markdown_max_bytes=self.s.markdown_max_html_bytes,
            )
        except Exception as exc:  # one unreadable page must not end the crawl
            log.warning("Page %s could not be processed: %s", result.final_url, type(exc).__name__)
            page = None
        if self.public and tdm.page_reserved(
            self.tdm,
            parse_url(result.final_url).path,
            result.headers.get("tdm-reservation"),
            page.tdm_reservation if page is not None else [],
        ):
            # Neither stored nor analysed, and its links are not followed. Its HTTP status stays.
            page_row.status, page_row.reason = "skipped", definitions.TDM_RESERVED
            page_row.message = TDM_RESERVED_MESSAGE
            return
        # Rendered before anything is stored, so no lock is held while the browser works.
        render = (
            self._render(page_row, result, page) if page is not None and page.extraction != "failed" else None
        )
        # The original bytes are stored even when the HTML could not be read, so the page can be
        # processed again by a later extractor.
        if not self._store(page_row, result, page):
            return
        if page is None:
            page_row.status, page_row.reason = "failed", "extraction_failed"
            page_row.message = "The page was fetched but its HTML could not be read."
            return
        if page.extraction == "failed":
            page_row.status, page_row.reason = "failed", "extraction_failed"
            page_row.message = (page.problems[0] if page.problems else "The HTML could not be read.")[:300]
            return

        page_row.status, page_row.reason = "completed", None
        page_row.title = (page.title or "")[:500] or None
        page_row.links_found = (
            len(page.internal_links) + len(page.external_links) + len(page.site_variant_links)
        )
        if page.extraction == "partial" or page.notes:
            page_row.message = "; ".join(page.problems + page.notes)[:300]
        rendered_links = self._record_render(render)
        # robots meta and X-Robots-Tag directives for all crawlers or for ZoiQuestBot by name.
        if "nofollow" in robots_directives(page, result.headers.get("x-robots-tag")):
            page_row.message = "The page asks crawlers not to follow its links (nofollow)."
            return
        child_link_depth = page_row.link_depth + 1 if page_row.link_depth is not None else None
        for link in page.internal_links:
            self.enqueue(
                link.url,
                depth=page_row.depth + 1,
                source="link",
                parent=page_row.id,
                link_depth=child_link_depth,
            )
        for url in rendered_links:
            self.enqueue(
                url,
                depth=page_row.depth + 1,
                source="rendered_link",
                parent=page_row.id,
                link_depth=child_link_depth,
            )
        if child_link_depth is not None and rendered_links:
            self._shorten_link_depths(rendered_links, child_link_depth)
        for link in page.site_variant_links:
            self.record_site_variant(
                link.url, depth=page_row.depth + 1, parent=page_row.id, link_depth=child_link_depth
            )
        if child_link_depth is not None:
            self._shorten_link_depths([link.url for link in page.internal_links], child_link_depth)

    # JavaScript rendering

    def _render(self, row: CrawlUrl, result: FetchResult, page: ProcessedPage) -> "_Render | None":
        """Renders the page with JavaScript when it may need it (app.collection.rendering), and
        compares the rendered page with the downloaded HTML. Nothing is recorded yet."""
        mode = self.crawl.render_mode or "off"
        if mode == "off" or self.rendered >= self.s.render_max_pages:
            return None
        reason = js.first_render_reason(page, row.source == "seed", mode, self.site_needs_js)
        if reason is None:
            return None
        if self.renderer is None:
            self.renderer = js.Renderer(self.s, self.r.fetcher)
        elif self.renderer.failed is not None:
            return None
        self.rendered += 1
        outcome = self.renderer.render(
            result.final_url,
            result.body or b"",
            result.content_type or "text/html",
            result.charset,
            self.rules.allows,
            self.site.origin,
        )
        record = PageRender(
            crawl_id=self.crawl.id,
            organization_id=self.crawl.organization_id,
            mode=self.crawl.mode,
            crawl_url_id=row.id,
            url=row.url,
            reason=reason,
            status="failed",
            message=(outcome.message or "")[:300] or None,
            navigated_to=outcome.navigated_to,
            requests={
                "made": outcome.requests_made,
                "fromCache": outcome.from_cache,
                "bytes": outcome.bytes_loaded,
                "refused": outcome.blocked,
            },
            robots_blocked=outcome.robots_blocked,
            robots_blocked_total=outcome.robots_blocked_total,
            elapsed_ms=outcome.elapsed_ms,
        )
        render = _Render(record)
        if outcome.status != "rendered" or not outcome.html:
            return render
        try:
            rendered = process_page(
                result.final_url,
                outcome.html.encode("utf-8"),
                "utf-8",
                markdown_max_bytes=self.s.markdown_max_html_bytes,
            )
        except Exception as exc:  # the downloaded page is still analysed
            log.warning("Rendered page %s could not be processed: %s", row.url, type(exc).__name__)
            rendered = None
        if rendered is None or rendered.extraction == "failed":
            record.message = "The page was rendered, but the rendered HTML could not be read."
            return render
        comparison = js.compare(page, rendered)
        render.links = comparison.pop("_renderedOnlyLinks")
        render.page = rendered
        record.status, record.comparison = "rendered", comparison
        record.needs_javascript = js.needs_javascript(comparison)
        if reason == "home_page" and record.needs_javascript:
            self.site_needs_js = True
        return render

    def _record_render(self, render: "_Render | None") -> list[str]:
        """Records a render of the page just stored; returns the links found only after rendering."""
        if render is None:
            return []
        self.session.add(render.record)
        if render.page is not None and render.links and self.last_snapshot_id is not None:
            only = set(render.links)
            links, seen = [], set()
            for link in render.page.internal_links:
                if link.url in only and link.url not in seen:
                    seen.add(link.url)
                    links.append(link)
            links = links[:RENDERED_LINKS_STORED]
            url_ids = self._site_url_ids(link.url for link in links)
            base = self.s.crawl_max_links_stored_per_page
            self.session.execute(
                insert(PageLink),
                [
                    {
                        "snapshot_id": self.last_snapshot_id,
                        "organization_id": self.crawl.organization_id,
                        "position": base + n,
                        "target_url_id": url_ids[_clean(link.url)],
                        "kind": "internal",
                        "element": link.element[:10],
                        "text": _clean(link.text)[:300] or None,
                        "nofollow": link.nofollow,
                        "rel": link.rel,
                        "rendered": True,
                    }
                    for n, link in enumerate(links)
                ],
            )
        record = render.record
        summary = dict(self.crawl.rendering or {})
        summary.update(
            engine="crawl4ai",
            mode=self.crawl.render_mode,
            limit=self.s.render_max_pages,
            browser=self.renderer.browser_version if self.renderer else None,
            pagesRendered=self.rendered,
            siteNeedsJavaScript=self.site_needs_js,
        )
        summary["failed"] = summary.get("failed", 0) + (record.status == "failed")
        summary["needingJavaScript"] = summary.get("needingJavaScript", 0) + bool(record.needs_javascript)
        summary["renderedOnlyLinks"] = summary.get("renderedOnlyLinks", 0) + len(render.links)
        summary["requestsMade"] = summary.get("requestsMade", 0) + record.requests.get("made", 0)
        summary["robotsBlocked"] = summary.get("robotsBlocked", 0) + record.robots_blocked_total
        if self.renderer is not None and self.renderer.failed:
            summary["browserProblem"] = self.renderer.failed
        self.crawl.rendering = summary
        return render.links

    def close_renderer(self) -> None:
        if self.renderer is not None:
            renderer, self.renderer = self.renderer, None
            try:
                renderer.close()
            except Exception as exc:
                log.warning(
                    "The renderer of crawl %s did not close cleanly: %s", self.crawl.id, type(exc).__name__
                )

    # Link and image checks, once the pages are crawled

    def verify(self) -> None:
        """Checks external links and images (app.collection.verification). A failure of the checks
        never fails the crawl: they are recorded as failed, and the pages stand."""
        if not self.s.verify_enabled or self.s.verify_max_requests <= 0:
            return
        targets = self._verify_targets()
        self.crawl.phase = "verifying"
        self.crawl.verification = {"status": "running", "engine": "crawlee", "targets": len(targets)}
        self.session.commit()
        if not targets:
            self.crawl.verification = {"status": "completed", "engine": "crawlee", "targets": 0}
            self.session.commit()
            return
        verifier = verification.Verifier(
            self.s,
            self.r.fetcher,
            self.site.origin,
            self.rules,
            # The site's own images are asked as its pages are: the crawl's delay, which includes
            # its Crawl-delay and any slowing down its answers asked for.
            self.delay,
            keep_alive=self._heartbeat,
            progress=self._verify_progress,
        )
        # The first check of the site's own images comes no sooner than its next page would have.
        self._wait_turn()
        try:
            run = verifier.run(targets)
        except (CrawlStopped, CrawlPaused, LeaseLost):
            raise
        except Exception as exc:
            log.exception("Link and image checks of crawl %s failed", self.crawl.id)
            self.session.rollback()
            self.crawl.verification = {
                "status": "failed",
                "engine": "crawlee",
                "targets": len(targets),
                "problem": type(exc).__name__,
            }
            self.session.commit()
            return
        rows = [
            {
                "crawl_id": self.crawl.id,
                "organization_id": self.crawl.organization_id,
                "mode": self.crawl.mode,
                "kind": c.kind,
                "url": c.url,
                "url_hash": hashlib.sha256(c.url.encode("utf-8")).hexdigest(),
                "host": c.host[:253],
                "pages": c.pages,
                "status": c.status,
                "reason": (c.reason or "")[:40] or None,
                "message": (c.message or "")[:300] or None,
                "http_status": c.http_status,
                "final_url": c.final_url,
                "redirects": c.redirects,
                "content_type": (c.content_type or "")[:100] or None,
                "content_length": c.content_length,
                "elapsed_ms": c.elapsed_ms,
                "attempts": c.attempts,
            }
            for c in run.checks
        ]
        # A check run again after an interruption replaces what the first attempt stored.
        self.session.execute(delete(LinkCheck).where(LinkCheck.crawl_id == self.crawl.id))
        if rows:
            self.session.execute(insert(LinkCheck), rows)
        self.crawl.verification = {"status": "completed", **run.summary}
        self.session.commit()

    def _verify_progress(self, checked: int) -> None:
        """Saves how many addresses the link and image checks have done, for the progress shown."""
        current = self.crawl.verification or {}
        if current.get("status") != "running" or current.get("checked") == checked:
            return
        self.crawl.verification = {**current, "checked": checked}
        self.session.commit()

    def _verify_targets(self) -> list[verification.VerifyTarget]:
        """The external links and images to check, the most used first, within the budget."""
        budget, org = self.s.verify_max_requests, self.crawl.organization_id
        pages = func.count(func.distinct(PageSnapshot.id))

        def used(model, column, *conditions):
            return self.session.execute(
                select(SiteUrl.url, pages)
                .select_from(model)
                .join(
                    PageSnapshot,
                    (PageSnapshot.id == model.snapshot_id)
                    & (PageSnapshot.organization_id == model.organization_id),
                )
                .join(SiteUrl, (SiteUrl.id == column) & (SiteUrl.organization_id == model.organization_id))
                .where(
                    PageSnapshot.crawl_id == self.crawl.id, PageSnapshot.organization_id == org, *conditions
                )
                .group_by(SiteUrl.url)
                .order_by(pages.desc(), SiteUrl.url)
                .limit(budget)
            ).all()

        links = used(PageLink, PageLink.target_url_id, PageLink.kind == "external")
        images = used(PageImage, PageImage.src_url_id)
        image_share = min(len(images), max(budget * 2 // 5, budget - len(links)))
        link_share = min(len(links), budget - image_share)
        return [
            verification.VerifyTarget(url, verification.EXTERNAL_LINK, n) for url, n in links[:link_share]
        ] + [verification.VerifyTarget(url, verification.IMAGE, n) for url, n in images[:image_share]]

    # Conditional requests

    def _request_page(self, row: CrawlUrl, conditional: dict[str, str] | None) -> FetchResult:
        self.crawl.pages_requested += 1
        return self._request(
            row.url,
            self._page_scope,
            max_bytes=self.crawl.max_page_bytes,
            timeout_seconds=self.crawl.page_timeout_seconds,
            conditional=conditional,
        )

    def _previous_snapshot(self, url: str) -> PageSnapshot | None:
        """The latest stored copy of this address for this organization and mode, if any."""
        if not self.s.crawl_conditional_requests:
            return None
        return self.session.scalar(
            select(PageSnapshot)
            .join(SiteUrl, SiteUrl.id == PageSnapshot.site_url_id)
            .where(
                SiteUrl.site_id == self.site.id,
                SiteUrl.url_hash == hashlib.sha256(_clean(url).encode("utf-8")).hexdigest(),
                PageSnapshot.organization_id == self.crawl.organization_id,
                PageSnapshot.mode == self.crawl.mode,
            )
            .order_by(PageSnapshot.fetched_at.desc(), PageSnapshot.id.desc())
            .limit(1)
        )

    def _use_stored_copy(
        self, row: CrawlUrl, result: FetchResult, previous: PageSnapshot
    ) -> tuple[FetchResult, str | None]:
        """The site says the page is unchanged: process the stored copy again, as if downloaded.
        If that copy cannot be read, the page is fetched again in full."""
        blob = self.session.get(ContentBlob, previous.html_blob_id)
        try:
            body = self.r.store.get(previous.mode, previous.organization_id, blob.sha256)
        except (StorageError, OSError) as exc:
            log.warning(
                "Stored copy of %s could not be read (%s); fetching it again", row.url, type(exc).__name__
            )
            again = self._request_page(row, None)
            return again, "The stored copy could not be read, so the page was fetched again in full."
        # A 304 may update the headers; those it leaves out keep their stored values.
        headers = dict(result.headers)
        stored_signals = previous.signals or {}
        if "x-robots-tag" not in headers and stored_signals.get("x_robots_tag"):
            headers["x-robots-tag"] = stored_signals["x_robots_tag"]
        if "link" not in headers:
            if isinstance(stored_signals.get("http_link"), dict):
                if stored_signals["http_link"].get("raw"):
                    headers["link"] = stored_signals["http_link"]["raw"]
            else:  # the stored copy predates recording the Link header: it is unknown
                result.link_header_known = False
        if not valid_etag(headers.get("etag")) and previous.etag:
            headers["etag"] = previous.etag
        if not headers.get("last-modified") and previous.last_modified:
            headers["last-modified"] = http_date(previous.last_modified)
        result.headers = headers
        result.outcome, result.message = "ok", "Not modified; the stored copy was used."
        result.body, result.from_stored_copy, result.stored_status = body, True, previous.http_status
        result.content_type, result.charset = previous.content_type, previous.http_charset
        return result, "Not modified since it was last stored (HTTP 304); the stored copy was processed."

    # Storage

    def _check_storage(self) -> None:
        """Pauses before the next page when free space or a budget has run out."""
        mode, org = self.crawl.mode, self.crawl.organization_id
        store = self.r.store
        reason = store.can_continue(mode, org, used=accounting.usage(self.session, org, mode))
        if reason is not None:
            raise CrawlPaused(reason, pause_message(reason, mode, store))
        if store.disk_state().level == "warn" and not self.disk_warned:
            self.disk_warned = True
            log.warning("Crawl %s: free space on the content drive is below the warning level", self.crawl.id)

    def _check_memory(self) -> None:
        """Pauses before the next page when the worker holds more memory than allowed."""
        used = memory.rss_bytes()
        if used is None:
            return
        if used >= self.s.worker_memory_pause_bytes:
            gc.collect()
            used = memory.rss_bytes() or 0
            if used >= self.s.worker_memory_pause_bytes:
                log.error("Crawl %s paused: the worker holds %d MB", self.crawl.id, used // 1_000_000)
                raise CrawlPaused(
                    "memory_high",
                    f"Paused: the crawl worker is using {used / 1e6:.0f} MB of memory, above its "
                    f"{self.s.worker_memory_pause_bytes / 1e6:.0f} MB limit. Restart the worker, "
                    "then resume.",
                )
        if used >= self.s.worker_memory_warn_bytes and not self.memory_warned:
            self.memory_warned = True
            log.warning(
                "Crawl %s: the worker holds %d MB, above the warning level", self.crawl.id, used // 1_000_000
            )

    def _store(self, row: CrawlUrl, result: FetchResult, page: ProcessedPage | None) -> bool:
        """Stores the page. Returns False, with the page marked failed, when storing failed.
        Raises CrawlPaused when there is no room."""
        mode, org = self.crawl.mode, self.crawl.organization_id
        store = self.r.store
        try:
            used = accounting.lock_usage(self.session, org, mode)
            html = store.put(mode, org, result.body or b"", used=used)
            markdown = None
            if page is not None and page.markdown_status == "generated":
                after = Stored(
                    used.organization_bytes + html.stored_bytes, used.mode_bytes + html.stored_bytes
                )
                markdown = store.put(mode, org, page.markdown.encode("utf-8"), used=after)
        except StorageRefused as refused:
            if refused.reason in PAUSE_REASONS:
                raise CrawlPaused(refused.reason, pause_message(refused.reason, mode, store)) from None
            return self._storage_failed(row, str(refused))
        except (OSError, StorageError) as exc:
            log.warning("Page %s could not be stored: %s", row.url, type(exc).__name__)
            return self._storage_failed(row, "The page was fetched but its content could not be stored.")
        try:
            with self.session.begin_nested():
                self._record_snapshot(row, result, page, html, markdown)
        except SQLAlchemyError as exc:
            log.warning("Page %s could not be recorded: %s", row.url, type(exc).__name__)
            return self._storage_failed(row, "The page was fetched but its record could not be saved.")
        return True

    @staticmethod
    def _storage_failed(row: CrawlUrl, message: str) -> bool:
        row.status, row.reason, row.message = "failed", "storage_failed", message[:300]
        return False

    def _record_snapshot(
        self,
        row: CrawlUrl,
        result: FetchResult,
        page: ProcessedPage | None,
        html: BlobRef,
        markdown: BlobRef | None,
    ) -> None:
        mode, org = self.crawl.mode, self.crawl.organization_id
        validators = read_validators(result.headers, now())
        html_id = accounting.record_blob(self.session, org, mode, html)
        markdown_id = accounting.record_blob(self.session, org, mode, markdown) if markdown else None
        all_links = (page.internal_links + page.external_links + page.site_variant_links) if page else []
        links = all_links[: self.s.crawl_max_links_stored_per_page]
        images = page.images[: self.s.crawl_max_images_stored_per_page] if page else []
        url_ids = self._site_url_ids(
            [row.url, *(link.url for link in links), *(i.src for i in images if i.src)]
        )
        snapshot = PageSnapshot(
            organization_id=org,
            mode=mode,
            crawl_id=self.crawl.id,
            crawl_url_id=row.id,
            site_id=self.site.id,
            site_url_id=url_ids[_clean(row.url)],
            fetched_at=row.fetched_at,
            # The page's status: for a stored copy reused after a 304, the status it was stored
            # with. The address's own record keeps the 304 the site answered.
            http_status=result.stored_status if result.from_stored_copy else result.status_code,
            content_type=result.content_type,
            raw_bytes=html.raw_bytes,
            html_blob_id=html_id,
            http_charset=(result.charset or "")[:40] or None,
            etag=validators.etag,
            last_modified=validators.last_modified,
            not_modified=result.from_stored_copy,
            markdown_blob_id=markdown_id,
            links_total=len(all_links),
            links_stored=len(links),
            images_total=len(page.images) if page else 0,
            images_stored=len(images),
            **page_facts(page, result.headers, link_header_known=result.link_header_known),
        )
        self.session.add(snapshot)
        self.session.flush()
        self.last_snapshot_id = snapshot.id
        if links:
            self.session.execute(
                insert(PageLink),
                [
                    {
                        "snapshot_id": snapshot.id,
                        "organization_id": org,
                        "position": n,
                        "target_url_id": url_ids[_clean(link.url)],
                        "kind": link.kind,
                        "element": link.element[:10],
                        "text": _clean(link.text)[:300] or None,
                        "nofollow": link.nofollow,
                        "rel": link.rel,
                    }
                    for n, link in enumerate(links)
                ],
            )
        if images:
            self.session.execute(
                insert(PageImage),
                [
                    {
                        "snapshot_id": snapshot.id,
                        "organization_id": org,
                        "position": n,
                        "src_url_id": url_ids[_clean(image.src)] if image.src else None,
                        "alt": None if image.alt is None else _clean(image.alt)[:1000],
                        "has_size": image.has_size,
                        "srcset": image.srcset,
                        "loading": (image.loading or "")[:10] or None,
                    }
                    for n, image in enumerate(images)
                ],
            )

    def _site_url_ids(self, urls: Iterable[str]) -> dict[str, int]:
        """Ids in the site's address dictionary. Known addresses are looked up in one query and
        only new ones are inserted, so a repeat crawl writes almost nothing here."""
        by_hash: dict[str, str] = {}
        for url in urls:
            url = _clean(url)
            by_hash.setdefault(hashlib.sha256(url.encode("utf-8")).hexdigest(), url)

        def lookup(hashes: list[str]) -> dict[str, int]:
            return dict(
                self.session.execute(
                    select(SiteUrl.url_hash, SiteUrl.id).where(
                        SiteUrl.site_id == self.site.id,
                        SiteUrl.url_hash == any_(cast(literal(hashes, ARRAY(String)), ARRAY(String))),
                    )
                ).all()
            )

        ids = lookup(list(by_hash))
        missing = [
            {
                "organization_id": self.crawl.organization_id,
                "site_id": self.site.id,
                "url": url,
                "url_hash": h,
            }
            for h, url in by_hash.items()
            if h not in ids
        ]
        if missing:
            ids.update(
                self.session.execute(
                    insert(SiteUrl)
                    .on_conflict_do_nothing(index_elements=["site_id", "url_hash"])
                    .returning(SiteUrl.url_hash, SiteUrl.id),
                    missing,
                ).all()
            )
            unresolved = [h for h in by_hash if h not in ids]
            if unresolved:  # added by someone else at the same moment
                ids.update(lookup(unresolved))
        return {url: ids[h] for h, url in by_hash.items()}

    def _record_redirect(self, row: CrawlUrl, result: FetchResult) -> CrawlUrl | None:
        """The redirecting address is recorded as a redirect; the page is recorded at its final address.

        Returns the row for the final address, or None when that page was already handled.
        """
        target = parse_url(result.final_url)
        key, digest = url_key(target)
        row.status, row.reason = "completed", "redirect"
        row.message = f"Redirects to {key}."[:300]
        existing = self.session.scalar(
            select(CrawlUrl).where(CrawlUrl.crawl_id == self.crawl.id, CrawlUrl.url_hash == digest)
        )
        if existing is not None and (
            existing.status == "fetching" or (existing.status == "completed" and existing.reason is None)
        ):
            row.message = f"Redirects to {key}, which this crawl already fetched."[:300]
            return None
        if existing is None:
            if self.crawl.discovered >= self.s.crawl_max_discovered:
                self.crawl.discovery_limited = True
                row.message = f"Redirects to {key}, not recorded: the discovery limit was reached."[:300]
                return None
            existing = CrawlUrl(
                crawl_id=self.crawl.id,
                organization_id=self.crawl.organization_id,
                url=key,
                url_hash=digest,
                depth=row.depth,
                link_depth=row.link_depth,
                source="redirect",
                discovered_from_id=row.id,
                status="fetching",
            )
            self.session.add(existing)
            self.session.flush()
            self.crawl.discovered += 1
            if self._recorded_hashes is not None:
                self._recorded_hashes.add(digest)
        elif row.link_depth is not None and (
            existing.link_depth is None or existing.link_depth > row.link_depth
        ):
            existing.link_depth = row.link_depth
        existing.fetched_at = row.fetched_at
        existing.http_status = result.status_code
        existing.final_url = None
        existing.redirects = 0
        existing.redirect_chain = None
        existing.content_type = result.content_type
        existing.bytes = result.body_bytes or None
        existing.elapsed_ms = result.elapsed_ms
        existing.message = None
        return existing

    # Progress and finishing

    def _update_counters(self) -> None:
        counts = dict(
            self.session.execute(
                select(CrawlUrl.status, func.count())
                .where(CrawlUrl.crawl_id == self.crawl.id)
                .group_by(CrawlUrl.status)
            ).all()
        )
        self.crawl.discovered = sum(counts.values())
        self.crawl.completed = counts.get("completed", 0)
        self.crawl.skipped = counts.get("skipped", 0)
        self.crawl.failed = counts.get("failed", 0)

    def pause(self, reason: str, message: str) -> None:
        """Keeps the queue and releases the crawl. Work on the current page is undone, and the
        page goes back in the queue."""
        self.session.rollback()
        crawl = self.session.get(Crawl, self.crawl.id)
        self.crawl = crawl
        if crawl.status == "cancelling":
            self.finish("cancelled", "cancelled", "Cancelled by a user.")
            return
        self.session.execute(
            update(CrawlUrl)
            .where(CrawlUrl.crawl_id == crawl.id, CrawlUrl.status == "fetching")
            .values(status="queued")
        )
        self._update_counters()
        crawl.status, crawl.pause_reason, crawl.paused_at = "paused", reason, now()
        crawl.phase = None
        crawl.message = message[:500]
        crawl.lease_owner = None
        crawl.lease_expires_at = None
        audit.record(
            self.session,
            action="crawl.pause",
            outcome="succeeded",
            organization_id=crawl.organization_id,
            actor_user_id=None,
            target_type="crawl",
            target_id=crawl.id,
            detail={"reason": reason, "pages_requested": crawl.pages_requested},
        )
        self.session.commit()

    def finish(self, status: str, reason: str, message: str) -> None:
        leftover = {"page_limit": "page_limit", "time_limit": "time_limit", "cancelled": "cancelled"}.get(
            reason, "not_reached"
        )
        self.session.execute(
            update(CrawlUrl)
            .where(CrawlUrl.crawl_id == self.crawl.id, CrawlUrl.status.in_(("queued", "fetching")))
            .values(
                status="skipped", reason=leftover, message="The crawl ended before this address was fetched."
            )
        )
        self._update_counters()
        summary = definitions.summarize(
            self.session.execute(
                select(CrawlUrl.status, CrawlUrl.reason, func.count())
                .where(CrawlUrl.crawl_id == self.crawl.id)
                .group_by(CrawlUrl.status, CrawlUrl.reason)
            ).all()
        )
        self.crawl.coverage, self.crawl.coverage_reason = definitions.coverage(
            summary, end_reason=reason, discovery_limited=self.crawl.discovery_limited
        )
        self.crawl.coverage_version = definitions.COVERAGE_VERSION
        self.crawl.status = status
        self.crawl.phase = None
        self.crawl.end_reason = reason
        self.crawl.message = message[:500]
        self.crawl.finished_at = now()
        self.crawl.lease_owner = None
        self.crawl.lease_expires_at = None
        audit.record(
            self.session,
            action="crawl.finish",
            outcome="failed" if status == "failed" else "succeeded",
            organization_id=self.crawl.organization_id,
            actor_user_id=None,
            target_type="crawl",
            target_id=self.crawl.id,
            detail={
                "status": status,
                "reason": reason,
                "coverage": self.crawl.coverage,
                "discovered": self.crawl.discovered,
                "pages_requested": self.crawl.pages_requested,
                "pages_analysed": summary["pagesAnalysed"],
                "skipped": self.crawl.skipped,
                "failed": self.crawl.failed,
            },
        )
        self.session.commit()


RENDERED_LINKS_STORED = 500  # per page: the links that appear only after rendering

# The next address to fetch: pages that links reach first, breadth first by the fewest links from
# the home page, then addresses known only from a sitemap (link_depth is null; nulls sort last). A
# limited crawl then reads the site as visitors and search engines reach it, instead of spending its
# pages on a long sitemap; sitemap-only addresses are fetched once the linked pages are done.
QUEUE_ORDER = (CrawlUrl.link_depth.asc().nulls_last(), CrawlUrl.depth, CrawlUrl.id)


@dataclasses.dataclass
class _Render:
    record: PageRender
    page: ProcessedPage | None = None
    links: list[str] = dataclasses.field(default_factory=list)


def pause_message(reason: str, mode: str, store: ContentStore) -> str:
    if reason == "disk_low":
        return (
            f"Paused: free space on the content drive is below {store.thresholds.pause / GB:.0f} GB. "
            f"It can resume when more than {store.thresholds.refuse / GB:.0f} GB is free."
        )
    if reason == "budget_organization":
        return f"Paused: the organization's {mode}-site storage budget is used up."
    return f"Paused: the {mode}-site storage budget for all organizations is used up."


def _clean(value: str | None) -> str:
    """PostgreSQL text cannot hold the NUL character; pages sometimes contain it."""
    return (value or "").replace("\x00", "")


def _clean_json(value):
    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, dict):
        return {_clean(str(k)): _clean_json(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean_json(v) for v in value]
    return value


@dataclasses.dataclass
class SitemapEntries:
    """What a sitemap listed that the crawl did not record as an address of the site."""

    rejected: int = 0
    rejected_entries: list[dict] = dataclasses.field(default_factory=list)
    not_recorded: int = 0

    def refuse(self, url: str, reason: str, message: str) -> None:
        self.rejected += 1
        if len(self.rejected_entries) < SITEMAP_REJECTS_KEPT:
            self.rejected_entries.append({"url": url[:2048], "reason": reason, "message": message[:200]})


def redirect_chain(result: FetchResult) -> list[dict] | None:
    """Each step of a redirect, ending with where it led: [{"url", "status"}]. None when the
    address did not redirect. A last step the crawl did not request (outside the site, refused, or
    blocked by robots.txt) has no status."""
    if not result.hops or result.hops[0].status not in REDIRECT_STATUSES:
        return None
    chain = [{"url": hop.url, "status": hop.status} for hop in result.hops]
    if result.final_url and result.final_url != result.hops[-1].url:
        chain.append({"url": result.final_url, "status": None})
    return chain[:REDIRECT_CHAIN_MAX]


def page_facts(
    page: ProcessedPage | None, headers: dict[str, str], *, link_header_known: bool = True
) -> dict:
    """Snapshot columns from the extracted page and the response headers. Signals use the
    extractor's own field names. http_link is None when the Link header is unknown (a 304 that
    left it out, answered from a copy stored before it was recorded)."""
    x_robots_tag = headers.get("x-robots-tag")
    if page is None:
        return {
            "extraction": "failed",
            "extractor_version": EXTRACTOR_VERSION,
            "markdown_status": "not_attempted",
            "signals": {"problems": ["The page could not be processed."], "notes": []},
        }
    signals = {
        "headings": page.headings,
        "canonicals": page.canonicals,
        "base_url": page.base_url,
        "robots": page.robots,
        "robots_meta": page.robots_meta,
        "x_robots_tag": x_robots_tag,
        "viewport": page.viewport,
        "hreflang": [dataclasses.asdict(h) for h in page.hreflang],
        "meta_refresh": dataclasses.asdict(page.meta_refresh) if page.meta_refresh else None,
        "social": page.social,
        "json_ld": dataclasses.asdict(page.json_ld),
        "javascript": dataclasses.asdict(page.javascript),
        "heading_order": page.heading_order,
        "insecure_resources": page.insecure_resources,
        "image_links": page.image_links,
        "structured_data": page.structured_data,
        # The Link header's address is resolved against the page's address, never <base href>.
        "http_link": details.link_header(headers.get("link"), page.url) if link_header_known else None,
        "problems": page.problems,
        "notes": page.notes,
    }
    return {
        "encoding": page.encoding,
        "encoding_source": page.encoding_source,
        "extraction": page.extraction,
        "extractor_version": page.extractor_version,
        "markdown_status": page.markdown_status,
        "title": _clean(page.title) or None,
        "title_count": page.title_count,
        "description": _clean(page.description) or None,
        "description_count": page.description_count,
        "canonical": _clean(page.canonical) or None,
        "language": _clean(page.language)[:40] or None,
        "word_count": page.word_count,
        "signals": _clean_json(signals),
    }
