"""What a check run reads: one crawl's addresses and stored page facts, loaded once.

Nothing here contacts the site or reads stored page content; checks work on the facts the crawl
recorded. Each address is classified once, so every rule counts the same address the same way:

- a page: an HTML page that was read, with its stored facts;
- not checked, with a reason: the crawl did not reach it, could not read it, or robots.txt kept
  it out, so nothing can be said about it;
- not applicable, with a reason: it is not a page a content rule applies to (a redirect, an
  error page, a link to another form of the site, a file that is not HTML, or robots.txt or a
  sitemap the crawl read as such).

An address that names robots.txt or a sitemap the crawl fetched as such is that file, not a page,
also in crawls made before the crawler recorded it so: there it may be stored as left out by a
limit, and is read as the file instead (app.crawling.review). The stored row is not changed.
"""

import dataclasses
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from sqlalchemy import distinct, func, select
from sqlalchemy.dialects.postgresql import array_agg
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.crawling import robots
from app.crawling.definitions import LIMIT_REASONS
from app.crawling.review import supporting_resources
from app.fetching.url_policy import UrlRefused, parse_url
from app.models import (
    ContentBlob,
    Crawl,
    CrawlSitemap,
    CrawlUrl,
    LinkCheck,
    PageImage,
    PageLink,
    PageRender,
    PageSnapshot,
    Site,
    SiteUrl,
)
from app.processing.html import directives_from
from app.storage.content_store import ContentStore, StorageError, content_store

# Fetch outcomes after which the page's content is unknown.
FETCH_FAILED = ("timeout", "network_error", "too_large", "refused", "unexpected_not_modified")
REDIRECT_FAILED = ("redirect_limit", "redirect_loop")
EXCLUDED = ("excluded", "outside_site", "site_variant")

# Reasons a subject was not checked, or does not apply. Codes are part of the API.
NOT_CRAWLED = "not_crawled"  # a limit, cancellation or an early end left it out
BLOCKED_BY_ROBOTS = "blocked_by_robots"  # robots.txt kept ZoiQuestBot out
# A public crawl did not store or analyse the page: the site reserves its text and data mining rights.
TDM_RESERVED = "tdm_reserved"
FETCH_FAILED_REASON = "fetch_failed"
EXTRACTION_FAILED = "extraction_failed"
NOT_STORED = "not_stored"
PAGES_REMOVED = "pages_removed"
# Not checked because there was no page to look at: it was not read, or its stored copy is gone.
PAGE_NOT_READ = (
    NOT_CRAWLED, BLOCKED_BY_ROBOTS, TDM_RESERVED, FETCH_FAILED_REASON, EXTRACTION_FAILED, NOT_STORED,
    PAGES_REMOVED,
)  # fmt: skip
JAVASCRIPT_LIKELY = "javascript_likely"
REFUSED_BY_POLICY = "refused_by_policy"
# The page was read by an earlier extractor version that did not record what the rule needs.
OLDER_EXTRACTOR = "older_extractor"
# The crawl started before it recorded what the rule needs (redirect steps, sitemap membership,
# refused sitemap entries or robots.txt): unknown, never taken as absent.
NOT_RECORDED = "not_recorded"
REDIRECT_STATUSES = (301, 302, 303, 307, 308)  # ZoiQuest's own address checks stopped the request


def normal(url: str | None) -> str | None:
    """The crawler's normal form of an address (fragment removed), or None when it cannot be read."""
    if not url:
        return None
    return _normal(url.split("#", 1)[0])


def refresh_target(address: "Address", page: "Page") -> str | None:
    """Where the page's meta refresh sends visitors at once (0 seconds, to another address), or None.
    Search engines treat such a refresh as a permanent redirect, so the page is a stub, not a page of
    its own; one that waits first leaves the page in place for its visitors, as a temporary redirect."""
    refresh = page.signal("meta_refresh")
    if not refresh or refresh.get("delay") != 0:
        return None
    target = normal(refresh.get("url"))
    return target if target and target != address.url else None


@lru_cache(maxsize=65_536)  # rules ask for the same addresses many times
def _normal(url: str) -> str | None:
    try:
        return parse_url(url).url
    except UrlRefused:
        return None


