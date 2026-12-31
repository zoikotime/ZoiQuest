"""How the background workers share one computer: both work while memory allows, otherwise they take
turns of equal length, and none waits for long (app.core.turns). Time is simulated, so hours pass in a
moment; the last tests use the test database."""

import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import psutil
import pytest
from sqlalchemy import select

from app.core import memory
from app.core.turns import DatabaseBoard, Turns, Worker
from app.db.session import _factory
from app.models import WorkerTurn

MINUTE = 60


class Computer:
    """A computer with simulated time and memory, shared by the workers of a test."""

    def __init__(self, memory_mb: int = 10_000) -> None:
        self.moment = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
        self.memory_mb = memory_mb
        self.rows: dict[str, Worker] = {}
        self.workers: list[Turns] = []
        self.crashed: list[Turns] = []

    def now(self) -> datetime:
        return self.moment

    def free_mb(self) -> int:
        return self.memory_mb - sum(r.uses_mb for r in self.rows.values())

    @contextmanager
    def open(self, worker: str):
        others = [r for name, r in self.rows.items() if name != worker]
        yield others, lambda row: self.rows.__setitem__(worker, row)

    def remove(self, worker: str) -> None:
        self.rows.pop(worker, None)

    def worker(self, module: str, turn_seconds: int = 300) -> Turns:
        turns = Turns(
            self,
            module,
            f"{module}-worker",
            turn_seconds=turn_seconds,
            reserve_mb=0,
            free_mb=self.free_mb,
            # A working one holds what its job needs; the others have lent their memory.
            uses_mb=lambda: turns.me.needs_mb if turns.me.state == "working" else 0,
            now=self.now,
        )
        self.workers.append(turns)
        return turns

    def pass_time(self, seconds: float) -> None:
        """Every worker that has not crashed reports every 10 seconds, as the real ones do."""
        end = self.moment + timedelta(seconds=seconds)
        while self.moment < end:
            self.moment = min(self.moment + timedelta(seconds=10), end)
            for worker in self.workers:
                if worker.me.worker in self.rows and worker not in self.crashed:
                    worker.beat()


@pytest.fixture
def computer() -> Computer:
    return Computer(memory_mb=1000)


# Together, or in turns ---------------------------------------------------------------------------


def test_a_worker_alone_starts_whatever_its_job_needs(computer):
    website = computer.worker("website")
    assert website.ask("crawl", 5000) is True
    assert computer.rows["website-worker"].state == "working"


def test_both_work_at_the_same_time_when_the_memory_allows(computer):
    website, search = computer.worker("website"), computer.worker("search")
    assert website.ask("crawl", 600) and search.ask("import", 400)
    computer.pass_time(20 * MINUTE)
    assert website.hand_over() is False  # nobody waits, so nobody stops


def test_the_second_waits_when_the_memory_does_not_allow_both_and_starts_when_the_first_is_done(computer):
    website, search = computer.worker("website"), computer.worker("search")
    assert website.ask("crawl", 700)
    assert search.ask("import", 400) is False
    waiting = computer.rows["search-worker"]
    assert (waiting.state, waiting.job, waiting.needs_mb) == ("waiting", "import", 400)
    computer.pass_time(30)
    assert search.ask("import", 400) is False
    assert computer.rows["search-worker"].since == waiting.since  # it has waited since the first time
    website.rest()
    assert search.ask("import", 400) is True


