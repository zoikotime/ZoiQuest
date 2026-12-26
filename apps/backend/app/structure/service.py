"""A crawl's structure, worked out when read from the links its pages stored: click depth, inbound and
outbound links of each page, sections and link totals. Nothing is stored; results of finished crawls
are kept in memory for a few crawls, since their stored links do not change.

Depth is reported with how sure it is: exact (coverage complete and no page's links cut off, or no
larger than the depth up to which no unseen link could give a shorter path; see
app.structure.graph.exact_up_to), at_most (a path was found but links may be missing, so the true
depth can only be smaller), not_linked (no followed link reaches the page, and no unseen link could)
or unknown (no path found in incomplete data). An unknown depth is null, never 0.
"""

import threading
import uuid
from collections import Counter, OrderedDict
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.checks.context import CrawlContext, load, normal
from app.checks.rules.common import directive_for
from app.checks.rules.links import DEEP_PAGE_CLICKS
from app.core.errors import ApiError
from app.models import Crawl, PageLink, PageSnapshot, SiteUrl
from app.structure.graph import exact_up_to, links_cut_off, nofollow_pages

MAX_LIMIT = 200
SECTIONS_SHOWN = 25
_CACHE_SIZE = 4
_cache: "OrderedDict[tuple, Structure]" = OrderedDict()
_lock = threading.Lock()


@dataclass(frozen=True)
class PageNode:
    page_id: int  # the snapshot id, as in the pages API
    address_id: int
    url: str
    title: str | None
    http_status: int | None
    section: str
    depth: int | None
    depth_status: str  # exact, at_most, not_linked or unknown
    inbound_followed: int
    inbound_nofollow: int
    outbound_internal: int
    outbound_external: int
    in_sitemap: bool | None
    indexable: bool
    links_cut_off: bool
    is_home: bool


@dataclass(frozen=True)
class Structure:
    crawl_id: uuid.UUID
    certain: bool  # coverage complete and no page's links cut off
    # Depths up to this one are exact; None when every depth is (see graph.exact_up_to).
    depth_exact_up_to: int | None
    pages: list[PageNode]
    addresses_total: int
    not_read: int
    internal_followed: int  # distinct (page, target) followed links
    internal_nofollow: int
    external: int
    pages_links_cut_off: int


def section_of(url: str) -> str:
    """The first segment of the address's path, such as /blog/; / for pages at the top level."""
    path = urlsplit(url).path or "/"
    parts = [p for p in path.split("/") if p]
    if len(parts) <= 1 and not path.endswith("/"):
        return "/"
    return f"/{parts[0]}/" if parts else "/"


def _build(context: CrawlContext) -> Structure:
    graph = context.link_graph()
    depths = context.click_depths()
    certain = context.coverage_complete and not links_cut_off(context)
    up_to = None if certain else exact_up_to(context, graph, depths)
    blocked = nofollow_pages(context)
    # Distinct linking pages per target. A page's links to itself do not count, every link on a page
    # whose robots directives say nofollow counts as a nofollow link, and a link to an address that
    # redirects to a page counts for that page too (as in the sitemap-only rule).
    followed_from: dict[str, set[int]] = {}
    nofollow_from: dict[str, set[int]] = {}
    for source in set(graph.followed) | set(graph.nofollow):
        followed = graph.followed.get(source, set())
        nofollow = graph.nofollow.get(source, set()) - followed
        if source in blocked:
            followed, nofollow = set(), followed | nofollow
        for url in followed:
            followed_from.setdefault(url, set()).add(source)
        for url in nofollow:
            nofollow_from.setdefault(url, set()).add(source)
    for address in context.addresses:
        target = context.address_at(normal(address.final_url)) if address.is_redirect else None
        if target is not None and target.id != address.id:
            followed_from.setdefault(target.url, set()).update(followed_from.get(address.url, ()))
            nofollow_from.setdefault(target.url, set()).update(nofollow_from.get(address.url, ()))

    def inbound(sources: dict[str, set[int]], address) -> int:
        return len(sources.get(address.url, set()) - {address.id})

    nodes: list[PageNode] = []
    for address in context.addresses:
        page = context.pages.get(address.id)
        if page is None:
            continue
        depth = depths.depth.get(address.id)
        if depth is not None:
            status = "exact" if up_to is None or depth <= up_to else "at_most"
        else:
            status = "not_linked" if up_to is None else "unknown"
        internal = graph.followed.get(address.id, set()) | graph.nofollow.get(address.id, set())
        nodes.append(
            PageNode(
                page_id=page.snapshot_id,
                address_id=address.id,
                url=address.url,
                title=page.title,
                http_status=address.http_status,
                section=section_of(address.url),
                depth=depth,
                depth_status=status,
                inbound_followed=inbound(followed_from, address),
                inbound_nofollow=len(
                    nofollow_from.get(address.url, set())
                    - followed_from.get(address.url, set())
                    - {address.id}
                ),
                outbound_internal=len(internal),
                outbound_external=graph.external.get(address.id, 0),
                in_sitemap=address.in_sitemap,
                indexable=not directive_for(page, "noindex"),
                links_cut_off=page.links_stored < page.links_total,
                is_home=address.is_home,
            )
        )
    return Structure(
        crawl_id=context.crawl_id,
        certain=certain,
        depth_exact_up_to=up_to,
        pages=nodes,
        addresses_total=len(context.addresses),
        not_read=len(context.addresses) - len(nodes),
        internal_followed=sum(len(t) for t in graph.followed.values()),
        internal_nofollow=sum(len(t - graph.followed.get(s, set())) for s, t in graph.nofollow.items()),
        external=sum(graph.external.values()),
        pages_links_cut_off=sum(1 for n in nodes if n.links_cut_off),
    )


