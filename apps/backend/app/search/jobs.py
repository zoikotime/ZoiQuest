"""Search Intelligence work done by the existing worker (app.worker): clustering runs and imports too
large for a request, and Search Console syncs.

The worker calls run_next only when no crawl and no check is waiting, and each call does one
bounded piece: one clustering run (at most cluster_max_keywords keywords, measured at about 13
seconds for 10,000), one import (at most import_max_rows rows, measured at about 2 minutes for 50,000
new keywords with three figures each on a busy computer) or one sync slice of a few days. So Search
work never holds a crawl back for longer than one piece, and crawls are taken first.

Before every crawl, and on every idle pass, the worker calls run_due. It queues the day's automatic
Search Console syncs (gsc.schedule_daily, at most once a minute), then runs one slice of every sync
that has waited longer than gsc_max_wait_minutes, crawls waiting or not. So a stream of crawls can
delay a sync but never stop it: the longest wait is gsc_max_wait_minutes plus the crawl already
running (crawl_max_duration_minutes at most). A sync handed back after a slice, or postponed by
Google's limits, waits from that time again, so the crawls always get their turn too.

Runs are claimed with FOR UPDATE SKIP LOCKED and a lease, the same way crawls are. A run whose
worker stopped is taken again when its lease expires; after run_max_attempts attempts it fails.
A queued run's lease time, when set, means "not before": a rate-limited sync waits until then.
"""

import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.models import SearchRun
from app.search import clustering, gsc, imports
from app.search.common import audit, now
from app.search.settings import get_search_settings

log = logging.getLogger("zoiquest.search.jobs")

WORKER_KINDS = ("clustering", "gsc_sync", "import")
EXPIRY_EVERY_SECONDS = 600
SCHEDULE_EVERY = timedelta(minutes=1)
_last_expiry = 0.0
_last_schedule: datetime | None = None  # on the application's clock, so tests can move it


def claim(session: Session, worker_id: str, waited_since: datetime | None = None) -> SearchRun | None:
    """Claims the oldest run that is due. With waited_since, only a Search Console sync that has been
    due since then or earlier: one that has waited too long behind crawls."""
    settings = get_search_settings()
    moment = now()
    if waited_since is None:
        kinds = WORKER_KINDS
        due = or_(
            and_(
                SearchRun.status == "queued",
                or_(SearchRun.lease_expires_at.is_(None), SearchRun.lease_expires_at <= moment),
            ),
            and_(SearchRun.status == "running", SearchRun.lease_expires_at <= moment),
        )
    else:
        kinds = ("gsc_sync",)
        due = or_(
            and_(
                SearchRun.status == "queued",
                func.coalesce(SearchRun.lease_expires_at, SearchRun.created_at) <= waited_since,
            ),
            # A worker stopped while it held the run: its lease ran out at least that long ago.
            and_(SearchRun.status == "running", SearchRun.lease_expires_at <= waited_since),
        )
    run = session.scalar(
        select(SearchRun)
        .where(SearchRun.kind.in_(kinds), due)
        .order_by(SearchRun.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if run is None:
        return None
    run.status = "running"
    run.lease_owner = worker_id[:80]
    run.lease_expires_at = moment + timedelta(seconds=settings.run_lease_seconds)
    run.attempts = (run.attempts or 0) + 1
    run.started_at = run.started_at or moment
    session.commit()
    return run


def _fail(session: Session, run: SearchRun, message: str) -> None:
    if run.kind == "import":
        imports.release(session, run, message)  # the file goes back to waiting, with the reason
        return
    session.execute(
        update(SearchRun)
        .where(SearchRun.id == run.id)
        .values(
            status="failed", error=message[:500], finished_at=now(), lease_owner=None, lease_expires_at=None
        )
    )
    audit(
        session,
        None,
        "clustering.failed" if run.kind == "clustering" else "gsc.sync_failed",
        organization_id=run.organization_id,
        project_id=run.project_id,
        target_type="search_run",
        target_id=run.id,
        detail={"error": message[:200]},
        outcome="failed",
    )
    session.commit()


def _expire_imports(session: Session) -> None:
    global _last_expiry
    if time.monotonic() - _last_expiry < EXPIRY_EVERY_SECONDS:
        return
    _last_expiry = time.monotonic()
    imports.expire_staged(session)
    session.commit()


def run_next(sessions: sessionmaker[Session], worker_id: str) -> bool:
    """Does one piece of Search work. Returns False when there was nothing to do."""
    with sessions() as session:
        _expire_imports(session)
        run = claim(session, worker_id)
        if run is None:
            return False
        _work(session, run, worker_id)
        return True


def schedule_due(sessions: sessionmaker[Session]) -> None:
    """Queues the day's automatic Search Console syncs, at most once a minute."""
    global _last_schedule
    moment = now()
    if _last_schedule is not None and _last_schedule <= moment < _last_schedule + SCHEDULE_EVERY:
        return
    _last_schedule = moment
    with sessions() as session:
        created = gsc.schedule_daily(session, moment)
    if created:
        log.info("Queued %s automatic Search Console sync(s)", len(created))


def run_due(sessions: sessionmaker[Session], worker_id: str) -> bool:
    """Called by the worker before every crawl. Queues the day's automatic syncs, then runs one slice
    of every Search Console sync that has waited longer than gsc_max_wait_minutes. Returns True if it
    ran any."""
    schedule_due(sessions)
    waited_since = now() - timedelta(minutes=get_search_settings().gsc_max_wait_minutes)
    ran = False
    while True:
        with sessions() as session:
            # Each sync has one turn: after its slice it has ended, or waits from now, past waited_since.
            run = claim(session, worker_id, waited_since)
            if run is None:
                return ran
            log.info("Search Console sync %s waited too long behind crawls; one slice runs now", run.id)
            _work(session, run, worker_id)
            ran = True


def _work(session: Session, run: SearchRun, worker_id: str) -> None:
    settings = get_search_settings()
    if run.attempts > settings.run_max_attempts:
        _fail(session, run, "The run was stopped after failing several times in a row.")
        return
    log.info("Search run %s (%s), attempt %s", run.id, run.kind, run.attempts)
    run_id = run.id
    try:
        if run.kind == "clustering":
            clustering.execute(session, run)
        elif run.kind == "import":
            imports.execute(session, run)
        else:
            # "lost": another worker took the run over while this one read Google; it wrote nothing.
            gsc.sync_slice(session, run)
    except Exception:
        log.exception("Search run %s failed", run_id)
        session.rollback()
        # Read again from the database, locked: with nothing to undo, the rollback leaves this worker's
        # own copy in the session, and another worker may have taken the run over meanwhile. Left alone
        # if so.
        run = session.get(SearchRun, run_id, populate_existing=True, with_for_update=True)
        if run is None or run.status != "running" or run.lease_owner != worker_id[:80]:
            session.rollback()
        elif run.attempts >= settings.run_max_attempts:
            _fail(session, run, "The run failed several times in a row; the worker log has details.")
        else:
            # Try again after a short pause, so one failing run does not hold the worker.
            run.status = "queued"
            run.lease_owner = None
            run.lease_expires_at = now() + timedelta(seconds=60)
            run.error = "The last attempt failed; it is tried again."
            session.commit()


def release(sessions: sessionmaker[Session], worker_id: str) -> None:
    """On shutdown, hand held runs back at once instead of waiting for their lease to expire."""
    with sessions() as session:
        session.execute(
            update(SearchRun)
            .where(SearchRun.lease_owner == worker_id[:80], SearchRun.status == "running")
            .values(lease_expires_at=now())
        )
        session.commit()
