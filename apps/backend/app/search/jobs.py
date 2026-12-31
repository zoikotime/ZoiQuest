"""Search Intelligence's queue: the jobs done by the Search worker (app.search.worker).

- Reading an uploaded workbook, and checking a file's rows, when they take too long for a request.
- Importing a file into a project: at most import_max_rows rows, measured at about 10 seconds for 50,000
  new keywords with three figures each, and up to 2 minutes on a busy computer.
- Grouping a project's keywords: at most cluster_max_keywords, about 5 seconds for 10,000.
- Search Console syncs, a few days a slice.

The job that has waited longest goes first. A sync handed back after a slice waits from then on, so it
lets the others through between two slices. All the same, a sync never waits longer than
gsc_max_wait_minutes behind them: run_due gives each one that has a slice. schedule_due queues the day's
automatic syncs (gsc.schedule_daily), at most once a minute.

Jobs are claimed with FOR UPDATE SKIP LOCKED and a lease, the same way crawls are (app.search.lease). A
job whose worker stopped is taken again when its lease expires; after run_max_attempts attempts it
fails. A queued job's lease time, when set, means "not before": a rate-limited sync waits until then.

A user can stop a grouping, an import or a sync, waiting or running (stop). A stopped grouping or import
leaves everything as it was, and a stopped import's file waits to be imported again. A stopped sync
keeps the days it has read.
"""

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.auth.identity import OrgAccess, require_admin
from app.core.background import Every
from app.core.errors import ApiError
from app.models import SearchImport, SearchRun
from app.search import clustering, gsc, imports
from app.search.common import KEY_SHARE, audit, not_found, now
from app.search.lease import Hold, RunLost
from app.search.settings import get_search_settings

log = logging.getLogger("zoiquest.search.jobs")

WORKER_KINDS = ("clustering", "gsc_sync", "import", "import_read", "import_check")
STOPPABLE = ("clustering", "gsc_sync", "import")
EXPIRY_EVERY_SECONDS = 600
SCHEDULE_EVERY = timedelta(minutes=1)
RENEW_SECONDS = 2  # and so how soon a worker learns that its job was stopped
_last_expiry = 0.0
_last_schedule: datetime | None = None  # on the application's clock, so tests can move it

# What a job needs in memory at most, this program's own part included, in MB (measured).
BASE_MB = 125
SYNC_MB = 200
PER_KEYWORD_MB = 0.017  # grouping
PER_ROW_MB = 0.0038  # importing or checking
PER_UNPACKED_MB = 6.0  # reading a workbook, for each MB it has unpacked


@dataclass(frozen=True)
class Due:
    """The job to do next, and the memory it needs."""

    kind: str
    needs_mb: int


def needs_mb(kind: str, *, keywords: int = 0, rows: int = 0, unpacked: int = 0) -> int:
    if kind == "gsc_sync":
        return SYNC_MB
    extra = keywords * PER_KEYWORD_MB + rows * PER_ROW_MB + unpacked / 1_000_000 * PER_UNPACKED_MB
    return round(BASE_MB + extra)


# The queue ----------------------------------------------------------------------------------------


def _waiting_since():
    return func.coalesce(SearchRun.lease_expires_at, SearchRun.created_at)


def _due(moment: datetime, waited_since: datetime | None):
    """Which jobs may start, or with waited_since, which syncs have been due since then or earlier. A
    running job is one whose worker has stopped: its lease has run out."""
    if waited_since is not None:
        return and_(
            SearchRun.kind == "gsc_sync",
            SearchRun.status.in_(("queued", "running")),
            _waiting_since() <= waited_since,
        )
    return and_(
        SearchRun.kind.in_(WORKER_KINDS),
        or_(
            and_(
                SearchRun.status == "queued",
                or_(SearchRun.lease_expires_at.is_(None), SearchRun.lease_expires_at <= moment),
            ),
            and_(SearchRun.status == "running", SearchRun.lease_expires_at <= moment),
        ),
    )


