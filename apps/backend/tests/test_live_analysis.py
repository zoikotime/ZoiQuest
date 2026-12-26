"""Live results while a crawl runs (app.checks.live): preliminary checks and analysis of the pages read
so far, replaced by the final results, which do not depend on them. Synthetic data: the local test
website only."""

import time
import uuid

import pytest
from sqlalchemy import select

from app.analysis import service as analysis_service
from app.analysis.engine import analyse
from app.checks import live as live_module
from app.checks import runs
from app.checks.content_text import BlockCache
from app.checks.context import load
from app.checks.engine import RULES, evaluate
from app.checks.live import IN_PROGRESS, LiveAnalysis
from app.crawling.service import claim_next
from app.db.session import _factory
from app.models import Crawl, CrawlAnalysis, PageSnapshot, TechnicalCheckRun, TechnicalFinding
from app.worker import run_once
from tests.test_crawls import H, Sleeps, client, make_runner, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

OUTSIDER = {"X-ZoiQuest-Test-User": "outsider@zoiquest.test"}


def _base(org, crawl_id) -> str:
    return f"/v1/orgs/{org.id}/crawls/{crawl_id}"


def _findings(db, crawl_id) -> set:
    db.expire_all()
    rows = db.execute(
        select(
            TechnicalFinding.rule_id,
            TechnicalFinding.fingerprint,
            TechnicalFinding.kind,
            TechnicalFinding.severity,
            TechnicalFinding.url,
            TechnicalFinding.evidence,
        ).where(TechnicalFinding.crawl_id == crawl_id)
    ).all()
    return {(r.rule_id, r.fingerprint, r.kind, r.severity, r.url, repr(r.evidence)) for r in rows}


def _runs(db, crawl_id) -> list[TechnicalCheckRun]:
    db.expire_all()
    return list(db.scalars(select(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == crawl_id)))


def _stored_pages(db, crawl_id) -> int:
    db.expire_all()
    return len(db.scalars(select(PageSnapshot.id).where(PageSnapshot.crawl_id == crawl_id)).all())


def _crawl_with_updates(client, org, site, settings, db, every: int = 4):
    """Runs a crawl through the worker with live updates made between its requests, in this thread
    (the worker's own live thread is off), and what the API showed after each update."""
    crawl = start(client, org, site, delayMs=2000)  # the recorded sleep returns at once
    crawl_id = uuid.UUID(crawl["id"])
    live = LiveAnalysis(_factory(), crawl_id)
    seen: list[dict] = []

    def during(calls: int) -> None:
        if calls % every or not live.update():
            return
        base = _base(org, crawl_id)
        seen.append(
            {
                "pages": _stored_pages(db, crawl_id),
                "crawl": client.get(base, headers=H).json(),
                "checks": client.get(f"{base}/checks", headers=H).json(),
                "findings": client.get(f"{base}/checks/findings", headers=H).json(),
                "analysis": client.get(f"{base}/analysis", headers=H).json(),
                "score": client.get(f"{base}/checks/score", headers=H).json(),
                "recommendations": client.get(f"{base}/recommendations", headers=H).json(),
                "patterns": client.get(f"{base}/checks/patterns", headers=H).json(),
                "resolutions": client.get(f"{base}/checks/resolutions", headers=H),
                "changes": client.get(
                    f"/v1/orgs/{org.id}/sites/{site.id}/checks/changes",
                    params={"target": str(crawl_id)},
                    headers=H,
                ),
            }
        )

    runner = make_runner(settings, sleep=Sleeps(on_sleep=during), live_analysis_enabled=False)
    assert run_once(runner)
    return crawl_id, live, seen


