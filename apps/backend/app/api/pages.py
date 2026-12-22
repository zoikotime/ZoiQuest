"""Stored crawl results: pages, links, images, content, crawl results, comparisons and storage
status. Organization members can read them; every query is limited to the organization."""

import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import audit
from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.crawling import service as crawls
from app.crawling.schemas import coverage_json
from app.db.session import get_session
from app.pages import service
from app.pages.schemas import (
    ImageListOut,
    ImageOut,
    LinkListOut,
    LinkOut,
    PageDetailOut,
    PageListOut,
    PageOut,
)
from app.sites.service import get_site
from app.storage.content_store import ContentStore, StorageError, content_store

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["pages"])

Limit = Query(default=50, ge=1, le=service.MAX_LIMIT)
BIGINT = 9_223_372_036_854_775_807
PageId = Path(ge=1, le=BIGINT)
_CHARSET = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def _cursor(value: str | None) -> int | None:
    if value is None:
        return None
    if not value.isdigit() or len(value) > 19 or int(value) > BIGINT:
        raise ApiError(
            422, "invalid_cursor", "The cursor is not valid. Use nextCursor from the previous page."
        )
    return int(value)


def _store(settings: Settings) -> ContentStore | None:
    try:
        return content_store(settings)
    except (OSError, StorageError):
        return None


