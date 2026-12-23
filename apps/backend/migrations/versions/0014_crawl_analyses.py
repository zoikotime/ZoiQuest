"""Stored crawl analyses, and a crawl queue that reads linked pages first.

- crawl_analyses: one row per finished crawl, with what the analysis found (app.analysis).
- crawl_urls: the queue index follows the new fetch order, linked pages first (link_depth, then
  depth), so addresses known only from a sitemap wait until the linked pages are done.

Existing rows are unchanged: earlier crawls are analysed when a worker is idle.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-23 00:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_crawl_urls_queue", table_name="crawl_urls")
    op.create_index(
        "ix_crawl_urls_queue", "crawl_urls", ["crawl_id", "status", "link_depth", "depth", "id"], unique=False
    )
    op.create_table(
        "crawl_analyses",
        sa.Column("crawl_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("version", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("message", sa.String(length=300), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('completed', 'failed')", name=op.f("ck_crawl_analyses_status")),
        sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f("ck_crawl_analyses_mode")),
        sa.ForeignKeyConstraint(
            ["crawl_id"], ["crawls.id"], name=op.f("fk_crawl_analyses_crawl_id_crawls"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_crawl_analyses_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("crawl_id", name=op.f("pk_crawl_analyses")),
    )


def downgrade() -> None:
    op.drop_table("crawl_analyses")
    op.drop_index("ix_crawl_urls_queue", table_name="crawl_urls")
    op.create_index("ix_crawl_urls_queue", "crawl_urls", ["crawl_id", "status", "depth", "id"], unique=False)
