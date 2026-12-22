"""Page storage: snapshots, links, images, content references, storage usage; crawl mode,
host and paused state.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21 15:13:21.607109
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "status IN ('queued', 'running', 'cancelling', 'cancelled', 'completed', 'failed')"
NEW_STATUSES = "status IN ('queued', 'running', 'paused', 'cancelling', 'cancelled', 'completed', 'failed')"


def upgrade() -> None:
    # Crawls first: snapshots refer to (id, organization_id, mode).
    op.add_column("crawls", sa.Column("mode", sa.String(length=10), server_default="owned", nullable=False))
    op.add_column("crawls", sa.Column("host", sa.String(length=253), nullable=True))
    op.execute("UPDATE crawls SET host = sites.host FROM sites WHERE sites.id = crawls.site_id")
    op.alter_column("crawls", "host", nullable=False)
    op.add_column("crawls", sa.Column("pause_reason", sa.String(length=40), nullable=True))
    op.add_column("crawls", sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint(op.f("ck_crawls_status"), "crawls", type_="check")
    op.create_check_constraint(op.f("ck_crawls_status"), "crawls", NEW_STATUSES)
    op.create_check_constraint(op.f("ck_crawls_owned_only"), "crawls", "mode = 'owned'")
    op.create_check_constraint(
        op.f("ck_crawls_pause_reason"), "crawls", "(status = 'paused') = (pause_reason IS NOT NULL)"
    )
    op.create_unique_constraint(op.f("uq_crawls_id_organization_id_mode"), "crawls", ["id", "organization_id", "mode"])
    op.drop_index("uq_crawls_active_site", table_name="crawls")
    op.create_index(
        "uq_crawls_active_site",
        "crawls",
        ["site_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running', 'paused', 'cancelling')"),
    )
    op.create_index(
        "uq_crawls_running_host",
        "crawls",
        ["host"],
        unique=True,
        postgresql_where=sa.text("status IN ('running', 'cancelling')"),
    )

    op.create_table('content_blobs',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('mode', sa.String(length=10), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('raw_bytes', sa.BigInteger(), nullable=False),
    sa.Column('stored_bytes', sa.BigInteger(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f('ck_content_blobs_mode')),
    sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f('ck_content_blobs_sha256')),
    sa.CheckConstraint('raw_bytes >= 0 AND stored_bytes > 0', name=op.f('ck_content_blobs_sizes')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_content_blobs_organization_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_content_blobs')),
    sa.UniqueConstraint('id', 'organization_id', 'mode', name=op.f('uq_content_blobs_id_organization_id_mode')),
    sa.UniqueConstraint('organization_id', 'mode', 'sha256', name=op.f('uq_content_blobs_organization_id_mode_sha256'))
    )
    op.create_table('storage_usage',
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('mode', sa.String(length=10), nullable=False),
    sa.Column('stored_bytes', sa.BigInteger(), server_default='0', nullable=False),
    sa.Column('blobs', sa.BigInteger(), server_default='0', nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f('ck_storage_usage_mode')),
    sa.CheckConstraint('stored_bytes >= 0 AND blobs >= 0', name=op.f('ck_storage_usage_positive')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_storage_usage_organization_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('organization_id', 'mode', name=op.f('pk_storage_usage'))
    )
    op.create_table('site_urls',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('site_id', sa.Uuid(), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('url_hash', sa.String(length=64), nullable=False),
    sa.Column('first_seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_site_urls_organization_id_organizations'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_site_urls_site_id_sites'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_site_urls')),
    sa.UniqueConstraint('id', 'organization_id', name=op.f('uq_site_urls_id_organization_id')),
    sa.UniqueConstraint('site_id', 'url_hash', name=op.f('uq_site_urls_site_id_url_hash'))
    )
    op.create_table('page_snapshots',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('mode', sa.String(length=10), nullable=False),
    sa.Column('crawl_id', sa.Uuid(), nullable=False),
    sa.Column('crawl_url_id', sa.BigInteger(), nullable=False),
    sa.Column('site_id', sa.Uuid(), nullable=False),
    sa.Column('site_url_id', sa.BigInteger(), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('http_status', sa.Integer(), nullable=True),
    sa.Column('content_type', sa.String(length=100), nullable=True),
    sa.Column('raw_bytes', sa.BigInteger(), nullable=False),
    sa.Column('html_blob_id', sa.BigInteger(), nullable=False),
    sa.Column('markdown_blob_id', sa.BigInteger(), nullable=True),
    sa.Column('encoding', sa.String(length=40), nullable=True),
    sa.Column('encoding_source', sa.String(length=20), nullable=True),
    sa.Column('extraction', sa.String(length=10), nullable=False),
    sa.Column('extractor_version', sa.String(length=10), nullable=False),
    sa.Column('markdown_status', sa.String(length=20), nullable=False),
    sa.Column('title', sa.Text(), nullable=True),
    sa.Column('title_count', sa.Integer(), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('description_count', sa.Integer(), nullable=False),
    sa.Column('canonical', sa.Text(), nullable=True),
    sa.Column('language', sa.String(length=40), nullable=True),
    sa.Column('word_count', sa.Integer(), nullable=True),
    sa.Column('links_total', sa.Integer(), nullable=False),
    sa.Column('links_stored', sa.Integer(), nullable=False),
    sa.Column('images_total', sa.Integer(), nullable=False),
    sa.Column('images_stored', sa.Integer(), nullable=False),
    sa.Column('signals', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(markdown_blob_id IS NULL) = (markdown_status <> 'generated')", name=op.f('ck_page_snapshots_markdown_blob')),
    sa.CheckConstraint("extraction IN ('ok', 'partial', 'failed')", name=op.f('ck_page_snapshots_extraction')),
    sa.CheckConstraint("markdown_status IN ('generated', 'skipped_large', 'failed', 'not_attempted')", name=op.f('ck_page_snapshots_markdown_status')),
    sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f('ck_page_snapshots_mode')),
    sa.ForeignKeyConstraint(['crawl_id', 'organization_id', 'mode'], ['crawls.id', 'crawls.organization_id', 'crawls.mode'], name='fk_page_snapshots_crawl', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['crawl_url_id'], ['crawl_urls.id'], name=op.f('fk_page_snapshots_crawl_url_id_crawl_urls'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['html_blob_id', 'organization_id', 'mode'], ['content_blobs.id', 'content_blobs.organization_id', 'content_blobs.mode'], name='fk_page_snapshots_html_blob', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['markdown_blob_id', 'organization_id', 'mode'], ['content_blobs.id', 'content_blobs.organization_id', 'content_blobs.mode'], name='fk_page_snapshots_markdown_blob', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_page_snapshots_organization_id_organizations'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['site_id'], ['sites.id'], name=op.f('fk_page_snapshots_site_id_sites'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['site_url_id', 'organization_id'], ['site_urls.id', 'site_urls.organization_id'], name='fk_page_snapshots_site_url'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_page_snapshots')),
    sa.UniqueConstraint('crawl_url_id', name=op.f('uq_page_snapshots_crawl_url_id')),
    sa.UniqueConstraint('id', 'organization_id', name=op.f('uq_page_snapshots_id_organization_id'))
    )
    op.create_index('ix_page_snapshots_crawl', 'page_snapshots', ['crawl_id'], unique=False)
    op.create_index('ix_page_snapshots_html_blob', 'page_snapshots', ['html_blob_id'], unique=False)
    op.create_index('ix_page_snapshots_markdown_blob', 'page_snapshots', ['markdown_blob_id'], unique=False)
    op.create_index('ix_page_snapshots_site_url', 'page_snapshots', ['site_url_id', 'fetched_at'], unique=False)
    op.create_table('page_images',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('snapshot_id', sa.BigInteger(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('src_url_id', sa.BigInteger(), nullable=True),
    sa.Column('alt', sa.Text(), nullable=True),
    sa.Column('has_size', sa.Boolean(), nullable=False),
    sa.Column('srcset', sa.Boolean(), nullable=False),
    sa.Column('loading', sa.String(length=10), nullable=True),
    sa.ForeignKeyConstraint(['snapshot_id', 'organization_id'], ['page_snapshots.id', 'page_snapshots.organization_id'], name='fk_page_images_snapshot', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['src_url_id', 'organization_id'], ['site_urls.id', 'site_urls.organization_id'], name='fk_page_images_src'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_page_images'))
    )
    op.create_index('ix_page_images_snapshot', 'page_images', ['snapshot_id'], unique=False)
    op.create_table('page_links',
    sa.Column('id', sa.BigInteger(), sa.Identity(always=False), nullable=False),
    sa.Column('snapshot_id', sa.BigInteger(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('target_url_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('element', sa.String(length=10), nullable=False),
    sa.Column('text', sa.String(length=300), nullable=True),
    sa.Column('nofollow', sa.Boolean(), nullable=False),
    sa.Column('rel', postgresql.ARRAY(sa.String(length=20)), nullable=False),
    sa.CheckConstraint("kind IN ('internal', 'external', 'site_variant')", name=op.f('ck_page_links_kind')),
    sa.ForeignKeyConstraint(['snapshot_id', 'organization_id'], ['page_snapshots.id', 'page_snapshots.organization_id'], name='fk_page_links_snapshot', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['target_url_id', 'organization_id'], ['site_urls.id', 'site_urls.organization_id'], name='fk_page_links_target'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_page_links'))
    )
    op.create_index('ix_page_links_snapshot', 'page_links', ['snapshot_id'], unique=False)
    op.create_index('ix_page_links_target', 'page_links', ['target_url_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_page_links_target', table_name='page_links')
    op.drop_index('ix_page_links_snapshot', table_name='page_links')
    op.drop_table('page_links')
    op.drop_index('ix_page_images_snapshot', table_name='page_images')
    op.drop_table('page_images')
    op.drop_index('ix_page_snapshots_site_url', table_name='page_snapshots')
    op.drop_index('ix_page_snapshots_markdown_blob', table_name='page_snapshots')
    op.drop_index('ix_page_snapshots_html_blob', table_name='page_snapshots')
    op.drop_index('ix_page_snapshots_crawl', table_name='page_snapshots')
    op.drop_table('page_snapshots')
    op.drop_table('site_urls')
    op.drop_table('storage_usage')
    op.drop_table('content_blobs')
    # A paused crawl cannot exist before this revision: it ends as cancelled.
    op.execute(
        "UPDATE crawls SET status = 'cancelled', end_reason = 'cancelled', finished_at = now(), "
        "pause_reason = NULL, paused_at = NULL, lease_owner = NULL, lease_expires_at = NULL, "
        "message = 'Paused crawl cancelled when the database was downgraded.' WHERE status = 'paused'"
    )
    op.drop_index("uq_crawls_running_host", table_name="crawls")
    op.drop_index("uq_crawls_active_site", table_name="crawls")
    op.create_index(
        "uq_crawls_active_site",
        "crawls",
        ["site_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running', 'cancelling')"),
    )
    op.drop_constraint(op.f("uq_crawls_id_organization_id_mode"), "crawls", type_="unique")
    op.drop_constraint(op.f("ck_crawls_pause_reason"), "crawls", type_="check")
    op.drop_constraint(op.f("ck_crawls_owned_only"), "crawls", type_="check")
    op.drop_constraint(op.f("ck_crawls_status"), "crawls", type_="check")
    op.create_check_constraint(op.f("ck_crawls_status"), "crawls", OLD_STATUSES)
    op.drop_column("crawls", "paused_at")
    op.drop_column("crawls", "pause_reason")
    op.drop_column("crawls", "host")
    op.drop_column("crawls", "mode")
