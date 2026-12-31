"""The website worker and the other workers of its computer: a crawl waits between two pages while another
worker has its turn, then goes on where it was, with the same results; and it gives back the memory it
does not use. Local test website only, and all content is synthetic test data."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update

from app import worker
from app.core import memory
from app.core.turns import DatabaseBoard, Turns
from app.crawling import sharing
from app.crawling.runner import CrawlRunner
from app.db.session import _factory
from app.fetching.fetcher import SafeFetcher
from app.models import Crawl, CrawlUrl, SearchRun, TechnicalCheckRun, TechnicalFinding, WorkerTurn
from app.search import worker as search_worker
from tests.support.workers import heard, listening, until, worker_program
from tests.test_crawls import FakeTime, H, Sleeps, client, make_runner, setup, start
from tests.test_search_worker import waiting_sync

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

MB = 1_000_000


class Time:
    """The clock of the workers' turns: every look at it is two seconds later."""

    def __init__(self) -> None:
        self.moment = datetime.now(UTC)

    def __call__(self) -> datetime:
        self.moment += timedelta(seconds=2)
        return self.moment


class Neighbour:
    """The Search worker, on the same computer: asks for its turn with a job of its own."""

    def __init__(self, turns: Turns, needs_mb: int = 400) -> None:
        self.turns = turns
        self.needs_mb = needs_mb

    def ask(self) -> bool:
        return self.turns.ask("import", self.needs_mb)

    def done(self) -> None:
        self.turns.rest()


@pytest.fixture
def board(db):
    db.execute(text("DELETE FROM worker_turns"))
    db.commit()
    yield DatabaseBoard(_factory(), "test")
    db.rollback()
    db.execute(text("DELETE FROM worker_turns"))
    db.commit()


@pytest.fixture
def turns_of(board):
    """Turns on a computer with memory for one large job at a time. A turn is over at once."""
    clock = Time()

    def make(module: str, name: str, turn_seconds: float = 0) -> Turns:
        turns = Turns(
            board,
            module,
            name,
            turn_seconds=turn_seconds,
            reserve_mb=0,
            free_mb=lambda: 0,
            uses_mb=lambda: turns.me.needs_mb if turns.me.state == "working" else 0,
            limit_mb=500,
            now=clock,
        )
        return turns

    return make


@pytest.fixture
def neighbour(turns_of) -> Neighbour:
    return Neighbour(turns_of("search", "search-worker"))


def crawl_view(client, org, crawl_id) -> dict:
    return client.get(f"/v1/orgs/{org.id}/crawls/{crawl_id}", headers=H).json()


def findings(db, crawl_id) -> list:
    """A crawl's findings with their evidence, except when each page was fetched."""
    rows = db.scalars(select(TechnicalFinding).where(TechnicalFinding.crawl_id == uuid.UUID(crawl_id)))
    return sorted(
        repr((r.rule_id, r.fingerprint, r.kind, r.severity, r.url, {**r.evidence, "fetchedAt": None}))
        for r in rows
    )


def crawl_with(settings, turns_of, sleep, name="test-worker", **overrides) -> tuple[CrawlRunner, Turns]:
    return make_runner(settings, sleep=sleep, worker=name, **overrides), turns_of("website", name)


# Its queue -----------------------------------------------------------------------------------------


def test_an_idle_worker_rests_and_does_the_clean_up(settings, db, turns_of, monkeypatch):
    cleaned = []
    monkeypatch.setattr(worker, "clean_up", cleaned.append)
    runner, turns = crawl_with(settings, turns_of, Sleeps())
    assert worker.work(runner, turns) is False
    row = db.scalar(select(WorkerTurn))
    assert (row.module, row.state, row.job, row.needs_mb) == ("website", "idle", None, 0)
    assert cleaned == [runner]


