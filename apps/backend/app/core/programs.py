"""Starts programs of this computer, keeps them running and stops them. Windows only, and with the
standard library only, so that the watcher stays small. app.services says which programs ZoiQuest has.

Each program runs hidden, apart from the window it was started in, with a log of its own in the run
folder. A watcher starts a program again that ended by itself, and gives up when it keeps doing so.
Without the watcher, the programs go on.

What runs is kept in programs.json: each program's number and the moment it began, since Windows gives
the numbers out again; how it is started; and no secret, because each program reads its settings itself.
"""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.core import memory
from app.core.background import STOP_FILE

BACKEND = Path(__file__).resolve().parents[2]
MAX_CRASHES = 5  # started again at most this many times within CRASH_SECONDS, then given up
CRASH_SECONDS = 600
LOG_BYTES = 5_000_000  # a longer log is set aside when its program starts
_NO_WINDOW = 0x08000000


class Refused(Exception):
    """Why nothing was started, for the person who asked."""


@dataclass(frozen=True)
class Program:
    name: str
    title: str
    command: list[str]
    folder: str
    env: dict[str, str] = field(default_factory=dict)
    address: str | None = None  # it answers here; without one, it is ready once it has said something
    ready: str = "/"  # the path that answers once it is ready
    stops_itself: bool = True  # when asked (app.core.background.stop_when_asked); others are just ended


@dataclass(frozen=True)
class Row:
    """A program as it is now."""

    name: str
    title: str
    state: str  # running, stopping, starting again, given up or stopped
    address: str | None
    pid: int | None = None
    since: float | None = None  # as time.time() counts
    memory_mb: int | None = None
    crashes: int = 0  # in the last CRASH_SECONDS


def python() -> tuple[str, dict[str, str]]:
    """This Python, and what it has to be told. On Windows, a virtual environment's python.exe starts the
    real one and waits for it; the real one is started directly here, as multiprocessing does, so that
    each program is one process."""
    base = getattr(sys, "_base_executable", None) or sys.executable
    if os.path.normcase(base) == os.path.normcase(sys.executable):
        return sys.executable, {}
    return base, {"__PYVENV_LAUNCHER__": sys.executable}


