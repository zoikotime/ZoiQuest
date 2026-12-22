"""The crawl worker. Run from apps/backend:  .venv\\Scripts\\python -m app.worker  [--once]

It runs one crawl at a time, to keep memory use low. If it is stopped, the crawl's lease
expires and the next worker resumes the crawl from its stored queue. When a crawl finishes, it
runs the technical checks on it (app.checks). When idle, it checks one finished crawl that has no
current check run, and runs the storage clean-up (app.storage.cleanup) every
storage_cleanup_interval_hours.
"""

import argparse
import logging
import os
import socket
import time
import uuid

from sqlalchemy import update

from app.checks.runs import FINISHED, ChecksRefused, run_checks, run_pending
from app.core.config import get_settings
from app.core.runtime import prepare_runtime
from app.crawling.runner import CrawlRunner
from app.crawling.service import claim_next, now
from app.db.session import _factory
from app.fetching.fetcher import SafeFetcher
from app.models import Crawl, CrawlUrl
from app.sites import opt_outs
from app.storage.cleanup import run_scheduled

log = logging.getLogger("zoiquest.worker")


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


def run_once(runner: CrawlRunner) -> bool:
    """Claims and runs one crawl. Returns False when there was nothing to do."""
    with runner.sessions() as session:
        crawl_id = claim_next(session, runner.worker_id, runner.settings)
    if crawl_id is None:
        return False
    log.info("Running crawl %s", crawl_id)
    status = runner.run(crawl_id)
    log.info("Crawl %s ended: %s", crawl_id, status)
    if purge_opted_out(runner, crawl_id):
        return True
    if status in FINISHED:
        check(runner, crawl_id)
    return True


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


def check(runner: CrawlRunner, crawl_id) -> None:
    """The technical checks of a finished crawl. A failure is logged and recorded; crawls go on."""
    with runner.sessions() as session:
        try:
            run_checks(session, crawl_id, store=runner.store)
        except ChecksRefused as refused:
            log.info("Checks of crawl %s not run: %s", crawl_id, refused.message)
        except Exception:
            log.exception("Checks of crawl %s failed", crawl_id)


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
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args()

    settings = get_settings()
    prepare_runtime(settings)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    runner = CrawlRunner(settings, SafeFetcher(settings), _factory(), worker_id())
    log.info("Worker %s started", runner.worker_id)
    try:
        while True:
            worked = run_once(runner)
            if args.once:
                break
            if not worked and not check_pending(runner):
                clean_up(runner)
                time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        log.info("Stopping")
    finally:
        release(runner)


if __name__ == "__main__":
    main()