def test_a_new_or_resumed_crawl_wakes_the_worker(client, setup, db):
    org, site = setup
    with listening("website") as bell:
        crawl = start(client, org, site)
        assert heard(bell)
        db.execute(update(Crawl).values(status="paused", pause_reason="time_limit", paused_at=func.now()))
        db.commit()
        resumed = client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/resume", headers=H)
        assert resumed.json()["status"] == "queued"
        assert heard(bell)


def test_the_program_begins_a_new_crawl_at_once(client, setup, db, board, tmp_path):
    org, site = setup
    with worker_program("app.worker", tmp_path):
        crawl = start(client, org, site)
        until(lambda: crawl_view(client, org, crawl["id"])["status"] != "queued")


def test_the_worker_asks_for_its_turn_before_it_takes_a_crawl(
    client, setup, settings, db, turns_of, neighbour
):
    org, site = setup
    crawl = start(client, org, site)
    assert crawl_view(client, org, crawl["id"])["waiting"] == {"waitingFor": "worker", "busyModules": []}
    assert neighbour.ask()
    runner, turns = crawl_with(settings, turns_of, Sleeps())
    assert worker.work(runner, turns) is False  # no room next to the import
    view = crawl_view(client, org, crawl["id"])
    assert view["status"] == "queued" and view["startedAt"] is None
    assert view["waiting"] == {"waitingFor": "memory", "busyModules": ["search"]}
    neighbour.done()
    assert worker.work(runner, turns) is True
    view = crawl_view(client, org, crawl["id"])
    assert view["status"] == "completed" and view["waiting"] is None


def test_a_crawl_starts_next_to_another_job_when_there_is_room_for_both(
    client, setup, settings, db, board, neighbour
):
    org, site = setup
    crawl = start(client, org, site, maxPages=10)
    neighbour.turns.limit_mb = None
    neighbour.turns.free_mb = lambda: 5000
    assert neighbour.ask()
    runner = make_runner(settings)
    turns = Turns(
        board,
        "website",
        "test-worker",
        turn_seconds=300,
        reserve_mb=150,
        free_mb=lambda: 1500,
        uses_mb=lambda: 50,
    )
    assert worker.work(runner, turns) is True
    assert crawl_view(client, org, crawl["id"])["status"] == "completed"


def test_the_checks_of_an_earlier_crawl_ask_for_a_turn_too(client, setup, settings, db, turns_of, neighbour):
    org, site = setup
    crawl = start(client, org, site)
    runner, turns = crawl_with(settings, turns_of, Sleeps())
    assert worker.run_once(runner)
    db.execute(text("DELETE FROM technical_check_runs"))
    db.commit()
    assert neighbour.ask()
    assert worker.work(runner, turns) is False
    row = db.scalar(select(WorkerTurn).where(WorkerTurn.module == "website"))
    assert (row.state, row.job) == ("waiting", "analysis")
    neighbour.done()
    assert worker.work(runner, turns) is True
    db.expire_all()
    assert db.scalar(select(TechnicalCheckRun.status)) == "completed"
    assert crawl["id"]


def test_search_jobs_are_left_to_the_search_worker(client, setup, settings, db, turns_of):
    org, _ = setup
    run = waiting_sync(db, org)
    runner, turns = crawl_with(settings, turns_of, Sleeps())
    assert worker.work(runner, turns) is False
    assert db.scalar(select(SearchRun.status).where(SearchRun.id == run)) == "queued"


def test_a_failure_outside_a_crawl_does_not_end_the_worker(settings, turns_of, monkeypatch, caplog):
    def broken(*args):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(worker, "next_due", broken)
    runner, turns = crawl_with(settings, turns_of, Sleeps())
    assert worker.work(runner, turns) is False
    assert "synthetic failure" in caplog.text


