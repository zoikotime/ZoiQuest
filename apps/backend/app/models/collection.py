"""What rendering and the link and image checks recorded for a crawl (app.collection).

page_renders: one row per page rendered with JavaScript: the downloaded HTML's facts beside the
rendered page's, the links and text that appear only after rendering, what changed (title,
description, canonical, robots, first heading), and the requests the render made or refused.
link_checks: one row per external link or image checked after the crawl, with its answer.

Both belong to the crawl's organization and mode, and go with the crawl's pages when retention
removes them.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

RENDER_STATUSES = ("rendered", "failed")
CHECK_KINDS = ("external_link", "image")
CHECK_STATUSES = ("ok", "redirected", "broken", "not_verifiable", "not_checked")


class PageRender(Base):
    __tablename__ = "page_renders"
    __table_args__ = (
        CheckConstraint("status IN ('rendered', 'failed')", name="status"),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        UniqueConstraint("crawl_url_id"),
        Index("ix_page_renders_crawl", "crawl_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    crawl_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    crawl_url_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("crawl_urls.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)
    # home_page, site_needs_javascript, looks_javascript_dependent or all_pages
    reason: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10))
    message: Mapped[str | None] = mapped_column(String(300))
    # The comparison (app.collection.rendering.compare): raw and rendered facts, rendered-only links
    # and text, and what changed. None when the render failed.
    comparison: Mapped[dict | None] = mapped_column(JSONB)
    needs_javascript: Mapped[bool | None]
    navigated_to: Mapped[str | None] = mapped_column(Text)
    requests: Mapped[dict] = mapped_column(JSONB, default=dict)  # made, from cache, bytes, refused
    robots_blocked: Mapped[list] = mapped_column(JSONB, default=list)  # a sample of same-site addresses
    robots_blocked_total: Mapped[int] = mapped_column(default=0)
    elapsed_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LinkCheck(Base):
    __tablename__ = "link_checks"
    __table_args__ = (
        CheckConstraint("kind IN ('external_link', 'image')", name="kind"),
        CheckConstraint(
            "status IN ('ok', 'redirected', 'broken', 'not_verifiable', 'not_checked')", name="status"
        ),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        UniqueConstraint("crawl_id", "kind", "url_hash"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    crawl_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(20))
    url: Mapped[str] = mapped_column(Text)
    url_hash: Mapped[str] = mapped_column(String(64))
    host: Mapped[str] = mapped_column(String(253))
    pages: Mapped[int] = mapped_column(default=0)  # crawled pages that link to it or show it
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(String(300))
    http_status: Mapped[int | None]
    final_url: Mapped[str | None] = mapped_column(Text)
    redirects: Mapped[int] = mapped_column(default=0)
    content_type: Mapped[str | None] = mapped_column(String(100))
    content_length: Mapped[int | None] = mapped_column(BigInteger)
    elapsed_ms: Mapped[int | None]
    attempts: Mapped[int] = mapped_column(default=0)
    checked_at: Mapped[datetime] = mapped_column(server_default=func.now())
