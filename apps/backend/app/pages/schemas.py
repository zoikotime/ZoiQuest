"""Response shapes for stored pages. JSON field names are camelCase, as in the console."""

from datetime import datetime

from app.models import PageImage, PageLink, PageSnapshot
from app.pages import service
from app.sites.schemas import Schema


class ContentStateOut(Schema):
    """stored, unavailable (should be stored but cannot be read now), not_generated (with reason
    too_large or not_attempted) or failed. bytes is the original size when known."""

    state: str
    reason: str | None = None
    bytes: int | None = None


class PageFactsOut(Schema):
    """What was read from the page's HTML. The whole object is null when the HTML could not be read."""

    title: str | None
    title_count: int
    description: str | None
    description_count: int
    canonical: str | None
    language: str | None
    word_count: int | None
    h1: list[str]
    noindex: bool
    nofollow: bool
    # likely, possible or unlikely: an estimate of whether the content needs JavaScript to appear.
    javascript_dependence: str | None


class PageOut(Schema):
    id: int
    url: str
    fetched_at: datetime
    http_status: int | None
    content_type: str | None
    raw_bytes: int
    # True when the site answered 304 and the stored copy was processed again.
    not_modified: bool
    extraction: str
    extractor_version: str
    facts: PageFactsOut | None
    links_total: int
    links_stored: int
    images_total: int
    images_stored: int
    # Only on a single page: whether its files are present (a list does not check files).
    html: ContentStateOut | None = None
    markdown: ContentStateOut

    @classmethod
    def of(cls, snapshot: PageSnapshot, url: str, states: dict | None = None) -> "PageOut":
        signals = snapshot.signals or {}
        facts = None
        if service.has_facts(snapshot):
            found = service.directives(signals)
            facts = PageFactsOut(
                title=snapshot.title,
                title_count=snapshot.title_count,
                description=snapshot.description,
                description_count=snapshot.description_count,
                canonical=snapshot.canonical,
                language=snapshot.language,
                word_count=snapshot.word_count,
                h1=list((signals.get("headings") or {}).get("h1") or []),
                noindex="noindex" in found,
                nofollow="nofollow" in found,
                javascript_dependence=service.javascript_dependence(signals),
            )
        state, reason = service.markdown_state(snapshot)
        return cls(
            id=snapshot.id,
            url=url,
            fetched_at=snapshot.fetched_at,
            http_status=snapshot.http_status,
            content_type=snapshot.content_type,
            raw_bytes=snapshot.raw_bytes,
            not_modified=snapshot.not_modified,
            extraction=snapshot.extraction,
            extractor_version=snapshot.extractor_version,
            facts=facts,
            links_total=snapshot.links_total,
            links_stored=snapshot.links_stored,
            images_total=snapshot.images_total,
            images_stored=snapshot.images_stored,
            html=ContentStateOut(**states["html"]) if states else None,
            markdown=ContentStateOut(**states["markdown"])
            if states
            else ContentStateOut(state=state, reason=reason),
        )


class PageDetailOut(PageOut):
    crawl_id: str
    encoding: str | None
    encoding_source: str | None
    http_charset: str | None
    etag: str | None
    last_modified: datetime | None
    # Every extracted signal, as the extractor version recorded it.
    signals: dict
    problems: list[str]
    notes: list[str]

    @classmethod
    def detail(cls, snapshot: PageSnapshot, url: str, states: dict) -> "PageDetailOut":
        base = PageOut.of(snapshot, url, states)
        signals = snapshot.signals or {}
        return cls(
            **base.model_dump(),
            crawl_id=str(snapshot.crawl_id),
            encoding=snapshot.encoding,
            encoding_source=snapshot.encoding_source,
            http_charset=snapshot.http_charset,
            etag=snapshot.etag,
            last_modified=snapshot.last_modified,
            signals=signals,
            problems=list(signals.get("problems") or []),
            notes=list(signals.get("notes") or []),
        )


class PageListOut(Schema):
    """state: stored, in_progress (the crawl is still running) or removed (retention removed the
    pages; items is then empty and total null)."""

    crawl_id: str
    state: str
    removed_at: datetime | None
    total: int | None
    limit: int
    next_cursor: str | None
    items: list[PageOut]


class LinkOut(Schema):
    position: int
    url: str
    kind: str
    element: str
    text: str | None
    nofollow: bool
    rel: list[str]

    @classmethod
    def of(cls, link: PageLink, url: str) -> "LinkOut":
        return cls(
            position=link.position,
            url=url,
            kind=link.kind,
            element=link.element,
            text=link.text,
            nofollow=link.nofollow,
            rel=link.rel or [],
        )


class LinkListOut(Schema):
    """linksTotal counts every link on the page; only linksStored were kept (the per-page limit)."""

    page_id: int
    links_total: int
    links_stored: int
    total: int
    limit: int
    next_cursor: str | None
    items: list[LinkOut]


class ImageOut(Schema):
    position: int
    # null: the image has no address.
    src: str | None
    # null: no alt attribute; "": an empty one (a decorative image).
    alt: str | None
    has_size: bool
    srcset: bool
    loading: str | None

    @classmethod
    def of(cls, image: PageImage, src: str | None) -> "ImageOut":
        return cls(
            position=image.position,
            src=src,
            alt=image.alt,
            has_size=image.has_size,
            srcset=image.srcset,
            loading=image.loading,
        )


class ImageListOut(Schema):
    page_id: int
    images_total: int
    images_stored: int
    total: int
    limit: int
    next_cursor: str | None
    items: list[ImageOut]