def test_a_larger_crawl_is_expected_to_need_more_memory(settings):
    assert 200 < sharing.own_mb(100) < sharing.own_mb(1000) <= 500 == sharing.own_mb(100_000)
    small = Crawl(max_pages=100, render_mode=None)
    off = settings.model_copy(update={"render_mode": "off"})
    auto = settings.model_copy(update={"render_mode": "auto"})
    assert sharing.crawl_mb(small, off) == sharing.own_mb(100)
    assert sharing.crawl_mb(small, auto) == sharing.own_mb(100) + sharing.BROWSER_MB
    # A crawl that began without rendering goes on without it.
    begun = Crawl(max_pages=100, render_mode="off", started_at=datetime.now(UTC))
    assert sharing.crawl_mb(begun, auto) == sharing.own_mb(100)


# Waiting between two pages ---------------------------------------------------------------------------


class Turn:
    """Drives a crawl that has to wait once: the other worker asks for its turn while the crawl reads,
    works for a few looks at the clock, and is done. look is called at each of the crawl's waits."""

    def __init__(self, neighbour: Neighbour, waits: int = 3, look=lambda n: None) -> None:
        self.neighbour = neighbour
        self.waits = waits
        self.look = look
        self.waited = 0
        self.state = "alone"  # the neighbour: alone, asked, working, done

    def __call__(self, seconds: float) -> None:
        if self.state == "alone":
            assert self.neighbour.ask() is False  # the crawl reads its pages
            self.state = "asked"
        elif self.state == "asked" and seconds == sharing.ASK_SECONDS:
            assert self.neighbour.ask() is True  # the crawl has handed over
            self.state = "working"
        if self.state == "working":
            self.neighbour.turns.beat()
            self.waited += 1
            self.look(self.waited)
            if self.waited >= self.waits:
                self.neighbour.done()
                self.state = "done"


def test_a_crawl_waits_between_two_pages_and_goes_on_where_it_was(
    client, setup, settings, db, shop, turns_of, neighbour
):
    org, site = setup
    alone = start(client, org, site, delayMs=1000)
    assert worker.run_once(make_runner(settings, crawl_conditional_requests=False))
    expected = findings(db, alone["id"])
    requests = list(shop.state.requests)
    pages = crawl_view(client, org, alone["id"])["progress"]
    shop.state.requests.clear()

    seen: list[tuple] = []

    def look(number: int) -> None:
        view = crawl_view(client, org, crawl["id"])
        seen.append((view["status"], view["waiting"]["waitingFor"], view["waiting"]["busyModules"]))
        counts.append(len(shop.state.requests))

    counts: list[int] = []
    driver = Turn(neighbour, look=look)
    crawl = start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, driver, crawl_conditional_requests=False)
    assert worker.work(runner, turns) is True
    assert driver.state == "done" and seen == [("running", "memory", ["search"])] * 3
    assert len(set(counts)) == 1 and 0 < counts[0] < len(requests)  # it asked for nothing meanwhile
    view = crawl_view(client, org, crawl["id"])
    assert view["status"] == "completed" and view["progress"] == pages
    assert shop.state.requests == requests  # the same addresses, once each, in the same order
    assert findings(db, crawl["id"]) == expected and len(expected) > 20


def test_the_time_a_crawl_waits_is_not_time_spent_crawling(client, setup, settings, db, turns_of, neighbour):
    """Its time limit counts the time it works."""
    org, site = setup
    time = FakeTime()
    driver = Turn(neighbour, waits=50)

    def sleep(seconds: float) -> None:
        time.sleep(seconds)
        driver(seconds)

    crawl = start(client, org, site, delayMs=1000)
    runner = make_runner(settings, sleep=sleep, clock=time.clock)
    assert worker.work(runner, turns_of("website", "test-worker")) is True
    assert driver.waited == 50
    view = crawl_view(client, org, crawl["id"])
    worked = sum(time.sleeps) - 50 * sharing.ASK_SECONDS
    assert view["status"] == "completed" and view["activeSeconds"] == pytest.approx(worked, abs=2.1)
    assert runner.clock == time.clock