@router.get("/crawls/{crawl_id}/pages", response_model=PageListOut)
def list_pages(
    crawl_id: uuid.UUID,
    extraction: Literal["ok", "partial", "failed"] | None = None,
    markdown: Literal["generated", "skipped_large", "failed", "not_attempted"] | None = None,
    not_modified: bool | None = Query(default=None, alias="notModified"),
    http_status: int | None = Query(default=None, alias="httpStatus", ge=100, le=599),
    url_contains: str | None = Query(default=None, alias="urlContains", min_length=1, max_length=200),
    issue: Literal[service.ISSUES] | None = None,  # type: ignore[valid-type]
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> PageListOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    state = service.pages_state(crawl)
    after = _cursor(cursor)
    if state == "removed":
        return PageListOut(
            crawl_id=str(crawl.id),
            state=state,
            removed_at=crawl.pages_removed_at,
            total=None,
            limit=limit,
            next_cursor=None,
            items=[],
        )
    filters = service.PageFilters(extraction, markdown, not_modified, http_status, url_contains, issue)
    rows, total, next_after = service.list_pages(session, access, crawl, filters, after, limit)
    return PageListOut(
        crawl_id=str(crawl.id),
        state=state,
        removed_at=None,
        total=total,
        limit=limit,
        next_cursor=str(next_after) if next_after is not None else None,
        items=[PageOut.of(snapshot, url) for snapshot, url in rows],
    )


@router.get("/crawls/{crawl_id}/pages/{page_id}", response_model=PageDetailOut)
def get_page(
    crawl_id: uuid.UUID,
    page_id: int = PageId,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PageDetailOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    snapshot, url = service.get_page(session, access, crawl, page_id)
    return PageDetailOut.detail(snapshot, url, service.content_states(session, _store(settings), snapshot))


@router.get("/crawls/{crawl_id}/pages/{page_id}/links", response_model=LinkListOut)
def page_links(
    crawl_id: uuid.UUID,
    page_id: int = PageId,
    kind: Literal["internal", "external", "site_variant"] | None = None,
    nofollow: bool | None = None,
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> LinkListOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    snapshot, _url = service.get_page(session, access, crawl, page_id)
    rows, total, next_after = service.list_links(session, snapshot, kind, nofollow, _cursor(cursor), limit)
    return LinkListOut(
        page_id=snapshot.id,
        links_total=snapshot.links_total,
        links_stored=snapshot.links_stored,
        total=total,
        limit=limit,
        next_cursor=str(next_after) if next_after is not None else None,
        items=[LinkOut.of(link, url) for link, url in rows],
    )


@router.get("/crawls/{crawl_id}/pages/{page_id}/images", response_model=ImageListOut)
def page_images(
    crawl_id: uuid.UUID,
    page_id: int = PageId,
    missing_alt: bool | None = Query(default=None, alias="missingAlt"),
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> ImageListOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    snapshot, _url = service.get_page(session, access, crawl, page_id)
    rows, total, next_after = service.list_images(session, snapshot, missing_alt, _cursor(cursor), limit)
    return ImageListOut(
        page_id=snapshot.id,
        images_total=snapshot.images_total,
        images_stored=snapshot.images_stored,
        total=total,
        limit=limit,
        next_cursor=str(next_after) if next_after is not None else None,
        items=[ImageOut.of(image, src) for image, src in rows],
    )


@router.get("/crawls/{crawl_id}/pages/{page_id}/content")
def page_content(
    crawl_id: uuid.UUID,
    page_id: int = PageId,
    format: Literal["html", "markdown"] = "html",  # noqa: A002 - the query parameter's name
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    """The stored original HTML (exact bytes) or Markdown, checked against its SHA-256 before it is
    sent. Always a plain-text download, never rendered: the page's own scripts never run. A public
    page's full copy is not available unless public_content_downloads is on: what was extracted from
    it is."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    service.get_page(session, access, crawl, page_id)  # 404 or 410 before anything else
    if crawl.mode == "public" and not settings.public_content_downloads:
        audit.record(
            session,
            action="page_content.read",
            outcome="refused",
            organization_id=access.organization.id,
            actor_user_id=access.principal.user.id,
            target_type="page_snapshot",
            target_id=str(page_id),
            detail={"crawl_id": str(crawl.id), "format": format, "code": "public_download_not_allowed"},
        )
        session.commit()
        raise ApiError(
            403,
            "public_download_not_allowed",
            "Full copies of public pages cannot be downloaded. The page's extracted facts, findings and "
            "evidence are available.",
        )
    store = _store(settings)
    if store is None:
        raise ApiError(503, "content_unavailable", "The stored content cannot be read now.")
    data, snapshot, sha = service.read_content(session, access, store, crawl, page_id, format)
    charset = "utf-8"
    if format == "html":
        known = snapshot.encoding or snapshot.http_charset or ""
        charset = known if _CHARSET.match(known) else ""
    media = f"text/plain; charset={charset}" if charset else "text/plain"
    name = f"page-{snapshot.id}.{'html' if format == 'html' else 'md'}.txt"
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-ZoiQuest-Content-SHA256": sha,
        },
    )


@router.get("/crawls/{crawl_id}/results")
def crawl_results(
    crawl_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    """Totals over the crawl's stored pages; null when retention removed them. final is false while
    the crawl runs. progress holds the address counts, kept even after pages are removed."""
    crawl = crawls.get_crawl(session, access, crawl_id)
    return {
        "crawlId": crawl.id,
        "status": crawl.status,
        "final": crawl.status in service.FINISHED,
        "removedAt": crawl.pages_removed_at,
        "pinned": crawl.pinned_at is not None,
        "coverage": coverage_json(crawl),
        "progress": crawls.progress(session, crawl),
        **service.results(session, access, crawl),
    }


@router.get("/sites/{site_id}/comparisons")
def compare(
    site_id: uuid.UUID,
    base: uuid.UUID | None = None,
    target: uuid.UUID | None = None,
    change: Literal["added", "dropped", "changed", "unchanged"] | None = None,
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """Pages of two crawls of a site, matched by address. By default the target is the latest
    completed crawl with stored pages and the base is the pinned baseline, or else the previous
    completed crawl. added: only in the target; dropped: only in the base."""
    site = get_site(session, access, site_id)
    base_crawl, target_crawl, chosen = service.comparison_crawls(session, access, site, base, target)
    base_ref = service.crawl_reference(session, base_crawl)
    target_ref = service.crawl_reference(session, target_crawl)
    result = service.compare(session, access, base_crawl, target_crawl, change, _cursor(cursor), limit)
    return {
        "siteId": site.id,
        "base": base_ref,
        "target": target_ref,
        "baseChosen": chosen,
        "complete": base_ref["coverage"]["state"] == "complete"
        and target_ref["coverage"]["state"] == "complete",
        "notes": service.comparison_notes(base_ref, target_ref),
        "comparedFields": list(service.COMPARED_FIELDS),
        "limit": limit,
        **result,
    }


@router.get("/storage")
def storage(
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    """The organization's stored bytes and budgets, crawl retention, and whether a crawl may start."""
    return service.storage_status(session, access, _store(settings), settings)
