"""What the background workers share: small tasks that repeat while a job runs, and a clean stop. With the
standard library only, because the programs' watcher uses it too (app.core.programs)."""

import logging
import os
import signal
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("zoiquest.background")

STOP_FILE = "ZQ_STOP_FILE"  # set by whoever starts the program (app.services), to be able to stop it


class Every:
    """Calls functions every few seconds, in a thread of its own, until the job in its with block ends.
    A function that fails is logged and called again the next time."""

    def __init__(self, seconds: float, *tasks: Callable[[], object]) -> None:
        self.seconds = seconds
        self.tasks = tasks
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="every", daemon=True)

    def __enter__(self) -> "Every":
        self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._done.set()
        self._thread.join(timeout=30)

    def _loop(self) -> None:
        while not self._done.wait(self.seconds):
            for task in self.tasks:
                try:
                    task()
                except Exception:
                    log.exception("A repeated task failed; it is tried again")


def stop_when_asked(file: Path | None = None, every: float = 1.0) -> None:
    """Ends this program as Ctrl+C does when the file appears, so that it can hand its job back.
    Windows has no other clean way to stop a program that has no window. Without a file, nothing is
    watched."""
    if file is None:
        name = os.environ.get(STOP_FILE)
        if not name:
            return
        file = Path(name)
    file.unlink(missing_ok=True)  # meant for a worker before this one

    def watch() -> None:
        while not file.exists():
            time.sleep(every)
        file.unlink(missing_ok=True)
        log.info("Asked to stop")
        signal.raise_signal(signal.SIGINT)

    threading.Thread(target=watch, name="stop", daemon=True).start()
