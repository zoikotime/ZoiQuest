"""Search Intelligence: named query segments on a research project.

One column on Search Intelligence's own search_projects table, and no new table:

- search_projects.segments: the project's named segments (app.search.segments), a JSON array of
  definitions, each a name with its terms and exclusions; an empty array for a project without any.
  Brand and non-brand segments come from the project's brand terms and are not stored.

Downgrading drops the column and the segments in it; brand terms are kept.

Revision ID: c5_0002
Revises: c5_0001
Create Date: 2026-12-23 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5_0002"
down_revision: str | None = "c5_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "search_projects",
        sa.Column("segments", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_search_projects_segments"), "search_projects", "jsonb_typeof(segments) = 'array'"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_search_projects_segments"), "search_projects", type_="check")
    op.drop_column("search_projects", "segments")
