"""A crawl's site structure: click depth, sections and internal links, worked out from its stored
links. Organization members can read it; every query is limited to the organization."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.pages import PageId, _cursor
from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.crawling import service as crawls
from app.crawling.schemas import coverage_view
from app.db.session import get_session
from app.structure import service
from app.structure.schemas import (
    InboundLinkListOut,
    InboundLinkOut,
    StructureOut,
    StructurePageListOut,
    StructurePageOut,
)

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["structure"])

Limit = Query(default=50, ge=1, le=service.MAX_LIMIT)


def _readable(crawl) -> None:
    if crawl.pages_removed_at is not None:
        raise ApiError(
            409,
            "pages_removed",
            "This crawl's pages were removed by retention, so its links are not available.",
        )


@router.get("/crawls/{crawl_id}/structure", response_model=StructureOut)
def get_structure(
    crawl_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> StructureOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    _readable(crawl)
    view = service.structure(session, crawl)
    return StructureOut(
        crawl_id=crawl.id,
        crawl_status=crawl.status,
        coverage=coverage_view(crawl),
        **service.summary(view),
    )


@router.get("/crawls/{crawl_id}/structure/pages", response_model=StructurePageListOut)
def list_structure_pages(
    crawl_id: uuid.UUID,
    depth: int | None = Query(default=None, ge=0, le=1000),
    depth_status: Literal["exact", "at_most", "not_linked", "unknown"] | None = Query(
        default=None, alias="depthStatus"
    ),
    section: str | None = Query(default=None, min_length=1, max_length=300),
    inbound_max: int | None = Query(default=None, alias="inboundMax", ge=0, le=1_000_000),
    url_contains: str | None = Query(default=None, alias="urlContains", min_length=1, max_length=300),
    sort: Literal["depth", "inbound", "url", "outbound"] = "depth",
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> StructurePageListOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    _readable(crawl)
    view = service.structure(session, crawl)
    offset = _cursor(cursor) or 0
    nodes, total, following = service.list_nodes(
        view,
        depth=depth,
        depth_status=depth_status,
        section=section,
        inbound_max=inbound_max,
        url_contains=url_contains,
        sort=sort,
        offset=offset,
        limit=limit,
    )
    return StructurePageListOut(
        crawl_id=crawl.id,
        certain=view.certain,
        total=total,
        limit=limit,
        next_cursor=str(following) if following is not None else None,
        items=[_page(n) for n in nodes],
    )


@router.get("/crawls/{crawl_id}/structure/pages/{page_id}", response_model=StructurePageOut)
def get_structure_page(
    crawl_id: uuid.UUID,
    page_id: int = PageId,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> StructurePageOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    _readable(crawl)
    return _page(service.node_for(service.structure(session, crawl), page_id))


@router.get("/crawls/{crawl_id}/structure/pages/{page_id}/inbound", response_model=InboundLinkListOut)
def list_inbound_links(
    crawl_id: uuid.UUID,
    page_id: int = PageId,
    cursor: str | None = None,
    limit: int = Limit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> InboundLinkListOut:
    crawl = crawls.get_crawl(session, access, crawl_id)
    _readable(crawl)
    node = service.node_for(service.structure(session, crawl), page_id)
    rows, total, following = service.inbound_links(session, crawl, node, _cursor(cursor), limit)
    return InboundLinkListOut(
        page_id=node.page_id,
        url=node.url,
        total=total,
        limit=limit,
        next_cursor=str(following) if following is not None else None,
        items=[
            InboundLinkOut(
                link_id=row[0],
                text=row[1],
                nofollow=row[2],
                element=row[3],
                from_page_id=row[4],
                target_url=row[5],
                from_url=source[0] if source else None,
                from_http_status=source[1] if source else None,
            )
            for row, source in rows
        ],
    )


def _page(n: service.PageNode) -> StructurePageOut:
    return StructurePageOut(
        page_id=n.page_id,
        url=n.url,
        title=n.title,
        http_status=n.http_status,
        section=n.section,
        click_depth=n.depth,
        depth_status=n.depth_status,
        inbound_followed=n.inbound_followed,
        inbound_nofollow=n.inbound_nofollow,
        outbound_internal=n.outbound_internal,
        outbound_external=n.outbound_external,
        in_sitemap=n.in_sitemap,
        indexable=n.indexable,
        links_cut_off=n.links_cut_off,
        is_home=n.is_home,
    )
