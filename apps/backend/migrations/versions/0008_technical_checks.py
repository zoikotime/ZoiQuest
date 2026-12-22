"""Technical checks: one run per crawl, a result for each rule with its counts, and the findings.

A unique key on (id, crawl_id) of crawl_urls lets a finding require an address of its own crawl.

Downgrading drops every check run, rule result and finding; they can be produced again from the
stored crawls.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint("uq_crawl_urls_id_crawl_id", "crawl_urls", ["id", "crawl_id"])

    op.create_table(
        "technical_check_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("crawl_id", sa.Uuid(), nullable=False),
        sa.Column("ruleset_version", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("crawl_coverage", sa.String(length=10), nullable=True),
        sa.Column("crawl_coverage_reason", sa.String(length=40), nullable=True),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f("ck_technical_check_runs_mode")),
        sa.CheckConstraint("status IN ('completed', 'failed')", name=op.f("ck_technical_check_runs_status")),
        sa.ForeignKeyConstraint(
            ["crawl_id", "organization_id", "mode"],
            ["crawls.id", "crawls.organization_id", "crawls.mode"],
            name="fk_technical_check_runs_crawl",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_technical_check_runs_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["site_id"], ["sites.id"], name=op.f("fk_technical_check_runs_site_id_sites"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technical_check_runs")),
        sa.UniqueConstraint("crawl_id", name=op.f("uq_technical_check_runs_crawl_id")),
        sa.UniqueConstraint("id", "organization_id", name=op.f("uq_technical_check_runs_id_organization_id")),
        sa.UniqueConstraint(
            "id",
            "crawl_id",
            "organization_id",
            "mode",
            name=op.f("uq_technical_check_runs_id_crawl_id_organization_id_mode"),
        ),
    )
    op.create_index("ix_technical_check_runs_site", "technical_check_runs", ["site_id", "finished_at"])

    op.create_table(
        "technical_rule_results",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.String(length=80), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("site_wide", sa.Boolean(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("subjects", sa.Integer(), nullable=False),
        sa.Column("passed", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("warnings", sa.Integer(), nullable=False),
        sa.Column("not_checked", sa.Integer(), nullable=False),
        sa.Column("not_applicable", sa.Integer(), nullable=False),
        sa.Column("findings", sa.Integer(), nullable=False),
        sa.Column("not_checked_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("not_applicable_reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.CheckConstraint(
            "severity IN ('critical', 'high', 'medium', 'low')", name=op.f("ck_technical_rule_results_severity")
        ),
        sa.CheckConstraint(
            "state IN ('passed', 'issues', 'incomplete', 'not_checked', 'not_applicable')",
            name=op.f("ck_technical_rule_results_state"),
        ),
        sa.CheckConstraint(
            "passed >= 0 AND errors >= 0 AND warnings >= 0 AND not_checked >= 0 AND not_applicable >= 0"
            " AND findings >= 0",
            name=op.f("ck_technical_rule_results_counts"),
        ),
        sa.CheckConstraint(
            "subjects = passed + errors + warnings + not_checked", name=op.f("ck_technical_rule_results_subjects")
        ),
        sa.CheckConstraint(
            "(state = 'issues') = (errors + warnings > 0)"
            " AND (findings > 0) = (errors + warnings > 0) AND findings <= errors + warnings"
            " AND (state <> 'passed' OR (not_checked = 0 AND subjects > 0))"
            " AND (state <> 'not_checked' OR (subjects > 0 AND subjects = not_checked))"
            " AND (state <> 'incomplete' OR (subjects > 0 AND (not_checked > 0 OR site_wide)))"
            " AND (state <> 'not_applicable' OR subjects = 0)",
            name=op.f("ck_technical_rule_results_state_counts"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "organization_id"],
            ["technical_check_runs.id", "technical_check_runs.organization_id"],
            name="fk_technical_rule_results_run",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technical_rule_results")),
        sa.UniqueConstraint("run_id", "rule_id", name=op.f("uq_technical_rule_results_run_id_rule_id")),
    )

    op.create_table(
        "technical_findings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("crawl_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.String(length=80), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("subject", sa.String(length=10), nullable=False),
        sa.Column("crawl_url_id", sa.BigInteger(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "severity IN ('critical', 'high', 'medium', 'low')", name=op.f("ck_technical_findings_severity")
        ),
        sa.CheckConstraint("kind IN ('error', 'warning')", name=op.f("ck_technical_findings_kind")),
        sa.CheckConstraint(
            "subject IN ('page', 'group', 'site', 'resource')", name=op.f("ck_technical_findings_subject")
        ),
        sa.CheckConstraint(
            "subject <> 'page' OR crawl_url_id IS NOT NULL", name=op.f("ck_technical_findings_page_subject")
        ),
        sa.CheckConstraint("fingerprint ~ '^[0-9a-f]{64}$'", name=op.f("ck_technical_findings_fingerprint")),
        sa.ForeignKeyConstraint(
            ["run_id", "crawl_id", "organization_id", "mode"],
            [
                "technical_check_runs.id",
                "technical_check_runs.crawl_id",
                "technical_check_runs.organization_id",
                "technical_check_runs.mode",
            ],
            name="fk_technical_findings_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["crawl_url_id", "crawl_id"],
            ["crawl_urls.id", "crawl_urls.crawl_id"],
            name="fk_technical_findings_crawl_url",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_technical_findings")),
        sa.UniqueConstraint("run_id", "fingerprint", name=op.f("uq_technical_findings_run_id_fingerprint")),
    )
    op.create_index("ix_technical_findings_run", "technical_findings", ["run_id", "id"])
    op.create_index("ix_technical_findings_run_rule", "technical_findings", ["run_id", "rule_id", "id"])
    op.create_index("ix_technical_findings_crawl_url", "technical_findings", ["crawl_url_id"])


def downgrade() -> None:
    op.drop_table("technical_findings")
    op.drop_table("technical_rule_results")
    op.drop_index("ix_technical_check_runs_site", table_name="technical_check_runs")
    op.drop_table("technical_check_runs")
    op.drop_constraint("uq_crawl_urls_id_crawl_id", "crawl_urls", type_="unique")