def test_preliminary_results_while_the_crawl_runs_then_the_final_results(client, setup, settings, db):
    org, site = setup
    crawl_id, live, seen = _crawl_with_updates(client, org, site, settings, db)
    assert len(seen) >= 2 and live.updates == len(seen)
    for number, view in enumerate(seen, start=1):
        assert view["crawl"]["status"] == "running"
        assert view["crawl"]["live"]["sequence"] == number
        assert view["crawl"]["live"]["pagesIncluded"] == view["pages"]  # every stored page, no more
        checks = view["checks"]
        assert checks["state"] == "preliminary" and checks["run"]["status"] == "preliminary"
        assert checks["run"]["live"]["sequence"] == number
        assert checks["run"]["coverage"]["state"] == "partial"
        assert checks["run"]["coverage"]["reason"] == IN_PROGRESS
        assert checks["run"]["compared"]["method"] is None  # never compared while it runs
        assert len(checks["rules"]) == len(RULES)
        # Rules across the whole site cannot be complete before the crawl ends.
        site_wide = [r for r in checks["rules"] if r["siteWide"]]
        assert site_wide and all(r["state"] != "passed" for r in site_wide)
        assert view["findings"]["preliminary"] is True
        assert all(f["change"] is None for f in view["findings"]["items"])
        assert view["analysis"]["state"] == "preliminary"
        assert view["analysis"]["live"]["sequence"] == number and view["analysis"]["data"]
        assert (view["score"]["state"], view["score"]["withheldReason"]) == ("withheld", "preliminary")
        assert view["recommendations"]["preliminary"] is True
        assert view["patterns"]["preliminary"] is True
        for compared in (view["changes"], view["resolutions"]):  # nothing is compared before the end
            assert compared.status_code == 409
            assert compared.json()["error"]["code"] == "checks_not_available"
    assert seen[-1]["pages"] > seen[0]["pages"]

    # The final results replace the preliminary ones.
    final = client.get(f"{_base(org, crawl_id)}/checks", headers=H).json()
    assert final["state"] == "completed" and final["run"]["live"] is None
    assert client.get(_base(org, crawl_id), headers=H).json()["live"] is None
    assert [r.status for r in _runs(db, crawl_id)] == ["completed"]
    assert db.get(CrawlAnalysis, crawl_id).status == "completed"
    # An update after the crawl has ended stores nothing.
    with pytest.raises(live_module._Stopped):
        live.update()
    assert [r.status for r in _runs(db, crawl_id)] == ["completed"]


def test_updates_are_computed_from_the_stored_state_alone(client, setup, settings, db):
    """Two updates of the same state give the same findings: nothing is merged or repeated."""
    org, site = setup
    crawl = start(client, org, site, delayMs=2000)
    crawl_id = uuid.UUID(crawl["id"])
    live = LiveAnalysis(_factory(), crawl_id)
    pairs: list[tuple[set, set]] = []

    def during(calls: int) -> None:
        if calls % 5 == 0 and live.update():
            first = _findings(db, crawl_id)
            assert live.update()  # the same state again
            pairs.append((first, _findings(db, crawl_id)))

    assert run_once(make_runner(settings, sleep=Sleeps(on_sleep=during), live_analysis_enabled=False))
    assert pairs
    for first, again in pairs:
        assert first == again
        fingerprints = [f[1] for f in first]
        assert len(fingerprints) == len(set(fingerprints))


def test_final_results_do_not_depend_on_the_live_updates(client, setup, settings, db):
    org, site = setup
    crawl_id, live, _ = _crawl_with_updates(client, org, site, settings, db, every=3)
    assert live.cache.hits + live.cache.misses > 0 and len(live.cache) > 0
    # With the text the live updates read, as the worker runs them, then without it.
    with _factory()() as session:
        runs.run_checks(session, crawl_id, blocks_cache=live.cache)
    with_cache = _findings(db, crawl_id)
    hits = live.cache.hits
    with _factory()() as session:
        runs.run_checks(session, crawl_id)
    assert _findings(db, crawl_id) == with_cache and with_cache
    assert live.cache.hits == hits  # the second run did not use it
    with _factory()() as session:
        cached = analysis_service.analyse_crawl(session, crawl_id, blocks_cache=live.cache).data
    with _factory()() as session:
        assert analysis_service.analyse_crawl(session, crawl_id).data == cached


def test_a_full_text_cache_keeps_what_it_holds():
    # Every run over a crawl reads its pages in the same order: a cache that evicted its oldest
    # entries would miss on every page once the crawl's text is larger than the cache.
    cache = BlockCache(max_chars=30)
    pages = [((f"{n:064x}", None), [str(n) * 10]) for n in range(5)]  # 10 characters each
    for _ in range(2):
        for key, blocks in pages:
            if cache.get(key) is None:
                cache.put(key, blocks, ["key"])
    assert (len(cache), cache.chars) == (3, 30)
    assert (cache.hits, cache.misses) == (3, 7)  # the second pass finds the first three pages
    assert cache.get(pages[0][0]) == ([str(0) * 10], ["key"])


