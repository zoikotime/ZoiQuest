"""Indexes for reading stored pages in order: a crawl's pages, and a page's links and images,
each walked by cursor.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21 17:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = (
    ("ix_page_snapshots_crawl", "page_snapshots", ["crawl_id", "id"], ["crawl_id"]),
    ("ix_page_links_snapshot", "page_links", ["snapshot_id", "position"], ["snapshot_id"]),
    ("ix_page_images_snapshot", "page_images", ["snapshot_id", "position"], ["snapshot_id"]),
)


def upgrade() -> None:
    for name, table, columns, _old in INDEXES:
        op.drop_index(name, table_name=table)
        op.create_index(name, table, columns)


def downgrade() -> None:
    for name, table, _columns, old in INDEXES:
        op.drop_index(name, table_name=table)
        op.create_index(name, table, old)