def _longest_wait(moment: datetime) -> datetime:
    return moment - timedelta(minutes=get_search_settings().gsc_max_wait_minutes)


def next_due(sessions: sessionmaker[Session]) -> Due | None:
    """The job a worker would do now, without taking it."""
    moment = now()
    overdue = _due(moment, _longest_wait(moment))
    with sessions() as session:
        found = session.execute(
            select(SearchRun.kind, SearchRun.params, SearchImport.row_count)
            .outerjoin(SearchImport, SearchImport.id == SearchRun.import_id)
            .where(or_(_due(moment, None), overdue))
            .order_by(case((overdue, 0), else_=1), _waiting_since())
            .limit(1)
        ).first()
    if found is None:
        return None
    kind, params, rows = found
    return Due(
        kind,
        needs_mb(
            kind,
            keywords=params.get("keywords", 0) if kind == "clustering" else 0,
            rows=rows or 0,
            unpacked=params.get("unpackedBytes", 0),
        ),
    )


def claim(session: Session, worker_id: str, waited_since: datetime | None = None) -> SearchRun | None:
    """Claims the job that has waited longest. With waited_since, only a Search Console sync that has
    been due since then or earlier: one that has waited too long behind other jobs."""
    moment = now()
    run = session.scalar(
        select(SearchRun)
        .where(_due(moment, waited_since))
        .order_by(_waiting_since())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if run is None:
        return None
    run.status = "running"
    run.lease_owner = worker_id[:80]
    run.lease_expires_at = moment + timedelta(seconds=get_search_settings().run_lease_seconds)
    run.attempts = (run.attempts or 0) + 1
    run.started_at = run.started_at or moment
    session.commit()
    return run


def expire_due(sessions: sessionmaker[Session]) -> None:
    """Drops uploaded files past their day, now and then."""
    global _last_expiry
    if time.monotonic() - _last_expiry < EXPIRY_EVERY_SECONDS:
        return
    _last_expiry = time.monotonic()
    with sessions() as session:
        imports.expire_staged(session)
        session.commit()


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


# Doing the jobs -------------------------------------------------------------------------------------


def run_next(sessions: sessionmaker[Session], worker_id: str) -> bool:
    """Does the job that has waited longest: a sync's slice, or one other job to its end. Returns False
    when there was nothing to do."""
    with sessions() as session:
        run = claim(session, worker_id)
        if run is None:
            return False
        _work(sessions, session, run, worker_id)
        return True


def run_due(sessions: sessionmaker[Session], worker_id: str) -> bool:
    """Queues the day's automatic syncs, then runs one slice of every Search Console sync that has
    waited longer than gsc_max_wait_minutes. Returns True if it ran any."""
    schedule_due(sessions)
    waited_since = _longest_wait(now())
    ran = False
    while True:
        with sessions() as session:
            # Each sync has one turn: after its slice it has ended, or waits from now, past waited_since.
            run = claim(session, worker_id, waited_since)
            if run is None:
                return ran
            log.info("Search Console sync %s has waited too long; one slice runs now", run.id)
            _work(sessions, session, run, worker_id)
            ran = True


def _work(sessions: sessionmaker[Session], session: Session, run: SearchRun, worker_id: str) -> None:
    settings = get_search_settings()
    if run.attempts > settings.run_max_attempts:
        _fail(session, run, "The run was stopped after failing several times in a row.")
        return
    log.info("Search run %s (%s), attempt %s", run.id, run.kind, run.attempts)
    run_id, import_id = run.id, run.import_id
    hold = Hold(sessions, run)
    try:
        with Every(RENEW_SECONDS, hold.renew):
            _do(session, run, hold)
    except RunLost:
        session.rollback()
        log.warning("Search run %s was stopped or taken over; this worker saved nothing of it", run_id)
    except Exception:
        log.exception("Search run %s failed", run_id)
        session.rollback()
        # Read again from the database, locked: with nothing to undo, the rollback leaves this worker's
        # own copy in the session, and another worker may have taken the run over meanwhile. Left alone
        # if so.
        run = _locked(session, run_id, import_id)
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


def _do(session: Session, run: SearchRun, hold: Hold) -> None:
    if run.kind == "clustering":
        clustering.execute(session, run, hold)
    elif run.kind == "import":
        imports.execute(session, run, hold)
    elif run.kind == "import_read":
        imports.read(session, run, hold)
    elif run.kind == "import_check":
        imports.check(session, run, hold)
    else:
        # "lost": another worker took the run over while this one read Google; it wrote nothing.
        gsc.sync_slice(session, run)


def _locked(session: Session, run_id: uuid.UUID, import_id: uuid.UUID | None) -> SearchRun | None:
    """The job read again and locked until the transaction ends, its file first (app.search.lease)."""
    if import_id is not None:
        session.execute(
            select(SearchImport.id).where(SearchImport.id == import_id).with_for_update(**KEY_SHARE)
        )
    return session.get(SearchRun, run_id, populate_existing=True, with_for_update=KEY_SHARE)


def _fail(session: Session, run: SearchRun, message: str) -> None:
    if run.kind == "import":
        imports.release(session, run, message)  # the file goes back to waiting, with the reason
        return
    if run.kind == "import_read":
        imports.unreadable(session, run)
        return
    session.execute(
        update(SearchRun)
        .where(SearchRun.id == run.id)
        .values(
            status="failed", error=message[:500], finished_at=now(), lease_owner=None, lease_expires_at=None
        )
    )
    if run.kind != "import_check":  # its answer is shown to whoever asked for it, and is no history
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


def release(sessions: sessionmaker[Session], worker_id: str) -> None:
    """On shutdown, hands held jobs back at once instead of waiting for their lease to expire. A stop is
    no failure, so it does not count as an attempt."""
    with sessions() as session:
        session.execute(
            update(SearchRun)
            .where(SearchRun.lease_owner == worker_id[:80], SearchRun.status == "running")
            .values(
                status="queued",
                lease_owner=None,
                lease_expires_at=now(),
                attempts=func.greatest(SearchRun.attempts - 1, 0),
            )
        )
        session.commit()


# Stopping a job --------------------------------------------------------------------------------------


def stop(session: Session, access: OrgAccess, run_id: uuid.UUID) -> dict:
    """Stops a waiting or running job at a user's wish. Its worker learns of it when it next renews its
    hold, ends the job at the next look at it (Hold.check), and saves nothing more."""
    found = session.execute(
        select(SearchRun.kind, SearchRun.import_id).where(
            SearchRun.id == run_id,
            SearchRun.organization_id == access.organization.id,
            SearchRun.kind.in_(STOPPABLE),
        )
    ).first()
    if found is None:
        raise not_found()
    if found.kind == "gsc_sync":
        require_admin(access)
    run = _locked(session, run_id, found.import_id)
    if run is None or run.status not in ("queued", "running"):
        session.rollback()
        raise ApiError(409, "not_running", "This has already finished or stopped.")
    run.status = "cancelled"
    run.error = None
    run.finished_at = now()
    run.lease_owner = None
    run.lease_expires_at = None
    if run.import_id is not None:
        session.execute(
            update(SearchImport)
            .where(SearchImport.id == run.import_id, SearchImport.status == "importing")
            .values(status="staged", error="It was stopped.")
        )
    audit(
        session,
        access,
        {"clustering": "clustering.stopped", "gsc_sync": "gsc.sync_stopped", "import": "import.stopped"}[
            run.kind
        ],
        project_id=run.project_id,
        target_type="search_run" if run.import_id is None else "search_import",
        target_id=run.id if run.import_id is None else run.import_id,
        detail={"runId": str(run.id)},
    )
    session.commit()
    return {"id": str(run.id), "kind": run.kind, "status": run.status}