def structure(session: Session, crawl: Crawl) -> Structure:
    """The crawl's structure. A running crawl is worked out on every request; a finished one is kept."""
    if crawl.status not in ("completed", "cancelled", "failed"):
        return _build(load(session, crawl))
    key = (crawl.id, crawl.pages_removed_at, crawl.coverage_basis, crawl.effective_coverage)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    built = _build(load(session, crawl))
    with _lock:
        _cache[key] = built
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return built


def summary(view: Structure) -> dict:
    """Totals for the structure page: pages by depth, sections, links. Missing data is null."""
    depths = Counter(n.depth for n in view.pages if n.depth is not None)
    known = [n for n in view.pages if n.depth is not None]
    # Every depth found is exact, and pages no followed link reaches are not linked.
    exact = view.depth_exact_up_to is None
    not_home = [n for n in view.pages if not n.is_home]
    sections: dict[str, list[PageNode]] = {}
    for node in view.pages:
        sections.setdefault(node.section, []).append(node)
    ranked = sorted(sections.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return {
        "certain": view.certain,
        "pages_read": len(view.pages),
        "addresses": view.addresses_total,
        "not_read": view.not_read,
        "depth": {
            "limit": DEEP_PAGE_CLICKS,
            "buckets": [{"depth": d, "pages": depths[d]} for d in sorted(depths)],
            "max": max(depths) if depths else None,
            # Depths up to this are exact; null when all are.
            "exact_up_to": view.depth_exact_up_to,
            # Found depths beyond exact_up_to are upper bounds, so the count needs them all exact.
            "deeper_than_limit": sum(1 for n in known if n.depth > DEEP_PAGE_CLICKS) if exact else None,
            # Pages no followed link reaches: a count only when no unseen link could reach them.
            "not_linked": sum(1 for n in view.pages if n.depth_status == "not_linked") if exact else None,
            "unknown": sum(1 for n in view.pages if n.depth_status == "unknown"),
        },
        "links": {
            "internal_followed": view.internal_followed,
            "internal_nofollow": view.internal_nofollow,
            "external": view.external,
            "pages_with_links_cut_off": view.pages_links_cut_off,
        },
        "inbound": {
            "pages_without_followed_inbound": (
                sum(1 for n in not_home if n.inbound_followed == 0) if view.certain else None
            ),
            "pages_with_one_followed_inbound": (
                sum(1 for n in not_home if n.inbound_followed == 1) if view.certain else None
            ),
        },
        "sections": [
            {
                "section": name,
                "pages": len(nodes),
                "average_depth": (
                    round(sum(n.depth for n in nodes if n.depth is not None) / k, 2)
                    if (k := sum(1 for n in nodes if n.depth is not None))
                    else None
                ),
                "max_depth": max((n.depth for n in nodes if n.depth is not None), default=None),
                "inbound_followed": sum(n.inbound_followed for n in nodes),
            }
            for name, nodes in ranked[:SECTIONS_SHOWN]
        ],
        "sections_total": len(sections),
    }


SORTS = ("depth", "inbound", "url", "outbound")


def list_nodes(
    view: Structure,
    *,
    depth: int | None,
    depth_status: str | None,
    section: str | None,
    inbound_max: int | None,
    url_contains: str | None = None,
    sort: str,
    offset: int,
    limit: int,
) -> tuple[list[PageNode], int, int | None]:
    nodes = view.pages
    if depth is not None:
        nodes = [n for n in nodes if n.depth == depth]
    if depth_status is not None:
        nodes = [n for n in nodes if n.depth_status == depth_status]
    if section is not None:
        nodes = [n for n in nodes if n.section == section]
    if inbound_max is not None:
        nodes = [n for n in nodes if n.inbound_followed <= inbound_max]
    if url_contains:
        needle = url_contains.lower()
        nodes = [n for n in nodes if needle in n.url.lower()]
    big = 1 << 30
    keys = {
        "depth": lambda n: (-(n.depth if n.depth is not None else big), n.url),
        "inbound": lambda n: (n.inbound_followed, n.url),
        "outbound": lambda n: (-n.outbound_internal, n.url),
        "url": lambda n: (n.url,),
    }
    nodes = sorted(nodes, key=keys[sort])
    page = nodes[offset : offset + limit]
    following = offset + limit if offset + limit < len(nodes) else None
    return page, len(nodes), following


def node_for(view: Structure, page_id: int) -> PageNode:
    found = next((n for n in view.pages if n.page_id == page_id), None)
    if found is None:
        raise ApiError(404, "not_found", "Not found.")
    return found


def inbound_links(
    session: Session, crawl: Crawl, node: PageNode, after: int | None, limit: int
) -> tuple[list, int, int | None]:
    """The stored links of the crawl's pages that point at this page (its fragment-free address), with
    the linking page, anchor text and nofollow, ordered by link id."""
    target = func.split_part(SiteUrl.url, "#", 1)
    base = (
        select(PageLink.id, PageLink.text, PageLink.nofollow, PageLink.element, PageSnapshot.id, SiteUrl.url)
        .select_from(PageLink)
        .join(SiteUrl, SiteUrl.id == PageLink.target_url_id)
        .join(
            PageSnapshot,
            (PageSnapshot.id == PageLink.snapshot_id)
            & (PageSnapshot.organization_id == PageLink.organization_id),
        )
        .where(
            PageLink.organization_id == crawl.organization_id,
            PageSnapshot.organization_id == crawl.organization_id,
            PageSnapshot.crawl_id == crawl.id,
            PageLink.kind == "internal",
            target.in_(_spellings(node.url)),
            PageSnapshot.id != node.page_id,
        )
    )
    total = session.scalar(select(func.count()).select_from(base.subquery()))
    query = base.order_by(PageLink.id).limit(limit + 1)
    if after is not None:
        query = query.where(PageLink.id > after)
    rows = session.execute(query).all()
    following = rows[limit - 1][0] if len(rows) > limit else None
    rows = rows[:limit]
    sources = _source_urls(session, crawl, [r[4] for r in rows])
    return [(r, sources.get(r[4])) for r in rows], total or 0, following


def _spellings(url: str) -> list[str]:
    """The stored forms of an address that the crawler treats as the same: with and without a
    trailing slash on the path's end are different addresses, so only the address itself and its
    normal form are matched."""
    return sorted({url, normal(url) or url})


def _source_urls(
    session: Session, crawl: Crawl, snapshot_ids: list[int]
) -> dict[int, tuple[str, int | None]]:
    if not snapshot_ids:
        return {}
    from app.models import CrawlUrl

    rows = session.execute(
        select(PageSnapshot.id, CrawlUrl.url, CrawlUrl.http_status)
        .join(CrawlUrl, CrawlUrl.id == PageSnapshot.crawl_url_id)
        .where(
            PageSnapshot.id.in_(snapshot_ids),
            PageSnapshot.organization_id == crawl.organization_id,
            CrawlUrl.crawl_id == crawl.id,
        )
    ).all()
    return {snapshot_id: (url, status) for snapshot_id, url, status in rows}
