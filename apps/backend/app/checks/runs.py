"""Running the technical checks on a finished crawl, and storing the result.

A run reads the crawl's stored facts only; it never contacts the site. It is stored in one
transaction: its rule results and findings appear together or not at all, and they replace the
crawl's earlier run. While it runs, the crawl's row is held with FOR SHARE, so retention cannot
remove the crawl's pages halfway through, and an advisory lock keeps two runs of the same crawl
apart.

A crawl whose stored pages were removed by retention is not checked again: its existing run is
kept, because a new one could only report its pages as not checked.

A re-check that fails never removes a completed run: the run stays the crawl's result (shown as
outdated when its rule set is older) and the failure is noted on it (recheck_failed_*). The worker
does not retry a crawl whose run notes a failure with the current rule set; an admin can run it
again. A completed re-check replaces the run, and with it the note. A crawl with no completed run
records the failure as a failed run, as before.

Before checking, a crawl whose coverage was recorded under an older definition has it reviewed from
its retained records (app.crawling.review), and the checks use the reviewed coverage when the review
could recompute it.

Each run is compared with the site's previous completed crawl (see app.checks.changes): its
findings are marked new, persisting or changed, and the previous crawl's findings that are gone are
stored with why. A run stores the comparison made when it ran; checking an older crawl again does
not change the runs of the crawls after it.

While a crawl runs, its run may be preliminary (app.checks.live): the same rules over the pages read
so far, stored by store_preliminary. A preliminary run is never compared, never counts as a crawl's
result once the crawl has ended, and never replaces a completed or failed run; the crawl's final
run replaces it.
"""

import logging
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, exists, insert, select, text
from sqlalchemy.orm import Session

import app.checks.rules  # noqa: F401 - registers the rules
from app import audit
from app.checks.changes import Comparison, compare, load_previous
from app.checks.context import load
from app.checks.engine import RULESET_VERSION, SEVERITY_ORDER, Evaluation, evaluate, note_for
from app.crawling.review import needs_review, review_coverage
from app.models import (
    Crawl,
    TechnicalCheckRun,
    TechnicalFinding,
    TechnicalFindingResolution,
    TechnicalRuleResult,
)
from app.sites import opt_outs
from app.storage.content_store import ContentStore

log = logging.getLogger("zoiquest.checks")

FINISHED = ("completed", "cancelled", "failed")
CHECKS_LOCK_NAMESPACE = 0x5A52
FINDINGS_BATCH = 1000
PRELIMINARY = "preliminary"
NOT_COMPARED = Comparison(previous=None, changes={}, resolutions=[])


class ChecksRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class RunResult:
    run_id: int
    crawl_id: uuid.UUID
    status: str
    summary: dict


def now() -> datetime:
    return datetime.now(UTC)


def run_checks(
    session: Session,
    crawl_id: uuid.UUID,
    *,
    rules=None,
    store: ContentStore | None = None,
    blocks_cache=None,
) -> RunResult:
    """Checks one finished crawl and stores the result, replacing the crawl's earlier run.

    Raises ChecksRefused when the crawl does not exist, has not finished, had its pages removed,
    or is being checked by someone else. Any other error rolls back; a completed run of the crawl
    is then kept, with the failure noted on it, and otherwise the failure is recorded as a failed
    run. store is where the crawl's copy of robots.txt is read (the configured content store when
    None). blocks_cache (app.checks.content_text.BlockCache) holds pages' text already read, such as
    by the crawl's live results; their results do not depend on it.
    """
    started = now()
    _review_first(session, crawl_id)
    crawl = session.scalar(select(Crawl).where(Crawl.id == crawl_id).with_for_update(read=True))
    if crawl is None:
        raise ChecksRefused("not_found", "The crawl does not exist.")
    if crawl.status not in FINISHED:
        raise ChecksRefused("crawl_not_finished", "Only a finished crawl can be checked.")
    if crawl.pages_removed_at is not None:
        raise ChecksRefused(
            "pages_removed", "Retention removed this crawl's pages; its earlier check results are kept."
        )
    if crawl.mode == "public" and opt_outs.opted_out(session, crawl.host):
        raise ChecksRefused("opted_out", opt_outs.MESSAGE)
    if not _lock(session, crawl.id):
        raise ChecksRefused("busy", "This crawl is being checked already.")
    try:
        context = load(session, crawl)
        context.store = store
        context.blocks_cache = blocks_cache
        evaluations = evaluate(context, rules)
        comparison = compare(
            crawl, context, evaluations, load_previous(session, crawl, rules, store, RULESET_VERSION)
        )
        run_id, summary = _store(session, crawl, context, evaluations, comparison, started)
        session.commit()
    except Exception as exc:
        session.rollback()
        log.exception("Checks of crawl %s failed", crawl_id)
        return _record_failure(session, crawl_id, started, exc)
    log.info("Checked crawl %s: %s", crawl_id, summary["rules"])
    return RunResult(run_id, crawl_id, "completed", summary)