@dataclass(frozen=True)
class Address:
    id: int
    url: str
    status: str
    reason: str | None
    http_status: int | None
    source: str
    fetched_at: datetime | None
    message: str | None
    final_url: str | None = None  # where a redirect led, when it led elsewhere
    redirects: int = 0  # redirect steps followed
    elapsed_ms: int | None = None  # time of the whole request, redirects included
    redirect_chain: list | None = None  # [{"url", "status"}] when it redirected (records_version 1)
    in_sitemap: bool | None = None  # None when the crawl did not record it

    @property
    def is_home(self) -> bool:
        return self.source == "seed"

    @property
    def is_redirect(self) -> bool:
        """The address itself answered with a redirect status. 304 (not modified) is not one."""
        return self.http_status in REDIRECT_STATUSES


@dataclass(frozen=True)
class Page:
    """A stored page's facts, as its extractor recorded them."""

    snapshot_id: int
    crawl_url_id: int
    http_status: int | None
    extraction: str
    extractor_version: str
    title: str | None
    title_count: int
    canonical: str | None
    signals: dict
    description: str | None = None
    description_count: int = 0
    language: str | None = None
    raw_bytes: int = 0
    links_total: int = 0
    links_stored: int = 0
    images_total: int = 0
    images_stored: int = 0
    html_blob_id: int | None = None  # the stored HTML; identical HTML shares one copy
    http_charset: str | None = None  # from Content-Type, to decode the stored HTML again

    def extracted_by(self, version: int) -> bool:
        """True when the page was read by this extractor version or a later one."""
        try:
            return int(self.extractor_version) >= version
        except (TypeError, ValueError):
            return False

    @property
    def canonical_in_use(self) -> str | None:
        """The canonical search engines use: the first canonical tag, else (from extractor version 3)
        the first canonical in the HTTP Link header."""
        if self.canonical:
            return self.canonical
        header = (self.signals or {}).get("http_link") if self.extracted_by(3) else None
        if isinstance(header, dict):
            return next((c for c in header.get("canonicals") or [] if isinstance(c, str)), None)
        return None

    def signal(self, name: str, default=None):
        value = (self.signals or {}).get(name)
        return default if value is None else value

    @property
    def javascript(self) -> str:
        """likely, possible or unlikely that the page's content needs JavaScript (an estimate)."""
        return ((self.signals or {}).get("javascript") or {}).get("dependence") or "unlikely"

    def directives(self, agent: str = "robots") -> set[str]:
        """robots directives for all crawlers (agent "robots") or for one crawler by name."""
        signals = self.signals or {}
        return directives_from(signals.get("robots_meta") or {}, signals.get("x_robots_tag"), agent)


@dataclass(frozen=True)
class Image:
    src: str | None  # None: the image has no address
    alt: str | None  # None: no alt attribute; "": an empty one
    has_size: bool
    srcset: bool


@dataclass(frozen=True)
class SitemapRecord:
    url: str
    source: str  # robots, default or index
    status: str  # read, invalid, failed or skipped
    http_status: int | None
    entries: int
    message: str | None
    # Refused entries (count and the first ones) and entries left unrecorded by the discovery
    # limit; None when the crawl did not record them.
    rejected: int | None = None
    rejected_entries: list | None = None
    not_recorded: int | None = None


@dataclass(frozen=True)
class RobotsCopy:
    """The crawl's stored robots.txt. state: stored (text holds it), no_file (the site had none,
    or it could not be read, so there was nothing to store), not_recorded (the crawl predates
    storing it), not_stored (storing it failed) or unreadable (the stored copy is missing or
    damaged)."""

    state: str
    text: str | None = None


@dataclass(frozen=True)
class LinkSources:
    """The stored pages that link to one address: how many, and the first of them (address ids)."""

    pages: int
    first: tuple[int, ...] = ()


@dataclass(frozen=True)
class FollowedSources:
    """Pages linking to one address: by at least one followed link (count, the first address ids),
    and by rel="nofollow" links (count, the first address ids)."""

    followed: int = 0
    followed_first: tuple[int, ...] = ()
    nofollow: int = 0
    nofollow_first: tuple[int, ...] = ()


@dataclass(frozen=True)
class Classified:
    kind: str  # page, not_checked or not_applicable
    reason: str | None = None
    page: Page | None = None


