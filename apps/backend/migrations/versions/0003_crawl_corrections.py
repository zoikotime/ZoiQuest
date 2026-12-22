"""Crawl corrections: page requests, active time, coverage and link depth.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21 13:35:07.460343
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("crawl_urls", sa.Column("link_depth", sa.Integer(), nullable=True))
    op.add_column("crawls", sa.Column("pages_requested", sa.Integer(), server_default="0", nullable=False))
    op.add_column("crawls", sa.Column("active_seconds", sa.Double(), server_default="0", nullable=False))
    op.add_column(
        "crawls", sa.Column("discovery_limited", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column("crawls", sa.Column("coverage", sa.String(length=10), nullable=True))
    op.add_column("crawls", sa.Column("coverage_reason", sa.String(length=40), nullable=True))
    op.create_check_constraint(
        op.f("ck_crawls_coverage"), "crawls", "coverage IN ('complete', 'partial', 'none')"
    )
    # Existing crawls: page requests are the addresses they fetched. Their coverage stays unknown.
    op.execute(
        "UPDATE crawls SET pages_requested = (SELECT count(*) FROM crawl_urls "
        "WHERE crawl_urls.crawl_id = crawls.id AND crawl_urls.fetched_at IS NOT NULL)"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_crawls_coverage"), "crawls", type_="check")
    op.drop_column("crawls", "coverage_reason")
    op.drop_column("crawls", "coverage")
    op.drop_column("crawls", "discovery_limited")
    op.drop_column("crawls", "active_seconds")
    op.drop_column("crawls", "pages_requested")
    op.drop_column("crawl_urls", "link_depth")
