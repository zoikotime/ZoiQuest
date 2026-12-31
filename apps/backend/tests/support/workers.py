"""For tests of the background workers: whether a bell rang, and a worker as a program of its own."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import text

from app.core.bell import Bell
from app.db.session import get_engine

BACKEND = Path(__file__).resolve().parents[2]
QUIET = 0.3  # seconds: how long a test listens to find that nothing rang


def heard(bell: Bell, seconds: float = 20) -> bool:
    """Whether the bell rings within so many seconds, as it says itself. One that rang before counts."""
    began = time.monotonic()
    rang = bell.wait(seconds)
    assert rang == (time.monotonic() - began < seconds * 0.9)
    return rang


@contextmanager
def listening(module: str) -> Iterator[Bell]:
    """A module's bell, heard from now on."""
    bell = Bell(get_engine(), module)
    bell.wait(0)
    try:
        yield bell
    finally:
        bell.close()


def until(found: Callable[[], object], seconds: float = 40) -> None:
    """Waits until found() is true."""
    limit = time.monotonic() + seconds
    while not found():
        assert time.monotonic() < limit, "It did not happen in time"
        time.sleep(0.1)


@contextmanager
def worker_program(program: str, folder: Path) -> Iterator[None]:
    """The worker, started the way it is in use, with nothing to do yet. It looks for a job only once a
    minute, so whatever it starts sooner, it was woken for."""
    env = os.environ | {"ZQ_LOCAL_DIRECTORY": str(folder)}
    command = [sys.executable, "-m", program, "--poll-seconds", "60"]
    worker = subprocess.Popen(command, cwd=BACKEND, env=env, stderr=subprocess.DEVNULL)  # noqa: S603
    listens = text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND query LIKE 'LISTEN%'"
    )
    try:
        with get_engine().connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            until(lambda: connection.scalar(listens))
        time.sleep(1)  # it looks once more, then waits
        yield
    finally:
        worker.kill()
        worker.wait()