@dataclass
class CrawlContext:
    crawl_id: uuid.UUID
    organization_id: uuid.UUID
    mode: str
    site_id: uuid.UUID
    # The crawl's coverage to use: the recorded value, or a review's when it recomputed it.
    coverage: str | None
    coverage_reason: str | None
    pages_removed: bool
    addresses: list[Address]
    pages: dict[int, Page]  # by crawl_url_id
    site_origin: str = ""
    robots_status: str | None = None  # not_fetched, found, none or unreachable
    robots_http_status: int | None = None
    sitemaps_done: bool = True
    sitemaps: list[SitemapRecord] = field(default_factory=list)
    # Loaded on first use, by snapshot id; tests may set them directly.
    images_by_snapshot: dict[int, list[Image]] | None = None
    site_variant_links_by_snapshot: dict[int, list[str]] | None = None
    session: Session | None = None
    records_version: int | None = None  # see app.crawling.definitions.RECORDS_VERSION
    robots_blob_id: int | None = None
    robots_copy_loaded: RobotsCopy | None = None  # loaded on first use; tests may set it
    store: ContentStore | None = None
    # Internal link targets, by the target's normal address: (pages linking, the first of their
    # address ids). Loaded on first use; tests may set it.
    internal_links_loaded: dict[str, LinkSources] | None = None
    robots_rules: dict[str, robots.RobotsRules] = field(default_factory=dict)
    addresses_by_url: dict[str, Address] | None = None
    coverage_basis: str | None = None  # recorded, unchanged, recomputed, outdated or not_reviewed
    # Followed internal links by target (rel="nofollow" apart). Loaded on first use; tests may set it.
    followed_links_loaded: dict[str, "FollowedSources"] | None = None
    # The link graph and click depths (app.structure.graph). Loaded on first use; tests may set them.
    link_graph_loaded: object | None = None
    click_depths_loaded: object | None = None
    # Main text of each read page (app.checks.content_text). Loaded on first use; tests may set it.
    main_texts_loaded: dict | None = None
    # Their joined text, kept when main_texts() reads them, so an analysis after the rules on the
    # same context (a live update) reads no page again.
    main_joined_loaded: dict[int, str] | None = None
    # JavaScript rendering (app.collection.rendering): the crawl's mode (None before rendering
    # existed) and its renders by crawl_url_id; the link and image checks' summary and results.
    render_mode: str | None = None
    rendering: dict | None = None
    verification: dict | None = None
    renders_loaded: dict[int, "Render"] | None = None
    link_checks_loaded: dict[tuple[str, str], "CheckedUrl"] | None = None
    external_links_by_snapshot: dict[int, list[str]] | None = None
    # Text blocks of stored copies (app.checks.content_text.BlockCache), shared by the runs over one
    # crawl so each copy is read once: the live results while it runs, then its final results.
    blocks_cache: object | None = None

    @property
    def coverage_complete(self) -> bool:
        return self.coverage == "complete"

    @property
    def robots_url(self) -> str:
        return self.site_origin + "/robots.txt"

    def recorded(self, version: int = 1) -> bool:
        """True when the crawl recorded the crawl-level data of this records version."""
        return self.records_version is not None and self.records_version >= version

    def robots_copy(self) -> RobotsCopy:
        if self.robots_copy_loaded is None:
            self.robots_copy_loaded = self._load_robots_copy()
        return self.robots_copy_loaded

    def robots_for(self, agent: str) -> robots.RobotsRules | None:
        """The stored robots.txt's rules for a crawler such as googlebot or bingbot (its own group,
        else the "*" group, as RFC 9309 sets out); None when there is no stored copy."""
        copy = self.robots_copy()
        if copy.state != "stored":
            return None
        if agent not in self.robots_rules:
            self.robots_rules[agent] = robots.parse(copy.text, agent)
        return self.robots_rules[agent]

    def address_at(self, url: str | None) -> Address | None:
        """The crawl's address with this normal form, if the crawl recorded it."""
        if self.addresses_by_url is None:
            self.addresses_by_url = {a.url: a for a in self.addresses}
        return self.addresses_by_url.get(url) if url else None

    def internal_links(self) -> dict[str, "LinkSources"]:
        """Every internal link target of the crawl's stored pages, with the pages linking to it."""
        if self.internal_links_loaded is None:
            self.internal_links_loaded = _load_internal_links(
                self.session, self.crawl_id, self.organization_id
            )
        return self.internal_links_loaded

    def followed_links(self) -> dict[str, "FollowedSources"]:
        """Every internal link target of the crawl's stored pages, with the pages linking to it by a
        link without rel="nofollow" and the pages linking to it only with one."""
        if self.followed_links_loaded is None:
            self.followed_links_loaded = _load_followed_links(
                self.session, self.crawl_id, self.organization_id
            )
        return self.followed_links_loaded

    def link_graph(self):
        """The crawl's internal link graph (app.structure.graph.LinkGraph)."""
        if self.link_graph_loaded is None:
            from app.structure.graph import load_graph

            self.link_graph_loaded = load_graph(self.session, self.crawl_id, self.organization_id)
        return self.link_graph_loaded

    def click_depths(self):
        """Fewest followed links from the home page to each address (app.structure.graph.Depths)."""
        if self.click_depths_loaded is None:
            from app.structure.graph import click_depths

            self.click_depths_loaded = click_depths(self, self.link_graph())
        return self.click_depths_loaded

    def main_texts(self) -> dict:
        """Main text by address id, or why it is not available (app.checks.content_text)."""
        if self.main_texts_loaded is None:
            from app.checks.content_text import load_texts

            joined: dict[int, str] = {}
            self.main_texts_loaded = load_texts(self, keep=joined.__setitem__)
            self.main_joined_loaded = joined
        return self.main_texts_loaded

    def _load_robots_copy(self) -> RobotsCopy:
        if not self.recorded(1):
            return RobotsCopy("not_recorded")
        if self.robots_status != "found":
            return RobotsCopy("no_file")
        if self.robots_blob_id is None or self.session is None:
            return RobotsCopy("not_stored")
        sha = self.session.scalar(
            select(ContentBlob.sha256).where(
                ContentBlob.id == self.robots_blob_id,
                ContentBlob.organization_id == self.organization_id,
                ContentBlob.mode == self.mode,
            )
        )
        if sha is None:
            return RobotsCopy("unreadable")
        try:
            data = (self.store or content_store(get_settings())).get(self.mode, self.organization_id, sha)
        except (StorageError, OSError):
            return RobotsCopy("unreadable")
        if data.startswith(b"\xef\xbb\xbf"):
            data = data[3:]
        return RobotsCopy("stored", data.decode("utf-8", errors="replace"))

    def renders(self) -> dict[int, "Render"]:
        """The crawl's JavaScript renders, by crawl_url_id."""
        if self.renders_loaded is None:
            self.renders_loaded = _load_renders(self.session, self.crawl_id, self.organization_id)
        return self.renders_loaded

    def checked(self, kind: str, url: str | None) -> "CheckedUrl | None":
        """The link or image check of an address (kind external_link or image), if it was checked."""
        if self.link_checks_loaded is None:
            self.link_checks_loaded = _load_checks(self.session, self.crawl_id, self.organization_id)
        return self.link_checks_loaded.get((kind, url or ""))

    def external_links(self, page: Page) -> list[str]:
        """Addresses of the page's links to other sites, in page order, without repeats."""
        if self.external_links_by_snapshot is None:
            self.external_links_by_snapshot = _load_external_links(
                self.session, self.crawl_id, self.organization_id
            )
        return self.external_links_by_snapshot.get(page.snapshot_id, [])

    @property
    def verified(self) -> bool:
        """Whether the link and image checks ran to completion for this crawl."""
        return (self.verification or {}).get("status") == "completed"

    def images(self, page: Page) -> list[Image]:
        if self.images_by_snapshot is None:
            self.images_by_snapshot = _load_images(self.session, self.crawl_id, self.organization_id)
        return self.images_by_snapshot.get(page.snapshot_id, [])

    def site_variant_links(self, page: Page) -> list[str]:
        """Addresses of the page's links to the other form of the site (http or https, www or not)."""
        if self.site_variant_links_by_snapshot is None:
            self.site_variant_links_by_snapshot = _load_variant_links(
                self.session, self.crawl_id, self.organization_id
            )
        return self.site_variant_links_by_snapshot.get(page.snapshot_id, [])

    def classify(self, address: Address) -> Classified:
        """What a rule about page content can say about this address."""
        status, reason = address.status, address.reason
        if status == "completed" and reason is None:
            page = self.pages.get(address.id)
            if page is None:
                return Classified("not_checked", PAGES_REMOVED if self.pages_removed else NOT_STORED)
            return Classified("page", page=page)
        if status == "completed" and reason == "redirect":
            return Classified("not_applicable", "redirect")
        if status == "failed":
            if reason == "extraction_failed":
                return Classified("not_checked", EXTRACTION_FAILED)
            if reason == "storage_failed":
                return Classified("not_checked", NOT_STORED)
            if reason == "http_error":
                return Classified("not_applicable", "http_error")
            if reason in REDIRECT_FAILED:
                return Classified("not_applicable", "redirect")
            return Classified("not_checked", FETCH_FAILED_REASON)
        if status == "skipped":
            if reason == "robots":
                return Classified("not_checked", BLOCKED_BY_ROBOTS)
            if reason == TDM_RESERVED:
                return Classified("not_checked", TDM_RESERVED)
            if reason in LIMIT_REASONS:
                return Classified("not_checked", NOT_CRAWLED)
            if reason in EXCLUDED:
                return Classified("not_applicable", "excluded")
            if reason == "not_html":
                return Classified("not_applicable", "not_html")
            return Classified("not_applicable", reason or "skipped")
        return Classified("not_checked", NOT_CRAWLED)  # queued or fetching: never reached

    def canonical_elsewhere(self, address: Address, page: Page) -> bool:
        """True when the canonical in use (the first tag, else the HTTP Link header's) names another
        address. A canonical that cannot be read is ignored, as search engines ignore it."""
        target = normal(page.canonical_in_use)
        return target is not None and target != address.url


