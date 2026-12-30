"""Joins the two lines of migrations that start from 0012: Website Intelligence (0013 to 0015) and
Search Intelligence (c5_0001 to c5_0003). They change different tables, so a database may have
applied either line first. From here on there is one line again.

- technical_finding_resolutions: the rule for the state is written again exactly as 0010 has it. A
  database that applied 0010 before "superseded" was added to it refuses that state; every other
  database has this rule already, and nothing changes there.

No row is changed.

Downgrading leads back to the two separate lines, and the steps below them delete data for good: the
website analyses, or everything in Search Intelligence. Upgrading again would not bring it back, so
downgrading refuses while a research project or a website analysis exists.

Revision ID: 0016
Revises: 0015, c5_0003
Create Date: 2026-12-30 13:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | Sequence[str] | None = ("0015", "c5_0003")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_technical_finding_resolutions_state"), "technical_finding_resolutions", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_technical_finding_resolutions_state"),
        "technical_finding_resolutions",
        "state IN ('resolved', 'not_rechecked', 'no_longer_applies', 'superseded')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    projects = bind.execute(sa.text("SELECT count(*) FROM search_projects")).scalar()
    analyses = bind.execute(sa.text("SELECT count(*) FROM crawl_analyses")).scalar()
    if projects or analyses:
        raise RuntimeError(
            f"{projects} research project(s) and {analyses} website analysis record(s) exist. Downgrading "
            "would delete Search Intelligence data or website analyses for good. Restore a backup taken "
            "before the upgrade instead."
        )
    # The rule for the state stays: 0010 defines it the same way.
