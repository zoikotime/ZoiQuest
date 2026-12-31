"""Request and response shapes for crawls. JSON field names are camelCase, as in the console."""

import uuid
from datetime import datetime

from pydantic import Field

from app.models import Crawl, CrawlSitemap, CrawlUrl
from app.sites.schemas import Schema


class StartCrawl(Schema):
    """Each limit is optional; the server's defaults and ceilings apply.

    maxPages limits page requests, including ones that fail or redirect.
    """

    max_pages: int | None = Field(default=None, ge=1)
    max_depth: int | None = Field(default=None, ge=0)
    delay_ms: int | None = Field(default=None, ge=0)
    page_timeout_seconds: float | None = Field(default=None, gt=0)
    max_page_bytes: int | None = Field(default=None, ge=1)
    # Public sites: a crawl larger than the first one's limit, after one the page limit cut short.
    expand: bool = False


class CrawlLimitsOut(Schema):
    max_pages: int
    max_depth: int
    delay_ms: int
    page_timeout_seconds: float
    max_page_bytes: int


class RecordedCoverageOut(Schema):
    state: str | None
    reason: str | None


class CoverageOut(Schema):
    """Set when the crawl ends: complete, partial or none, with the reason when not complete.

    Both are null while the crawl is running and for crawls that ended before coverage was recorded.

    basis says where state and reason come from: recorded (when the crawl ended, under the current
    definition of coverage), or a review of an older crawl from its retained records: unchanged,
    recomputed (state and reason are the review's; recorded keeps what the crawl recorded),
    outdated (the records could not settle it; the recorded value is shown as it was) or
    not_reviewed (not reviewed yet; the recorded value is shown). Null with no coverage.
    """

    state: str | None
    reason: str | None
    basis: str | None = None
    recorded: RecordedCoverageOut | None = None
    reviewed_at: datetime | None = None

    @classmethod
    def of(cls, crawl: Crawl) -> "CoverageOut":
        return cls(**coverage_view(crawl))


def coverage_view(crawl: Crawl) -> dict:
    """The crawl's coverage to use, where it comes from, and what was recorded, in snake case."""
    return {
        "state": crawl.effective_coverage,
        "reason": crawl.effective_coverage_reason,
        "basis": crawl.coverage_basis,
        "recorded": (
            {"state": crawl.coverage, "reason": crawl.coverage_reason} if crawl.coverage is not None else None
        ),
        "reviewed_at": crawl.coverage_reviewed_at if crawl.coverage_basis not in (None, "recorded") else None,
    }


def coverage_json(crawl: Crawl) -> dict:
    """coverage_view with camelCase keys, for responses built as plain dicts."""
    view = coverage_view(crawl)
    view["reviewedAt"] = view.pop("reviewed_at")
    return view


class LiveOut(Schema):
    """The latest live update of a running crawl's results (app.checks.live): its number (it rises
    with each update), the database time of the crawl state it was computed from, the pages read by
    then out of the addresses known, and how long it took. The final results replace it."""

    sequence: int
    as_of: datetime
    pages_included: int
    addresses_known: int
    duration_ms: int

    @classmethod
    def of(cls, live: dict | None) -> "LiveOut | None":
        if not live:
            return None
        return cls(
            sequence=live["sequence"],
            as_of=datetime.fromisoformat(live["asOf"]),
            pages_included=live["pagesIncluded"],
            addresses_known=live["addressesKnown"],
            duration_ms=live["durationMs"],
        )


class CrawlOut(Schema):
    id: uuid.UUID
    site_id: uuid.UUID
    mode: str
    status: str
    # Set while the crawl is paused: disk_low, budget_organization, budget_mode or memory_high.
    pause_reason: str | None
    paused_at: datetime | None
    end_reason: str | None
    message: str | None
    limits: CrawlLimitsOut
    robots_status: str
    robots_http_status: int | None
    robots_rules: dict
    coverage: CoverageOut
    progress: dict
    active_seconds: float
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested_at: datetime | None
    # Set when this crawl is the site's pinned baseline: its pages are kept whatever its age.
    pinned_at: datetime | None
    # Set when retention removed this crawl's stored pages; only the summary and the address
    # list remain, and progress.pagesStored is then 0.
    pages_removed_at: datetime | None
    # While running: crawling (pages) or verifying (links and images afterwards).
    phase: str | None = None
    # JavaScript rendering (auto, all or off; None before rendering existed) and its summary;
    # the link and image checks' summary. None: not done.
    render_mode: str | None = None
    rendering: dict | None = None
    verification: dict | None = None
    # The latest live update of its results while it runs (single crawl reads only); null otherwise.
    live: LiveOut | None = None
    # Why it does not go on at the moment, {waitingFor, busyModules} (app.core.turns.waits_for; single
    # crawl reads only); null while a worker runs it, and once its final results are there.
    waiting: dict | None = None

    @classmethod
    def of(cls, crawl: Crawl, progress: dict) -> "CrawlOut":
        return cls(
            id=crawl.id,
            site_id=crawl.site_id,
            mode=crawl.mode,
            status=crawl.status,
            pause_reason=crawl.pause_reason,
            paused_at=crawl.paused_at,
            end_reason=crawl.end_reason,
            message=crawl.message,
            limits=CrawlLimitsOut(
                max_pages=crawl.max_pages,
                max_depth=crawl.max_depth,
                delay_ms=crawl.delay_ms,
                page_timeout_seconds=crawl.page_timeout_seconds,
                max_page_bytes=crawl.max_page_bytes,
            ),
            robots_status=crawl.robots_status,
            robots_http_status=crawl.robots_http_status,
            robots_rules=crawl.robots_rules or {},
            coverage=CoverageOut.of(crawl),
            progress=progress,
            active_seconds=round(crawl.active_seconds or 0.0, 1),
            created_at=crawl.created_at,
            started_at=crawl.started_at,
            finished_at=crawl.finished_at,
            cancel_requested_at=crawl.cancel_requested_at,
            pinned_at=crawl.pinned_at,
            pages_removed_at=crawl.pages_removed_at,
            phase=crawl.phase,
            render_mode=crawl.render_mode,
            rendering=crawl.rendering,
            verification=crawl.verification,
        )


class CrawlUrlOut(Schema):
    """depth is the address's place in the crawl queue (sitemap addresses start at 1), not click
    depth. linkDepth is the fewest links from the home page found in this crawl, or null."""

    url: str
    depth: int
    link_depth: int | None
    source: str
    status: str
    reason: str | None
    message: str | None
    http_status: int | None
    final_url: str | None
    redirects: int
    content_type: str | None
    bytes: int | None
    elapsed_ms: int | None
    title: str | None
    links_found: int | None
    fetched_at: datetime | None

    @classmethod
    def of(cls, row: CrawlUrl) -> "CrawlUrlOut":
        return cls(**{name: getattr(row, name) for name in cls.model_fields})


class CrawlUrlPage(Schema):
    total: int
    limit: int
    offset: int
    items: list[CrawlUrlOut]


class CrawlSitemapOut(Schema):
    url: str
    source: str
    status: str
    kind: str | None
    http_status: int | None
    entries: int
    added: int
    message: str | None

    @classmethod
    def of(cls, row: CrawlSitemap) -> "CrawlSitemapOut":
        return cls(**{name: getattr(row, name) for name in cls.model_fields})
