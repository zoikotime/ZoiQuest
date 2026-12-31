"""Starting, stopping and watching ZoiQuest's programs (app.core.programs, app.services). Small programs
written here stand in for most of the real ones; the last test starts the API and both workers."""

import json
import socket
import subprocess
import sys
import time
from dataclasses import asdict

import pytest
from sqlalchemy import text

from app import services
from app.core import memory
from app.core.config import BACKEND_DIR, Settings
from app.core.programs import MAX_CRASHES, Program, Programs, Refused, end, python
from app.services import ServiceSettings

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="only for a computer with Windows")

# Works until it is asked to stop, as the workers do.
WORKS = """
import time
from app.core.background import stop_when_asked
stop_when_asked()
print("began", flush=True)
try:
    while True:
        time.sleep(0.05)
except KeyboardInterrupt:
    print("handed its job back", flush=True)
"""

# Never looks whether it should stop, and has a program of its own.
STUCK = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print("child", child.pid, flush=True)
time.sleep(60)
"""


def program(name: str, code: str = WORKS, **values) -> Program:
    exe, env = python()
    return Program(name, name.title(), [exe, "-c", code], str(BACKEND_DIR), env, **values)


def pid_of(started: Programs, name: str) -> int | None:
    return {row.name: row.pid for row in started.status()}[name]


def wait_until(true, seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def test_the_watcher_needs_the_standard_library_only():
    """It runs as long as the programs do, so it has to stay small. -S: without the installed packages."""
    command = [sys.executable, "-S", "-c", "import app.core.programs"]
    found = subprocess.run(command, cwd=BACKEND_DIR, capture_output=True, text=True)  # noqa: S603
    assert found.returncode == 0, found.stderr


@pytest.fixture
def run(tmp_path):
    """Makes a set of programs in a folder of its own, and stops what is left of them at the end."""
    made: list[Programs] = []

    def make(*programs: Program, **values) -> Programs:
        options = {"look_seconds": 0.1, "stop_seconds": 10, "ready_seconds": 20, "say": lambda line: None}
        made.append(Programs(tmp_path, list(programs), **(options | values)))
        return made[-1]

    yield make
    for each in made:
        each.stop_seconds = 0
        each.stop()


def test_everything_starts_once_with_a_log_of_its_own(run, tmp_path):
    started = run(program("one"), program("two"))
    assert started.start() is True
    before = [(row.name, row.state, row.pid) for row in started.status()]
    assert [(name, state) for name, state, _ in before] == [("one", "running"), ("two", "running")]
    assert started.start() is True  # what runs is left alone
    assert [(row.name, row.state, row.pid) for row in started.status()] == before
    assert (
        (tmp_path / "one.log").read_text().split() == (tmp_path / "two.log").read_text().split() == ["began"]
    )


def test_stopping_lets_each_program_hand_its_work_back(run, tmp_path):
    started = run(program("one"), program("two"))
    started.start()
    watcher = started.watcher()
    assert memory.running(watcher) is not None
    assert started.stop() is True
    assert [(row.state, row.pid) for row in started.status()] == [("stopped", None)] * 2
    for name in ("one", "two"):
        assert (tmp_path / f"{name}.log").read_text().split("\n")[1] == "handed its job back"
    assert wait_until(lambda: memory.running(watcher) is None)  # nothing left to watch
    assert started.stop() is True  # nothing to do


def test_a_program_that_does_not_end_when_asked_is_ended_with_its_own_programs(run, tmp_path):
    started = run(program("stuck", STUCK), stop_seconds=0.5)
    started.start()
    child = int((tmp_path / "stuck.log").read_text().split()[1])
    assert memory.running(child) is not None
    assert started.stop() is True
    assert pid_of(started, "stuck") is None and wait_until(lambda: memory.running(child) is None)


def test_a_crashed_program_is_started_again_and_the_other_goes_on(run):
    started = run(program("one"), program("two"))
    started.start()
    one, two = pid_of(started, "one"), pid_of(started, "two")
    end(one)
    assert wait_until(lambda: pid_of(started, "one") not in (None, one))
    assert pid_of(started, "two") == two
    assert {row.name: row.crashes for row in started.status()} == {"one": 1, "two": 0}


def test_a_program_that_keeps_crashing_is_given_up(run, tmp_path, monkeypatch):
    flag = tmp_path / "works"
    crashing = f"""
