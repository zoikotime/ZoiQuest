"""Coverage reviews of crawls, and failed re-checks noted on the run they left in place.

- crawls: the coverage version the recorded coverage was computed with, and a review of it under
  the current version. The recorded coverage is never changed; a review adds its own value beside it.
  Existing crawls get NULL: recorded under version 1, not reviewed.
- technical_check_runs: when a re-check of a crawl fails, its completed run stays its result and
  the failure (when, rule set, kind of error) is noted on that run.

No existing value is changed. Downgrading removes these columns and what they hold.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-22 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("crawls", sa.Column("coverage_version", sa.SmallInteger(), nullable=True))
    op.add_column("crawls", sa.Column("coverage_review", sa.String(length=12), nullable=True))
    op.add_column("crawls", sa.Column("reviewed_coverage", sa.String(length=10), nullable=True))
    op.add_column("crawls", sa.Column("reviewed_coverage_reason", sa.String(length=40), nullable=True))
    op.add_column("crawls", sa.Column("reviewed_coverage_version", sa.SmallInteger(), nullable=True))
    op.add_column("crawls", sa.Column("coverage_reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f("ck_crawls_coverage_review"),
        "crawls",
        "coverage_review IS NULL OR coverage_review IN ('unchanged', 'recomputed', 'outdated')",
    )
    op.create_check_constraint(
        op.f("ck_crawls_reviewed_coverage"), "crawls", "reviewed_coverage IN ('complete', 'partial', 'none')"
    )
    op.create_check_constraint(
        op.f("ck_crawls_reviewed_coverage_set"),
        "crawls",
        "(coverage_review IS NULL OR coverage_review = 'outdated') = (reviewed_coverage IS NULL)",
    )

    op.add_column(
        "technical_check_runs", sa.Column("recheck_failed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("technical_check_runs", sa.Column("recheck_failed_ruleset", sa.String(length=10), nullable=True))
    op.add_column(
        "technical_check_runs", sa.Column("recheck_failed_message", sa.String(length=500), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_technical_check_runs_recheck_failed"),
        "technical_check_runs",
        "(recheck_failed_at IS NULL) = (recheck_failed_ruleset IS NULL)"
        " AND (recheck_failed_at IS NULL) = (recheck_failed_message IS NULL)"
        " AND (recheck_failed_at IS NULL OR status = 'completed')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_technical_check_runs_recheck_failed"), "technical_check_runs", type_="check")
    op.drop_column("technical_check_runs", "recheck_failed_message")
    op.drop_column("technical_check_runs", "recheck_failed_ruleset")
    op.drop_column("technical_check_runs", "recheck_failed_at")

    op.drop_constraint(op.f("ck_crawls_reviewed_coverage_set"), "crawls", type_="check")
    op.drop_constraint(op.f("ck_crawls_reviewed_coverage"), "crawls", type_="check")
    op.drop_constraint(op.f("ck_crawls_coverage_review"), "crawls", type_="check")
    op.drop_column("crawls", "coverage_reviewed_at")
    op.drop_column("crawls", "reviewed_coverage_version")
    op.drop_column("crawls", "reviewed_coverage_reason")
    op.drop_column("crawls", "reviewed_coverage")
    op.drop_column("crawls", "coverage_review")
    op.drop_column("crawls", "coverage_version")
