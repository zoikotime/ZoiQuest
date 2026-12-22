"""Findings across crawls: each run is compared with the site's previous completed crawl. A finding
is new, persisting or changed, and a finding of the previous crawl that is gone is recorded with
why: resolved, not rechecked, no longer applying, or superseded by another finding.

Existing runs and findings get NULL in every new column: they were never compared, so whether a
finding was new is unknown, never assumed. A reference to a crawl becomes NULL when that crawl is
deleted (only that column; the row stays).

Downgrading drops the comparison columns and the resolutions; running the checks again produces
them.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-21 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREVIOUS_OUTCOMES = "'passed', 'not_checked', 'not_applicable', 'reported', 'not_seen', 'unknown'"


def upgrade() -> None:
    op.add_column("technical_check_runs", sa.Column("compared_crawl_id", sa.Uuid(), nullable=True))
    op.add_column("technical_check_runs", sa.Column("comparison", sa.String(length=20), nullable=True))
    op.create_foreign_key(
        "fk_technical_check_runs_compared_crawl",
        "technical_check_runs",
        "crawls",
        ["compared_crawl_id", "organization_id", "mode"],
        ["id", "organization_id", "mode"],
        ondelete="SET NULL (compared_crawl_id)",
    )
    op.create_check_constraint(
        op.f("ck_technical_check_runs_comparison"),
        "technical_check_runs",
        "comparison IS NULL OR comparison IN ('evaluated', 'stored_findings', 'unavailable')",
    )
    op.create_index("ix_technical_check_runs_compared_crawl", "technical_check_runs", ["compared_crawl_id"])

    op.add_column("technical_findings", sa.Column("change", sa.String(length=12), nullable=True))
    op.add_column("technical_findings", sa.Column("previous_outcome", sa.String(length=20), nullable=True))
    op.add_column(
        "technical_findings",
        sa.Column("change_detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("technical_findings", sa.Column("first_seen_crawl_id", sa.Uuid(), nullable=True))
    op.add_column("technical_findings", sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_technical_findings_first_seen_crawl",
        "technical_findings",
        "crawls",
        ["first_seen_crawl_id", "organization_id", "mode"],
        ["id", "organization_id", "mode"],
        ondelete="SET NULL (first_seen_crawl_id)",
    )
    op.create_check_constraint(
        op.f("ck_technical_findings_change"),
        "technical_findings",
        "change IS NULL OR change IN ('new', 'persisting', 'changed')",
    )
    op.create_check_constraint(
        op.f("ck_technical_findings_previous_outcome"),
        "technical_findings",
        f"previous_outcome IS NULL OR (change = 'new' AND previous_outcome IN ({PREVIOUS_OUTCOMES}))",
    )
    op.create_check_constraint(
        op.f("ck_technical_findings_first_seen"),
        "technical_findings",
        "(change IS NULL) = (first_seen_at IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_technical_findings_change_fields"),
        "technical_findings",
        "(change = 'new') = (previous_outcome IS NOT NULL) AND (change_detail IS NULL OR change = 'changed')",
    )
    op.create_index("ix_technical_findings_first_seen_crawl", "technical_findings", ["first_seen_crawl_id"])

    op.create_table(
        "technical_finding_resolutions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("crawl_id", sa.Uuid(), nullable=False),
        sa.Column("previous_crawl_id", sa.Uuid(), nullable=True),
        sa.Column("rule_id", sa.String(length=80), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("subject", sa.String(length=10), nullable=False),
        sa.Column("crawl_url_id", sa.BigInteger(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("first_seen_crawl_id", sa.Uuid(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "severity IN ('critical', 'high', 'medium', 'low')",
            name=op.f("ck_technical_finding_resolutions_severity"),
        ),
        sa.CheckConstraint(
            "kind IN ('error', 'warning')", name=op.f("ck_technical_finding_resolutions_kind")
        ),
        sa.CheckConstraint(
            "subject IN ('page', 'group', 'site', 'resource')",
            name=op.f("ck_technical_finding_resolutions_subject"),
        ),
        sa.CheckConstraint(
            "state IN ('resolved', 'not_rechecked', 'no_longer_applies', 'superseded')",
            name=op.f("ck_technical_finding_resolutions_state"),
        ),
        sa.CheckConstraint(
            "(state = 'resolved') = (reason IS NULL)", name=op.f("ck_technical_finding_resolutions_reason")
        ),
        sa.CheckConstraint(
            "fingerprint ~ '^[0-9a-f]{64}$'", name=op.f("ck_technical_finding_resolutions_fingerprint")
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "crawl_id", "organization_id", "mode"],
            [
                "technical_check_runs.id",
                "technical_check_runs.crawl_id",
                "technical_check_runs.organization_id",
                "technical_check_runs.mode",
            ],
            name="fk_technical_finding_resolutions_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["crawl_url_id", "crawl_id"],
            ["crawl_urls.id", "crawl_urls.crawl_id"],
            name="fk_technical_finding_resolutions_crawl_url",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["previous_crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            name="fk_technical_finding_resolutions_previous_crawl",
            ondelete="SET NULL (previous_crawl_id)",
        ),
        sa.ForeignKeyConstraint(
            ["first_seen_crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            name="fk_technical_finding_resolutions_first_seen_crawl",
            ondelete="SET NULL (first_seen_crawl_id)",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technical_finding_resolutions")),
        sa.UniqueConstraint(
            "run_id", "fingerprint", name=op.f("uq_technical_finding_resolutions_run_id_fingerprint")
        ),
    )
    op.create_index("ix_technical_finding_resolutions_run", "technical_finding_resolutions", ["run_id", "id"])
    op.create_index(
        "ix_technical_finding_resolutions_crawl_url", "technical_finding_resolutions", ["crawl_url_id"]
    )
    op.create_index(
        "ix_technical_finding_resolutions_previous_crawl",
        "technical_finding_resolutions",
        ["previous_crawl_id"],
    )
    op.create_index(
        "ix_technical_finding_resolutions_first_seen_crawl",
        "technical_finding_resolutions",
        ["first_seen_crawl_id"],
    )


def downgrade() -> None:
    op.drop_table("technical_finding_resolutions")
    op.drop_index("ix_technical_findings_first_seen_crawl", table_name="technical_findings")
    op.drop_constraint(op.f("ck_technical_findings_change_fields"), "technical_findings", type_="check")
    op.drop_constraint(op.f("ck_technical_findings_first_seen"), "technical_findings", type_="check")
    op.drop_constraint(op.f("ck_technical_findings_previous_outcome"), "technical_findings", type_="check")
    op.drop_constraint(op.f("ck_technical_findings_change"), "technical_findings", type_="check")
    op.drop_constraint("fk_technical_findings_first_seen_crawl", "technical_findings", type_="foreignkey")
    for column in ("first_seen_at", "first_seen_crawl_id", "change_detail", "previous_outcome", "change"):
        op.drop_column("technical_findings", column)
    op.drop_index("ix_technical_check_runs_compared_crawl", table_name="technical_check_runs")
    op.drop_constraint(op.f("ck_technical_check_runs_comparison"), "technical_check_runs", type_="check")
    op.drop_constraint("fk_technical_check_runs_compared_crawl", "technical_check_runs", type_="foreignkey")
    op.drop_column("technical_check_runs", "comparison")
    op.drop_column("technical_check_runs", "compared_crawl_id")
