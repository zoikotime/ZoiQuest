"""One Search job, one worker.

A worker that takes a job (app.search.jobs.claim) holds it until its lease ends, and renews the lease
while it works (Hold.renew, in a thread of its own). So a job may take as long as it needs, and one
whose worker has stopped is taken over a little later.

A worker can lose a job before it is done: a user stopped it, or the worker was silent for so long that
another took it over. Its long loops look for that (Hold.check), and every job confirms its hold in the
transaction that saves its results, just before the end (Hold.confirm). So a job's results are saved
once, by the worker that holds it, or not at all.

Lock order: an uploaded file's row first, then its job's. Whoever changes both keeps to it, so nobody
ends up waiting for each other.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import SearchImport, SearchRun
from app.search.common import KEY_SHARE, now
from app.search.settings import get_search_settings


class RunLost(Exception):
    """The job is no longer this worker's: it was stopped, or another worker has taken it over."""


class Hold:
    """A worker's hold on the job it has claimed. Without sessions, as for a small job done while a
    request waits, the lease is not renewed."""

    def __init__(self, sessions: sessionmaker[Session] | None, run: SearchRun) -> None:
        self.sessions = sessions
        self.run_id = run.id
        self.import_id = run.import_id
        self.owner = run.lease_owner
        self.lost = False

    def renew(self) -> None:
        if self.sessions is None or self.lost:
            return
        with self.sessions() as session:
            run = session.scalar(
                select(SearchRun)
                .where(SearchRun.id == self.run_id)
                .with_for_update(skip_locked=True, **KEY_SHARE)
            )
            if run is not None and run.status == "running" and run.lease_owner == self.owner:
                run.lease_expires_at = now() + timedelta(seconds=get_search_settings().run_lease_seconds)
                session.commit()
            elif run is not None:
                self.lost = True
            else:
                # Locked: this job is saving its results, or a user is just stopping it. Looked at again
                # soon. A job that is gone was deleted with its project or its file.
                self.lost = session.scalar(select(SearchRun.id).where(SearchRun.id == self.run_id)) is None

    def check(self) -> None:
        if self.lost:
            raise RunLost

    def confirm(self, session: Session) -> None:
        """Locks the job until the transaction ends. Whoever wants to stop it now finds it done."""
        if self.import_id is not None:
            session.execute(
                select(SearchImport.id).where(SearchImport.id == self.import_id).with_for_update(**KEY_SHARE)
            )
        held = session.execute(
            select(SearchRun.status, SearchRun.lease_owner)
            .where(SearchRun.id == self.run_id)
            .with_for_update(**KEY_SHARE)
        ).first()
        if held is None or held.status != "running" or held.lease_owner != self.owner:
            self.lost = True
            raise RunLost
