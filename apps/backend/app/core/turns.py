"""How the background workers of one computer share its memory.

Each part of ZoiQuest has a worker of its own (app.worker for websites, app.search.worker for Search),
with its own queue. They are equals: which part a worker belongs to never matters here.

Before a job starts, its worker asks (Turns.ask) with the memory the job needs at most:

- When nothing else is running, it starts.
- When there is room for it next to the jobs that run, it starts, and they work at the same time. Room
  is the memory that is free now, less a reserve and less what the running jobs may still come to need.
- Otherwise it waits, and the workers take turns. A turn lasts at least worker_turn_seconds, over as
  many jobs as fit in it. When it is used up and another worker waits, the running one hands over at
  its next safe point (Turns.hand_over): a crawl between two pages, Search between two jobs. The one
  that has waited longest goes next.

A job that cannot stop at once makes a turn longer. So the time each worker worked while another waited
is counted (served_seconds), and a worker that got less keeps its turn until it has had as much. One
that begins starts from the others' count: time in which it had nothing to do is not made up for.

Every worker has one row in worker_turns, written under a lock for its computer, and renews it while it
works. A worker not seen for GONE_SECONDS has crashed: it is ignored and its row removed. A worker that
waits, rests or only checks links has given its memory back (app.core.memory.lend) and holds nobody
back. The table has no customer data; the jobs themselves are in their modules' queues.

A new part of ZoiQuest joins by asking under its own name, with its own worker and its own queue.
"""

import dataclasses
import logging
import socket
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import Select, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.core import memory
from app.core.bell import Bell
from app.core.config import Settings
from app.models import WorkerTurn

log = logging.getLogger("zoiquest.turns")

MB = 1_000_000
LIGHT_MB = 100  # a job that needs no more holds nobody back
GONE_SECONDS = 60
REST_SECONDS = 20  # an idle worker says so this often
LOOK_SECONDS = 1  # how often a turn that is used up looks for others
ASK_SECONDS = 2.0  # how often a job that waits asks for its turn again
IDLE_SECONDS = 5.0  # how often an idle worker looks for work; a new job wakes it at once (app.core.bell)
_LOCK = 1_734_501  # this table's advisory lock; its second half is the computer


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Worker:
    """A worker as its row says."""

    worker: str
    module: str
    state: str = "idle"  # idle, waiting or working
    job: str | None = None
    needs_mb: int = 0
    uses_mb: int = 0
    since: datetime = field(default_factory=_utc_now)  # in this state
    turn_started_at: datetime | None = None
    served_seconds: float = 0.0
    seen_at: datetime = field(default_factory=_utc_now)


Save = Callable[[Worker], None]


class Board(Protocol):
    """Where the workers of one computer see each other."""

    def open(self, worker: str) -> AbstractContextManager[tuple[list[Worker], Save]]:
        """The other workers' rows, and a way to save one's own. Only one worker at a time has it."""

    def remove(self, worker: str) -> None: ...


# The rules ----------------------------------------------------------------------------------------


def alive(others: Iterable[Worker], moment: datetime) -> list[Worker]:
    limit = timedelta(seconds=GONE_SECONDS)
    return [o for o in others if abs(moment - o.seen_at) <= limit]


def _served(me: Worker, waiting: list[Worker], moment: datetime) -> float:
    """The time this worker has worked while another waited, this turn included."""
    if not waiting or me.turn_started_at is None:
        return me.served_seconds
    began = max(me.turn_started_at, min(o.since for o in waiting))
    return me.served_seconds + max((moment - began).total_seconds(), 0.0)


def turn_over(me: Worker, others: list[Worker], moment: datetime, turn_seconds: float) -> bool:
    """Whether others go first now. A worker without a turn has none to keep."""
    if me.turn_started_at is None:
        return True
    waiting = [o for o in others if o.state == "waiting"]
    if not waiting or (moment - me.turn_started_at).total_seconds() < turn_seconds:
        return False
    served = _served(me, waiting, moment)
    return any(o.served_seconds <= served for o in waiting)


def may_start(
    me: Worker, needs_mb: int, others: list[Worker], moment: datetime, turn_seconds: float, room_mb: float
) -> bool:
    """Whether a job that needs needs_mb may start. room_mb: free memory, less the reserve."""
    working = [o for o in others if o.state == "working"]
    since = me.since if me.state == "waiting" else moment
    ahead = [o for o in others if o.state == "waiting" and o.since < since]
    if not turn_over(me, others, moment, turn_seconds):
        ahead = []
    if not ahead and not any(o.needs_mb > LIGHT_MB for o in working):
        return True
    promised = sum(max(o.needs_mb - o.uses_mb, 0) for o in working) + sum(o.needs_mb for o in ahead)
    return room_mb - promised >= needs_mb - me.uses_mb