def test_a_waiting_crawl_keeps_its_lease(client, setup, settings, db, turns_of, neighbour):
    org, site = setup
    left: list[timedelta] = []

    def look(number: int) -> None:
        with _factory()() as session:
            crawl_row = session.get(Crawl, uuid.UUID(crawl["id"]))
            left.append(crawl_row.lease_expires_at - datetime.now(UTC))
            # As if the time had passed: only the waiting crawl itself can move it on again.
            crawl_row.lease_expires_at = datetime.now(UTC) + timedelta(seconds=5)
            session.commit()

    driver = Turn(neighbour, waits=4, look=look)
    crawl = start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, driver)
    assert worker.work(runner, turns) is True
    assert len(left) == 4 and all(seconds > timedelta(seconds=150) for seconds in left[1:])


def test_a_crawl_can_be_cancelled_while_it_waits(client, setup, settings, db, shop, turns_of, neighbour):
    org, site = setup
    at_cancel: list[int] = []

    def look(number: int) -> None:
        if number == 2:
            response = client.post(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/cancel", headers=H)
            assert response.json()["status"] == "cancelling"
            at_cancel.append(len(shop.state.requests))

    driver = Turn(neighbour, waits=8, look=look)
    crawl = start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, driver)
    assert worker.work(runner, turns) is True
    assert [len(shop.state.requests)] == at_cancel  # nothing more was asked for
    view = crawl_view(client, org, crawl["id"])
    assert view["status"] == "cancelled" and view["progress"]["pagesStored"] >= 1
    # The pages it had read are analysed, once it is this worker's turn again.
    db.expire_all()
    run = db.scalar(select(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == uuid.UUID(crawl["id"])))
    assert run.status == "completed" and driver.state == "done"


def test_a_crawl_taken_over_while_it_waits_is_left_alone(
    client, setup, settings, db, shop, turns_of, neighbour
):
    org, site = setup
    requests: list[int] = []

    def look(number: int) -> None:
        if number == 2:
            with _factory()() as session:
                session.execute(
                    update(Crawl)
                    .where(Crawl.id == uuid.UUID(crawl["id"]))
                    .values(lease_owner="another-worker")
                )
                session.commit()
            requests.append(len(shop.state.requests))

    crawl = start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, Turn(neighbour, waits=6, look=look))
    assert worker.work(runner, turns) is True
    assert [len(shop.state.requests)] == requests
    db.expire_all()
    row = db.get(Crawl, uuid.UUID(crawl["id"]))
    assert (row.status, row.lease_owner) == ("running", "another-worker")


def test_a_worker_stopped_while_its_crawl_waits_hands_it_back(
    client, setup, settings, db, shop, turns_of, neighbour
):
    org, site = setup

    def look(number: int) -> None:
        if number == 2:
            raise KeyboardInterrupt

    crawl = start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, Turn(neighbour, waits=6, look=look))
    with pytest.raises(KeyboardInterrupt):
        worker.work(runner, turns)
    worker.release(runner)
    turns.leave()
    neighbour.done()
    read = list(shop.state.requests)
    view = crawl_view(client, org, crawl["id"])
    assert view["status"] == "running" and view["waiting"]["waitingFor"] == "worker"
    # The next worker goes on with the addresses that are left.
    following, turns = crawl_with(settings, turns_of, Sleeps(), name="next-worker")
    assert worker.work(following, turns) is True
    assert crawl_view(client, org, crawl["id"])["status"] == "completed"
    again = shop.state.requests[len(read) :]
    pages = [r for r in again if r != "/robots.txt" and "sitemap" not in r]
    assert not set(pages) & {r for r in read if r != "/robots.txt" and "sitemap" not in r}


def test_a_failure_of_the_turns_does_not_fail_the_crawl(
    client, setup, settings, db, turns_of, monkeypatch, caplog
):
    org, site = setup
    crawl = start(client, org, site)
    runner, turns = crawl_with(settings, turns_of, Sleeps())
    monkeypatch.setattr(turns, "hand_over", lambda: 1 / 0)
    assert worker.work(runner, turns) is True
    assert crawl_view(client, org, crawl["id"])["status"] == "completed"
    assert "ZeroDivisionError" in caplog.text


