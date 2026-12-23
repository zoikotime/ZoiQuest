"""A crawl's analysis: distributions, link importance, content intelligence and opportunities
(app.analysis). Organization members can read it; every query is limited to the organization."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.analysis import VERSION, service
from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.crawling import service as crawls
from app.crawling.schemas import coverage_view
from app.db.session import get_session

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["analysis"])

PAGE_SORTS = ("link_score", "words", "inbound", "depth", "readability", "url")


def camel(value):
    """snake_case keys to camelCase, as every other response uses."""
    if isinstance(value, dict):
        return {_camel(k): camel(v) for k, v in value.items()}
    if isinstance(value, list):
        return [camel(v) for v in value]
    return value


def _camel(key):
    if not isinstance(key, str) or "_" not in key:
        return key
    head, *rest = key.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


@router.get("/crawls/{crawl_id}/analysis")
def get_analysis(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    """state: completed, outdated (an older analysis; analysed again when a worker is idle),
    preliminary (the pages a running crawl has read so far: live says when and from how many),
    pending, failed, not_available (pages removed before analysis) or crawl_not_finished. data is
    null unless state is completed, outdated or preliminary; its pages are listed by
    /analysis/pages."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    row = service.analysis_of(session, access, crawl)
    data = live = None
    if row is not None and row.data is not None:
        data = {k: v for k, v in row.data.items() if k not in ("pages", "live")}
        live = row.data.get("live")
    return {
        "crawlId": crawl.id,
        "crawlStatus": crawl.status,
        "mode": crawl.mode,
        "state": service.state(crawl, row),
        "version": row.version if row else None,
        "currentVersion": VERSION,
        "analysedAt": row.created_at if row else None,
        "elapsedMs": row.elapsed_ms if row else None,
        "message": row.message if row else None,
        "coverage": camel(coverage_view(crawl)),
        "live": camel(live),
        "data": camel(data),
    }


@router.get("/crawls/{crawl_id}/analysis/pages")
def analysis_pages(
    crawl_id: uuid.UUID,
    sort: Literal[PAGE_SORTS] = "link_score",  # type: ignore[valid-type]
    order: Literal["asc", "desc"] | None = None,
    q: str | None = Query(default=None, max_length=200, description="Part of the address or title"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """The analysis of each page read: indexability, click depth, links, link score, main-text
    words, readability and main terms. Missing values are null and sort last."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    row = service.analysis_of(session, access, crawl)
    pages = list((row.data or {}).get("pages", [])) if row is not None else []
    if q:
        needle = q.casefold()
        pages = [p for p in pages if needle in (p.get("url") or "").casefold()
                 or needle in (p.get("title") or "").casefold()]  # fmt: skip
    descending = (order or ("asc" if sort in ("depth", "url") else "desc")) == "desc"
    known = [p for p in pages if p.get(sort) is not None]
    unknown = [p for p in pages if p.get(sort) is None]
    known.sort(key=lambda p: p.get("url") or "")  # ties stay in address order: the sort is stable
    known.sort(key=lambda p: p[sort], reverse=descending)
    ordered = known + sorted(unknown, key=lambda p: p.get("url") or "")
    return {
        "crawlId": crawl.id,
        "state": service.state(crawl, row),
        "total": len(ordered),
        "offset": offset,
        "limit": limit,
        "items": camel(ordered[offset : offset + limit]),
    }