# A worker's side ----------------------------------------------------------------------------------


class Turns:
    """One worker's part in sharing the computer. Its methods may be called from several threads."""

    def __init__(
        self,
        board: Board,
        module: str,
        worker: str,
        *,
        turn_seconds: float,
        reserve_mb: float,
        free_mb: Callable[[], float],
        uses_mb: Callable[[], float],
        limit_mb: float | None = None,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.board = board
        self.turn_seconds = turn_seconds
        self.reserve_mb = reserve_mb
        self.free_mb = free_mb
        self.uses_mb = uses_mb
        self.limit_mb = limit_mb
        self.now = now
        self.me = Worker(worker, module, since=now(), seen_at=now())
        self._written = False
        self._looked_at: datetime | None = None
        self._lock = threading.RLock()

    def ask(self, job: str, needs_mb: int) -> bool:
        """Whether the job may start now. When it may not, this worker is on record as waiting; it gives
        its memory back and asks again a little later."""
        with self._lock, self.board.open(self.me.worker) as (rows, save):
            moment = self.now()
            others = alive(rows, moment)
            me = dataclasses.replace(self.me, job=job, uses_mb=self._uses())
            if me.state == "idle":
                counts = [o.served_seconds for o in others if o.state != "idle"]
                me = dataclasses.replace(me, served_seconds=min(counts, default=0.0))
            starts = may_start(me, needs_mb, others, moment, self.turn_seconds, self._room(me, others))
            if starts and me.state != "working":
                me = dataclasses.replace(me, state="working", since=moment, turn_started_at=moment)
            elif not starts:
                me = self._waiting(me, others, moment)
            self._save(save, dataclasses.replace(me, needs_mb=needs_mb), moment)
            return starts

    def hand_over(self) -> bool:
        """At a safe point of a running job: whether it has to wait now, because its turn is used up and
        another worker waits. It is then on record as waiting and continues once ask says so."""
        moment, me = self.now(), self.me
        if me.state != "working" or me.turn_started_at is None:
            return False
        if (moment - me.turn_started_at).total_seconds() < self.turn_seconds:
            return False
        if self._looked_at is not None and 0 <= (moment - self._looked_at).total_seconds() < LOOK_SECONDS:
            return False
        self._looked_at = moment
        with self._lock, self.board.open(me.worker) as (rows, save):
            others = alive(rows, moment)
            if not turn_over(self.me, others, moment, self.turn_seconds):
                return False
            # What the job holds now shows what it needs, whatever was expected.
            uses = self._uses()
            me = dataclasses.replace(self.me, needs_mb=max(self.me.needs_mb, uses), uses_mb=uses)
            self._save(save, self._waiting(me, others, moment), moment)
            return True

    def needs(self, needs_mb: int) -> None:
        """What the running job needs from now on."""
        with self._lock:
            if needs_mb != self.me.needs_mb:
                self._write(needs_mb=needs_mb)

    def beat(self) -> None:
        """Says that this worker is still there, and how much memory it holds."""
        self._write()

    def rest(self) -> None:
        """No job is due."""
        with self._lock:
            moment = self.now()
            idle = self.me.state == "idle"
            if self._written and idle and (moment - self.me.seen_at).total_seconds() < REST_SECONDS:
                return
            since = self.me.since if idle else moment
            self._write(state="idle", job=None, needs_mb=0, since=since, turn_started_at=None)

    def pause(self) -> float:
        """After how many seconds the worker looks for work again."""
        return ASK_SECONDS if self.me.state == "waiting" else IDLE_SECONDS

    def wait(self, bell: Bell, seconds: float | None = None) -> None:
        """Returns when the worker should look for work again: once the bell rings, or after so many seconds.

        While another worker has the turn, this one gives its memory back at once. Without a job it does so
        when none has come for that long: the steps of an import follow each other within moments, and each
        time a program gives its memory back, Windows spends up to half a second of processor time on it
        (measured), which the other workers could use."""
        seconds = seconds or self.pause()
        if self.me.state == "waiting":
            memory.lend()
            bell.wait(seconds)
        elif not bell.wait(seconds):
            memory.lend()

    def leave(self) -> None:
        """The worker stops."""
        with self._lock:
            self.board.remove(self.me.worker)
            self._written = False

    def _waiting(self, me: Worker, others: list[Worker], moment: datetime) -> Worker:
        if me.state == "waiting":
            return me
        served = _served(me, [o for o in others if o.state == "waiting"], moment)
        return dataclasses.replace(
            me, state="waiting", since=moment, turn_started_at=None, served_seconds=served
        )

    def _uses(self) -> int:
        return int(self.uses_mb() or 0)

    def _room(self, me: Worker, others: list[Worker]) -> float:
        if self.limit_mb is None:
            return self.free_mb() - self.reserve_mb
        return self.limit_mb - me.uses_mb - sum(o.uses_mb for o in others)

    def _write(self, **changes) -> None:
        with self._lock, self.board.open(self.me.worker) as (_, save):
            self._save(save, dataclasses.replace(self.me, uses_mb=self._uses(), **changes), self.now())

    def _save(self, save: Save, me: Worker, moment: datetime) -> None:
        me = dataclasses.replace(me, seen_at=moment)
        save(me)
        self.me, self._written = me, True


class DatabaseBoard:
    """The worker_turns table, for the workers of one computer."""

    def __init__(self, sessions: sessionmaker[Session], computer: str) -> None:
        self.sessions = sessions
        self.computer = computer[:100]

    @contextmanager
    def open(self, worker: str) -> Iterator[tuple[list[Worker], Save]]:
        with self.sessions() as session:
            session.execute(select(func.pg_advisory_xact_lock(_LOCK, func.hashtext(self.computer))))
            session.execute(
                delete(WorkerTurn).where(
                    WorkerTurn.computer == self.computer,
                    WorkerTurn.worker != worker,
                    WorkerTurn.seen_at < _utc_now() - timedelta(seconds=GONE_SECONDS),
                )
            )
            names = [f.name for f in dataclasses.fields(Worker)]
            rows = session.execute(
                select(*(getattr(WorkerTurn, name) for name in names)).where(
                    WorkerTurn.computer == self.computer, WorkerTurn.worker != worker
                )
            )
            others = [Worker(**row._mapping) for row in rows]

            def save(me: Worker) -> None:
                values = dataclasses.asdict(me) | {"computer": self.computer}
                session.execute(
                    insert(WorkerTurn)
                    .values(**values)
                    .on_conflict_do_update(index_elements=[WorkerTurn.worker], set_=values)
                )

            yield others, save
            session.commit()

    def remove(self, worker: str) -> None:
        with self.sessions() as session:
            session.execute(delete(WorkerTurn).where(WorkerTurn.worker == worker))
            session.commit()


def waits_for(session: Session, module: str) -> dict:
    """What a module's job that is due waits for, to show the people who wait for it:
    - "worker": none of the module's workers is running.
    - "memory": they wait until the jobs of other modules leave enough; whose is in busyModules.
    - "queue": a worker is there and takes it as soon as it has done the jobs before it."""
    states = session.scalars(_seen(WorkerTurn.state).where(WorkerTurn.module == module)).all()
    if not states:
        return {"waitingFor": "worker", "busyModules": []}
    if any(state != "waiting" for state in states):
        return {"waitingFor": "queue", "busyModules": []}
    return _memory(session)


def waits(session: Session, worker: str | None) -> dict | None:
    """The same for a job a worker has begun: what it waits for until its next turn, or None."""
    state = session.scalar(_seen(WorkerTurn.state).where(WorkerTurn.worker == worker))
    return _memory(session) if state == "waiting" else None


def _seen(column) -> Select:
    """Something about the workers that are running now."""
    return select(column).where(WorkerTurn.seen_at >= _utc_now() - timedelta(seconds=GONE_SECONDS))


def _memory(session: Session) -> dict:
    working = session.scalars(_seen(WorkerTurn.module).where(WorkerTurn.state == "working"))
    return {"waitingFor": "memory", "busyModules": sorted(set(working))}


def for_worker(
    settings: Settings,
    sessions: sessionmaker[Session],
    module: str,
    worker: str,
    uses_mb: Callable[[], float] | None = None,
) -> Turns:
    """The turns of a worker on this computer."""
    return Turns(
        DatabaseBoard(sessions, socket.gethostname()),
        module,
        worker[:80],
        turn_seconds=settings.worker_turn_seconds,
        reserve_mb=settings.worker_memory_reserve_mb,
        limit_mb=settings.worker_memory_total_mb,
        free_mb=lambda: (memory.available_bytes() or 0) / MB,
        uses_mb=uses_mb or (lambda: (memory.rss_bytes() or 0) / MB),
    )
