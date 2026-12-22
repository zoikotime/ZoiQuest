"""Retention: pinned baselines, removed-page markers on crawls, the clean-up run log and the
installation identity that binds a content folder to this database.

Rows that refer to a site's addresses now go with the site when it is deleted; before, deleting
a site whose crawls had stored links failed.

Downgrading drops pins and the record of which crawls had their pages removed; those crawls keep
their summaries, and their pages stay removed.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21 16:01:41.690022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


SITE_URL_KEYS = (
    ("fk_page_snapshots_site_url", "page_snapshots", "site_url_id"),
    ("fk_page_links_target", "page_links", "target_url_id"),
    ("fk_page_images_src", "page_images", "src_url_id"),
)


def _site_url_keys(ondelete: str | None) -> None:
    for name, table, column in SITE_URL_KEYS:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(
            name,
            table,
            "site_urls",
            [column, "organization_id"],
            ["id", "organization_id"],
            ondelete=ondelete,
        )


def upgrade() -> None:
    _site_url_keys("CASCADE")
    op.create_table(
        "installation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("installation_id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_installation_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_installation")),
    )
    op.execute("INSERT INTO installation (id) VALUES (1)")
    op.create_table(
        "storage_cleanup_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("trigger", sa.String(length=10), nullable=False),
        sa.Column("dry_run", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'refused')", name=op.f("ck_storage_cleanup_runs_status")
        ),
        sa.CheckConstraint("trigger IN ('command', 'worker')", name=op.f("ck_storage_cleanup_runs_trigger")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storage_cleanup_runs")),
    )
    op.create_index("ix_storage_cleanup_runs_started", "storage_cleanup_runs", ["started_at"], unique=False)

    op.add_column("crawls", sa.Column("pinned_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("crawls", sa.Column("pinned_by", sa.Uuid(), nullable=True))
    op.add_column("crawls", sa.Column("pages_removed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_crawls_pinned_by_users"), "crawls", "users", ["pinned_by"], ["id"], ondelete="SET NULL"
    )
    op.create_check_constraint(
        op.f("ck_crawls_pinned"),
        "crawls",
        "pinned_at IS NULL OR (status = 'completed' AND mode = 'owned' AND pages_removed_at IS NULL)",
    )
    op.create_index(
        "uq_crawls_pinned_site",
        "crawls",
        ["site_id"],
        unique=True,
        postgresql_where=sa.text("pinned_at IS NOT NULL"),
    )


def downgrade() -> None:
    _site_url_keys(None)
    op.drop_index("uq_crawls_pinned_site", table_name="crawls", postgresql_where=sa.text("pinned_at IS NOT NULL"))
    op.drop_constraint(op.f("ck_crawls_pinned"), "crawls", type_="check")
    op.drop_constraint(op.f("fk_crawls_pinned_by_users"), "crawls", type_="foreignkey")
    op.drop_column("crawls", "pages_removed_at")
    op.drop_column("crawls", "pinned_by")
    op.drop_column("crawls", "pinned_at")
    op.drop_index("ix_storage_cleanup_runs_started", table_name="storage_cleanup_runs")
    op.drop_table("storage_cleanup_runs")
    op.drop_table("installation")