def load(session: Session, crawl: Crawl) -> CrawlContext:
    addresses = [
        Address(**row._mapping)
        for row in session.execute(
            select(
                CrawlUrl.id,
                CrawlUrl.url,
                CrawlUrl.status,
                CrawlUrl.reason,
                CrawlUrl.http_status,
                CrawlUrl.source,
                CrawlUrl.fetched_at,
                CrawlUrl.message,
                CrawlUrl.final_url,
                CrawlUrl.redirects,
                CrawlUrl.elapsed_ms,
                CrawlUrl.redirect_chain,
                CrawlUrl.in_sitemap,
            )
            .where(CrawlUrl.crawl_id == crawl.id)
            .order_by(CrawlUrl.id)
        ).all()
    ]
    pages = {
        row.crawl_url_id: Page(**row._mapping)
        for row in session.execute(
            select(
                PageSnapshot.id.label("snapshot_id"),
                PageSnapshot.crawl_url_id,
                PageSnapshot.http_status,
                PageSnapshot.extraction,
                PageSnapshot.extractor_version,
                PageSnapshot.title,
                PageSnapshot.title_count,
                PageSnapshot.canonical,
                PageSnapshot.signals,
                PageSnapshot.description,
                PageSnapshot.description_count,
                PageSnapshot.language,
                PageSnapshot.raw_bytes,
                PageSnapshot.links_total,
                PageSnapshot.links_stored,
                PageSnapshot.images_total,
                PageSnapshot.images_stored,
                PageSnapshot.html_blob_id,
                PageSnapshot.http_charset,
            )
            .where(PageSnapshot.crawl_id == crawl.id, PageSnapshot.organization_id == crawl.organization_id)
            .order_by(PageSnapshot.crawl_url_id)  # the same order on every run
        ).all()
    }
    sitemaps = [
        SitemapRecord(**row._mapping)
        for row in session.execute(
            select(
                CrawlSitemap.url,
                CrawlSitemap.source,
                CrawlSitemap.status,
                CrawlSitemap.http_status,
                CrawlSitemap.entries,
                CrawlSitemap.message,
                CrawlSitemap.rejected,
                CrawlSitemap.rejected_entries,
                CrawlSitemap.not_recorded,
            )
            .where(CrawlSitemap.crawl_id == crawl.id)
            .order_by(CrawlSitemap.id)
        ).all()
    ]
    origin = session.scalar(
        select(Site.origin).where(Site.id == crawl.site_id, Site.organization_id == crawl.organization_id)
    )
    resources = supporting_resources(session, crawl, origin or "")
    if resources:
        addresses = [_as_resource(address, resources) for address in addresses]
    return CrawlContext(
        crawl_id=crawl.id,
        organization_id=crawl.organization_id,
        mode=crawl.mode,
        site_id=crawl.site_id,
        coverage=crawl.effective_coverage,
        coverage_reason=crawl.effective_coverage_reason,
        coverage_basis=crawl.coverage_basis,
        pages_removed=crawl.pages_removed_at is not None,
        addresses=addresses,
        pages=pages,
        site_origin=origin or "",
        robots_status=crawl.robots_status,
        robots_http_status=crawl.robots_http_status,
        sitemaps_done=crawl.sitemaps_done,
        sitemaps=sitemaps,
        session=session,
        records_version=crawl.records_version,
        robots_blob_id=crawl.robots_blob_id,
        render_mode=crawl.render_mode,
        rendering=crawl.rendering,
        verification=crawl.verification,
    )


