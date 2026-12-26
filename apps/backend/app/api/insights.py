"""A checked crawl's health score, recommendations and recurring causes, worked out from its stored
rule results and findings. Organization members can read them; every query is limited to the
organization. The lists are bounded (by the number of rules, and at most 100 causes), so they are
returned whole. While a crawl runs they read its preliminary results, and say so."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.checks import insights, patterns, reading
from app.checks.runs import PRELIMINARY
from app.crawling import service as crawls
from app.db.session import get_session
from app.sites.schemas import Schema

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["checks"])

Severity = Literal["critical", "high", "medium", "low"]


class GroupScoreOut(Schema):
    group: str
    value: int | None
    rules: int


class DeductionOut(Schema):
    rule_id: str
    severity: str
    pass_share: float
    points: float


class UnavailableOut(Schema):
    area: str
    needs: str


class ScoreOut(Schema):
    """state is provisional (the method's weights are not approved yet) or withheld, with the reason:
    preliminary (the crawl is still running), no_coverage, too_little_judged or no_rules_counted.
    value is null when withheld."""

    crawl_id: uuid.UUID
    run_id: int
    ruleset_version: str
    state: str
    value: int | None
    withheld_reason: str | None
    method: str
    coverage: str | None
    judged_share: float | None
    rules_counted: int
    # Of the rules counted, those that found issues: the score counts rules, not issues.
    rules_with_issues: int
    rules_left_out: dict[str, int]
    groups: list[GroupScoreOut]
    top_deductions: list[DeductionOut]
    unavailable: list[UnavailableOut]


class SharedTextOut(Schema):
    field: str  # title or description
    value: str


class ExampleOut(Schema):
    finding_id: int
    url: str | None
    subject: str
    # For a finding about a group of pages: its first pages, how many there are, and the text they
    # share (null for near-duplicates, which share no single text).
    pages: list[str] | None = None
    pages_total: int | None = None
    shared: SharedTextOut | None = None


class PatternPageOut(Schema):
    crawl_url_id: int
    url: str


class PatternOut(Schema):
    """A recurring cause behind one rule's findings (app.checks.patterns), inferred from counts:
    site_wide (value null), section (value: the section's path) or shared_value (value: the shared
    address, heading or robots.txt rule). pages of out_of: for site_wide, of the pages the rule
    judged; for section, of the section's read pages; for shared_value, of the rule's pages."""

    id: str
    kind: str
    rule_id: str
    rule_title: str
    group: str
    severity: str
    value: str | None
    pages: int
    out_of: int
    share: float
    explanation: str
    basis: str  # inferred: worked out from the findings, not observed directly
    examples: list[PatternPageOut]


class PatternListOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
    preliminary: bool
    total: int
    items: list[PatternOut]


class RecommendationOut(Schema):
    priority: int
    rule_id: str
    group: str
    title: str
    severity: str
    # confirmed: the stored evidence shows the problem; likely: a likely problem or one of intent.
    confidence: str
    affected: int
    findings: int
    new_findings: int
    judged: int
    affected_share: float
    # Subjects the rule could not check: more may be affected.
    not_checked: int
    why: str
    how: str
    detection: str
    limits: str
    examples: list[ExampleOut]
    # Recurring causes behind its findings (see PatternOut): where one fix may cover many pages.
    causes: list[PatternOut] = []


class RecommendationListOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
    preliminary: bool = False
    total: int
    items: list[RecommendationOut]


@router.get("/crawls/{crawl_id}/checks/score", response_model=ScoreOut)
def get_score(
    crawl_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> ScoreOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl)
    results = reading.rule_results(session, run, access)
    return ScoreOut(
        crawl_id=crawl.id, run_id=run.id, ruleset_version=run.ruleset_version, **insights.score(run, results)
    )


@router.get("/crawls/{crawl_id}/recommendations", response_model=RecommendationListOut)
def list_recommendations(
    crawl_id: uuid.UUID,
    group: str | None = None,
    severity: Severity | None = None,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> RecommendationListOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl)
    results = reading.rule_results(session, run, access)
    causes: dict[str, list[dict]] = {}
    for cause in patterns.patterns(session, run, results):
        causes.setdefault(cause["rule_id"], []).append(cause)
    items = [
        {**i, "causes": causes.get(i["rule_id"], [])}
        for i in insights.recommendations(session, run, results)
        if (group is None or i["group"] == group) and (severity is None or i["severity"] == severity)
    ]
    return RecommendationListOut(
        crawl_id=crawl.id, run_id=run.id, preliminary=run.status == PRELIMINARY, total=len(items), items=items
    )


@router.get("/crawls/{crawl_id}/checks/patterns", response_model=PatternListOut)
def list_patterns(
    crawl_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> PatternListOut:
    """Recurring causes across the crawl's findings, most severe first: rules failing on nearly
    every page, in one section, or with the same address, heading or robots.txt rule on many pages.
    Inferred from counts (basis: inferred); each names its pages and the fact it rests on."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    run = reading.completed_run(session, access, crawl)
    items = patterns.patterns(session, run, reading.rule_results(session, run, access))
    return PatternListOut(
        crawl_id=crawl.id, run_id=run.id, preliminary=run.status == PRELIMINARY, total=len(items), items=items
    )
