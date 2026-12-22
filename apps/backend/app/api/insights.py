"""A checked crawl's health score and recommendations, worked out from its stored rule results.
Organization members can read them; every query is limited to the organization. Both lists are
bounded by the number of rules, so they are returned whole."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.checks import insights, reading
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
    no_coverage, too_little_judged or no_rules_counted. value is null when withheld."""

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
    rules_left_out: dict[str, int]
    groups: list[GroupScoreOut]
    top_deductions: list[DeductionOut]
    unavailable: list[UnavailableOut]


class ExampleOut(Schema):
    finding_id: int
    url: str | None
    subject: str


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


class RecommendationListOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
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
    items = insights.recommendations(session, run, reading.rule_results(session, run, access))
    items = [
        i
        for i in items
        if (group is None or i["group"] == group) and (severity is None or i["severity"] == severity)
    ]
    return RecommendationListOut(crawl_id=crawl.id, run_id=run.id, total=len(items), items=items)