def test_the_final_analysis_waits_for_its_turn(client, setup, settings, db, turns_of, neighbour, monkeypatch):
    """The other worker started a job while this one only checked links; the analysis comes after it."""
    org, site = setup
    crawl = start(client, org, site)
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        if seconds == sharing.ASK_SECONDS:
            waits.append(seconds)
            view = crawl_view(client, org, crawl["id"])
            assert view["status"] == "completed" and view["waiting"]["waitingFor"] == "memory"
            assert view["waiting"]["busyModules"] == ["search"]
            if len(waits) == 3:
                neighbour.done()

    runner, turns = crawl_with(settings, turns_of, sleep)
    run = CrawlRunner.run

    def run_with_links(self, crawl_id):
        status = run(self, crawl_id)
        turns.needs(sharing.LINKS_MB)  # as while it checks links, when others may start
        assert neighbour.ask()
        return status

    monkeypatch.setattr(CrawlRunner, "run", run_with_links)
    assert worker.work(runner, turns) is True
    assert len(waits) == 3
    db.expire_all()
    assert db.scalar(select(TechnicalCheckRun.status)) == "completed"
    assert crawl_view(client, org, crawl["id"])["waiting"] is None


# Memory it does not use ------------------------------------------------------------------------------


class Children:
    """The browser's processes as the computer reports them."""

    def __init__(self) -> None:
        self.cpu: dict[int, float] = {}

    def __call__(self) -> list[memory.Process]:
        return [memory.Process(pid, 100 * MB, cpu, began=0.0) for pid, cpu in self.cpu.items()]


@pytest.fixture
def shared(client, setup, settings, db, turns_of, monkeypatch):
    """A crawl under way, and what it lends: "own" memory or the browser's processes."""
    org, site = setup
    start(client, org, site, maxPages=100)
    children, lent = Children(), []
    monkeypatch.setattr(memory, "child_processes", children)
    monkeypatch.setattr(
        memory, "lend", lambda processes=None: lent.append(processes and [p.pid for p in processes] or "own")
    )
    runner = make_runner(settings, render_mode="auto")
    turns = turns_of("website", "test-worker", turn_seconds=300)
    turns.limit_mb = 5000
    with _factory()() as session:
        crawl = session.scalar(select(Crawl))
        crawl.status, crawl.lease_owner, crawl.phase = "running", "test-worker", "crawling"
        session.commit()
    share = sharing.SharedCrawl(runner, turns, crawl.id, pages=100, browser=True)
    assert turns.ask("crawl", share.needs)
    return share, children, lent


def test_the_browsers_memory_is_lent_while_it_is_not_used(shared):
    share, children, lent = shared
    full, own = sharing.own_mb(100) + sharing.BROWSER_MB, sharing.own_mb(100)
    share.look()
    assert share.turns.me.needs_mb == full and not lent  # no page yet: the browser is still to come
    children.cpu = {1: 1.0, 2: 3.0}
    share.page_stored()
    share.look()
    children.cpu = {1: 1.0, 2: 6.0}  # still at work
    share.look()
    assert share.turns.me.needs_mb == full and not lent
    children.cpu = {1: 1.05, 2: 6.05}  # a tenth of a second since the last look: not used
    share.look()
    assert not lent  # it may only be between two pages
    share.look()
    assert lent == [[1, 2]] and share.turns.me.needs_mb == own
    share.look()
    assert lent == [[1, 2], [1, 2]]  # what came back meanwhile goes again
    children.cpu = {1: 1.05, 2: 8.0}  # a page needs it
    share.look()
    assert len(lent) == 2 and share.turns.me.needs_mb == full


def test_a_crawl_that_never_started_a_browser_needs_no_memory_for_one(shared):
    share, _, lent = shared
    share.page_stored()
    share.look()
    share.look()
    assert share.turns.me.needs_mb == sharing.own_mb(100) and not lent


