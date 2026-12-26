"""Technical check results. Organization members read them; only admins run a crawl's checks
again. Every query is limited to the organization and the crawl's mode; another organization's
crawl, site or finding is "not found"."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app import audit
from app.api.pages import BIGINT, Limit, _cursor, _store
from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.checks import reading
from app.checks.engine import RULES, RULESET_VERSION
from app.checks.runs import PRELIMINARY, ChecksRefused, run_checks
from app.checks.schemas import (
    ChangeItemOut,
    ChangesOut,
    ChecksOut,
    CoverageOut,
    CrawlRefOut,
    FindingDetailOut,
    FindingListOut,
    FindingOut,
    PageFindingsOut,
    ResolutionDetailOut,
    ResolutionListOut,
    ResolutionOut,
    RuleCatalogueOut,
    RuleOut,
    RuleResultOut,
    RunOut,
)
from app.collection import summary
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.crawling import service as crawls
from app.crawling.service import ADMIN_ONLY
from app.db.session import get_session
from app.pages import service as pages
from app.sites.service import get_site

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["checks"])


def RowId():  # noqa: N802 - one Path per route: FastAPI binds each to its parameter
    return Path(ge=1, le=BIGINT)


Severity = Literal["critical", "high", "medium", "low"]
RuleState = Literal["passed", "issues", "incomplete", "not_checked", "not_applicable"]
GROUPS = tuple(sorted({r.group for r in RULES.values()}))
Group = Literal[GROUPS]  # type: ignore[valid-type]
RuleId = Query(default=None, alias="rule", min_length=1, max_length=80)


def _group_of(rule_id: str) -> str | None:
    rule = RULES.get(rule_id)
    return rule.group if rule else None


@router.get("/checks/rules", response_model=RuleCatalogueOut)
def rule_catalogue(
    group: Group | None = None,  # type: ignore[valid-type]
    access: OrgAccess = Depends(_access),
) -> RuleCatalogueOut:
    """Every rule: why it matters, how it is detected, how to fix it, and its limits."""
    items = [RuleOut.of(r) for r in RULES.values() if group is None or r.group == group]
    return RuleCatalogueOut(ruleset_version=RULESET_VERSION, total=len(items), items=items)


@router.get("/crawls/{crawl_id}/checks", response_model=ChecksOut)
def checks(
    crawl_id: uuid.UUID,
    state: RuleState | None = None,
    group: Group | None = None,  # type: ignore[valid-type]
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> ChecksOut:
    """The crawl's check run, its coverage, and each rule's result with passed, error, warning,
    not checked (with reasons) and not applicable counts. Most severe rules first."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.run_of(session, access, crawl)
    results = []
    if run is not None and run.status in ("completed", PRELIMINARY):
        results = [
            RuleResultOut.of(r)
            for r in reading.rule_results(session, run, access)
            if (state is None or r.state == state) and (group is None or _group_of(r.rule_id) == group)
        ]
    return ChecksOut(
        crawl_id=crawl.id,
        state=reading.checks_state(crawl, run),
        run=RunOut.of(run) if run else None,
        rules=results,
        link_checks=summary.link_checks(session, crawl),
    )