def _lock(session: Session, crawl_id: uuid.UUID) -> bool:
    """The crawl's checks lock, held until the transaction ends; False when another holds it."""
    return bool(
        session.scalar(
            text("SELECT pg_try_advisory_xact_lock(CAST(:namespace AS integer), hashtext(:crawl))"),
            {"namespace": CHECKS_LOCK_NAMESPACE, "crawl": str(crawl_id)},
        )
    )


def store_preliminary(
    session: Session, crawl_id: uuid.UUID, context, evaluations: list[Evaluation], started, live: dict
) -> int | None:
    """Stores a running crawl's preliminary run, in place of its previous one; the caller commits.
    Nothing is stored (None) when the crawl has ended, another run of it is being stored, a completed
    or failed run exists, or the stored preliminary run was computed from a later state of the crawl
    (live["asOf"]). live gains its sequence number: the stored one's plus one."""
    if not _lock(session, crawl_id):
        return None
    crawl = session.get(Crawl, crawl_id, populate_existing=True)
    if crawl is None or crawl.status in FINISHED:
        return None
    existing = session.scalar(select(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == crawl_id))
    if existing is not None:
        stored = (existing.summary or {}).get("live") or {}
        if existing.status != PRELIMINARY or stored.get("asOf", "") >= live["asOf"]:
            return None
        live["sequence"] = int(stored.get("sequence", 0)) + 1
    else:
        live["sequence"] = 1
    run_id, _ = _store(
        session, crawl, context, evaluations, NOT_COMPARED, started, status=PRELIMINARY, live=live
    )
    return run_id


def _review_first(session: Session, crawl_id: uuid.UUID) -> None:
    """Reviews the crawl's coverage in its own transaction when it was recorded under an older
    definition, so the checks read the reviewed coverage and a failed check does not undo it."""
    crawl = session.get(Crawl, crawl_id)
    needed = crawl is not None and needs_review(crawl)
    session.rollback()
    if not needed:
        return
    crawl = session.scalar(select(Crawl).where(Crawl.id == crawl_id).with_for_update())
    if crawl is not None:
        review_coverage(session, crawl)
    session.commit()