def _as_resource(address: Address, resources) -> Address:
    """An address left out by a limit that names robots.txt or a sitemap the crawl read is that file."""
    if address.status != "skipped" or address.reason not in LIMIT_REASONS:
        return address
    resource = resources.get(address.url)
    if resource is None:
        return address
    return dataclasses.replace(address, reason=resource.kind, http_status=resource.http_status)


def _crawl_snapshots(crawl_id: uuid.UUID, organization_id: uuid.UUID):
    return select(PageSnapshot.id).where(
        PageSnapshot.crawl_id == crawl_id, PageSnapshot.organization_id == organization_id
    )


def _load_images(session: Session | None, crawl_id, organization_id) -> dict[int, list[Image]]:
    found: dict[int, list[Image]] = {}
    if session is None:
        return found
    rows = session.execute(
        select(PageImage.snapshot_id, SiteUrl.url, PageImage.alt, PageImage.has_size, PageImage.srcset)
        .outerjoin(SiteUrl, SiteUrl.id == PageImage.src_url_id)
        .where(
            PageImage.organization_id == organization_id,
            PageImage.snapshot_id.in_(_crawl_snapshots(crawl_id, organization_id)),
        )
        .order_by(PageImage.snapshot_id, PageImage.position)
    )
    for snapshot_id, src, alt, has_size, srcset in rows:
        found.setdefault(snapshot_id, []).append(Image(src, alt, has_size, srcset))
    return found