@router.get("/crawls/{crawl_id}/checks/findings", response_model=FindingListOut)
def findings(
    crawl_id: uuid.UUID,
    severity: Severity | None = None,
    kind: Literal["error", "warning"] | None = None,
    rule: str | None = RuleId,
    group: Group | None = None,  # type: ignore[valid-type]
    change: Literal["new", "persisting", "changed", "unknown"] | None = None,
    subject: Literal["page", "group", "site", "resource"] | None = None,
    url_contains: str | None = Query(default=None, alias="urlContains", min_length=1, max_length=200),
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> FindingListOut:
    """The crawl's findings, without their evidence (see a single finding). change unknown: the
    finding was not compared with an earlier crawl."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl)
    filters = reading.FindingFilters(
        severity, kind, reading.rule_ids(group, rule), change, subject, url_contains
    )
    rows, total, next_after = reading.list_findings(session, access, run, filters, _cursor(cursor), limit)
    return FindingListOut(
        crawl_id=crawl.id,
        run_id=run.id,
        preliminary=run.status == PRELIMINARY,
        coverage=CoverageOut(
            state=run.crawl_coverage,
            reason=run.crawl_coverage_reason,
            basis=(run.summary or {}).get("coverageBasis"),
        ),
        total=total,
        limit=limit,
        next_cursor=str(next_after) if next_after is not None else None,
        items=[FindingOut.of(f) for f in rows],
    )


@router.get("/crawls/{crawl_id}/checks/findings/{finding_id}", response_model=FindingDetailOut)
def finding(
    crawl_id: uuid.UUID,
    finding_id: int = RowId(),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> FindingDetailOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl)
    return FindingDetailOut.detail(reading.get_finding(session, access, run, finding_id), run)


@router.get("/crawls/{crawl_id}/checks/resolutions", response_model=ResolutionListOut)
def resolutions(
    crawl_id: uuid.UUID,
    state: Literal["resolved", "not_rechecked", "no_longer_applies", "superseded"] | None = None,
    severity: Severity | None = None,
    rule: str | None = RuleId,
    group: Group | None = None,  # type: ignore[valid-type]
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> ResolutionListOut:
    """Findings of the crawl compared when this crawl was checked that this crawl did not report,
    and why. Empty when nothing was compared (see the run's compared method). Not available while
    the results are preliminary: nothing is compared before the crawl ends."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl, final_only=True)
    rows, total, next_after = reading.list_resolutions(
        session, access, run, state, severity, reading.rule_ids(group, rule), _cursor(cursor), limit
    )
    return ResolutionListOut(
        crawl_id=crawl.id,
        run_id=run.id,
        compared_crawl_id=run.compared_crawl_id,
        method=run.comparison,
        total=total,
        limit=limit,
        next_cursor=str(next_after) if next_after is not None else None,
        items=[ResolutionOut.of(r) for r in rows],
    )


@router.get("/crawls/{crawl_id}/checks/resolutions/{resolution_id}", response_model=ResolutionDetailOut)
def resolution(
    crawl_id: uuid.UUID,
    resolution_id: int = RowId(),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> ResolutionDetailOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl, final_only=True)
    return ResolutionDetailOut.detail(reading.get_resolution(session, access, run, resolution_id))


@router.get("/crawls/{crawl_id}/pages/{page_id}/findings", response_model=PageFindingsOut)
def page_findings(
    crawl_id: uuid.UUID,
    page_id: int = RowId(),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> PageFindingsOut:
    """The page's findings and the groups that list it, most severe first."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    snapshot, url = pages.get_page(session, access, crawl, page_id)
    run = reading.completed_run(session, access, crawl)
    return PageFindingsOut(
        crawl_id=crawl.id,
        run_id=run.id,
        preliminary=run.status == PRELIMINARY,
        page_id=snapshot.id,
        crawl_url_id=snapshot.crawl_url_id,
        url=url,
        items=[FindingOut.of(f) for f in reading.page_findings(session, access, run, snapshot)],
    )


@router.get("/sites/{site_id}/checks/changes", response_model=ChangesOut)
def changes_between(
    site_id: uuid.UUID,
    base: uuid.UUID | None = None,
    target: uuid.UUID | None = None,
    change: Literal["new", "persisting", "changed", "gone"] = "new",
    state: Literal["resolved", "not_rechecked", "no_longer_applies", "superseded", "undetermined"]
    | None = None,
    severity: Severity | None = None,
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ChangesOut:
    """New, persisting, changed and gone findings between two crawls of the site. By default the
    target is the latest crawl with completed checks and the base is the pinned baseline, or else
    the crawl the target was compared with when it was checked. counts cover all findings; items
    are those of one change (and for gone, optionally one state), by cursor."""
    site = get_site(session, access, site_id)
    base_crawl, base_run, target_crawl, target_run, chosen = reading.change_crawls(
        session, access, site, base, target
    )
    stored = target_run.compared_crawl_id == base_crawl.id and target_run.comparison in (
        "evaluated",
        "stored_findings",
    )
    if stored:
        items = reading.stored_changes(session, access, target_run)
    else:
        items = reading.computed_changes(
            session, access, base_crawl, base_run, target_crawl, target_run, _store(settings)
        )
    counts = reading.change_counts(items)
    chosen_items = sorted(
        (
            i
            for i in items
            if i.change == change
            and (state is None or i.state == state)
            and (severity is None or i.severity == severity)
        ),
        key=lambda i: i.id,
    )
    total = len(chosen_items)
    after = _cursor(cursor)
    if after is not None:
        chosen_items = [i for i in chosen_items if i.id > after]
    page = chosen_items[:limit]
    more = len(chosen_items) > limit
    return ChangesOut(
        site_id=site.id,
        base=CrawlRefOut(**reading.crawl_reference(base_crawl, base_run)),
        target=CrawlRefOut(**reading.crawl_reference(target_crawl, target_run)),
        base_chosen=chosen,
        method="stored" if stored else "computed",
        complete=all(c.effective_coverage == "complete" for c in (base_crawl, target_crawl)),
        notes=reading.comparison_notes(base_crawl, target_crawl, base_run, target_run),
        counts=counts,
        change=change,
        total=total,
        limit=limit,
        next_cursor=str(page[-1].id) if more else None,
        items=[ChangeItemOut.of(i) for i in page],
    )


@router.post("/crawls/{crawl_id}/checks/run", response_model=ChecksOut)
def run_again(
    crawl_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ChecksOut:
    """Admins only: checks the crawl again from its stored data, replacing its run."""
    crawl = crawls.get_crawl(session, access, crawl_id)

    def record(outcome: str, detail: dict) -> None:
        audit.record(
            session, action="checks.run", outcome=outcome, organization_id=access.organization.id,
            actor_user_id=access.principal.user.id, target_type="crawl", target_id=crawl.id, detail=detail,
        )  # fmt: skip
        session.commit()

    if not access.is_admin:
        record("refused", {"code": "forbidden"})
        raise ApiError(403, "forbidden", ADMIN_ONLY)
    try:
        result = run_checks(session, crawl.id, store=_store(settings))
    except ChecksRefused as refused:
        session.rollback()
        record("refused", {"code": refused.code})
        status = {"not_found": 404, "pages_removed": 410}.get(refused.code, 409)
        raise ApiError(status, refused.code, refused.message) from None
    record("succeeded" if result.status == "completed" else "failed", {"status": result.status})
    session.expire_all()
    return checks(crawl.id, None, None, access, session)
