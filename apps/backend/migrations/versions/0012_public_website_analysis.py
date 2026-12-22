"""Public Website Analysis: sites in public mode, their own source grants, public crawls and the
crawler opt-out list.

- sites: a mode (owned, the default for every existing site, or public) and, for public sites, the
  purpose the user confirmed. A public site never carries an ownership proof. An organization can hold
  the same address once per mode.
- source_grants: a public_site kind, separate from owned_site.
- crawls: public crawls are allowed, and a crawl's mode must be its site's mode (a foreign key on
  site and mode), so the database itself refuses owned and public mixing.
- crawl_opt_outs: hosts whose owners asked not to be analysed. Checked before any public crawl.

Existing rows are unchanged (sites become owned). Downgrading refuses while public sites exist, so
public data is never silently reclassified as owned.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-22 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sites", sa.Column("mode", sa.String(length=10), nullable=False, server_default="owned")
    )
    op.add_column("sites", sa.Column("public_purpose", sa.String(length=40), nullable=True))
    op.create_check_constraint(op.f("ck_sites_mode"), "sites", "mode IN ('owned', 'public')")
    op.create_check_constraint(
        op.f("ck_sites_public_without_proof"),
        "sites",
        "mode = 'owned' OR (proof_method IS NULL AND proof_digest IS NULL AND public_purpose IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_sites_purpose_public_only"), "sites", "mode = 'public' OR public_purpose IS NULL"
    )
    op.drop_constraint(op.f("uq_sites_organization_id_origin"), "sites", type_="unique")
    op.create_unique_constraint(
        op.f("uq_sites_organization_id_mode_origin"), "sites", ["organization_id", "mode", "origin"]
    )
    op.create_unique_constraint(op.f("uq_sites_id_mode"), "sites", ["id", "mode"])

    op.drop_constraint(op.f("ck_source_grants_source_kind"), "source_grants", type_="check")
    op.create_check_constraint(
        op.f("ck_source_grants_source_kind"), "source_grants", "source_kind IN ('owned_site', 'public_site')"
    )

    op.drop_constraint(op.f("ck_crawls_owned_only"), "crawls", type_="check")
    op.create_check_constraint(op.f("ck_crawls_mode"), "crawls", "mode IN ('owned', 'public')")
    op.create_foreign_key(
        op.f("fk_crawls_site_mode"),
        "crawls",
        "sites",
        ["site_id", "mode"],
        ["id", "mode"],
        ondelete="CASCADE",
    )

    op.create_table(
        "crawl_opt_outs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("host = lower(host)", name=op.f("ck_crawl_opt_outs_lower_case")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crawl_opt_outs")),
        sa.UniqueConstraint("host", name=op.f("uq_crawl_opt_outs_host")),
    )


def downgrade() -> None:
    bind = op.get_bind()
    public = bind.execute(sa.text("SELECT count(*) FROM sites WHERE mode = 'public'")).scalar()
    if public:
        raise RuntimeError(
            f"{public} public site(s) exist. Remove them before downgrading, so their data is not kept as owned."
        )
    op.drop_table("crawl_opt_outs")
    op.drop_constraint(op.f("fk_crawls_site_mode"), "crawls", type_="foreignkey")
    op.drop_constraint(op.f("ck_crawls_mode"), "crawls", type_="check")
    op.create_check_constraint(op.f("ck_crawls_owned_only"), "crawls", "mode = 'owned'")
    op.drop_constraint(op.f("ck_source_grants_source_kind"), "source_grants", type_="check")
    op.create_check_constraint(
        op.f("ck_source_grants_source_kind"), "source_grants", "source_kind IN ('owned_site')"
    )
    op.drop_constraint(op.f("uq_sites_id_mode"), "sites", type_="unique")
    op.drop_constraint(op.f("uq_sites_organization_id_mode_origin"), "sites", type_="unique")
    op.create_unique_constraint(op.f("uq_sites_organization_id_origin"), "sites", ["organization_id", "origin"])
    op.drop_constraint(op.f("ck_sites_purpose_public_only"), "sites", type_="check")
    op.drop_constraint(op.f("ck_sites_public_without_proof"), "sites", type_="check")
    op.drop_constraint(op.f("ck_sites_mode"), "sites", type_="check")
    op.drop_column("sites", "public_purpose")
    op.drop_column("sites", "mode")
