"""Crawl routes. Starting a crawl only queues it; the worker runs it."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.checks.runs import PRELIMINARY
from app.core.config import Settings, get_settings
from app.crawling import service
from app.crawling.schemas import CrawlOut, CrawlSitemapOut, CrawlUrlOut, CrawlUrlPage, LiveOut, StartCrawl
from app.db.session import get_session
from app.models import TechnicalCheckRun
from app.sites.service import get_site

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["crawls"])


@router.post("/sites/{site_id}/crawls", response_model=CrawlOut, status_code=202)
def start(
    site_id: uuid.UUID,
    body: StartCrawl,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CrawlOut:
    site = get_site(session, access, site_id)
    limits = service.CrawlLimits(**body.model_dump())
    crawl = service.start_crawl(session, access, site, limits, settings)
    return CrawlOut.of(crawl, service.progress(session, crawl))


@router.get("/sites/{site_id}/crawls", response_model=list[CrawlOut])
def list_for_site(
    site_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> list[CrawlOut]:
    site = get_site(session, access, site_id)
    return [CrawlOut.of(c, service.progress(session, c)) for c in service.list_crawls(session, access, site)]


@router.get("/crawls/{crawl_id}", response_model=CrawlOut)
def get_one(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> CrawlOut:
    """The crawl, with live: the latest update of its preliminary results while it runs, and waiting:
    why it does not go on at the moment, if it does not."""
    crawl = service.get_crawl(session, access, crawl_id)
    out = CrawlOut.of(crawl, service.progress(session, crawl))
    run = session.execute(
        select(TechnicalCheckRun.status, TechnicalCheckRun.summary).where(
            TechnicalCheckRun.crawl_id == crawl.id,
            TechnicalCheckRun.organization_id == access.organization.id,
        )
    ).first()
    preliminary = run is not None and run.status == PRELIMINARY
    out.live = LiveOut.of((run.summary or {}).get("live") if preliminary else None)
    out.waiting = service.waiting(session, crawl, analysed=run is not None and not preliminary)
    return out


@router.post("/crawls/{crawl_id}/resume", response_model=CrawlOut)
def resume(
    crawl_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CrawlOut:
    crawl = service.resume_crawl(session, access, service.get_crawl(session, access, crawl_id), settings)
    return CrawlOut.of(crawl, service.progress(session, crawl))


@router.post("/crawls/{crawl_id}/cancel", response_model=CrawlOut)
def cancel(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> CrawlOut:
    crawl = service.cancel_crawl(session, access, service.get_crawl(session, access, crawl_id))
    return CrawlOut.of(crawl, service.progress(session, crawl))


@router.post("/crawls/{crawl_id}/pin", response_model=CrawlOut)
def pin(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> CrawlOut:
    crawl = service.pin_crawl(session, access, service.get_crawl(session, access, crawl_id))
    return CrawlOut.of(crawl, service.progress(session, crawl))


@router.delete("/crawls/{crawl_id}/pin", response_model=CrawlOut)
def unpin(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> CrawlOut:
    crawl = service.unpin_crawl(session, access, service.get_crawl(session, access, crawl_id))
    return CrawlOut.of(crawl, service.progress(session, crawl))


@router.get("/crawls/{crawl_id}/urls", response_model=CrawlUrlPage)
def urls(
    crawl_id: uuid.UUID,
    status: Literal["queued", "fetching", "completed", "skipped", "failed"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> CrawlUrlPage:
    crawl = service.get_crawl(session, access, crawl_id)
    rows, total = service.list_urls(session, crawl, status, limit, offset)
    return CrawlUrlPage(total=total, limit=limit, offset=offset, items=[CrawlUrlOut.of(r) for r in rows])


@router.get("/crawls/{crawl_id}/sitemaps", response_model=list[CrawlSitemapOut])
def crawl_sitemaps(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> list[CrawlSitemapOut]:
    crawl = service.get_crawl(session, access, crawl_id)
    return [CrawlSitemapOut.of(s) for s in service.list_sitemaps(session, crawl)]