def _store(
    session: Session,
    crawl: Crawl,
    context,
    evaluations: list[Evaluation],
    comparison: Comparison,
    started,
    *,
    status: str = "completed",
    live: dict | None = None,
) -> tuple[int, dict]:
    summary = _summary(evaluations, context.coverage_complete)
    summary["changes"] = comparison.summary()
    summary["coverageBasis"] = context.coverage_basis
    if live is not None:
        summary["live"] = live
    previous = comparison.previous
    replaced = delete(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == crawl.id)
    if status == PRELIMINARY:  # only a preliminary run gives way to another
        replaced = replaced.where(TechnicalCheckRun.status == PRELIMINARY)
    session.execute(replaced)
    run_id = session.scalar(
        insert(TechnicalCheckRun)
        .values(
            organization_id=crawl.organization_id,
            mode=crawl.mode,
            site_id=crawl.site_id,
            crawl_id=crawl.id,
            ruleset_version=RULESET_VERSION,
            status=status,
            crawl_coverage=context.coverage,
            crawl_coverage_reason=context.coverage_reason,
            summary=summary,
            compared_crawl_id=previous.crawl_id if previous else None,
            comparison=previous.comparison if previous else None,
            started_at=started,
            finished_at=now(),
        )
        .returning(TechnicalCheckRun.id)
    )
    session.execute(
        insert(TechnicalRuleResult),
        [
            {
                "run_id": run_id,
                "organization_id": crawl.organization_id,
                "rule_id": ev.rule.id,
                "severity": ev.rule.severity,
                "site_wide": ev.rule.site_wide,
                "state": ev.state(context.coverage_complete),
                "subjects": ev.subjects,
                "passed": ev.passed,
                "errors": ev.errors,
                "warnings": ev.warnings,
                "not_checked": ev.not_checked,
                "not_applicable": ev.not_applicable,
                "findings": len(ev.findings),
                "not_checked_reasons": dict(ev.not_checked_reasons),
                "not_applicable_reasons": dict(ev.not_applicable_reasons),
                "note": note_for(ev.rule, context),
            }
            for ev in evaluations
        ],
    )
    rows = [
        {
            "run_id": run_id,
            "organization_id": crawl.organization_id,
            "mode": crawl.mode,
            "crawl_id": crawl.id,
            "rule_id": ev.rule.id,
            "severity": f.severity,
            "kind": f.kind,
            "subject": f.subject,
            "crawl_url_id": f.crawl_url_id,
            "url": f.url,
            "fingerprint": f.fingerprint,
            "evidence": f.evidence,
            **_change_columns(comparison, f.fingerprint),
        }
        for ev in evaluations
        for f in ev.findings
    ]
    for start in range(0, len(rows), FINDINGS_BATCH):
        session.execute(insert(TechnicalFinding), rows[start : start + FINDINGS_BATCH])
    gone = [
        {
            "run_id": run_id,
            "organization_id": crawl.organization_id,
            "mode": crawl.mode,
            "crawl_id": crawl.id,
            "previous_crawl_id": previous.crawl_id,
            "rule_id": r.earlier.rule_id,
            "severity": r.earlier.severity,
            "kind": r.earlier.kind,
            "subject": r.earlier.subject,
            "crawl_url_id": _address_id(context, r.earlier.url) if r.earlier.subject == "page" else None,
            "url": r.earlier.url,
            "fingerprint": r.earlier.fingerprint,
            "state": r.state,
            "reason": r.reason,
            "evidence": r.earlier.evidence,
            "first_seen_crawl_id": r.earlier.first_seen_crawl_id
            if r.earlier.first_seen_at is not None
            else previous.crawl_id,
            "first_seen_at": r.earlier.first_seen_at or previous.started_at,
        }
        for r in comparison.resolutions
    ]
    for start in range(0, len(gone), FINDINGS_BATCH):
        session.execute(insert(TechnicalFindingResolution), gone[start : start + FINDINGS_BATCH])
    return run_id, summary


def _change_columns(comparison: Comparison, fp: str) -> dict:
    """None in every column when nothing was compared: unknown, never new."""
    change = comparison.changes.get(fp)
    if change is None:
        return dict.fromkeys(
            ("change", "previous_outcome", "change_detail", "first_seen_crawl_id", "first_seen_at")
        )
    return {
        "change": change.change,
        "previous_outcome": change.previous_outcome,
        "change_detail": change.detail,
        "first_seen_crawl_id": change.first_seen_crawl_id,
        "first_seen_at": change.first_seen_at,
    }


def _address_id(context, url: str | None) -> int | None:
    address = context.address_at(url)
    return address.id if address else None


def _summary(evaluations: list[Evaluation], coverage_complete: bool) -> dict:
    """Counts only: rules by state, and findings by severity and kind."""
    states = Counter(ev.state(coverage_complete) for ev in evaluations)
    findings = {severity: {"errors": 0, "warnings": 0} for severity in SEVERITY_ORDER}
    for ev in evaluations:
        for f in ev.findings:
            findings[f.severity]["errors" if f.kind == "error" else "warnings"] += 1
    return {
        "rules": {
            state: states.get(state, 0)
            for state in ("issues", "passed", "incomplete", "not_checked", "not_applicable")
        },
        "rulesTotal": len(evaluations),
        "findings": findings,
        "findingsTotal": sum(len(ev.findings) for ev in evaluations),
        "coverageComplete": coverage_complete,
    }


