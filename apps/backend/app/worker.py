"""The website worker. Run from apps/backend:  .venv\\Scripts\\python -m app.worker  [--once]

It runs one crawl at a time, to keep memory use low. If it is stopped, the crawl's lease
expires and the next worker resumes the crawl from its stored queue. While a crawl runs, a thread
keeps its live results (app.checks.live): the checks and analysis of the pages read so far. When a
crawl finishes, it stops that thread, runs the technical checks on the crawl (app.checks), then
analyses it (app.analysis), reusing the pages' text the live results read. When no crawl is due, it
checks one finished crawl that has no current check run, or analyses one with no current analysis. When
idle, it runs the storage clean-up (app.storage.cleanup) every storage_cleanup_interval_hours.

Search Intelligence has a worker of its own (app.search.worker). Neither waits for the other's queue,
and one that fails or is stopped leaves the other alone. Both share the computer's memory: before each
crawl or analysis, this worker asks for its turn (app.core.turns), and a long crawl lets another worker
in between two pages (app.crawling.sharing). While it has nothing to do, it gives its memory back.
"""

import argparse
import logging
import os
import socket
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

from sqlalchemy import update

from app.analysis import service as analysis
from app.analysis.service import analyse_crawl, analyse_pending
from app.checks import runs as checks
from app.checks.content_text import BlockCache
from app.checks.live import LiveAnalysis
from app.checks.runs import FINISHED, ChecksRefused, run_checks, run_pending
from app.core import memory
from app.core.background import Every, stop_when_asked
from app.core.bell import Bell
from app.core.config import get_settings
from app.core.runtime import prepare_runtime
from app.core.turns import Turns, for_worker
from app.crawling import service
from app.crawling.runner import CrawlRunner
from app.crawling.service import claim_next, now
from app.crawling.sharing import BEAT_SECONDS, SharedCrawl, crawl_mb, own_mb, renders
from app.db.session import _factory, get_engine
from app.fetching.fetcher import SafeFetcher
from app.models import Crawl, CrawlUrl
from app.sites import opt_outs
from app.storage.cleanup import run_scheduled

log = logging.getLogger("zoiquest.worker")


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


# Its queue ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Due:
    """What to do next, a crawl or an analysis, and the memory it needs."""

    job: str
    needs_mb: int


def next_due(runner: CrawlRunner) -> Due | None:
    """The oldest crawl that is due, without taking it; without one, the checks or the analysis of a
    finished crawl that has none."""
    with runner.sessions() as session:
        crawl = service.next_due(session)
        if crawl is not None:
            return Due("crawl", crawl_mb(crawl, runner.settings))
        for pending in (checks.pending, analysis.pending):
            for crawl_id in pending(session, limit=1):
                return Due("analysis", own_mb(session.get(Crawl, crawl_id).completed or 0))
    return None


def work(runner: CrawlRunner, turns: Turns) -> bool:
    """Does what is due next, if its turn has come. Returns whether something was done. A failure
    outside a crawl is logged and tried again at the next pass; the worker goes on."""
    try:
        due = next_due(runner)
        if due is not None:
            if not turns.ask(due.job, due.needs_mb):
                return False
            if due.job == "crawl":
                return run_once(runner, turns)
            with Every(BEAT_SECONDS, turns.beat):
                if check_pending(runner) or analyse_idle(runner):
                    return True
        turns.rest()
        clean_up(runner)
    except Exception:
        log.exception("Website work failed; it is tried again")
    return False


def run_once(runner: CrawlRunner, turns: Turns | None = None) -> bool:
    """Claims and runs one crawl. Returns False when there was nothing to do. With turns, the crawl
    shares the computer with the other workers; without, it asks nobody."""
    with runner.sessions() as session:
        crawl_id = claim_next(session, runner.worker_id, runner.settings)
        if crawl_id is None:
            return False
        shared = None
        if turns is not None:
            crawl = session.get(Crawl, crawl_id)
            shared = SharedCrawl(runner, turns, crawl_id, crawl.max_pages, renders(crawl, runner.settings))
    log.info("Running crawl %s", crawl_id)
    with shared or nullcontext():
        live = start_live(runner, crawl_id)
        runner.on_page_stored = after_each_page(live, shared)
        try:
            status = runner.run(crawl_id)
        finally:
            cache = stop_live(runner, live)
        log.info("Crawl %s ended: %s", crawl_id, status)
        if purge_opted_out(runner, crawl_id):
            return True
        if status in FINISHED:
            if shared is not None:
                shared.wait_for_analysis()
            check(runner, crawl_id, cache)
            analyse(runner, crawl_id, cache)
    return True