def test_rule_by_rule_evaluation_with_the_cache_matches_a_plain_evaluation(client, setup, settings, db):
    """The live thread evaluates rule by rule, with a text cache; the result is the same."""
    org, site = setup
    crawl = start(client, org, site)
    assert run_once(make_runner(settings, live_analysis_enabled=False))
    with _factory()() as session:
        crawl_row = session.get(Crawl, uuid.UUID(crawl["id"]))
        plain = evaluate(load(session, crawl_row))
        cache = BlockCache()
        for _ in range(2):  # cold, then warm
            context = load(session, crawl_row)
            context.blocks_cache = cache
            by_rule = [ev for rule_id, rule in RULES.items() for ev in evaluate(context, {rule_id: rule})]
            assert [(e.rule.id, [f.fingerprint for f in e.findings], e.passed) for e in by_rule] == [
                (e.rule.id, [f.fingerprint for f in e.findings], e.passed) for e in plain
            ]
        assert cache.hits > 0
        context = load(session, crawl_row)
        context.blocks_cache = cache
        cached_analysis = analyse(context)
        assert analyse(load(session, crawl_row)) == cached_analysis


def test_an_update_summarises_each_main_text_once_for_the_rules_and_the_analysis(
    client, setup, settings, db, monkeypatch
):
    """A live update evaluates the rules, then analyses, on one context: the analysis uses the main
    texts the rules read, and is the same as an analysis on a fresh context."""
    from app.checks import content_text

    org, site = setup
    crawl = start(client, org, site)
    assert run_once(make_runner(settings, live_analysis_enabled=False))
    calls: list[int] = []
    summarize = content_text.summarize
    monkeypatch.setattr(content_text, "summarize", lambda *a, **k: calls.append(1) or summarize(*a, **k))
    with _factory()() as session:
        crawl_row = session.get(Crawl, uuid.UUID(crawl["id"]))
        fresh = analyse(load(session, crawl_row))
        pages = len(calls)
        assert pages > 0
        context = load(session, crawl_row)
        evaluate(context)
        assert len(calls) == 2 * pages  # the rules read each page's main text once
        assert analyse(context) == fresh
        assert len(calls) == 2 * pages  # and the analysis did not read them again


def test_a_late_or_older_update_never_replaces_a_newer_or_final_result(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site, delayMs=2000)
    crawl_id = uuid.UUID(crawl["id"])
    live = LiveAnalysis(_factory(), crawl_id)
    late: dict = {}

    def during(calls: int) -> None:
        if late or calls < 8 or not live.update():
            return
        with _factory()() as session:
            context = load(session, session.get(Crawl, crawl_id))
            context.coverage, context.coverage_reason = "partial", IN_PROGRESS
            late.update(context=context, evaluations=evaluate(context), data=analyse(context))
            session.rollback()
        # Computed from an earlier state than the stored update: not stored.
        older = {"asOf": "2000-01-01T00:00:00.000000+00:00", "pagesIncluded": 1, "addressesKnown": 1}
        with _factory()() as session:
            context, evaluations = late["context"], late["evaluations"]
            assert runs.store_preliminary(session, crawl_id, context, evaluations, None, older) is None
            session.rollback()

    assert run_once(make_runner(settings, sleep=Sleeps(on_sleep=during), live_analysis_enabled=False))
    assert late
    final = _findings(db, crawl_id)
    later = {"asOf": "2999-01-01T00:00:00.000000+00:00", "pagesIncluded": 1, "addressesKnown": 1}
    with _factory()() as session:
        # The crawl has ended and has its final run: a late update is not stored.
        stored = runs.store_preliminary(session, crawl_id, late["context"], late["evaluations"], None, later)
        assert stored is None
        session.rollback()
    with _factory()() as session:
        crawl_row = session.get(Crawl, crawl_id)
        assert not analysis_service.store_preliminary(session, crawl_row, late["data"], 1, later)
        session.commit()
    assert [r.status for r in _runs(db, crawl_id)] == ["completed"] and _findings(db, crawl_id) == final
    db.expire_all()
    assert db.get(CrawlAnalysis, crawl_id).status == "completed"