def _record_failure(session: Session, crawl_id: uuid.UUID, started, exc: Exception) -> RunResult:
    """Records a failure without losing a result. A completed run, of any rule set, is kept as the
    crawl's result and the failure is noted on it, which also stops the worker retrying it with
    this rule set. A failed run of the current rule set is kept as it was. Otherwise (no run, a
    preliminary run, or a failed run of an older rule set) a failed run is recorded, so the crawl is
    not retried at every idle moment."""
    existing = session.scalar(select(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == crawl_id))
    if existing is not None and existing.status == "completed":
        message = f"The checks could not be completed ({type(exc).__name__})."
        existing.recheck_failed_at = now()
        existing.recheck_failed_ruleset = RULESET_VERSION
        existing.recheck_failed_message = message
        audit.record(
            session,
            action="checks.recheck_failed",
            outcome="failed",
            organization_id=existing.organization_id,
            actor_user_id=None,
            target_type="crawl",
            target_id=crawl_id,
            detail={"runId": existing.id, "runRulesetVersion": existing.ruleset_version,
                    "rulesetVersion": RULESET_VERSION, "error": type(exc).__name__},
        )  # fmt: skip
        session.commit()
        return RunResult(existing.id, crawl_id, "failed", {})
    if existing is not None and existing.status == "failed" and existing.ruleset_version == RULESET_VERSION:
        session.rollback()
        return RunResult(existing.id, crawl_id, "failed", {})
    if existing is not None:
        session.delete(existing)
        session.flush()
    crawl = session.get(Crawl, crawl_id)
    run_id = session.scalar(
        insert(TechnicalCheckRun)
        .values(
            organization_id=crawl.organization_id,
            mode=crawl.mode,
            site_id=crawl.site_id,
            crawl_id=crawl_id,
            ruleset_version=RULESET_VERSION,
            status="failed",
            crawl_coverage=crawl.coverage,
            crawl_coverage_reason=crawl.coverage_reason,
            summary={},
            message=f"The checks could not be completed ({type(exc).__name__}).",
            started_at=started,
            finished_at=now(),
        )
        .returning(TechnicalCheckRun.id)
    )
    session.commit()
    return RunResult(run_id, crawl_id, "failed", {})


def pending(session: Session, limit: int = 1) -> list[uuid.UUID]:
    """Finished crawls without a run of the current rule set, oldest first. A check that failed
    with the current rule set (a failed run, or a failure noted on the run it left in place) is not
    retried automatically; an admin runs it again. A preliminary run is not a finished crawl's run:
    such a crawl is checked."""
    current = exists().where(
        TechnicalCheckRun.crawl_id == Crawl.id,
        TechnicalCheckRun.status != PRELIMINARY,
        (TechnicalCheckRun.ruleset_version == RULESET_VERSION)
        | (TechnicalCheckRun.recheck_failed_ruleset == RULESET_VERSION),
    )
    return list(
        session.scalars(
            select(Crawl.id)
            .where(Crawl.status.in_(FINISHED), Crawl.pages_removed_at.is_(None), ~current)
            .order_by(Crawl.finished_at, Crawl.id)
            .limit(limit)
        )
    )


def run_pending(
    sessions: Callable[[], Session], limit: int = 1, *, store: ContentStore | None = None
) -> list[RunResult]:
    results = []
    with sessions() as session:
        crawl_ids = pending(session, limit)
    for crawl_id in crawl_ids:
        with sessions() as session:
            try:
                results.append(run_checks(session, crawl_id, store=store))
            except ChecksRefused as refused:
                log.info("Checks of crawl %s not run: %s", crawl_id, refused.message)
                if refused.code == "opted_out":
                    # Deleted instead, so it is not picked again.
                    session.rollback()
                    opt_outs.purge_crawl_if_opted_out(session, crawl_id)
    return results