@dataclass
class Render:
    status: str  # rendered or failed
    reason: str
    message: str | None
    comparison: dict | None
    needs_javascript: bool | None
    navigated_to: str | None
    robots_blocked: list
    robots_blocked_total: int


@dataclass
class CheckedUrl:
    status: str  # ok, redirected, broken, not_verifiable or not_checked
    reason: str | None
    http_status: int | None
    final_url: str | None
    content_type: str | None
    content_length: int | None
    message: str | None


def _load_renders(session: Session | None, crawl_id, organization_id) -> dict[int, Render]:
    if session is None:
        return {}
    rows = session.scalars(
        select(PageRender).where(
            PageRender.crawl_id == crawl_id, PageRender.organization_id == organization_id
        )
    )
    return {
        r.crawl_url_id: Render(
            r.status,
            r.reason,
            r.message,
            r.comparison,
            r.needs_javascript,
            r.navigated_to,
            r.robots_blocked or [],
            r.robots_blocked_total,
        )
        for r in rows
    }


def _load_checks(session: Session | None, crawl_id, organization_id) -> dict[tuple[str, str], CheckedUrl]:
    if session is None:
        return {}
    rows = session.scalars(
        select(LinkCheck).where(LinkCheck.crawl_id == crawl_id, LinkCheck.organization_id == organization_id)
    )
    return {
        (r.kind, r.url): CheckedUrl(
            r.status, r.reason, r.http_status, r.final_url, r.content_type, r.content_length, r.message
        )
        for r in rows
    }


def _load_external_links(session: Session | None, crawl_id, organization_id) -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}
    if session is None:
        return found
    rows = session.execute(
        select(PageLink.snapshot_id, SiteUrl.url)
        .join(SiteUrl, SiteUrl.id == PageLink.target_url_id)
        .where(
            PageLink.organization_id == organization_id,
            PageLink.kind == "external",
            PageLink.snapshot_id.in_(_crawl_snapshots(crawl_id, organization_id)),
        )
        .order_by(PageLink.snapshot_id, PageLink.position)
    )
    for snapshot_id, url in rows:
        urls = found.setdefault(snapshot_id, [])
        if url not in urls:
            urls.append(url)
    return found


