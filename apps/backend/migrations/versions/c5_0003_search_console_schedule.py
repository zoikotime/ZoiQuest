"""Search Intelligence: the automatic daily Search Console sync.

Two columns on Search Intelligence's own search_gsc_properties table, and no new table:

- auto_sync: whether the worker syncs the property every day by itself (on by default). Admins can
  turn it off; syncs they start themselves work either way.
- auto_sync_day: the last Search Console day (a Pacific Time day) an automatic sync was queued for,
  or found already read. It is checked and set while the property's row is locked, so two workers
  never queue the same day twice.

Overlapping syncs of one property were already impossible: uq_search_runs_one_active_per_property
(c5_0001) allows one waiting or running sync per property.

Downgrading drops both columns; synced data and sync history are kept.

Revision ID: c5_0003
Revises: c5_0002
Create Date: 2026-12-24 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5_0003"
down_revision: str | None = "c5_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "search_gsc_properties",
        sa.Column("auto_sync", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column("search_gsc_properties", sa.Column("auto_sync_day", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("search_gsc_properties", "auto_sync_day")
    op.drop_column("search_gsc_properties", "auto_sync")