def test_a_finished_crawl_with_only_preliminary_results_is_checked_and_analysed(
    client, setup, settings, db, monkeypatch
):
    """The worker stopped after the crawl ended but before its final results: they are still made,
    and a failed final check replaces the preliminary run with a failed one."""
    org, site = setup
    crawl = start(client, org, site, delayMs=2000)
    crawl_id = uuid.UUID(crawl["id"])
    live = LiveAnalysis(_factory(), crawl_id)
    runner = make_runner(settings, sleep=Sleeps(on_sleep=lambda calls: calls % 6 == 0 and live.update()))
    with runner.sessions() as session:
        assert claim_next(session, runner.worker_id, runner.settings) == crawl_id
    assert runner.run(crawl_id) == "completed"  # without the worker's final results
    assert live.updates and [r.status for r in _runs(db, crawl_id)] == ["preliminary"]
    checks = client.get(f"{_base(org, crawl_id)}/checks", headers=H).json()
    assert checks["state"] == "preliminary"  # shown, but marked, until the final run
    with _factory()() as session:
        assert crawl_id in runs.pending(session, limit=10)
        assert crawl_id in analysis_service.pending(session, limit=10)

    def broken(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(runs, "evaluate", broken)
    with _factory()() as session:
        assert runs.run_checks(session, crawl_id).status == "failed"
    [run] = _runs(db, crawl_id)
    assert run.status == "failed" and _findings(db, crawl_id) == set()
    with _factory()() as session:
        assert crawl_id not in runs.pending(session, limit=10)  # not retried automatically
    monkeypatch.undo()
    with _factory()() as session:
        assert analysis_service.analyse_crawl(session, crawl_id).status == "completed"
        assert crawl_id not in analysis_service.pending(session, limit=10)


def test_the_worker_thread_updates_while_the_crawl_runs(client, setup, settings, db, monkeypatch):
    made: list[LiveAnalysis] = []

    class Recorded(LiveAnalysis):
        def start(self):
            made.append(self)
            return super().start()

    monkeypatch.setattr("app.worker.LiveAnalysis", Recorded)
    org, site = setup
    crawl = start(client, org, site, delayMs=250)
    runner = make_runner(settings, sleep=time.sleep, live_analysis_min_interval_seconds=0.5)
    assert run_once(runner)
    [live] = made
    assert live.updates >= 1 and live.failures == 0
    assert not live._thread.is_alive()
    assert runner.on_page_stored is None
    crawl_id = uuid.UUID(crawl["id"])
    assert [r.status for r in _runs(db, crawl_id)] == ["completed"]
    assert db.get(CrawlAnalysis, crawl_id).status == "completed"
    # The final run read the pages' text from the live updates' cache.
    assert live.cache.hits > 0


def test_a_cancelled_crawl_gets_final_results_for_the_pages_it_read(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site, delayMs=2000)
    crawl_id = uuid.UUID(crawl["id"])
    live = LiveAnalysis(_factory(), crawl_id)

    def during(calls: int) -> None:
        if calls == 9:
            assert live.update()
            response = client.post(f"{_base(org, crawl_id)}/cancel", headers=H)
            assert response.json()["status"] == "cancelling"

    assert run_once(make_runner(settings, sleep=Sleeps(on_sleep=during), live_analysis_enabled=False))
    assert client.get(_base(org, crawl_id), headers=H).json()["status"] == "cancelled"
    assert [r.status for r in _runs(db, crawl_id)] == ["completed"]
    checks = client.get(f"{_base(org, crawl_id)}/checks", headers=H).json()
    assert checks["state"] == "completed" and checks["run"]["coverage"]["reason"] == "cancelled"


def test_failed_updates_stop_after_a_few_and_leave_the_crawl_alone(client, setup, settings, db, monkeypatch):
    org, site = setup
    crawl = start(client, org, site, delayMs=250)
    attempts: list[int] = []

    def broken(self):
        attempts.append(1)
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(LiveAnalysis, "update", broken)
    runner = make_runner(settings, sleep=time.sleep, live_analysis_min_interval_seconds=0.5)
    assert run_once(runner)
    assert 1 <= len(attempts) <= live_module.MAX_FAILURES
    crawl_id = uuid.UUID(crawl["id"])
    assert client.get(_base(org, crawl_id), headers=H).json()["status"] == "completed"
    assert [r.status for r in _runs(db, crawl_id)] == ["completed"]


def test_live_results_belong_to_their_organization(client, setup, settings, db):
    org, site = setup
    crawl_id, _, seen = _crawl_with_updates(client, org, site, settings, db)
    assert seen
    base = _base(org, crawl_id)
    for path in ("", "/checks", "/checks/patterns", "/recommendations", "/analysis"):
        assert client.get(base + path, headers=OUTSIDER).status_code in (403, 404)
