"""The analysis of a finished crawl (app.analysis): one row per crawl.

data holds what the analysis found from the crawl's stored pages, links and check results: page,
status and indexability distributions, the internal link graph (link importance, weakly linked
pages), and content intelligence (topics, readability, related pages that do not link to each other).
It holds addresses, titles and terms, not copies of pages, so it stays when retention removes the
crawl's pages, as check results do; it goes with the crawl (ON DELETE CASCADE).
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CrawlAnalysis(Base):
    __tablename__ = "crawl_analyses"
    __table_args__ = (
        # preliminary: the pages a running crawl has read so far (app.checks.live).
        CheckConstraint("status IN ('completed', 'failed', 'preliminary')", name="status"),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
    )

    crawl_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("crawls.id", ondelete="CASCADE"), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))
    version: Mapped[str] = mapped_column(String(20))  # app.analysis.VERSION when it was computed
    status: Mapped[str] = mapped_column(String(12))
    message: Mapped[str | None] = mapped_column(String(300))  # why it failed
    data: Mapped[dict | None] = mapped_column(JSONB)  # None when it failed
    elapsed_ms: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
