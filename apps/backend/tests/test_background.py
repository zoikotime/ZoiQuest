"""What the background workers share: small tasks that repeat while a job runs, being woken for a new job,
and a clean stop."""

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.core.background import Every
from app.core.bell import Bell, ring
from app.db.session import _factory, get_engine
from tests.support.workers import QUIET, heard, listening

BACKEND = Path(__file__).resolve().parents[1]


def test_a_task_repeats_while_the_job_runs_and_ends_with_it():
    beats: list[float] = []
    enough = threading.Event()

    def beat() -> None:
        beats.append(time.monotonic())
        if len(beats) >= 3:
            enough.set()

    with Every(0.02, beat):
        assert enough.wait(5)
    count = len(beats)
    time.sleep(0.1)
    assert len(beats) == count


def test_a_failing_task_neither_stops_the_others_nor_the_job(caplog):
    done = threading.Event()

    def broken() -> None:
        raise RuntimeError("synthetic failure")

    with Every(0.02, broken, done.set):
        assert done.wait(5)
    assert "synthetic failure" in caplog.text


# Being woken --------------------------------------------------------------------------------------


@pytest.fixture
def bell(migrated):
    with listening("trial") as bell:
        yield bell


def test_a_worker_is_woken_as_soon_as_its_job_is_saved(bell):
    with _factory()() as session:
        ring(session, "trial")
        assert not heard(bell, QUIET)  # nobody can see the job yet
        session.commit()
    assert heard(bell)


def test_a_worker_is_not_woken_for_a_job_that_was_not_saved_or_is_anothers(bell):
    with _factory()() as session:
        ring(session, "trial")
        session.rollback()
        ring(session, "other")
        session.commit()
    assert not heard(bell, QUIET)


def test_jobs_queued_while_the_worker_was_busy_wake_it_once(bell):
    for _ in range(3):
        with _factory()() as session:
            ring(session, "trial")
            session.commit()
    assert heard(bell)
    assert not heard(bell, QUIET)


def test_a_worker_that_cannot_be_woken_looks_at_its_usual_pace(caplog):
    nowhere = create_engine("postgresql+psycopg://nobody@127.0.0.1:9/none?connect_timeout=2")
    bell = Bell(nowhere, "trial")
    assert not heard(bell, QUIET) and not heard(bell, QUIET)
    assert "looks for jobs" in caplog.text
    bell.close()


def test_a_worker_listens_again_after_its_connection_was_lost(bell):
    with get_engine().begin() as connection:
        ended = connection.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = current_database() AND query LIKE 'LISTEN%'"
            )
        )
        assert ended.scalars().all() == [True]
    assert not heard(bell, QUIET)  # it notices, and waits as long as it would have
    bell.wait(QUIET)  # and listens again
    with _factory()() as session:
        ring(session, "trial")
        session.commit()
    assert heard(bell)


# Being stopped ------------------------------------------------------------------------------------


WORKER = """
import sys, time
from pathlib import Path
from app.core.background import stop_when_asked
stop_when_asked(Path(sys.argv[1]), every=0.05)
print("working", flush=True)
try:
    while True:
        time.sleep(30)
except KeyboardInterrupt:
    print("handed its job back", flush=True)
"""


def test_a_worker_asked_to_stop_ends_cleanly(tmp_path):
    """The same way as Ctrl+C, so it can hand its job back; the request itself is then removed."""
    request = tmp_path / "worker.stop"
    worker = subprocess.Popen(  # noqa: S603 - this interpreter with a program written here
        [sys.executable, "-c", WORKER, str(request)], cwd=BACKEND, stdout=subprocess.PIPE, text=True
    )
    try:
        assert worker.stdout.readline().strip() == "working"
        request.touch()
        out, _ = worker.communicate(timeout=20)
        assert out.strip() == "handed its job back" and worker.returncode == 0
        assert not request.exists()
    finally:
        worker.kill()


def test_an_old_request_does_not_stop_a_new_worker(tmp_path):
    request = tmp_path / "worker.stop"
    request.touch()
    worker = subprocess.Popen(  # noqa: S603 - this interpreter with a program written here
        [sys.executable, "-c", WORKER, str(request)], cwd=BACKEND, stdout=subprocess.PIPE, text=True
    )
    try:
        assert worker.stdout.readline().strip() == "working"
        time.sleep(0.5)
        assert worker.poll() is None and not request.exists()
    finally:
        worker.kill()
