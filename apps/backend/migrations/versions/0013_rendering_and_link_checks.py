"""JavaScript rendering and link and image checks.

- crawls: phase (crawling, or verifying links and images afterwards), render_mode and what
  rendering did, and what the link and image checks found.
- crawl_urls: a new source, rendered_link, for links that appear only once JavaScript has run.
- page_links: rendered, true for such links (stored beside the downloaded HTML's own links).
- page_renders: one row per page rendered with JavaScript, comparing it with the downloaded HTML.
- link_checks: one row per external link or image checked after a crawl.

Existing rows are unchanged: earlier crawls have no rendering or checks recorded (None).
Downgrading refuses while rendered-link addresses exist, so no crawl record is silently changed.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("crawls", sa.Column("phase", sa.String(length=20), nullable=True))
    op.add_column("crawls", sa.Column("render_mode", sa.String(length=10), nullable=True))
    op.add_column("crawls", sa.Column("rendering", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column("crawls", sa.Column("verification", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.create_check_constraint(op.f("ck_crawls_phase"), "crawls", "phase IN ('crawling', 'verifying')")
    op.create_check_constraint(
        op.f("ck_crawls_render_mode"), "crawls", "render_mode IN ('auto', 'all', 'off')"
    )

    op.drop_constraint(op.f("ck_crawl_urls_source"), "crawl_urls", type_="check")
    op.create_check_constraint(
        op.f("ck_crawl_urls_source"),
        "crawl_urls",
        "source IN ('seed', 'link', 'sitemap', 'redirect', 'rendered_link')",
    )
    op.add_column("page_links", sa.Column("rendered", sa.Boolean(), server_default="false", nullable=False))

    op.create_table(
        "page_renders",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("crawl_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("crawl_url_id", sa.BigInteger(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("message", sa.String(length=300), nullable=True),
        sa.Column("comparison", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("needs_javascript", sa.Boolean(), nullable=True),
        sa.Column("navigated_to", sa.Text(), nullable=True),
        sa.Column("requests", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("robots_blocked", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("robots_blocked_total", sa.Integer(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('rendered', 'failed')", name=op.f("ck_page_renders_status")),
        sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f("ck_page_renders_mode")),
        sa.ForeignKeyConstraint(
            ["crawl_id"], ["crawls.id"], name=op.f("fk_page_renders_crawl_id_crawls"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["crawl_url_id"],
            ["crawl_urls.id"],
            name=op.f("fk_page_renders_crawl_url_id_crawl_urls"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_page_renders_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_page_renders")),
        sa.UniqueConstraint("crawl_url_id", name=op.f("uq_page_renders_crawl_url_id")),
    )
    op.create_index("ix_page_renders_crawl", "page_renders", ["crawl_id"])

    op.create_table(
        "link_checks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("crawl_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("url_hash", sa.String(length=64), nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("message", sa.String(length=300), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("final_url", sa.Text(), nullable=True),
        sa.Column("redirects", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=True),
        sa.Column("content_length", sa.BigInteger(), nullable=True),
        sa.Column("elapsed_ms", sa.Integer(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('external_link', 'image')", name=op.f("ck_link_checks_kind")),
        sa.CheckConstraint(
            "status IN ('ok', 'redirected', 'broken', 'not_verifiable', 'not_checked')",
            name=op.f("ck_link_checks_status"),
        ),
        sa.CheckConstraint("mode IN ('owned', 'public')", name=op.f("ck_link_checks_mode")),
        sa.ForeignKeyConstraint(
            ["crawl_id"], ["crawls.id"], name=op.f("fk_link_checks_crawl_id_crawls"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_link_checks_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_link_checks")),
        sa.UniqueConstraint(
            "crawl_id", "kind", "url_hash", name=op.f("uq_link_checks_crawl_id_kind_url_hash")
        ),
    )


def downgrade() -> None:
    bind = op.get_bind()
    rendered = bind.execute(
        sa.text("SELECT count(*) FROM crawl_urls WHERE source = 'rendered_link'")
    ).scalar()
    links = bind.execute(sa.text("SELECT count(*) FROM page_links WHERE rendered")).scalar()
    if rendered or links:
        raise RuntimeError(
            f"{rendered} crawl addresses and {links} links were found through rendering; downgrading would "
            "misrecord them. Delete those crawls first."
        )
    op.drop_table("link_checks")
    op.drop_column("page_links", "rendered")
    op.drop_index("ix_page_renders_crawl", table_name="page_renders")
    op.drop_table("page_renders")
    op.drop_constraint(op.f("ck_crawl_urls_source"), "crawl_urls", type_="check")
    op.create_check_constraint(
        op.f("ck_crawl_urls_source"), "crawl_urls", "source IN ('seed', 'link', 'sitemap', 'redirect')"
    )
    op.drop_constraint(op.f("ck_crawls_render_mode"), "crawls", type_="check")
    op.drop_constraint(op.f("ck_crawls_phase"), "crawls", type_="check")
    op.drop_column("crawls", "verification")
    op.drop_column("crawls", "rendering")
    op.drop_column("crawls", "render_mode")
    op.drop_column("crawls", "phase")
