"""Website Intelligence overview: every owned and public site of the organization with its latest crawl
and latest checked crawl (findings by severity and the health score), totals, and recent crawls. One
request for the console's overview and site list. Members can read it; it is limited to the
organization.

A crawl that was stopped, or broken by an error of ours, before it read any page says nothing about its
site: it never replaces the site's last results, and is never shown as zero issues. The recent crawls
still list it."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.checks import insights, reading
from app.checks.engine import RULESET_VERSION
from app.core.config import Settings, get_settings
from app.crawling import service as crawls
from app.crawling.schemas import CoverageOut, coverage_view
from app.db.session import get_session
from app.models import Crawl, Site, TechnicalCheckRun
from app.sites import public
from app.sites.schemas import Schema, SiteOut

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["website"])

RECENT = 10

# Ended, for a reason that is not the site's, before any page was read or had failed (coverage "none" with
# addresses completed: it only met a redirect). Any other failed crawl is kept: that a site cannot be
# reached is a result.
_SAYS_NOTHING = and_(
    or_(
        Crawl.status == "cancelled",
        func.coalesce(Crawl.end_reason, "").in_(("error", "not_authorized")),
    ),
    Crawl.failed == 0,
    or_(Crawl.completed == 0, func.coalesce(Crawl.coverage, "") == "none"),
)


class CrawlBriefOut(Schema):
    id: uuid.UUID
    status: str
    mode: str
    created_at: datetime
    finished_at: datetime | None
    end_reason: str | None
    coverage: CoverageOut
    pages_completed: int | None
    pages_failed: int | None


class ScoreBriefOut(Schema):
    state: str
    value: int | None
    withheld_reason: str | None
    method: str


class CheckedBriefOut(Schema):
    crawl_id: uuid.UUID
    run_id: int
    finished_at: datetime
    ruleset_version: str
    # The run used an older rule set; the worker checks the crawl again when it is idle.
    outdated: bool
    findings: dict[str, dict[str, int]]
    findings_total: int
    rules: dict[str, int]
    score: ScoreBriefOut


class SiteOverviewOut(Schema):
    site: SiteOut
    latest_crawl: CrawlBriefOut | None
    latest_checked: CheckedBriefOut | None


class RecentCrawlOut(Schema):
    crawl_id: uuid.UUID
    site_id: uuid.UUID
    origin: str
    mode: str
    status: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class TotalsOut(Schema):
    owned: int
    owned_authorized: int
    public: int
    crawls_active: int
    critical: int
    high: int


class AvailabilityOut(Schema):
    enabled: bool
    scope: str
    reason: str | None
    missing: list[str] = []


class WebsiteOverviewOut(Schema):
    totals: TotalsOut
    sites: list[SiteOverviewOut]
    recent: list[RecentCrawlOut]
    public_analysis: AvailabilityOut


def _brief(session: Session, crawl: Crawl) -> CrawlBriefOut:
    progress = crawls.progress(session, crawl)
    return CrawlBriefOut(
        id=crawl.id,
        status=crawl.status,
        mode=crawl.mode,
        created_at=crawl.created_at,
        finished_at=crawl.finished_at,
        end_reason=crawl.end_reason,
        coverage=coverage_view(crawl),
        pages_completed=progress.get("completed"),
        pages_failed=progress.get("failed"),
    )


def _checked(session: Session, access: OrgAccess, run: TechnicalCheckRun) -> CheckedBriefOut:
    summary = run.summary or {}
    score = insights.score(run, reading.rule_results(session, run, access))
    return CheckedBriefOut(
        crawl_id=run.crawl_id,
        run_id=run.id,
        finished_at=run.finished_at,
        ruleset_version=run.ruleset_version,
        outdated=run.ruleset_version != RULESET_VERSION,
        findings=summary.get("findings") or {},
        findings_total=summary.get("findingsTotal") or 0,
        rules=summary.get("rules") or {},
        score=ScoreBriefOut(
            state=score["state"],
            value=score["value"],
            withheld_reason=score["withheld_reason"],
            method=score["method"],
        ),
    )


@router.get("/website/overview", response_model=WebsiteOverviewOut)
def overview(
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> WebsiteOverviewOut:
    org = access.organization.id
    sites = list(session.scalars(select(Site).where(Site.organization_id == org).order_by(Site.created_at)))
    items: list[SiteOverviewOut] = []
    critical = high = active = 0
    for site in sites:
        # The newest crawl, passing over ones that say nothing unless the site has no other.
        latest = session.scalar(
            select(Crawl)
            .where(Crawl.site_id == site.id, Crawl.organization_id == org)
            .order_by(_SAYS_NOTHING, Crawl.created_at.desc())
            .limit(1)
        )
        run = session.scalar(
            select(TechnicalCheckRun)
            .join(Crawl, Crawl.id == TechnicalCheckRun.crawl_id)
            .where(
                TechnicalCheckRun.site_id == site.id,
                TechnicalCheckRun.organization_id == org,
                TechnicalCheckRun.status == "completed",
                ~_SAYS_NOTHING,
            )
            .order_by(Crawl.created_at.desc())
            .limit(1)
        )
        checked = _checked(session, access, run) if run else None
        if checked:
            critical += sum(checked.findings.get("critical", {}).values())
            high += sum(checked.findings.get("high", {}).values())
        if latest and latest.status in ("queued", "running", "paused", "cancelling"):
            active += 1
        items.append(
            SiteOverviewOut(
                site=SiteOut.of(site),
                latest_crawl=_brief(session, latest) if latest else None,
                latest_checked=checked,
            )
        )
    by_id = {s.id: s for s in sites}
    recent = session.scalars(
        select(Crawl).where(Crawl.organization_id == org).order_by(Crawl.created_at.desc()).limit(RECENT)
    ).all()
    owned = [s for s in sites if s.mode == "owned"]
    return WebsiteOverviewOut(
        totals=TotalsOut(
            owned=len(owned),
            owned_authorized=sum(1 for s in owned if SiteOut.of(s).status == "authorized"),
            public=len(sites) - len(owned),
            crawls_active=active,
            critical=critical,
            high=high,
        ),
        sites=items,
        recent=[
            RecentCrawlOut(
                crawl_id=c.id,
                site_id=c.site_id,
                origin=by_id[c.site_id].origin,
                mode=c.mode,
                status=c.status,
                created_at=c.created_at,
                started_at=c.started_at,
                finished_at=c.finished_at,
            )
            for c in recent
        ],
        public_analysis=AvailabilityOut(**public.availability(settings)),
    )