import sys, time
from pathlib import Path
print("synthetic failure" if not Path({str(flag)!r}).exists() else "works", flush=True)
time.sleep(0.3 if not Path({str(flag)!r}).exists() else 60)
"""
    started = run(program("broken", crashing), program("two"))
    started.start()
    assert wait_until(lambda: started.status()[0].state == "given up")
    row = started.status()[0]
    assert row.pid is None and row.crashes == MAX_CRASHES + 1
    assert started.status()[1].state == "running"
    flag.touch()
    assert started.start() is True  # a person asks again: it is tried again
    assert started.status()[0].state == "running" and started.status()[0].crashes == 0


def test_the_programs_go_on_without_the_watcher(run):
    started = run(program("one"))
    started.start()
    one, watcher = pid_of(started, "one"), started.watcher()
    end(watcher)
    assert started.watcher() is None and pid_of(started, "one") == one
    assert started.start() is True  # only the watcher was missing
    assert started.watcher() not in (None, watcher) and pid_of(started, "one") == one


def test_a_number_that_now_belongs_to_another_program_is_left_alone(run, tmp_path):
    mine = run(program("mine"))
    mine.start()
    pid = pid_of(mine, "mine")
    other = Programs(tmp_path / "other", [program("one")], say=lambda line: None)
    (tmp_path / "other").mkdir()
    # As it is after the computer was restarted: the number is in use, by a program begun at another time.
    record = {"programs": {"one": {"pid": pid, "began": 1.0, "crashes": []}}, "watcher": None}
    (tmp_path / "other" / "programs.json").write_text(json.dumps(record))
    assert other.status()[0].state == "stopped"
    assert other.stop() is True
    assert pid_of(mine, "mine") == pid


def test_a_port_in_use_is_said_before_anything_starts(run):
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        started = run(program("one"), program("web", address=f"http://127.0.0.1:{port}"))
        with pytest.raises(Refused, match=f"port {port}"):
            started.start()
    assert [row.state for row in started.status()] == ["stopped", "stopped"]


def test_some_programs_can_be_started_and_stopped_alone(run):
    started = run(program("one"), program("two"), program("three"))
    started.start(["one", "two"])
    assert [row.state for row in started.status()] == ["running", "running", "stopped"]
    two = pid_of(started, "two")
    started.stop(["one"])
    assert [row.state for row in started.status()] == ["stopped", "running", "stopped"]
    assert pid_of(started, "two") == two and started.watcher() is not None


def test_a_program_that_cannot_start_is_said_with_its_last_words(run):
    said: list[str] = []
    started = run(program("broken", "raise SystemExit('synthetic failure')"), say=said.append)
    assert started.start() is False
    assert "synthetic failure" in "\n".join(said)


def test_a_program_is_ready_when_its_address_answers(run):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    serve = f"""
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        ready = self.path == "/ready" and time.monotonic() > began + 1
        self.send_response(200 if ready else 503); self.end_headers()
    def log_message(self, *args): pass
began = time.monotonic()
print("loading", flush=True)
HTTPServer(("127.0.0.1", {port}), Answer).serve_forever()
"""
    web = program("web", serve, address=f"http://127.0.0.1:{port}", ready="/ready", stops_itself=False)
    began = time.monotonic()
    started = run(web)
    assert started.start() is True and time.monotonic() - began > 1
    assert started.start() is True  # its own port is no obstacle
    assert started.stop() is True


# The real programs ----------------------------------------------------------------------------------


def test_the_programs_of_zoiquest(tmp_path):
    settings = Settings(
        database_url="postgresql+psycopg://user:synthetic-secret@127.0.0.1:5434/zoiquest_test",
        local_directory=tmp_path,
        _env_file=None,
    )
    ports = ServiceSettings(
        api_port=8123, console_port=3123, dev_identity="admin@zoiquest.test", _env_file=None
    )
    found = {p.name: p for p in services.programs(settings, ports, node="node.exe")}
    assert list(found) == ["api", "website-worker", "search-worker", "console"]
    assert found["api"].command[1:] == ["-m", "app.services", "api", "8123"]
    assert found["website-worker"].command[1:] == ["-m", "app.worker"]
    assert found["search-worker"].command[1:] == ["-m", "app.search.worker"]
    assert found["console"].command[-5:] == ["start", "-H", "127.0.0.1", "-p", "3123"]
    assert found["console"].env["ZQ_API_URL"] == found["api"].address == "http://127.0.0.1:8123"
    assert found["console"].env["ZQ_DEV_IDENTITY"] == "admin@zoiquest.test"
    # The API answers many people at once; each worker does one job at a time.
    assert found["api"].env["ZQ_DATABASE_POOL_SIZE"] == "5"
    assert "ZQ_DATABASE_POOL_SIZE" not in found["website-worker"].env
    # What is kept about them holds no secret.
    assert "synthetic-secret" not in json.dumps([asdict(p) for p in found.values()])


def test_a_pool_set_by_hand_is_kept(tmp_path):
    settings = Settings(
        database_url="postgresql+psycopg://user:x@127.0.0.1:5434/zoiquest_test",
        local_directory=tmp_path,
        database_pool_size=3,
        _env_file=None,
    )
    api = services.programs(settings, ServiceSettings(_env_file=None), node="node.exe")[0]
    assert "ZQ_DATABASE_POOL_SIZE" not in api.env


def test_the_api_and_both_workers_start_and_stop(run, settings, db):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    ports = ServiceSettings(api_port=port, _env_file=None)
    real = [p for p in services.programs(settings, ports, node="node.exe") if p.name != "console"]
    said: list[str] = []
    started = run(*real, stop_seconds=30, ready_seconds=60, say=said.append)
    assert started.start() is True, "\n".join(said)

    def workers() -> dict[str, str]:
        db.commit()
        rows = db.execute(text("SELECT worker, module, state FROM worker_turns")).all()
        pids = {str(row.pid): row.name for row in started.status()}
        return {pids[worker.split(":")[1]]: f"{module} {state}" for worker, module, state in rows}

    assert wait_until(lambda: len(workers()) == 2)
    assert workers() == {"website-worker": "website idle", "search-worker": "search idle"}
    assert started.stop() is True
    assert workers() == {}  # each left by itself, as after Ctrl+C
