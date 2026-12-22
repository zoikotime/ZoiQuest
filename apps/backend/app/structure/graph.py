"""The internal link graph of a crawl's stored pages, and click depth.

Click depth is the fewest followed links from the home page to a page. It is worked out from the
links the crawl stored, never from the order in which the crawler found addresses. A link counts when
it is internal and has no rel="nofollow", on a page whose robots meta tag or X-Robots-Tag header does
not say nofollow. A redirect is not a click: an address that redirects passes its depth to the
address it leads to.

Depths found from incomplete data (a partial crawl, or pages whose links were cut off) can only be
too large, never too small: a missing link could only give a shorter path. A depth at or below a
limit is therefore certain on any crawl; a larger depth, or no path at all, is certain only when the
crawl's coverage is complete and no page's links were cut off.
"""

from collections import deque
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.checks.context import Address, CrawlContext, normal
from app.models import PageLink, PageSnapshot, SiteUrl


@dataclass
class LinkGraph:
    """Links of the crawl's stored pages, by the linking address (crawl_url_id): the normal
    addresses of internal targets by followed and by rel="nofollow" links, and the number of distinct
    external targets."""

    followed: dict[int, set[str]] = field(default_factory=dict)
    nofollow: dict[int, set[str]] = field(default_factory=dict)
    external: dict[int, int] = field(default_factory=dict)


def load_graph(session: Session | None, crawl_id, organization_id) -> LinkGraph:
    """One row per distinct (page, kind, nofollow, target without its fragment), from the database."""
    graph = LinkGraph()
    if session is None:
        return graph
    target = func.split_part(SiteUrl.url, "#", 1)
    rows = session.execute(
        select(PageSnapshot.crawl_url_id, PageLink.kind, PageLink.nofollow, target)
        .distinct()
        .select_from(PageLink)
        .join(SiteUrl, SiteUrl.id == PageLink.target_url_id)
        .join(
            PageSnapshot,
            (PageSnapshot.id == PageLink.snapshot_id)
            & (PageSnapshot.organization_id == PageLink.organization_id),
        )
        .where(
            PageLink.organization_id == organization_id,
            PageLink.kind.in_(("internal", "external")),
            PageSnapshot.crawl_id == crawl_id,
            PageSnapshot.organization_id == organization_id,
        )
    )
    externals: dict[int, set[str]] = {}
    for source, kind, nofollow, url in rows:
        if kind == "external":
            externals.setdefault(source, set()).add(url)
            continue
        key = normal(url)
        if key is None:
            continue
        (graph.nofollow if nofollow else graph.followed).setdefault(source, set()).add(key)
    graph.external = {source: len(urls) for source, urls in externals.items()}
    return graph


@dataclass(frozen=True)
class Depths:
    """Click depth by address id, and for each reached address the address it was reached from
    (None for the home page), so the shortest path can be shown."""

    depth: dict[int, int]
    parent: dict[int, int | None]

    def path(self, address_id: int, by_id: dict[int, Address], limit: int = 12) -> list[str]:
        """The addresses from the home page to this one, at most `limit` of them (the last ones)."""
        chain: list[str] = []
        current: int | None = address_id
        seen: set[int] = set()
        while current is not None and current not in seen:
            seen.add(current)
            address = by_id.get(current)
            if address is not None:
                chain.append(address.url)
            current = self.parent.get(current)
        chain.reverse()
        return chain[-limit:]


def nofollow_pages(context: CrawlContext) -> set[int]:
    """Pages whose robots meta tag or X-Robots-Tag header says nofollow for all crawlers."""
    return {address_id for address_id, page in context.pages.items() if "nofollow" in page.directives()}


def click_depths(context: CrawlContext, graph: LinkGraph) -> Depths:
    """Fewest followed links from the home page to each address the links reach (0-1 breadth-first
    search: a link adds one click, a redirect none)."""
    home = next((a for a in context.addresses if a.is_home), None)
    if home is None:
        return Depths({}, {})
    blocked = nofollow_pages(context)
    depth: dict[int, int] = {home.id: 0}
    parent: dict[int, int | None] = {home.id: None}
    queue: deque[int] = deque([home.id])
    by_id = {a.id: a for a in context.addresses}
    while queue:
        current = queue.popleft()
        address = by_id[current]
        here = depth[current]
        # A redirect leads to its target at the same depth.
        if address.is_redirect and address.final_url:
            target = context.address_at(normal(address.final_url))
            if target is not None and (target.id not in depth or depth[target.id] > here):
                depth[target.id] = here
                parent[target.id] = current
                queue.appendleft(target.id)
        if current in blocked:
            continue
        for url in graph.followed.get(current, ()):
            target = context.address_at(url)
            if target is None or target.id == current:
                continue
            if target.id not in depth or depth[target.id] > here + 1:
                depth[target.id] = here + 1
                parent[target.id] = current
                queue.append(target.id)
    return Depths(depth, parent)


def links_cut_off(context: CrawlContext) -> bool:
    """Some stored page has more links than were stored, so the graph is missing links."""
    return any(page.links_stored < page.links_total for page in context.pages.values())
