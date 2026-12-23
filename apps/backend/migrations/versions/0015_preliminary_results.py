"""Preliminary results while a crawl runs.

- technical_check_runs and crawl_analyses: status may also be 'preliminary', the results for the
  pages a running crawl has read so far (app.checks.live). The column widens from 10 to 12
  characters. The crawl's final run and analysis replace them when it ends.

Existing rows are unchanged. The downgrade deletes preliminary rows, which exist only while crawls
run; their pages stay, and the worker checks and analyses finished crawls again when idle.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-23 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("technical_check_runs", "crawl_analyses")


def _status(table: str, length: int, existing: int, values: str) -> None:
    op.drop_constraint(op.f(f"ck_{table}_status"), table, type_="check")
    op.alter_column(
        table,
        "status",
        type_=sa.String(length=length),
        existing_type=sa.String(length=existing),
        existing_nullable=False,
    )
    op.create_check_constraint(op.f(f"ck_{table}_status"), table, f"status IN ({values})")


def upgrade() -> None:
    for table in TABLES:
        _status(table, 12, 10, "'completed', 'failed', 'preliminary'")


def downgrade() -> None:
    op.execute("DELETE FROM technical_check_runs WHERE status = 'preliminary'")
    op.execute("DELETE FROM crawl_analyses WHERE status = 'preliminary'")
    for table in TABLES:
        _status(table, 10, 12, "'completed', 'failed'")