def start_live(runner: CrawlRunner, crawl_id) -> LiveAnalysis | None:
    """Starts the crawl's live results, which the crawler wakes after each page it stores."""
    if not runner.settings.live_analysis_enabled:
        return None
    return LiveAnalysis(
        runner.sessions,
        crawl_id,
        store=runner.store,
        min_interval=runner.settings.live_analysis_min_interval_seconds,
    ).start()


def after_each_page(live: LiveAnalysis | None, shared: SharedCrawl | None) -> Callable[[], None] | None:
    """What the crawler calls between two pages: the live results are woken, then the crawl may have to
    wait for its next turn."""
    steps = [part.page_stored for part in (live, shared) if part is not None]
    if not steps:
        return None

    def page_stored() -> None:
        for step in steps:
            step()

    return page_stored


def stop_live(runner: CrawlRunner, live: LiveAnalysis | None) -> BlockCache | None:
    """Stops the crawl's live results before its final checks; returns the pages' text they read."""
    runner.on_page_stored = None
    if live is None:
        return None
    live.stop()
    return live.cache


def purge_opted_out(runner: CrawlRunner, crawl_id) -> bool:
    """A public crawl that stopped because its site's owner opted out: its host's public data is
    deleted now (app.sites.opt_outs). True when that happened."""
    with runner.sessions() as session:
        try:
            if opt_outs.purge_crawl_if_opted_out(session, crawl_id):
                log.info("Crawl %s: the site's owner opted out; its public data was deleted", crawl_id)
                return True
        except Exception:
            log.exception("Opted-out data of crawl %s could not be deleted; clean-up retries", crawl_id)
            return True  # not checked either: the site may no longer be analysed
    return False


def check(runner: CrawlRunner, crawl_id, cache: BlockCache | None = None) -> None:
    """The technical checks of a finished crawl. A failure is logged and recorded; crawls go on."""
    with runner.sessions() as session:
        try:
            run_checks(session, crawl_id, store=runner.store, blocks_cache=cache)
        except ChecksRefused as refused:
            log.info("Checks of crawl %s not run: %s", crawl_id, refused.message)
        except Exception:
            log.exception("Checks of crawl %s failed", crawl_id)


def analyse(runner: CrawlRunner, crawl_id, cache: BlockCache | None = None) -> None:
    """The analysis of a finished crawl (app.analysis). A failure is logged and recorded."""
    with runner.sessions() as session:
        try:
            analyse_crawl(session, crawl_id, store=runner.store, blocks_cache=cache)
        except Exception:
            log.exception("Analysis of crawl %s failed", crawl_id)


def analyse_idle(runner: CrawlRunner) -> bool:
    """Analyses one finished crawl with no current analysis. Returns True if one was analysed."""
    try:
        return bool(analyse_pending(runner.sessions, limit=1, store=runner.store))
    except Exception:
        log.exception("Pending analyses failed; they are tried again when the worker is next idle")
        return False


def check_pending(runner: CrawlRunner) -> bool:
    """Checks one finished crawl that has no current check run. Returns True if one was checked."""
    try:
        return bool(run_pending(runner.sessions, limit=1, store=runner.store))
    except Exception:
        log.exception("Pending checks failed; they are tried again when the worker is next idle")
        return False


def release(runner: CrawlRunner) -> None:
    """On shutdown, hand any held crawl back at once instead of waiting for the lease to expire."""
    with runner.sessions() as session:
        held = session.scalars(
            update(Crawl)
            .where(Crawl.lease_owner == runner.worker_id)
            .values(lease_expires_at=now())
            .returning(Crawl.id)
        ).all()
        if held:
            session.execute(
                update(CrawlUrl)
                .where(CrawlUrl.crawl_id.in_(held), CrawlUrl.status == "fetching")
                .values(status="queued")
            )
        session.commit()


def clean_up(runner: CrawlRunner) -> None:
    """The scheduled storage clean-up, when due. A failure is logged; crawls go on."""
    try:
        run_scheduled(runner.settings, runner.sessions, runner.store)
    except Exception:
        log.exception("Storage clean-up failed; it is tried again at the next interval")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.worker")
    parser.add_argument("--once", action="store_true", help="Run at most one crawl, then exit")
    parser.add_argument("--poll-seconds", type=float, help="Look for work this often")
    args = parser.parse_args()

    settings = get_settings()
    prepare_runtime(settings)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stop_when_asked()
    runner = CrawlRunner(settings, SafeFetcher(settings), _factory(), worker_id())
    turns = for_worker(settings, runner.sessions, "website", runner.worker_id, uses_mb=memory.held_mb)
    bell = Bell(get_engine(), "website")
    log.info("Worker %s started", runner.worker_id)
    try:
        if args.once:
            run_once(runner)
        while not args.once:
            if not work(runner, turns):
                turns.wait(bell, args.poll_seconds)
    except KeyboardInterrupt:
        log.info("Stopping")
    finally:
        release(runner)
        turns.leave()
        bell.close()


if __name__ == "__main__":
    main()
