"""The Search worker. Run from apps/backend:  .venv\\Scripts\\python -m app.search.worker  [--once]

It does the jobs of Search Intelligence (app.search.jobs) one after another. The website worker
(app.worker) has its own jobs and its own process: neither waits for the other's queue, and one that
fails or is stopped leaves the other alone. Both share the computer's memory: before each job, this
worker asks for its turn (app.core.turns). While it waits or has nothing to do, it gives its memory back.

If it is stopped, the next worker does its job from the beginning, or a sync from its next day; nothing
is saved twice.
"""

import argparse
import logging
import os
import socket
import uuid

from sqlalchemy.orm import Session, sessionmaker

from app.core.background import Every, stop_when_asked
from app.core.bell import Bell
from app.core.config import get_settings
from app.core.runtime import prepare_runtime
from app.core.turns import Turns, for_worker
from app.db.session import _factory, get_engine
from app.search import jobs

log = logging.getLogger("zoiquest.search.worker")

BEAT_SECONDS = 10


def work(sessions: sessionmaker[Session], worker_id: str, turns: Turns) -> bool:
    """Does the next job, if one is due and may start now. Returns whether it did one. A failure outside
    a job is logged and tried again at the next pass; the worker goes on."""
    try:
        jobs.schedule_due(sessions)
        jobs.expire_due(sessions)
        job = jobs.next_due(sessions)
        if job is None:
            turns.rest()
            return False
        if not turns.ask(job.kind, job.needs_mb):
            return False
        with Every(BEAT_SECONDS, turns.beat):
            return jobs.run_due(sessions, worker_id) or jobs.run_next(sessions, worker_id)
    except Exception:
        log.exception("Search work failed; it is tried again")
        return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.search.worker")
    parser.add_argument("--once", action="store_true", help="Do at most one job, then exit")
    parser.add_argument("--poll-seconds", type=float, help="Look for work this often")
    args = parser.parse_args()

    settings = get_settings()
    prepare_runtime(settings)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stop_when_asked()
    sessions = _factory()
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
    turns = for_worker(settings, sessions, "search", worker_id)
    bell = Bell(get_engine(), "search")
    log.info("Search worker %s started", worker_id)
    try:
        while True:
            worked = work(sessions, worker_id, turns)
            if args.once:
                break
            if not worked:
                turns.wait(bell, args.poll_seconds)
    except KeyboardInterrupt:
        log.info("Stopping")
    finally:
        jobs.release(sessions, worker_id)
        turns.leave()
        bell.close()


if __name__ == "__main__":
    main()
