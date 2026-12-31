"""A crawl's part in sharing the computer's memory with the other workers (app.core.turns).

Between two pages, a crawl can wait without losing anything: the page is stored, nothing is being
fetched and no transaction is open. When its turn is used up and another worker waits, it waits there
(page_stored). It stays this worker's crawl and keeps its place, its pace and its results so far. The
time it waits is not time spent crawling, so its time limit stands still. When a user cancels it
meanwhile, it ends at once.

While it works, look() says every few seconds what it still needs, and gives back the rest:
- The browser that renders pages, while no page needs it. Its memory comes back as it is used again.
- Nearly everything while it only checks links and images. That needs no turn, so others may start; the
  checks and analysis after it then wait until there is room for them (wait_for_analysis).
"""

import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import select, update

from app.core import memory
from app.core.background import Every
from app.core.config import Settings
from app.core.turns import ASK_SECONDS, MB, Turns
from app.crawling.runner import CrawlRunner, now
from app.models import Crawl

log = logging.getLogger("zoiquest.crawl")

BEAT_SECONDS = 10.0  # how often a job says that it is still there

# What a crawl needs in memory at most, in MB (measured): the worker itself, which holds the crawl's
# addresses and its pages' text for the checks, and the browser.
WORKER_MB = 200
PER_PAGE_MB = 0.26
WORKER_MAX_MB = 500  # above it the crawl pauses (worker_memory_pause_bytes)
BROWSER_MB = 400
LINKS_MB = 60  # while links and images are checked

# A browser that used less processor time than this between two looks was not used.
BROWSER_BUSY_SECONDS = 0.2
QUIET_LOOKS = 2
OWN_BUSY_SECONDS = 0.2  # the same for this process while it waits


def own_mb(pages: int) -> int:
    """What the worker itself needs to crawl or analyse so many pages."""
    return round(min(WORKER_MB + PER_PAGE_MB * pages, WORKER_MAX_MB))


def renders(crawl: Crawl, settings: Settings) -> bool:
    """Whether the crawl may start a browser. One under way keeps the mode it began with."""
    mode = settings.render_mode if crawl.started_at is None else crawl.render_mode
    return mode in ("auto", "all") and settings.render_max_pages > 0


def crawl_mb(crawl: Crawl, settings: Settings) -> int:
    return own_mb(crawl.max_pages) + (BROWSER_MB if renders(crawl, settings) else 0)


class SharedCrawl:
    """One crawl and its final analysis, for as long as the with block lasts."""

    def __init__(self, runner: CrawlRunner, turns: Turns, crawl_id: uuid.UUID, pages: int, browser: bool):
        self.runner = runner
        self.turns = turns
        self.crawl_id = crawl_id
        self.own = own_mb(pages)
        self.needs = self.own + (BROWSER_MB if browser else 0)
        self._full = self.needs
        self._crawling = True  # until its final checks and analysis
        self._waiting = False
        self._waited = 0.0  # seconds, on the runner's clock
        self._clock = runner.clock
        self._pages = 0
        self._browser: dict[int, float] = {}  # processor time by process, at the last look
        self._quiet = 0  # looks in a row at which the browser had not been used
        self._own_time = 0.0
        self._every = Every(BEAT_SECONDS, self.look, turns.beat)

    def __enter__(self) -> "SharedCrawl":
        self._clock = self.runner.clock
        self.runner.clock = lambda: self._clock() - self._waited
        self._every.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        self._every.__exit__(*exc)
        self.runner.clock = self._clock

    # Waiting

    def page_stored(self) -> None:
        """Called by the crawler between two pages; returns when the crawl may go on."""
        self._pages += 1
        try:
            if not self.turns.hand_over():
                return
        except Exception:
            log.exception("Crawl %s could not find out whose turn it is; it goes on", self.crawl_id)
            return
        log.info("Crawl %s waits between two pages: it is another worker's turn", self.crawl_id)
        began = self._clock()
        self._waiting = True
        try:
            while not self._ask("crawl", self.needs) and self._keep():
                self._lend()
                self.runner.sleep(ASK_SECONDS)
        finally:
            self._waiting = False
            waited = self._clock() - began
            self._waited += waited
        log.info("Crawl %s goes on after %.0f s", self.crawl_id, waited)

    def wait_for_analysis(self) -> None:
        """Before the crawl's final checks and analysis: waits until there is room for them."""
        self._crawling = False
        while not self._ask("analysis", self.own):
            self._lend()
            self.runner.sleep(ASK_SECONDS)

    def _ask(self, job: str, needs_mb: int) -> bool:
        try:
            return self.turns.ask(job, needs_mb)
        except Exception:
            log.exception("Crawl %s could not ask for its turn; it asks again", self.crawl_id)
            return False

    def _keep(self) -> bool:
        """Renews this worker's hold on the waiting crawl. False when there is nothing left to wait for:
        it was cancelled, or is no longer this worker's. The crawler finds that out before its next page."""
        lease = timedelta(seconds=self.runner.settings.crawl_lease_seconds)
        try:
            with self.runner.sessions() as session:
                status = session.scalar(
                    update(Crawl)
                    .where(Crawl.id == self.crawl_id, Crawl.lease_owner == self.runner.worker_id)
                    .values(lease_expires_at=now() + lease)
                    .returning(Crawl.status)
                )
                session.commit()
        except Exception:
            log.exception("The hold on waiting crawl %s was not renewed; it is tried again", self.crawl_id)
            return True
        return status == "running"

    def _lend(self) -> None:
        """Gives back the memory of a crawl that waits: its own once the last live update is done."""
        children = memory.child_processes()
        if children:
            memory.lend(children)
        used = time.process_time()
        if used - self._own_time < OWN_BUSY_SECONDS:
            memory.lend()
        self._own_time = used

    # Working

    def look(self) -> None:
        """Says what the crawl needs from now on, and gives back what it does not use."""
        if self._waiting or not self._crawling:
            return
        if self._phase() == "verifying":
            self.turns.needs(LINKS_MB)
            if (memory.rss_bytes() or 0) > LINKS_MB * MB:
                memory.lend()
            return
        children = memory.child_processes()
        times = {p.pid: p.cpu_seconds for p in children}
        worked = sum(seconds - self._browser.get(pid, 0.0) for pid, seconds in times.items())
        self._browser = times
        self._quiet = 0 if worked >= BROWSER_BUSY_SECONDS else self._quiet + 1
        # The first page starts the browser. Without one by then, this crawl has none.
        unused = self._pages > 0 and (not children or self._quiet >= QUIET_LOOKS)
        if unused and children:
            memory.lend(children)
        self.needs = self.own if unused else self._full
        self.turns.needs(self.needs)

    def _phase(self) -> str | None:
        with self.runner.sessions() as session:
            return session.scalar(select(Crawl.phase).where(Crawl.id == self.crawl_id))
