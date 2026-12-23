"""Stored page content: snapshots of crawled pages, their links and images, the content files
they point to, and storage usage per organization and mode.

Every row carries its organization, and content rows carry their mode (owned or public). Composite
foreign keys tie each reference to a row of the same organization and mode, so the database
itself refuses a snapshot that points at another organization's content, or owned content that
points at public content.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

MODES = ("owned", "public")
EXTRACTION_STATES = ("ok", "partial", "failed")
MARKDOWN_STATES = ("generated", "skipped_large", "failed", "not_attempted")
LINK_KINDS = ("internal", "external", "site_variant")


class ContentBlob(Base):
    """A stored content file. The file is written before this row; the row is the reference."""

    __tablename__ = "content_blobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "mode", "sha256"),
        UniqueConstraint("id", "organization_id", "mode"),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        CheckConstraint("raw_bytes >= 0 AND stored_bytes > 0", name="sizes"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    sha256: Mapped[str] = mapped_column(String(64))
    raw_bytes: Mapped[int] = mapped_column(BigInteger)
    stored_bytes: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(server_default=func.now())


class StorageUsage(Base):
    """Bytes of stored content per organization and mode: the sum of its content_blobs rows,
    kept up to date in the same transaction that adds or removes them."""

    __tablename__ = "storage_usage"
    __table_args__ = (
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        CheckConstraint("stored_bytes >= 0 AND blobs >= 0", name="positive"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    mode: Mapped[str] = mapped_column(String(10), primary_key=True)
    stored_bytes: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    blobs: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class SiteUrl(Base):
    """Each address seen on a site (pages, link targets, image sources), stored once per site."""

    __tablename__ = "site_urls"
    __table_args__ = (
        UniqueConstraint("site_id", "url_hash"),
        UniqueConstraint("id", "organization_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    site_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)
    url_hash: Mapped[str] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PageSnapshot(Base):
    """One fetched page in one crawl: the stored original bytes, and what was extracted from them.

    A snapshot exists only when the original bytes were stored. A page whose HTML could not be
    read still gets a snapshot (extraction "failed"), so it can be processed again later.
    """

    __tablename__ = "page_snapshots"
    __table_args__ = (
        UniqueConstraint("crawl_url_id"),
        UniqueConstraint("id", "organization_id"),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        CheckConstraint("extraction IN ('ok', 'partial', 'failed')", name="extraction"),
        CheckConstraint(
            "markdown_status IN ('generated', 'skipped_large', 'failed', 'not_attempted')",
            name="markdown_status",
        ),
        CheckConstraint(
            "(markdown_blob_id IS NULL) = (markdown_status <> 'generated')", name="markdown_blob"
        ),
        ForeignKeyConstraint(
            ["crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            ondelete="CASCADE",
            name="fk_page_snapshots_crawl",
        ),
        ForeignKeyConstraint(
            ["html_blob_id", "organization_id", "mode"],
            ["content_blobs.id", "content_blobs.organization_id", "content_blobs.mode"],
            ondelete="RESTRICT",
            name="fk_page_snapshots_html_blob",
        ),
        ForeignKeyConstraint(
            ["markdown_blob_id", "organization_id", "mode"],
            ["content_blobs.id", "content_blobs.organization_id", "content_blobs.mode"],
            ondelete="RESTRICT",
            name="fk_page_snapshots_markdown_blob",
        ),
        ForeignKeyConstraint(
            ["site_url_id", "organization_id"],
            ["site_urls.id", "site_urls.organization_id"],
            ondelete="CASCADE",
            name="fk_page_snapshots_site_url",
        ),
        Index("ix_page_snapshots_crawl", "crawl_id", "id"),  # a crawl's pages in order, by cursor
        Index("ix_page_snapshots_site_url", "site_url_id", "fetched_at"),
        Index("ix_page_snapshots_html_blob", "html_blob_id"),
        Index("ix_page_snapshots_markdown_blob", "markdown_blob_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    crawl_id: Mapped[uuid.UUID]
    crawl_url_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("crawl_urls.id", ondelete="CASCADE"))
    site_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"))
    site_url_id: Mapped[int] = mapped_column(BigInteger)
    fetched_at: Mapped[datetime]
    http_status: Mapped[int | None]
    content_type: Mapped[str | None] = mapped_column(String(100))
    raw_bytes: Mapped[int] = mapped_column(BigInteger)
    html_blob_id: Mapped[int] = mapped_column(BigInteger)
    markdown_blob_id: Mapped[int | None] = mapped_column(BigInteger)
    http_charset: Mapped[str | None] = mapped_column(String(40))  # from Content-Type, to decode again
    encoding: Mapped[str | None] = mapped_column(String(40))
    encoding_source: Mapped[str | None] = mapped_column(String(20))
    # Validators for the next conditional request; only well-formed values are kept.
    etag: Mapped[str | None] = mapped_column(String(512))
    last_modified: Mapped[datetime | None]
    # True when the site answered 304 (not modified) and the stored copy was processed again.
    not_modified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    extraction: Mapped[str] = mapped_column(String(10))
    extractor_version: Mapped[str] = mapped_column(String(10))
    markdown_status: Mapped[str] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(Text)
    title_count: Mapped[int] = mapped_column(default=0)
    description: Mapped[str | None] = mapped_column(Text)
    description_count: Mapped[int] = mapped_column(default=0)
    canonical: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(40))
    word_count: Mapped[int | None]
    # Totals on the page, and how many rows were stored (fewer only when a page has more than the
    # per-page limit; the difference is never hidden).
    links_total: Mapped[int] = mapped_column(default=0)
    links_stored: Mapped[int] = mapped_column(default=0)
    images_total: Mapped[int] = mapped_column(default=0)
    images_stored: Mapped[int] = mapped_column(default=0)
    # Every other extracted signal (headings, robots, hreflang, social tags, JSON-LD, JavaScript
    # estimate, problems and notes), as the extractor version recorded it.
    signals: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class PageLink(Base):
    __tablename__ = "page_links"
    __table_args__ = (
        CheckConstraint("kind IN ('internal', 'external', 'site_variant')", name="kind"),
        ForeignKeyConstraint(
            ["snapshot_id", "organization_id"],
            ["page_snapshots.id", "page_snapshots.organization_id"],
            ondelete="CASCADE",
            name="fk_page_links_snapshot",
        ),
        ForeignKeyConstraint(
            ["target_url_id", "organization_id"],
            ["site_urls.id", "site_urls.organization_id"],
            ondelete="CASCADE",
            name="fk_page_links_target",
        ),
        Index("ix_page_links_snapshot", "snapshot_id", "position"),
        Index("ix_page_links_target", "target_url_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(BigInteger)
    organization_id: Mapped[uuid.UUID]
    position: Mapped[int]
    target_url_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(20))
    element: Mapped[str] = mapped_column(String(10))
    text: Mapped[str | None] = mapped_column(String(300))
    nofollow: Mapped[bool] = mapped_column(Boolean)
    rel: Mapped[list[str]] = mapped_column(ARRAY(String(20)))
    # True: the link appears only once JavaScript has run (app.collection.rendering).
    rendered: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class PageImage(Base):
    __tablename__ = "page_images"
    __table_args__ = (
        ForeignKeyConstraint(
            ["snapshot_id", "organization_id"],
            ["page_snapshots.id", "page_snapshots.organization_id"],
            ondelete="CASCADE",
            name="fk_page_images_snapshot",
        ),
        ForeignKeyConstraint(
            ["src_url_id", "organization_id"],
            ["site_urls.id", "site_urls.organization_id"],
            ondelete="CASCADE",
            name="fk_page_images_src",
        ),
        Index("ix_page_images_snapshot", "snapshot_id", "position"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(BigInteger)
    organization_id: Mapped[uuid.UUID]
    position: Mapped[int]
    src_url_id: Mapped[int | None] = mapped_column(BigInteger)  # None: the image has no address
    alt: Mapped[str | None] = mapped_column(Text)  # None: no alt attribute; "": an empty one
    has_size: Mapped[bool]
    srcset: Mapped[bool]
    loading: Mapped[str | None] = mapped_column(String(10))


class StorageCleanupRun(Base):
    """One run of the storage clean-up (app.storage.cleanup): what it found and what it changed."""

    __tablename__ = "storage_cleanup_runs"
    __table_args__ = (
        CheckConstraint("trigger IN ('command', 'worker')", name="trigger"),
        CheckConstraint("status IN ('running', 'completed', 'failed', 'refused')", name="status"),
        Index("ix_storage_cleanup_runs_started", "started_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    trigger: Mapped[str] = mapped_column(String(10))
    dry_run: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(10), default="running")
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    # Counts only: never page content, addresses or organization names.
    report: Mapped[dict] = mapped_column(JSONB, default=dict)


class Installation(Base):
    """One row: the identity of this database. The content folder records it on its first
    clean-up, so a clean-up never runs against a folder that belongs to another database."""

    __tablename__ = "installation"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    installation_id: Mapped[uuid.UUID] = mapped_column(server_default=func.gen_random_uuid())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