def test_a_worker_whose_job_waits_asks_again_sooner_than_an_idle_one_looks_for_work(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.rest()
    assert website.pause() == 5  # a new job wakes it at once
    assert search.ask("import", 700) is True
    assert website.ask("crawl", 700) is False
    assert website.pause() == 2


def test_neither_module_is_ever_first_by_its_name(computer):
    for first, second in (("website", "search"), ("search", "website")):
        a, b = computer.worker(first), computer.worker(second)
        assert a.ask("job", 700) is True and b.ask("job", 700) is False
        a.rest()
        assert b.ask("job", 700) is True and a.ask("job", 700) is False
        b.rest()


def test_a_turn_lasts_five_minutes_and_then_the_one_that_waits_goes_first(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.ask("crawl", 700)
    computer.pass_time(10)
    search.ask("import", 700)
    computer.pass_time(289)
    assert website.hand_over() is False
    computer.pass_time(1)
    assert website.hand_over() is True
    assert computer.rows["website-worker"].state == "waiting"
    # The crawl asks again first, but the import has waited longer.
    assert website.ask("crawl", 700) is False
    assert search.ask("import", 700) is True
    assert website.ask("crawl", 700) is False


def test_a_crawl_that_worked_alone_for_long_hands_over_as_soon_as_another_job_waits(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.ask("crawl", 700)
    computer.pass_time(40 * MINUTE)
    assert website.hand_over() is False
    search.ask("import", 700)
    computer.pass_time(2)
    assert website.hand_over() is True


def test_a_turn_covers_several_short_jobs_but_not_more_than_its_length(computer):
    website, search = computer.worker("website"), computer.worker("search")
    search.ask("import", 700)
    website.ask("crawl", 700)
    for _ in range(2):
        computer.pass_time(120)
        assert search.ask("import", 700) is True  # 2 and 4 minutes into its turn
        assert website.ask("crawl", 700) is False
    computer.pass_time(120)
    assert search.ask("import", 700) is False
    assert website.ask("crawl", 700) is True


def test_a_job_that_needs_little_memory_holds_nobody_back(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.ask("crawl", 900)
    assert search.ask("import", 400) is False
    website.needs(60)  # the crawl only checks links now, and has lent its memory
    assert search.ask("import", 1500) is True
    # The crawl's last step needs memory again: it takes its turn like any other job.
    assert website.ask("checks", 400) is False


def test_a_worker_that_is_gone_blocks_nobody(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.ask("crawl", 700)
    assert search.ask("import", 700) is False
    computer.crashed.append(website)
    computer.pass_time(59)
    assert search.ask("import", 700) is False
    computer.pass_time(2)  # the crawl's worker has not been seen for a minute: it crashed
    assert search.ask("import", 700) is True


def test_a_working_worker_that_reports_in_is_not_taken_for_gone(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.ask("crawl", 700)
    for _ in range(20):
        computer.pass_time(10)
        assert search.ask("import", 700) is False


def test_a_stopped_worker_leaves_at_once(computer):
    website, search = computer.worker("website"), computer.worker("search")
    website.ask("crawl", 700)
    assert search.ask("import", 700) is False
    website.leave()
    assert search.ask("import", 700) is True


# Equal shares over time --------------------------------------------------------------------------


def contest(computer: Computer, plans: dict[str, tuple[float, float]], seconds: int, turn_seconds=300):
    """Lets modules compete for one computer. plans: for each module, the seconds between two moments at
    which its work can wait, and when its work begins; there is always more. A worker that waits asks
    every 2 seconds. Returns each module's working time and its longest wait."""
    turns = {m: computer.worker(m, turn_seconds) for m in plans}
    start = computer.moment
    worked = dict.fromkeys(plans, 0.0)
    longest = dict.fromkeys(plans, 0.0)
    waiting_since: dict[str, datetime] = {}
    next_at = {m: start + timedelta(seconds=begin) for m, (_, begin) in plans.items()}
    running: set[str] = set()
    while (computer.moment - start).total_seconds() < seconds:
        module = min(next_at, key=lambda m: next_at[m])
        computer.moment = max(computer.moment, next_at[module])
        piece = plans[module][0]
        for m in running:
            turns[m].beat()
        if module in running and turns[module].hand_over():
            running.discard(module)
            waiting_since[module] = computer.moment
        if module in running or turns[module].ask("job", 700):
            if module in waiting_since:
                waited = (computer.moment - waiting_since.pop(module)).total_seconds()
                longest[module] = max(longest[module], waited)
            running.add(module)
            worked[module] += piece
            next_at[module] = computer.moment + timedelta(seconds=piece)
        else:
            waiting_since.setdefault(module, computer.moment)
            next_at[module] = computer.moment + timedelta(seconds=2)
    return worked, longest


@pytest.mark.parametrize("search_job", [5, 45, 100, 120])
def test_two_modules_with_endless_work_each_get_half_the_time(computer, search_job):
    """Pages of a crawl come every 2 seconds; a Search job cannot stop before its end."""
    worked, longest = contest(computer, {"website": (2, 0), "search": (search_job, 60)}, 4 * 3600)
    share = worked["website"] / sum(worked.values())
    assert 0.45 <= share <= 0.55, worked
    assert max(longest.values()) <= 8 * MINUTE, longest


def test_a_late_start_is_not_made_up_for(computer):
    """The Search worker joins after an hour: it gets half of the time from then on, not all of it."""
    worked, longest = contest(computer, {"website": (2, 0), "search": (100, 3600)}, 3 * 3600)
    assert 0.45 <= worked["search"] / 7200 <= 0.55, worked
    assert longest["website"] <= 8 * MINUTE


def test_three_modules_share_equally_and_none_starves(computer):
    """A later part of ZoiQuest joins with a name of its own; nothing else changes."""
    plans = {"website": (2, 0), "search": (100, 10), "backlinks": (30, 20)}
    worked, longest = contest(computer, plans, 6 * 3600)
    for module in plans:
        assert 0.28 <= worked[module] / sum(worked.values()) <= 0.39, worked
    assert max(longest.values()) <= 16 * MINUTE  # two others take their turns first


@pytest.mark.parametrize("busy", ["website", "search"])
def test_twenty_waiting_jobs_of_one_module_do_not_hold_one_job_of_the_other_back(computer, busy):
    other = "search" if busy == "website" else "website"
    piece = 2 if busy == "website" else 120
    a, b = computer.worker(busy), computer.worker(other)
    assert a.ask("job", 700)
    computer.pass_time(1)
    asked, jobs_left = computer.moment, 20
    while not b.ask("job", 700):
        # The busy module works through its jobs, one after another, 3 minutes each.
        computer.pass_time(piece)
        if a.me.state == "working" and a.hand_over():
            continue
        jobs_left -= 1 if (computer.moment - asked).total_seconds() % 180 < piece else 0
        a.ask("job", 700)
        assert (computer.moment - asked).total_seconds() <= 8 * MINUTE
    assert jobs_left > 0


# In the database ----------------------------------------------------------------------------------


def database_turns(module: str, computer: str = "test-computer", free: int = 500, **options) -> Turns:
    return Turns(
        DatabaseBoard(_factory(), computer),
        module,
        f"{computer}:{module}",
        turn_seconds=options.pop("turn_seconds", 300),
        reserve_mb=0,
        free_mb=lambda: free,
        uses_mb=lambda: 0,
        **options,
    )


@pytest.fixture
def board(db):
    db.query(WorkerTurn).delete()
    db.commit()
    yield db
    db.query(WorkerTurn).delete()
    db.commit()


def test_workers_see_each_other_through_the_database(board):
    website, search = database_turns("website"), database_turns("search")
    assert website.ask("crawl", 700) is True and search.ask("import", 400) is False
    rows = {r.module: r for r in board.scalars(select(WorkerTurn))}
    assert (rows["website"].state, rows["website"].job, rows["website"].needs_mb) == ("working", "crawl", 700)
    assert (rows["search"].state, rows["search"].job, rows["search"].needs_mb) == ("waiting", "import", 400)
    assert rows["website"].computer == "test-computer" and rows["website"].worker == "test-computer:website"
    website.leave()
    board.expire_all()
    assert [r.module for r in board.scalars(select(WorkerTurn))] == ["search"]
    assert search.ask("import", 400) is True


def test_workers_on_another_computer_do_not_matter(board):
    assert database_turns("website", "computer-a").ask("crawl", 700) is True
    assert database_turns("search", "computer-b").ask("import", 700) is True


def test_only_one_of_two_that_ask_at_the_same_moment_starts(board):
    for _ in range(15):
        a, b = database_turns("website"), database_turns("search")
        barrier, answers = threading.Barrier(2), {}

        def ask(turns: Turns, barrier=barrier, answers=answers) -> None:
            barrier.wait()
            answers[turns.me.module] = turns.ask("job", 700)

        threads = [threading.Thread(target=ask, args=(t,)) for t in (a, b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(answers.values()) == [False, True]
        a.leave()
        b.leave()


def test_the_row_of_a_crashed_worker_is_removed(board):
    website, search = database_turns("website"), database_turns("search")
    website.ask("crawl", 700)
    long_ago = datetime.now(UTC) - timedelta(minutes=5)
    board.execute(WorkerTurn.__table__.update().values(seen_at=long_ago))
    board.commit()
    assert search.ask("import", 700) is True
    assert [r.module for r in board.scalars(select(WorkerTurn))] == ["search"]
    # It was only slow: its next report brings the whole row back.
    website.beat()
    assert {r.module: r.state for r in board.scalars(select(WorkerTurn))} == {
        "search": "working",
        "website": "working",
    }


def test_an_idle_worker_writes_only_now_and_then(board, monkeypatch):
    website = database_turns("website")
    website.rest()
    first = board.scalar(select(WorkerTurn.seen_at))
    website.rest()
    board.rollback()
    assert board.scalar(select(WorkerTurn.seen_at)) == first


# Between two jobs ----------------------------------------------------------------------------------


class Doorbell:
    """Rings, or does not, while a worker waits, and sees how much memory it holds meanwhile."""

    def __init__(self, rings: bool) -> None:
        self.rings = rings

    def wait(self, seconds: float) -> bool:
        self.seconds, self.held = seconds, memory.rss_bytes()
        return self.rings


@pytest.fixture
def leftover():
    """What a finished job has left in memory: 64 MB."""
    return bytearray(b"zoiquest" * 8_000_000)


def test_a_worker_keeps_its_memory_when_the_next_job_follows_at_once(computer, leftover):
    """The steps of one import do. Fetching everything back for each would only cost processor time."""
    search = computer.worker("search")
    search.rest()
    before = memory.rss_bytes()
    search.wait(Doorbell(rings=True))
    assert before - memory.rss_bytes() < 10_000_000


def test_a_worker_gives_its_memory_back_once_no_job_has_come_for_a_while(computer, leftover):
    search, bell = computer.worker("search"), Doorbell(rings=False)
    search.rest()
    before = memory.rss_bytes()
    search.wait(bell)
    assert bell.seconds == 5 and before - bell.held < 10_000_000
    assert before - memory.rss_bytes() > 50_000_000


def test_a_worker_that_waits_for_its_turn_gives_its_memory_back_at_once(computer, leftover):
    """The other one needs it now."""
    website, search, bell = computer.worker("website"), computer.worker("search"), Doorbell(rings=False)
    assert website.ask("crawl", 700) and not search.ask("import", 400)
    before = memory.rss_bytes()
    search.wait(bell)
    assert bell.seconds == 2 and before - bell.held > 50_000_000


def test_a_worker_can_be_told_how_often_to_look_for_work(computer):
    search, bell = computer.worker("search"), Doorbell(rings=True)
    search.wait(bell, 60)
    assert bell.seconds == 60


# Memory --------------------------------------------------------------------------------------------


def test_the_computer_says_how_much_memory_is_free():
    free = memory.available_bytes()
    assert free is not None and 1_000_000 < free < 10**13


def test_lending_gives_memory_back_and_loses_nothing():
    data = bytearray(b"zoiquest" * 8_000_000)  # 64 MB
    before = memory.rss_bytes()
    assert memory.lend() is True
    after = memory.rss_bytes()
    assert before - after > 50_000_000
    assert data.count(b"zoiquest") == 8_000_000


def _brought_back(process: memory.Process) -> int:
    """How many pages of memory Windows has brought back to a program so far."""
    return psutil.Process(process.pid).memory_info().num_page_faults


def test_what_a_resting_program_uses_again_and_again_stays_with_it():
    """Giving that back as well would only cost the processor time to bring it back each time."""
    program = (
        "import time; much, little = bytearray(b'z' * 80_000_000), bytearray(6_000_000)\n"
        "print('ready', flush=True)\n"
        "while True: little[::4096] = bytes(len(little[::4096])); time.sleep(0.01)"
    )
    child = subprocess.Popen([sys.executable, "-c", program], stdout=subprocess.PIPE)  # noqa: S603
    try:
        child.stdout.readline()
        (it,) = [p for p in memory.child_processes() if p.rss > 80_000_000]
        assert memory.lend([it]) is True
        time.sleep(0.5)
        assert 6_000_000 < memory.running(it.pid).rss < 20_000_000
        brought_back = _brought_back(it)
        assert memory.lend([it]) is True
        time.sleep(0.5)
        assert _brought_back(it) - brought_back < 500  # its 6 MB would be 1,500 pages
    finally:
        child.kill()
        child.wait()
        child.stdout.close()