def _load_variant_links(session: Session | None, crawl_id, organization_id) -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}
    if session is None:
        return found
    rows = session.execute(
        select(PageLink.snapshot_id, SiteUrl.url)
        .join(SiteUrl, SiteUrl.id == PageLink.target_url_id)
        .where(
            PageLink.organization_id == organization_id,
            PageLink.kind == "site_variant",
            PageLink.snapshot_id.in_(_crawl_snapshots(crawl_id, organization_id)),
        )
        .order_by(PageLink.snapshot_id, PageLink.position)
    )
    for snapshot_id, url in rows:
        found.setdefault(snapshot_id, []).append(url)
    return found


LINK_SOURCES_KEPT = 50


def _load_internal_links(session: Session | None, crawl_id, organization_id) -> dict[str, LinkSources]:
    """One row per link target (fragments removed in the query), merged by the crawler's normal
    form. Grouping happens in the database, so a crawl with millions of stored links returns one
    row per distinct target."""
    found: dict[str, LinkSources] = {}
    if session is None:
        return found
    target = func.split_part(SiteUrl.url, "#", 1)
    rows = session.execute(
        select(
            target,
            func.count(distinct(PageSnapshot.crawl_url_id)),
            array_agg(distinct(PageSnapshot.crawl_url_id))[1:LINK_SOURCES_KEPT],
        )
        .select_from(PageLink)
        .join(SiteUrl, SiteUrl.id == PageLink.target_url_id)
        .join(
            PageSnapshot,
            (PageSnapshot.id == PageLink.snapshot_id)
            & (PageSnapshot.organization_id == PageLink.organization_id),
        )
        .where(
            PageLink.organization_id == organization_id,
            PageLink.kind == "internal",
            PageSnapshot.crawl_id == crawl_id,
            PageSnapshot.organization_id == organization_id,
        )
        .group_by(target)
    )
    for url, pages, ids in rows:
        key = normal(url)
        if key is None:
            continue
        ids = tuple(sorted(ids or ()))
        if key in found:  # written differently (such as the host's case), the same address; a page
            # linking to both spellings is then counted twice in the total, a rare overcount
            before = found[key]
            merged = tuple(sorted(set(before.first) | set(ids)))[:LINK_SOURCES_KEPT]
            found[key] = LinkSources(before.pages + pages, merged)
        else:
            found[key] = LinkSources(pages, ids)
    return found


FOLLOWED_KEPT = 10
NOFOLLOW_KEPT = 20


def _load_followed_links(session: Session | None, crawl_id, organization_id) -> dict[str, FollowedSources]:
    """Internal link targets of the crawl's stored pages, by normal address, with the pages linking
    by followed links and by rel="nofollow" links. Grouped in the database."""
    found: dict[str, FollowedSources] = {}
    if session is None:
        return found
    target = func.split_part(SiteUrl.url, "#", 1)
    rows = session.execute(
        select(
            target,
            PageLink.nofollow,
            func.count(distinct(PageSnapshot.crawl_url_id)),
            array_agg(distinct(PageSnapshot.crawl_url_id))[1:NOFOLLOW_KEPT],
        )
        .select_from(PageLink)
        .join(SiteUrl, SiteUrl.id == PageLink.target_url_id)
        .join(
            PageSnapshot,
            (PageSnapshot.id == PageLink.snapshot_id)
            & (PageSnapshot.organization_id == PageLink.organization_id),
        )
        .where(
            PageLink.organization_id == organization_id,
            PageLink.kind == "internal",
            PageSnapshot.crawl_id == crawl_id,
            PageSnapshot.organization_id == organization_id,
        )
        .group_by(target, PageLink.nofollow)
    )
    for url, nofollow, pages, ids in rows:
        key = normal(url)
        if key is None:
            continue
        ids = tuple(sorted(ids or ()))
        before = found.get(key, FollowedSources())
        if nofollow:
            merged = tuple(sorted(set(before.nofollow_first) | set(ids)))[:NOFOLLOW_KEPT]
            found[key] = dataclasses.replace(before, nofollow=before.nofollow + pages, nofollow_first=merged)
        else:
            merged = tuple(sorted(set(before.followed_first) | set(ids)))[:FOLLOWED_KEPT]
            found[key] = dataclasses.replace(before, followed=before.followed + pages, followed_first=merged)
    return found
