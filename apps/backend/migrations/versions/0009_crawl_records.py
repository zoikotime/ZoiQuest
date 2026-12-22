"""Crawl records for technical checks: each redirect step, sitemap membership and refused sitemap
entries, and a stored copy of robots.txt, with the version of what a crawl records.

Existing rows get NULL in every new column: what an earlier crawl did not record is unknown, never
false or zero. Crawls started from now on record them (records_version 1).

Downgrading drops these columns. The robots.txt copies stay in the content store as references
without a crawl, and the clean-up releases them like any other unused content.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-21 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("crawls", sa.Column("records_version", sa.Integer(), nullable=True))
    op.add_column("crawls", sa.Column("robots_blob_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_crawls_robots_blob",
        "crawls",
        "content_blobs",
        ["robots_blob_id", "organization_id", "mode"],
        ["id", "organization_id", "mode"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_crawls_robots_blob",
        "crawls",
        ["robots_blob_id"],
        unique=False,
        postgresql_where=sa.text("robots_blob_id IS NOT NULL"),
    )

    op.add_column("crawl_urls", sa.Column("redirect_chain", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("crawl_urls", sa.Column("in_sitemap", sa.Boolean(), nullable=True))

    op.add_column("crawl_sitemaps", sa.Column("rejected", sa.Integer(), nullable=True))
    op.add_column(
        "crawl_sitemaps", sa.Column("rejected_entries", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("crawl_sitemaps", sa.Column("not_recorded", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_crawl_sitemaps_entry_counts"),
        "crawl_sitemaps",
        "(rejected IS NULL OR rejected >= 0) AND (not_recorded IS NULL OR not_recorded >= 0)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_crawl_sitemaps_entry_counts"), "crawl_sitemaps", type_="check")
    op.drop_column("crawl_sitemaps", "not_recorded")
    op.drop_column("crawl_sitemaps", "rejected_entries")
    op.drop_column("crawl_sitemaps", "rejected")
    op.drop_column("crawl_urls", "in_sitemap")
    op.drop_column("crawl_urls", "redirect_chain")
    op.drop_index("ix_crawls_robots_blob", table_name="crawls", postgresql_where=sa.text("robots_blob_id IS NOT NULL"))
    op.drop_constraint("fk_crawls_robots_blob", "crawls", type_="foreignkey")
    op.drop_column("crawls", "robots_blob_id")
    op.drop_column("crawls", "records_version")
