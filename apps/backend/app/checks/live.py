"""Live results while a crawl runs: the technical checks and the analysis of the pages read so far,
updated as more arrive.

The worker starts one LiveAnalysis for each crawl it runs. The crawler calls page_stored() after
each page it stores (the page's copy, links, images and render are committed together), which wakes
this thread. An update reads the crawl as one consistent state (a REPEATABLE READ transaction), runs
every rule (app.checks.engine) and the analysis (app.analysis.engine) on it, and stores the results as
the crawl's preliminary run and analysis, replacing the previous ones in one transaction.

Nothing is merged: each update is computed from the stored state alone, so pages that finish out of
order cannot duplicate or contradict findings, and an update computed from an earlier state never
replaces one from a later state. Addresses not read yet count as not crawled. The coverage is
partial (in_progress), so rules across the whole site are incomplete, and no score is given.

Updates are at least min_interval seconds apart, and at least SLOWDOWN times as long as the last one
took, so the crawl keeps most of the time. Each page's text is read from storage once and kept in a
BlockCache, which the final checks and analysis reuse. A failed update leaves the previous one in
place; after MAX_FAILURES in a row the crawl gets no more updates. When the crawl ends, the worker
stops this thread (an update under way stops between rules and stores nothing), then runs the final
checks and analysis, which replace the preliminary results and do not depend on them.
"""

import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.checks.rules  # noqa: F401 - registers the rules
from app.analysis import engine as analysis_engine
from app.analysis import service as analysis_service
from app.checks import runs
from app.checks.content_text import BlockCache
from app.checks.context import load
from app.checks.engine import RULES, Evaluation, evaluate
from app.models import Crawl
from app.storage.content_store import ContentStore

log = logging.getLogger("zoiquest.live")

IN_PROGRESS = "in_progress"  # the coverage reason of a preliminary run
MAX_FAILURES = 3
SLOWDOWN = 1.5
POLL_SECONDS = 2.0


class _Stopped(Exception):
    """The crawl ended, or the thread was asked to stop: nothing is stored."""


class LiveAnalysis:
    def __init__(
        self,
        sessions: Callable[[], Session],
        crawl_id: uuid.UUID,
        *,
        store: ContentStore | None = None,
        min_interval: float = 2.0,
        cache: BlockCache | None = None,
    ) -> None:
        self.sessions = sessions
        self.crawl_id = crawl_id
        self.store = store
        self.min_interval = min_interval
        self.cache = cache if cache is not None else BlockCache()
        self.updates = 0  # stored
        self.failures = 0  # in a row
        self.durations: list[float] = []  # seconds, of each update computed
        self._signalled = 0  # pages stored, as the crawler reported them
        self._included = 0  # the count the last update started from
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # The worker's side

    def start(self) -> "LiveAnalysis":
        self._thread = threading.Thread(target=self._loop, name=f"live-{self.crawl_id}", daemon=True)
        self._thread.start()
        return self

    def page_stored(self) -> None:
        """Called by the crawler after it commits a page."""
        self._signalled += 1
        self._wake.set()

    def stop(self, timeout: float = 300.0) -> None:
        """Stops the thread and waits for it; an update under way stores nothing."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                log.warning("Live results of crawl %s did not stop in %s s", self.crawl_id, timeout)

    # The thread

    def _loop(self) -> None:
        next_at = time.monotonic() + self.min_interval  # the first update waits as well
        while not self._stop.is_set():
            self._wake.wait(POLL_SECONDS)
            self._wake.clear()
            if self._stop.is_set() or self._signalled == self._included:
                continue
            if self._stop.wait(max(next_at - time.monotonic(), 0)):
                break
            signalled = self._signalled
            started = time.monotonic()
            try:
                self.update()
                self.failures = 0
            except _Stopped:
                break
            except Exception:
                self.failures += 1
                log.exception("A live update of crawl %s failed; the previous one stays", self.crawl_id)
                if self.failures >= MAX_FAILURES:
                    log.warning("Live results of crawl %s stopped after repeated failures", self.crawl_id)
                    break
            self._included = signalled
            took = time.monotonic() - started
            next_at = time.monotonic() + max(self.min_interval, SLOWDOWN * took)

    def _check_stop(self) -> None:
        if self._stop.is_set():
            raise _Stopped

    def update(self) -> bool:
        """Computes one update from the crawl's stored state and stores it. False when nothing was
        stored: no page read yet, or a later or final result is already stored. Raises _Stopped when
        the crawl has ended or the thread is stopping."""
        started_at = datetime.now(UTC)
        clock = time.monotonic()
        with self.sessions() as session:
            session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            crawl = session.get(Crawl, self.crawl_id)
            if crawl is None or crawl.status in runs.FINISHED or crawl.pages_removed_at is not None:
                raise _Stopped
            as_of = session.scalar(select(func.now()))  # the time of this consistent state
            context = load(session, crawl)
            if not context.pages:
                return False
            context.store = self.store
            context.blocks_cache = self.cache
            context.coverage, context.coverage_reason = "partial", IN_PROGRESS
            evaluations: list[Evaluation] = []
            for rule_id, definition in RULES.items():  # as evaluate(context), with a stop between rules
                self._check_stop()
                evaluations.extend(evaluate(context, {rule_id: definition}))
            self._check_stop()
            data = analysis_engine.analyse(context)
            self._check_stop()
            session.rollback()
        duration = time.monotonic() - clock
        self.durations.append(duration)
        live = {
            "asOf": as_of.astimezone(UTC).isoformat(timespec="microseconds"),
            "pagesIncluded": len(context.pages),
            "addressesKnown": len(context.addresses),
            "durationMs": round(duration * 1000),
        }
        with self.sessions() as session:
            run_id = runs.store_preliminary(session, self.crawl_id, context, evaluations, started_at, live)
            if run_id is None:
                session.rollback()
                return False
            crawl = session.get(Crawl, self.crawl_id)
            analysis_service.store_preliminary(session, crawl, data, live["durationMs"], live)
            session.commit()
        self.updates += 1
        log.info(
            "Live update %s of crawl %s: %s pages in %.1f s",
            live["sequence"],
            self.crawl_id,
            live["pagesIncluded"],
            duration,
        )
        return True
