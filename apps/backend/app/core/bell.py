"""Waking a background worker as soon as a job is queued for it."""

import logging
import time

import psycopg
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

log = logging.getLogger("zoiquest.background")


def _channel(module: str) -> str:
    return f"zoiquest_{module}"


def ring(session: Session, module: str) -> None:
    """Wakes the module's worker for a job queued in this session, once the session commits."""
    session.execute(select(func.pg_notify(_channel(module), "")))


class Bell:
    """Where a module's worker waits for its next job. It is woken as soon as one is queued (ring), so it
    needs to look only now and then for what nobody rings for, such as a job whose worker has stopped.
    When it cannot be woken, because the database cannot be reached, it waits the whole time instead."""

    def __init__(self, engine: Engine, module: str) -> None:
        self.engine = engine
        self.module = module
        self._line: psycopg.Connection | None = None  # one of its own: it stays open

    def wait(self, seconds: float) -> bool:
        """Returns once the bell rings, or after so many seconds: whether there may be a job now. Rings
        since the last time count as one."""
        try:
            if self._line is None:
                url = self.engine.url.set(drivername="postgresql")
                self._line = psycopg.connect(url.render_as_string(hide_password=False), autocommit=True)
                self._line.execute(f'LISTEN "{_channel(self.module)}"')
                return True  # a job may have been queued just before: the worker looks once more
            rang = bool(list(self._line.notifies(timeout=seconds, stop_after=1)))
            list(self._line.notifies(timeout=0))
            return rang
        except psycopg.Error as problem:
            log.warning("The %s worker looks for jobs every %s s: %s", self.module, seconds, problem)
            self.close()
            time.sleep(seconds)
            return False

    def close(self) -> None:
        if self._line is not None:
            self._line.close()
            self._line = None
