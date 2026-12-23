"""Reading technical check results: a crawl's run and rule results, its findings and the findings
of the compared crawl that are gone, a page's findings, the rule catalogue, and findings between
any two crawls of a site (by default the pinned baseline and the latest checked crawl).

Every query is limited to the caller's organization and to the crawl's mode. Lists are paged by
cursor (the row id) and never carry evidence; a single finding does.

Between the compared crawl stored with a run and the run's crawl, the stored classification is
returned as it is. Between any other two crawls it is worked out when read: findings are matched
by fingerprint from the two runs' stored findings, and a finding of the base that the target does
not report is judged by checking the target crawl again from its stored data with the rules
concerned (never contacting the site). It is resolved only when its subject was checked and
passed; when the target crawl can no longer be checked again, it is undetermined.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

import app.checks.rules  # noqa: F401 - registers the rules
from app.auth.identity import OrgAccess
from app.checks import changes
from app.checks.context import load
from app.checks.engine import RULES, RULESET_VERSION, SEVERITY_ORDER, evaluate
from app.checks.runs import FINISHED, PRELIMINARY
from app.core.errors import ApiError
from app.crawling.schemas import coverage_view
from app.models import (
    Crawl,
    PageSnapshot,
    Site,
    TechnicalCheckRun,
    TechnicalFinding,
    TechnicalFindingResolution,
    TechnicalRuleResult,
)
from app.storage.content_store import ContentStore

MAX_LIMIT = 200
CHANGES = ("new", "persisting", "changed")
GONE_STATES = ("resolved", "not_rechecked", "no_longer_applies", "superseded")
# When a gone finding cannot be judged when read: the target crawl's pages were removed, or its
# run used an older rule set than the one that would judge it now.
UNDETERMINED = "undetermined"
TARGET_PAGES_REMOVED = "target_pages_removed"
TARGET_RULES_OUTDATED = "target_rules_outdated"


# A crawl's run


def run_of(session: Session, access: OrgAccess, crawl: Crawl) -> TechnicalCheckRun | None:
    return session.scalar(
        select(TechnicalCheckRun).where(
            TechnicalCheckRun.crawl_id == crawl.id,
            TechnicalCheckRun.organization_id == access.organization.id,
            TechnicalCheckRun.mode == crawl.mode,
        )
    )


def checks_state(crawl: Crawl, run: TechnicalCheckRun | None) -> str:
    """crawl_not_finished, pending (finished, not checked yet), not_checked (its pages were removed
    before it was checked), failed, outdated (checked with an older rule set; it is checked again
    when a worker is idle), preliminary (the pages a running crawl has read so far, until its final
    run) or completed."""
    if run is not None and run.status == PRELIMINARY:
        return PRELIMINARY
    if run is None:
        if crawl.status not in FINISHED:
            return "crawl_not_finished"
        return "not_checked" if crawl.pages_removed_at is not None else "pending"
    if run.status == "failed":
        return "failed"
    return "completed" if run.ruleset_version == RULESET_VERSION else "outdated"


def completed_run(
    session: Session, access: OrgAccess, crawl: Crawl, *, final_only: bool = False
) -> TechnicalCheckRun:
    """The crawl's run to read: a completed one, or, unless final_only, the preliminary run of a
    running crawl (its findings so far; never compared with another crawl)."""
    run = run_of(session, access, crawl)
    state = checks_state(crawl, run)
    readable = ("completed",) if final_only else ("completed", PRELIMINARY)
    if run is None or run.status not in readable:
        raise ApiError(409, "checks_not_available", _UNAVAILABLE[state])
    return run


_UNAVAILABLE = {
    PRELIMINARY: "The crawl is still running: its results so far are preliminary and are not compared.",
    "crawl_not_finished": "The crawl has not finished; it is checked when it does.",
    "pending": "The crawl has not been checked yet.",
    "not_checked": "Retention removed this crawl's pages before it was checked.",
    "failed": "The checks of this crawl failed. An admin can run them again.",
}


def rule_results(session: Session, run: TechnicalCheckRun, access: OrgAccess) -> list[TechnicalRuleResult]:
    return list(
        session.scalars(
            select(TechnicalRuleResult)
            .where(
                TechnicalRuleResult.run_id == run.id,
                TechnicalRuleResult.organization_id == access.organization.id,
            )
            .order_by(_severity_rank(TechnicalRuleResult.severity), TechnicalRuleResult.rule_id)
        )
    )


def _severity_rank(column):
    return case({severity: rank for rank, severity in enumerate(SEVERITY_ORDER)}, value=column, else_=9)


def rule_ids(group: str | None, rule_id: str | None) -> list[str] | None:
    """The rules a filter keeps, or None for all."""
    if group is None and rule_id is None:
        return None
    return [
        r.id
        for r in RULES.values()
        if (group is None or r.group == group) and (rule_id is None or r.id == rule_id)
    ] or [rule_id or ""]  # an unknown rule still filters (and finds only stored findings of it)


# Findings


@dataclass
class FindingFilters:
    severity: str | None = None
    kind: str | None = None
    rules: list[str] | None = None
    change: str | None = None  # new, persisting, changed, or unknown (never compared)
    subject: str | None = None
    url_contains: str | None = None


def _scoped_findings(access: OrgAccess, run: TechnicalCheckRun):
    return and_(
        TechnicalFinding.run_id == run.id,
        TechnicalFinding.organization_id == access.organization.id,
        TechnicalFinding.mode == run.mode,
    )


def _contains(column, text: str):
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


def list_findings(
    session: Session, access: OrgAccess, run: TechnicalCheckRun, filters: FindingFilters, after, limit: int
) -> tuple[list[TechnicalFinding], int, int | None]:
    conditions = [_scoped_findings(access, run)]
    if filters.severity:
        conditions.append(TechnicalFinding.severity == filters.severity)
    if filters.kind:
        conditions.append(TechnicalFinding.kind == filters.kind)
    if filters.rules is not None:
        conditions.append(TechnicalFinding.rule_id.in_(filters.rules))
    if filters.change == "unknown":
        conditions.append(TechnicalFinding.change.is_(None))
    elif filters.change:
        conditions.append(TechnicalFinding.change == filters.change)
    if filters.subject:
        conditions.append(TechnicalFinding.subject == filters.subject)
    if filters.url_contains:
        conditions.append(_contains(TechnicalFinding.url, filters.url_contains))
    return _page(session, TechnicalFinding, conditions, after, limit)


def _page(session: Session, model, conditions: list, after: int | None, limit: int):
    total = session.scalar(select(func.count()).select_from(model).where(*conditions))
    if after is not None:
        conditions = [*conditions, model.id > after]
    rows = list(session.scalars(select(model).where(*conditions).order_by(model.id).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, total, rows[-1].id if more else None


def get_finding(
    session: Session, access: OrgAccess, run: TechnicalCheckRun, finding_id: int
) -> TechnicalFinding:
    finding = session.scalar(
        select(TechnicalFinding).where(_scoped_findings(access, run), TechnicalFinding.id == finding_id)
    )
    if finding is None:
        raise ApiError(404, "not_found", "Not found.")
    return finding


def page_findings(
    session: Session, access: OrgAccess, run: TechnicalCheckRun, snapshot: PageSnapshot
) -> list[TechnicalFinding]:
    """The page's own findings, then the groups (such as duplicate titles) whose evidence lists it.
    A group's evidence lists at most 50 of its pages, so a page of a larger group may be missing
    from the groups."""
    member = TechnicalFinding.evidence["pages"]["items"].contains([{"crawlUrlId": snapshot.crawl_url_id}])
    return list(
        session.scalars(
            select(TechnicalFinding)
            .where(
                _scoped_findings(access, run),
                (TechnicalFinding.crawl_url_id == snapshot.crawl_url_id)
                | ((TechnicalFinding.subject == "group") & member),
            )
            .order_by(_severity_rank(TechnicalFinding.severity), TechnicalFinding.id)
            .limit(MAX_LIMIT)
        )
    )


# Findings of the compared crawl that are gone


def _scoped_resolutions(access: OrgAccess, run: TechnicalCheckRun):
    return and_(
        TechnicalFindingResolution.run_id == run.id,
        TechnicalFindingResolution.organization_id == access.organization.id,
        TechnicalFindingResolution.mode == run.mode,
    )


def list_resolutions(
    session: Session,
    access: OrgAccess,
    run: TechnicalCheckRun,
    state: str | None,
    severity: str | None,
    rules: list[str] | None,
    after: int | None,
    limit: int,
) -> tuple[list[TechnicalFindingResolution], int, int | None]:
    conditions = [_scoped_resolutions(access, run)]
    if state:
        conditions.append(TechnicalFindingResolution.state == state)
    if severity:
        conditions.append(TechnicalFindingResolution.severity == severity)
    if rules is not None:
        conditions.append(TechnicalFindingResolution.rule_id.in_(rules))
    return _page(session, TechnicalFindingResolution, conditions, after, limit)


def get_resolution(
    session: Session, access: OrgAccess, run: TechnicalCheckRun, resolution_id: int
) -> TechnicalFindingResolution:
    row = session.scalar(
        select(TechnicalFindingResolution).where(
            _scoped_resolutions(access, run), TechnicalFindingResolution.id == resolution_id
        )
    )
    if row is None:
        raise ApiError(404, "not_found", "Not found.")
    return row


# Between two crawls


def _crawl_in_site(session: Session, access: OrgAccess, site: Site, crawl_id: uuid.UUID, role: str) -> Crawl:
    crawl = session.scalar(
        select(Crawl).where(Crawl.id == crawl_id, Crawl.organization_id == access.organization.id)
    )
    if crawl is None:
        raise ApiError(404, "not_found", "Not found.")
    if crawl.site_id != site.id:
        raise ApiError(422, "crawls_not_comparable", f"The {role} crawl is of another site.")
    return crawl


def _started(crawl: Crawl) -> datetime:
    return crawl.started_at or crawl.created_at


def change_crawls(
    session: Session, access: OrgAccess, site: Site, base_id: uuid.UUID | None, target_id: uuid.UUID | None
) -> tuple[Crawl, TechnicalCheckRun, Crawl, TechnicalCheckRun, str]:
    """The base and target crawls with their completed runs, and how the base was chosen:
    requested, pinned, or previous (the crawl the target's run was compared with). By default the
    target is the site's latest crawl with completed checks."""
    requested_base = _crawl_in_site(session, access, site, base_id, "base") if base_id else None
    if target_id is not None:
        target = _crawl_in_site(session, access, site, target_id, "target")
    else:
        target = session.scalar(
            select(Crawl)
            .join(
                TechnicalCheckRun,
                and_(
                    TechnicalCheckRun.crawl_id == Crawl.id,
                    TechnicalCheckRun.organization_id == Crawl.organization_id,
                    TechnicalCheckRun.mode == Crawl.mode,
                ),
            )
            .where(
                Crawl.site_id == site.id,
                Crawl.organization_id == access.organization.id,
                TechnicalCheckRun.status == "completed",
            )
            .order_by(func.coalesce(Crawl.started_at, Crawl.created_at).desc(), Crawl.id.desc())
            .limit(1)
        )
        if target is None:
            raise ApiError(409, "no_comparison_available", "No crawl of this site has completed checks.")
    target_run = completed_run(session, access, target, final_only=True)
    if requested_base is not None:
        base, chosen = requested_base, "requested"
    else:
        base = session.scalar(
            select(Crawl).where(
                Crawl.site_id == site.id,
                Crawl.organization_id == access.organization.id,
                Crawl.mode == target.mode,
                Crawl.pinned_at.is_not(None),
                Crawl.id != target.id,
                func.coalesce(Crawl.started_at, Crawl.created_at) < _started(target),
            )
        )
        chosen = "pinned"
        if base is None and target_run.compared_crawl_id is not None:
            base = session.scalar(
                select(Crawl).where(
                    Crawl.id == target_run.compared_crawl_id, Crawl.organization_id == access.organization.id
                )
            )
            chosen = "previous"
        if base is None:
            raise ApiError(
                409, "no_comparison_available", "There is no earlier completed crawl to compare with."
            )
    if base.id == target.id:
        raise ApiError(422, "crawls_not_comparable", "Choose two different crawls.")
    if base.mode != target.mode:
        raise ApiError(422, "crawls_not_comparable", "The two crawls are of different kinds.")
    if base.status != "completed":
        raise ApiError(
            422,
            "crawls_not_comparable",
            "The base must be a completed crawl: what a cancelled or failed crawl did not reach would "
            "look resolved.",
        )
    if _started(base) >= _started(target):
        raise ApiError(422, "crawls_not_comparable", "The base crawl must have started before the target.")
    base_run = completed_run(session, access, base, final_only=True)
    return base, base_run, target, target_run, chosen


def crawl_reference(crawl: Crawl, run: TechnicalCheckRun) -> dict:
    return {
        "id": crawl.id,
        "status": crawl.status,
        "startedAt": crawl.started_at,
        "finishedAt": crawl.finished_at,
        "pinned": crawl.pinned_at is not None,
        "pagesRemoved": crawl.pages_removed_at is not None,
        "coverage": coverage_view(crawl),
        "runId": run.id,
        "rulesetVersion": run.ruleset_version,
    }


@dataclass
class ChangeItem:
    id: int  # the target's finding id, or for a gone finding the base's finding id
    finding_id: int | None
    base_finding_id: int | None
    rule_id: str
    severity: str
    kind: str
    subject: str
    url: str | None
    change: str  # new, persisting, changed or gone
    changed_fields: list[str]
    previous_outcome: str | None
    first_seen_crawl_id: uuid.UUID | None
    first_seen_at: datetime | None
    state: str | None = None  # for gone findings
    reason: str | None = None


def stored_changes(session: Session, access: OrgAccess, run: TechnicalCheckRun) -> list[ChangeItem]:
    """The classification stored with the target's run, against the crawl it was compared with."""
    items = [
        ChangeItem(
            id=f.id,
            finding_id=f.id,
            base_finding_id=None,
            rule_id=f.rule_id,
            severity=f.severity,
            kind=f.kind,
            subject=f.subject,
            url=f.url,
            change=f.change,
            changed_fields=sorted((f.change_detail or {}).keys()),
            previous_outcome=f.previous_outcome,
            first_seen_crawl_id=f.first_seen_crawl_id,
            first_seen_at=f.first_seen_at,
        )  # fmt: skip
        for f in session.scalars(
            select(TechnicalFinding).where(_scoped_findings(access, run)).order_by(TechnicalFinding.id)
        )
    ]
    items += [
        ChangeItem(
            id=r.id,
            finding_id=None,
            base_finding_id=None,
            rule_id=r.rule_id,
            severity=r.severity,
            kind=r.kind,
            subject=r.subject,
            url=r.url,
            change="gone",
            changed_fields=[],
            previous_outcome=None,
            first_seen_crawl_id=r.first_seen_crawl_id,
            first_seen_at=r.first_seen_at,
            state=r.state,
            reason=r.reason,
        )  # fmt: skip
        for r in session.scalars(
            select(TechnicalFindingResolution)
            .where(_scoped_resolutions(access, run))
            .order_by(TechnicalFindingResolution.id)
        )
    ]
    return items


def computed_changes(
    session: Session,
    access: OrgAccess,
    base: Crawl,
    base_run: TechnicalCheckRun,
    target: Crawl,
    target_run: TechnicalCheckRun,
    store: ContentStore | None,
) -> list[ChangeItem]:
    """Findings between two runs, worked out now from their stored findings; gone findings are
    judged by checking the target crawl again with the rules concerned."""
    earlier = {
        f.fingerprint: f
        for f in session.scalars(select(TechnicalFinding).where(_scoped_findings(access, base_run)))
    }
    same_rules = base_run.ruleset_version == target_run.ruleset_version
    items: list[ChangeItem] = []
    reported = set()
    for f in session.scalars(
        select(TechnicalFinding).where(_scoped_findings(access, target_run)).order_by(TechnicalFinding.id)
    ):
        reported.add(f.fingerprint)
        before = earlier.get(f.fingerprint)
        fields: list[str] = []
        if before is not None:
            fields = [name for name in ("severity", "kind") if getattr(before, name) != getattr(f, name)]
            if same_rules and changes.comparable(before.evidence) != changes.comparable(f.evidence):
                fields.append("evidence")
        change = "new" if before is None else ("changed" if fields else "persisting")
        items.append(
            ChangeItem(
                id=f.id,
                finding_id=f.id,
                base_finding_id=before.id if before else None,
                rule_id=f.rule_id,
                severity=f.severity,
                kind=f.kind,
                subject=f.subject,
                url=f.url,
                change=change,
                changed_fields=fields,
                previous_outcome=None,
                first_seen_crawl_id=f.first_seen_crawl_id,
                first_seen_at=f.first_seen_at,
            )  # fmt: skip
        )
    gone = sorted((f for fp, f in earlier.items() if fp not in reported), key=lambda f: f.id)
    for f, (state, reason) in zip(
        gone, _judge(session, gone, target, target_run, store, base_run.ruleset_version), strict=True
    ):
        items.append(
            ChangeItem(
                id=f.id,
                finding_id=None,
                base_finding_id=f.id,
                rule_id=f.rule_id,
                severity=f.severity,
                kind=f.kind,
                subject=f.subject,
                url=f.url,
                change="gone",
                changed_fields=[],
                previous_outcome=None,
                first_seen_crawl_id=f.first_seen_crawl_id if f.first_seen_at else base.id,
                first_seen_at=f.first_seen_at or _started(base),
                state=state,
                reason=reason,
            )  # fmt: skip
        )
    return items


def _judge(
    session: Session,
    gone: list[TechnicalFinding],
    target: Crawl,
    target_run: TechnicalCheckRun,
    store: ContentStore | None,
    base_version: str | None = None,
) -> list[tuple[str, str | None]]:
    if not gone:
        return []
    locked = session.scalar(select(Crawl).where(Crawl.id == target.id).with_for_update(read=True))
    if locked.pages_removed_at is not None:
        return [(UNDETERMINED, TARGET_PAGES_REMOVED)] * len(gone)
    if target_run.ruleset_version != RULESET_VERSION:
        return [(UNDETERMINED, TARGET_RULES_OUTDATED)] * len(gone)
    earliers = [
        changes.Earlier(
            rule_id=f.rule_id,
            severity=f.severity,
            kind=f.kind,
            subject=f.subject,
            url=f.url,
            fingerprint=f.fingerprint,
            evidence=f.evidence,
            members=changes._members_from_evidence(f.evidence) if f.subject == "group" else None,
        )  # fmt: skip
        for f in gone
    ]
    context = load(session, locked)
    context.store = store
    concerned = {rule_id: RULES[rule_id] for rule_id in {f.rule_id for f in gone} if rule_id in RULES}
    evaluations = evaluate(context, concerned) if concerned else []
    judged = {
        r.earlier.fingerprint: (r.state, r.reason)
        for r in changes.judge_gone(earliers, evaluations, context, base_version)
    }
    return [judged.get(f.fingerprint, (UNDETERMINED, "unknown")) for f in gone]


def change_counts(items: list[ChangeItem]) -> dict:
    counts = {"new": 0, "persisting": 0, "changed": 0, "unknown": 0}
    gone = dict.fromkeys((*GONE_STATES, UNDETERMINED), 0)
    for item in items:
        if item.change == "gone":
            gone[item.state] = gone.get(item.state, 0) + 1
        else:
            counts[item.change or "unknown"] += 1
    return {"findings": counts, "gone": gone}


def comparison_notes(
    base: Crawl, target: Crawl, base_run: TechnicalCheckRun, target_run: TechnicalCheckRun
) -> list[str]:
    notes = []
    if base.effective_coverage != "complete" or target.effective_coverage != "complete":
        notes.append(
            "At least one crawl's coverage is not complete: a finding missing from it may only mean a page "
            "was not reached. Gone findings say whether they were checked again."
        )
    if base_run.ruleset_version != target_run.ruleset_version:
        notes.append(
            "The two crawls were checked with different rule sets: evidence is not compared, and some "
            "findings may come and go with the rules rather than the site."
        )
    return notes
