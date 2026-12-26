"""Response shapes for a crawl's structure. JSON field names are camelCase, as in the console."""

import uuid

from app.crawling.schemas import CoverageOut
from app.sites.schemas import Schema


class DepthBucketOut(Schema):
    depth: int
    pages: int


class DepthSummaryOut(Schema):
    """Pages by click depth. Depths up to exactUpTo are exact (all of them when it is null); deeper
    ones are upper bounds, and counts that need exact depths are then null rather than 0."""

    limit: int
    buckets: list[DepthBucketOut]
    max: int | None
    exact_up_to: int | None = None
    deeper_than_limit: int | None
    not_linked: int | None
    unknown: int


class LinkTotalsOut(Schema):
    internal_followed: int
    internal_nofollow: int
    external: int
    pages_with_links_cut_off: int


class InboundSummaryOut(Schema):
    """Pages (the home page apart) with no, or one, followed internal link from another page. Null
    when the data is incomplete, because an unseen page could link to them."""

    pages_without_followed_inbound: int | None
    pages_with_one_followed_inbound: int | None


class SectionOut(Schema):
    section: str
    pages: int
    average_depth: float | None
    max_depth: int | None
    inbound_followed: int


class StructureOut(Schema):
    crawl_id: uuid.UUID
    crawl_status: str
    coverage: CoverageOut
    # True when coverage is complete and no page's links were cut off: depths are then exact.
    certain: bool
    pages_read: int
    addresses: int
    not_read: int
    depth: DepthSummaryOut
    links: LinkTotalsOut
    inbound: InboundSummaryOut
    sections: list[SectionOut]
    sections_total: int


class StructurePageOut(Schema):
    page_id: int
    url: str
    title: str | None
    http_status: int | None
    section: str
    click_depth: int | None
    # exact, at_most (a path was found in incomplete data), not_linked or unknown.
    depth_status: str
    inbound_followed: int
    inbound_nofollow: int
    outbound_internal: int
    outbound_external: int
    in_sitemap: bool | None
    indexable: bool
    links_cut_off: bool
    is_home: bool


class StructurePageListOut(Schema):
    crawl_id: uuid.UUID
    certain: bool
    total: int
    limit: int
    next_cursor: str | None
    items: list[StructurePageOut]


class InboundLinkOut(Schema):
    link_id: int
    from_page_id: int
    from_url: str | None
    from_http_status: int | None
    target_url: str
    text: str | None
    element: str
    nofollow: bool


class InboundLinkListOut(Schema):
    page_id: int
    url: str
    total: int
    limit: int
    next_cursor: str | None
    items: list[InboundLinkOut]