def test_a_crawl_that_checks_links_needs_next_to_nothing(shared, db):
    share, _, lent = shared
    db.execute(update(Crawl).values(phase="verifying"))
    db.commit()
    share.look()
    assert lent == ["own"] and share.turns.me.needs_mb == sharing.LINKS_MB <= 100
    row = db.scalar(select(WorkerTurn).where(WorkerTurn.module == "website"))
    assert (row.state, row.needs_mb) == ("working", sharing.LINKS_MB)


def test_what_checking_links_needs_all_the_time_stays_with_the_worker(shared, db, monkeypatch):
    """Giving it back every few seconds and fetching it again would only cost processor time."""
    share, _, lent = shared
    db.execute(update(Crawl).values(phase="verifying"))
    db.commit()
    for holds, times in ((300, 1), (sharing.LINKS_MB, 1), (40, 1), (90, 2)):
        monkeypatch.setattr(memory, "rss_bytes", lambda mb=holds: mb * MB)
        share.look()
        assert lent == ["own"] * times


def test_a_waiting_crawl_lends_its_own_memory_and_the_browsers(
    client, setup, settings, turns_of, neighbour, monkeypatch
):
    org, site = setup
    children, lent = Children(), []
    children.cpu = {7: 1.0}
    monkeypatch.setattr(memory, "child_processes", children)
    monkeypatch.setattr(
        memory, "lend", lambda processes=None: lent.append(processes and [p.pid for p in processes] or "own")
    )
    start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, Turn(neighbour, waits=3))
    assert worker.work(runner, turns) is True
    assert lent.count([7]) >= 3 and "own" in lent


def test_the_worker_asks_nobody_when_it_is_used_on_its_own(client, setup, settings, db, board):
    """As the measurements and most tests use it."""
    org, site = setup
    start(client, org, site)
    assert worker.run_once(CrawlRunner(settings, SafeFetcher(settings), _factory(), "alone", sleep=Sleeps()))
    assert db.scalar(select(WorkerTurn)) is None
    assert db.scalar(select(CrawlUrl).where(CrawlUrl.status == "queued")) is None


# A part of ZoiQuest that does not exist yet -----------------------------------------------------------


class Trial:
    """One as small as it can be: a queue of its own and a worker of its own."""

    def __init__(self, turns: Turns, jobs: int) -> None:
        self.turns = turns
        self.queue = list(range(jobs))
        self.done: list[int] = []

    def work(self) -> bool:
        if not self.queue:
            self.turns.rest()
            return False
        if not self.turns.ask("trial", 400):
            return False
        self.done.append(self.queue.pop(0))
        return True


def test_a_third_part_joins_without_the_other_two_knowing_it(client, setup, settings, db, turns_of):
    """Three workers with memory for one: each gets its turns, and the crawl's result is the same."""
    org, site = setup
    alone = start(client, org, site, delayMs=1000)
    assert worker.run_once(make_runner(settings, crawl_conditional_requests=False))
    expected = findings(db, alone["id"])

    sync = waiting_sync(db, org)
    trial = Trial(turns_of("trial", "trial-worker"), jobs=2)
    search = turns_of("search", "search-worker")
    order: list[str] = []

    def others(seconds: float) -> None:
        """What the other two programs do while the crawl pauses or waits."""
        if trial.work():
            order.append("trial")
        if search_worker.work(_factory(), "search-worker", search):
            order.append("search")

    crawl = start(client, org, site, delayMs=1000)
    runner, turns = crawl_with(settings, turns_of, others, crawl_conditional_requests=False)
    assert worker.work(runner, turns) is True
    assert trial.done == [0, 1] and sorted(order) == ["search", "trial", "trial"]
    assert db.scalar(select(SearchRun.status).where(SearchRun.id == sync)) != "queued"
    assert crawl_view(client, org, crawl["id"])["status"] == "completed"
    assert findings(db, crawl["id"]) == expected