def end(pid: int) -> None:
    """Ends a program at once, with the programs it started."""
    taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
    subprocess.run(  # noqa: S603 - Windows' own program, with a number
        [str(taskkill), "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=_NO_WINDOW
    )


def answers(port: int, path: str | None = None) -> bool:
    """Whether something answers at a port of this computer; with a path, whether it is ready."""
    try:
        if path is None:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            return True
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request("GET", path)
            return connection.getresponse().status < 500
        finally:
            connection.close()
    except (OSError, http.client.HTTPException):
        return False


class Programs:
    """The programs of one run folder. A command and the watcher may use it at the same time."""

    def __init__(
        self,
        folder: Path,
        programs: Sequence[Program] = (),
        *,
        stop_seconds: float = 45,
        ready_seconds: float = 90,
        look_seconds: float = 2,
        say: Callable[[str], object] = print,
    ) -> None:
        self.folder = folder
        self.programs = list(programs)
        self.stop_seconds = stop_seconds
        self.ready_seconds = ready_seconds
        self.look_seconds = look_seconds
        self.say = say

    # What runs

    @contextmanager
    def _record(self) -> Iterator[dict[str, Any]]:
        """What runs, as programs.json says; changes are saved. Only one program at a time has it."""
        self.folder.mkdir(parents=True, exist_ok=True)
        file = self.folder / "programs.json"
        with _locked(self.folder / "programs.lock"):
            before = file.read_text(encoding="utf-8") if file.exists() else ""
            try:
                record = json.loads(before)
            except ValueError:
                record = {"programs": {}, "watcher": None}
            yield record
            after = json.dumps(record, indent=1)
            if after != before:
                file.write_text(after, encoding="utf-8")

    @staticmethod
    def _alive(entry: dict | None) -> memory.Process | None:
        """The program of an entry while it runs. Another program that has its number now is not it."""
        process = memory.running(entry["pid"]) if entry else None
        return process if process is not None and process.began == entry["began"] else None

    def status(self) -> list[Row]:
        with self._record() as record:
            watched = self._alive(record["watcher"]) is not None
            return [self._row(p, record["programs"].get(p.name), watched) for p in self.programs]

    def _row(self, program: Program, entry: dict | None, watched: bool) -> Row:
        row = {"name": program.name, "title": program.title, "address": program.address}
        if entry is None:
            return Row(**row, state="stopped")
        row["crashes"] = len(_recent(entry))
        process = self._alive(entry)
        if process is None:
            again = watched and not entry.get("stopping")
            state = "given up" if entry.get("gave_up") else "starting again" if again else "stopped"
            return Row(**row, state=state)
        return Row(
            **row,
            state="stopping" if entry.get("stopping") else "running",
            pid=process.pid,
            since=entry["since"],
            memory_mb=round(process.rss / 1_000_000),
        )

    def watcher(self) -> int | None:
        """The watcher's number while it runs."""
        with self._record() as record:
            process = self._alive(record["watcher"])
        return process.pid if process else None

    # Starting

    def start(self, names: Sequence[str] = ()) -> bool:
        """Starts what is not running yet, all of it or the named programs. Returns whether everything
        asked for is ready."""
        wanted = [p for p in self.programs if not names or p.name in names]
        self._finish_stopping([p.name for p in wanted])
        with self._record() as record:
            entries = record["programs"]
            missing = [p for p in wanted if self._alive(entries.get(p.name)) is None]
            for program in missing:
                port = urlsplit(program.address).port if program.address else None
                if port and answers(port):
                    raise Refused(
                        f"{program.title} cannot start: another program already uses port {port}. "
                        "Nothing was started."
                    )
            watched = self._alive(record["watcher"]) is not None
            for name in [n for n, e in entries.items() if not watched and self._alive(e) is None]:
                del entries[name]  # from before the computer was restarted, say: not asked for now
            quiet_until = {p.name: self._set_aside(p.name) for p in missing}
            for program in missing:
                entries[program.name] = self._launch(program) | {"crashes": []}
            if not watched:
                record["watcher"] = self._launch(self._watcher())
        return self._wait_until_ready(wanted, quiet_until)

    def _launch(self, program: Program) -> dict:
        """Starts a program and returns its entry."""
        self._stop_file(program.name).unlink(missing_ok=True)
        env = os.environ | program.env
        if program.stops_itself:
            env[STOP_FILE] = str(self._stop_file(program.name))
        with open(self._log(program.name), "ab") as log:
            process = subprocess.Popen(  # noqa: S603 - the programs given
                program.command,
                cwd=program.folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=_NO_WINDOW,
            )
        found = memory.running(process.pid)
        process.returncode = 0  # it runs on by itself: nobody here waits for its end
        return {
            "pid": process.pid,
            "began": found.began if found else 0.0,
            "since": time.time(),
            "program": asdict(program),
        }

    def _watcher(self) -> Program:
        exe, env = python()
        command = [exe, "-m", "app.core.programs", str(self.folder), str(self.look_seconds)]
        return Program("watcher", "Watcher", command, str(BACKEND), env, stops_itself=False)

    def _wait_until_ready(self, wanted: list[Program], quiet_until: dict[str, int]) -> bool:
        """quiet_until: how long the log of each program started now was before."""
        waiting = {p.name: p for p in wanted}
        all_ready = True
        end_at = time.monotonic() + self.ready_seconds
        while waiting:
            rows = {row.name: row for row in self.status()}
            for name, program in list(waiting.items()):
                row, new = rows[name], name in quiet_until
                if row.state in ("stopped", "given up") or (new and (row.crashes or row.pid is None)):
                    self.say(f"{program.title:<16} ended by itself. The end of {self._log(name)}:")
                    self.say(self._last_words(name))
                    all_ready = False
                elif row.pid is not None and self._is_ready(program, quiet_until.get(name, -1)):
                    self.say(f"{program.title:<16} {'started' if new else 'already running'}")
                elif time.monotonic() > end_at:
                    self.say(f"{program.title:<16} is not ready yet; see {self._log(name)}")
                    all_ready = False
                else:
                    continue
                del waiting[name]
            if waiting:
                time.sleep(0.1)
        return all_ready

    def _is_ready(self, program: Program, quiet_until: int) -> bool:
        if program.address:
            return answers(urlsplit(program.address).port or 80, program.ready)
        return _size(self._log(program.name)) > quiet_until

    # Stopping

    def stop(self, names: Sequence[str] = ()) -> bool:
        """Asks programs to end, all of them or the named ones, and ends those that do not. Returns
        whether they have ended."""
        with self._record() as record:
            asked = [name for name in record["programs"] if not names or name in names]
            for name in asked:
                record["programs"][name]["stopping"] = True  # so the watcher leaves it alone
        return self._finish_stopping(asked)

    def _finish_stopping(self, names: Sequence[str]) -> bool:
        with self._record() as record:
            stopping = {n: e for n, e in record["programs"].items() if n in names and e.get("stopping")}
        end_at = time.monotonic() + self.stop_seconds
        asked = []
        for name, entry in stopping.items():
            process = self._alive(entry)
            if process and entry["program"]["stops_itself"]:
                self._stop_file(name).touch()
                asked.append(entry)
            elif process:
                end(process.pid)
        for entry in asked:
            while self._alive(entry) and time.monotonic() < end_at:
                time.sleep(0.05)
            if process := self._alive(entry):
                end(process.pid)
        with self._record() as record:
            for name, entry in stopping.items():
                self._stop_file(name).unlink(missing_ok=True)
                if self._alive(entry) is None:
                    record["programs"].pop(name, None)
            return not any(name in record["programs"] for name in stopping)

    # Watching

    def watch(self) -> None:
        """Starts again what ended by itself, until nothing is left to watch."""
        while True:
            with self._record() as record:
                if not record["programs"]:
                    record["watcher"] = None
                    return
                for name, entry in record["programs"].items():
                    if entry.get("stopping") or entry.get("gave_up") or self._alive(entry):
                        continue
                    entry["crashes"] = [*_recent(entry), time.time()]
                    if len(entry["crashes"]) > MAX_CRASHES:
                        entry["gave_up"] = True
                        _note(f"{name} keeps ending by itself: it is not started again")
                    else:
                        entry |= self._launch(Program(**entry["program"]))
                        _note(f"{name} ended by itself and was started again")
            memory.lend()
            time.sleep(self.look_seconds)

    # Files

    def _log(self, name: str) -> Path:
        return self.folder / f"{name}.log"

    def _stop_file(self, name: str) -> Path:
        return self.folder / f"{name}.stop"

    def _set_aside(self, name: str) -> int:
        """Sets a long log aside. Returns how long the log is now."""
        if _size(self._log(name)) > LOG_BYTES:
            self._log(name).replace(self.folder / f"{name}.old.log")
        return _size(self._log(name))

    def _last_words(self, name: str, lines: int = 8) -> str:
        words = self._log(name).read_text(encoding="utf-8", errors="replace").rstrip().split("\n")
        return "\n".join(f"    {line}" for line in words[-lines:])


@contextmanager
def _locked(file: Path, seconds: float = 20) -> Iterator[None]:
    """Holds the file's lock. Windows gives it back when the program ends, however it ends."""
    import msvcrt

    end_at = time.monotonic() + seconds
    with open(file, "a+b") as lock:
        while True:
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > end_at:
                    raise
                time.sleep(0.02)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _recent(entry: dict) -> list[float]:
    return [moment for moment in entry.get("crashes", []) if moment > time.time() - CRASH_SECONDS]


def _size(file: Path) -> int:
    return file.stat().st_size if file.exists() else 0


def _note(line: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}", flush=True)


if __name__ == "__main__":  # the watcher
    Programs(Path(sys.argv[1]), look_seconds=float(sys.argv[2])).watch()
