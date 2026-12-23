"""Crawls of verified sites: the crawl itself, its address queue and the sitemaps it read.

This records what was found, fetched, skipped or failed, and why. Page content and what was
extracted from it are stored in app.models.content.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.crawling.definitions import COVERAGE_VERSION
from app.db.base import Base, CreatedMixin, IdMixin

CRAWL_STATUSES = ("queued", "running", "paused", "cancelling", "cancelled", "completed", "failed")
# A site has at most one crawl in these states. A paused crawl still holds its place.
ACTIVE_STATUSES = ("queued", "running", "paused", "cancelling")
# Why a crawl was paused: not enough free disk space, a storage budget is used up, or the worker
# holds too much memory.
PAUSE_REASONS = ("disk_low", "budget_organization", "budget_mode", "memory_high")
COVERAGE_STATES = ("complete", "partial", "none")
# A review of a crawl's recorded coverage under the current coverage version (see
# app.crawling.review): unchanged (same result), recomputed (a different result, kept beside the
# recorded one) or outdated (the stored records cannot establish it; the recorded value stands).
COVERAGE_REVIEWS = ("unchanged", "recomputed", "outdated")
URL_STATUSES = ("queued", "fetching", "completed", "skipped", "failed")


class Crawl(IdMixin, CreatedMixin, Base):
    __tablename__ = "crawls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'paused', 'cancelling', 'cancelled', 'completed', 'failed')",
            name="status",
        ),
        # A crawl's mode is its site's mode, so owned and public data never mix. Whether public crawls
        # may run at all is decided by the application (app.crawling.public).
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        ForeignKeyConstraint(
            ["site_id", "mode"], ["sites.id", "sites.mode"], ondelete="CASCADE", name="fk_crawls_site_mode"
        ),
        CheckConstraint("(status = 'paused') = (pause_reason IS NOT NULL)", name="pause_reason"),
        UniqueConstraint("id", "organization_id", "mode"),
        CheckConstraint(
            "robots_status IN ('not_fetched', 'found', 'none', 'unreachable')", name="robots_status"
        ),
        CheckConstraint("coverage IN ('complete', 'partial', 'none')", name="coverage"),
        CheckConstraint("phase IN ('crawling', 'verifying')", name="phase"),
        CheckConstraint("render_mode IN ('auto', 'all', 'off')", name="render_mode"),
        CheckConstraint(
            "coverage_review IS NULL OR coverage_review IN ('unchanged', 'recomputed', 'outdated')",
            name="coverage_review",
        ),
        CheckConstraint("reviewed_coverage IN ('complete', 'partial', 'none')", name="reviewed_coverage"),
        # A review that could compute a value records it; an outdated review records none.
        CheckConstraint(
            "(coverage_review IS NULL OR coverage_review = 'outdated') = (reviewed_coverage IS NULL)",
            name="reviewed_coverage_set",
        ),
        # One active crawl per site at a time.
        Index(
            "uq_crawls_active_site",
            "site_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running', 'paused', 'cancelling')"),
        ),
        # A pinned baseline is a completed owned crawl that still has its pages; one per site.
        CheckConstraint(
            "pinned_at IS NULL OR (status = 'completed' AND mode = 'owned' AND pages_removed_at IS NULL)",
            name="pinned",
        ),
        Index(
            "uq_crawls_pinned_site", "site_id", unique=True, postgresql_where=text("pinned_at IS NOT NULL")
        ),
        # The stored copy of robots.txt belongs to the crawl's own organization and mode.
        ForeignKeyConstraint(
            ["robots_blob_id", "organization_id", "mode"],
            ["content_blobs.id", "content_blobs.organization_id", "content_blobs.mode"],
            ondelete="RESTRICT",
            name="fk_crawls_robots_blob",
        ),
        Index("ix_crawls_robots_blob", "robots_blob_id", postgresql_where=text("robots_blob_id IS NOT NULL")),
        # One crawl running per host at a time, across all organizations, to be gentle on the host.
        Index(
            "uq_crawls_running_host",
            "host",
            unique=True,
            postgresql_where=text("status IN ('running', 'cancelling')"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    site_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    # owned: a verified site of the organization. public: reserved for public website analysis.
    mode: Mapped[str] = mapped_column(String(10), default="owned", server_default="owned")
    host: Mapped[str] = mapped_column(String(253))
    pause_reason: Mapped[str | None] = mapped_column(String(40))
    paused_at: Mapped[datetime | None]
    # Retention (app.storage.retention). A pinned crawl is the site's baseline: its pages are kept
    # whatever its age. pages_removed_at is set when its stored pages were removed and only this
    # summary, its address list and its sitemaps remain.
    pinned_at: Mapped[datetime | None]
    pinned_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    pages_removed_at: Mapped[datetime | None]

    # Limits chosen for this crawl, within the settings' ceilings.
    max_pages: Mapped[int]
    max_depth: Mapped[int]
    delay_ms: Mapped[int]
    page_timeout_seconds: Mapped[float]
    max_page_bytes: Mapped[int]

    robots_status: Mapped[str] = mapped_column(String(20), default="not_fetched")
    robots_http_status: Mapped[int | None]
    robots_rules: Mapped[dict] = mapped_column(JSONB, default=dict)
    # The robots.txt file as received, in the content store; None when it was not found, could not
    # be stored, or the crawl predates storing it (records_version).
    robots_blob_id: Mapped[int | None] = mapped_column(BigInteger)
    sitemaps_done: Mapped[bool] = mapped_column(default=False)
    # See app.crawling.definitions.RECORDS_VERSION. Set when the crawl first starts.
    records_version: Mapped[int | None]

    discovered: Mapped[int] = mapped_column(default=0)
    completed: Mapped[int] = mapped_column(default=0)
    skipped: Mapped[int] = mapped_column(default=0)
    failed: Mapped[int] = mapped_column(default=0)
    # Page requests made (robots.txt and sitemaps not included). The page limit counts these.
    pages_requested: Mapped[int] = mapped_column(default=0, server_default="0")
    # Time spent crawling, summed across workers; waiting in the queue does not count.
    active_seconds: Mapped[float] = mapped_column(default=0.0, server_default="0")
    # Set when addresses were left unrecorded because the discovery limit was reached.
    discovery_limited: Mapped[bool] = mapped_column(default=False, server_default="false")
    # Set when the crawl ends: complete, partial or none (see app.crawling.definitions). Never
    # changed afterwards: a later review records its result in the reviewed_* columns instead.
    coverage: Mapped[str | None] = mapped_column(String(10))
    coverage_reason: Mapped[str | None] = mapped_column(String(40))
    # The coverage version (definitions.COVERAGE_VERSION) the recorded coverage was computed with;
    # NULL for crawls that ended before versions were recorded (version 1).
    coverage_version: Mapped[int | None] = mapped_column(SmallInteger)
    coverage_review: Mapped[str | None] = mapped_column(String(12))
    reviewed_coverage: Mapped[str | None] = mapped_column(String(10))
    reviewed_coverage_reason: Mapped[str | None] = mapped_column(String(40))
    reviewed_coverage_version: Mapped[int | None] = mapped_column(SmallInteger)
    coverage_reviewed_at: Mapped[datetime | None]

    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    cancel_requested_at: Mapped[datetime | None]
    # The worker holding the crawl renews this lease; an expired lease lets another worker resume it.
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_expires_at: Mapped[datetime | None]
    # Why the crawl ended: finished, page_limit, time_limit, cancelled, robots_unreachable,
    # site_unreachable, site_refused (repeated 403 and 429 answers), home_redirects_elsewhere,
    # not_authorized or error.
    end_reason: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(String(500))
    # What a running crawl is doing: crawling its pages, or checking links and images afterwards.
    phase: Mapped[str | None] = mapped_column(String(20))
    # JavaScript rendering for this crawl (auto, all or off) and what it did; the link and image
    # checks after the crawl and what they found (app.collection). None: not done, or before both.
    render_mode: Mapped[str | None] = mapped_column(String(10))
    rendering: Mapped[dict | None] = mapped_column(JSONB)
    verification: Mapped[dict | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    @property
    def coverage_basis(self) -> str | None:
        """recorded (under the current coverage version), unchanged, recomputed, outdated, or
        not_reviewed (an older version, not reviewed yet). None while the crawl has no coverage."""
        if self.coverage is None:
            return None
        if self.coverage_version == COVERAGE_VERSION:
            return "recorded"
        if self.coverage_review is not None and self.reviewed_coverage_version == COVERAGE_VERSION:
            return self.coverage_review
        return "not_reviewed"

    @property
    def effective_coverage(self) -> str | None:
        """The coverage to use: the reviewed value when the review recomputed it, else the recorded."""
        return self.reviewed_coverage if self.coverage_basis == "recomputed" else self.coverage

    @property
    def effective_coverage_reason(self) -> str | None:
        return self.reviewed_coverage_reason if self.coverage_basis == "recomputed" else self.coverage_reason


class CrawlUrl(Base):
    __tablename__ = "crawl_urls"
    __table_args__ = (
        UniqueConstraint("crawl_id", "url_hash"),
        UniqueConstraint("id", "crawl_id"),  # lets other rows require an address of the same crawl
        CheckConstraint("status IN ('queued', 'fetching', 'completed', 'skipped', 'failed')", name="status"),
        # rendered_link: a link that appears only once JavaScript has run (app.collection.rendering).
        CheckConstraint("source IN ('seed', 'link', 'sitemap', 'redirect', 'rendered_link')", name="source"),
        # The crawl queue's order (app.crawling.runner.QUEUE_ORDER): linked pages first.
        Index("ix_crawl_urls_queue", "crawl_id", "status", "link_depth", "depth", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    crawl_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)
    url_hash: Mapped[str] = mapped_column(String(64))
    # Position in the crawl queue: the home page is 0 and sitemap addresses start at 1. It orders
    # the crawl and applies the depth limit. It is not click depth.
    depth: Mapped[int]
    # Fewest links from the home page found during this crawl; None when the address was found only
    # through a sitemap or a redirect from such an address.
    link_depth: Mapped[int | None]
    source: Mapped[str] = mapped_column(String(20))
    discovered_from_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("crawl_urls.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(20), default="queued")
    # Why it was skipped, failed or not analysed, as a code: robots, excluded, outside_site,
    # site_variant, not_html, depth_limit, page_limit, time_limit, cancelled, not_reached,
    # duplicate, redirect, extraction_failed, or a fetch outcome such as http_error or timeout.
    reason: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(String(300))
    http_status: Mapped[int | None]
    final_url: Mapped[str | None] = mapped_column(Text)
    redirects: Mapped[int] = mapped_column(default=0)
    # Each step when the address redirected: [{"url", "status"}], ending with the address it led
    # to. The last step has no status when it was not requested (outside the site, or blocked by
    # robots.txt). None when it did not redirect, or the crawl predates recording it.
    redirect_chain: Mapped[list | None] = mapped_column(JSONB)
    # Whether a sitemap of the crawl lists the address. None when the crawl predates recording it.
    in_sitemap: Mapped[bool | None] = mapped_column(default=False)
    content_type: Mapped[str | None] = mapped_column(String(100))
    bytes: Mapped[int | None]
    elapsed_ms: Mapped[int | None]
    title: Mapped[str | None] = mapped_column(String(500))
    links_found: Mapped[int | None]
    fetched_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CrawlSitemap(Base):
    __tablename__ = "crawl_sitemaps"
    __table_args__ = (
        UniqueConstraint("crawl_id", "url"),
        CheckConstraint("status IN ('read', 'invalid', 'failed', 'skipped')", name="status"),
        CheckConstraint(
            "(rejected IS NULL OR rejected >= 0) AND (not_recorded IS NULL OR not_recorded >= 0)",
            name="entry_counts",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    crawl_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20))  # robots, default or index
    status: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str | None] = mapped_column(String(20))
    http_status: Mapped[int | None]
    entries: Mapped[int] = mapped_column(default=0)
    added: Mapped[int] = mapped_column(default=0)
    message: Mapped[str | None] = mapped_column(String(300))
    # Entries the crawl refused (outside the site, or an address that cannot be read): the count
    # and the first ones with their reason; entries of the site left unrecorded because the
    # discovery limit was reached. None when the crawl predates recording them.
    rejected: Mapped[int | None] = mapped_column(default=0)
    rejected_entries: Mapped[list | None] = mapped_column(JSONB, default=list)
    not_recorded: Mapped[int | None] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CrawlOptOut(Base):
    """A host whose owner asked not to be analysed. No public crawl of it, or of its subdomains, starts."""

    __tablename__ = "crawl_opt_outs"
    __table_args__ = (
        UniqueConstraint("host"),
        CheckConstraint("host = lower(host)", name="lower_case"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    host: Mapped[str] = mapped_column(String(253))
    reason: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
