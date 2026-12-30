"""Search Intelligence: research projects, keywords, keyword lists, imported files and their
metric values, processing runs, clusters, topics, page mappings, Search Console connections,
properties and performance rows, and opportunities. Fifteen new tables; no existing table changes
except one:

- source_grants: a search_console kind, for the recorded permission to read an organization's
  Search Console data, separate from owned_site and public_site.

Every new table carries its organization, and composite foreign keys keep each reference inside one
organization (and project). Downgrading drops the new tables and refuses while Search Console grants
exist, so a grant is never left with a kind the old constraint does not know.

The revision ID is c5_0001 rather than the next number, so it cannot collide with the Website
Intelligence migrations being written at the same time; at integration it is placed after their
last revision.

Revision ID: c5_0001
Revises: 0012
Create Date: 2026-12-22 17:10:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5_0001"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_source_grants_source_kind"), "source_grants", type_="check")
    op.create_check_constraint(
        op.f("ck_source_grants_source_kind"),
        "source_grants",
        "source_kind IN ('owned_site', 'public_site', 'search_console')",
    )

    op.create_table(
        "search_gsc_connections",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source_grant_id", sa.Uuid(), nullable=True),
        sa.Column("state_hash", sa.String(length=64), nullable=True),
        sa.Column("verifier_enc", sa.LargeBinary(), nullable=True),
        sa.Column("pending_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("return_to", sa.String(length=300), nullable=True),
        sa.Column("refresh_token_enc", sa.LargeBinary(), nullable=True),
        sa.Column("token_key_id", sa.String(length=16), nullable=True),
        sa.Column("scope", sa.String(length=300), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disconnected_by", sa.Uuid(), nullable=True),
        sa.Column("last_error_code", sa.String(length=40), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status <> 'active' OR refresh_token_enc IS NOT NULL",
            name=op.f("ck_search_gsc_connections_active_token"),
        ),
        sa.CheckConstraint(
            "status <> 'pending' OR state_hash IS NOT NULL",
            name=op.f("ck_search_gsc_connections_pending_state"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'needs_reconnect', 'disconnected', 'failed')",
            name=op.f("ck_search_gsc_connections_status"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_search_gsc_connections_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["disconnected_by"],
            ["users.id"],
            name=op.f("fk_search_gsc_connections_disconnected_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_gsc_connections_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_grant_id"],
            ["source_grants.id"],
            name=op.f("fk_search_gsc_connections_source_grant_id_source_grants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_gsc_connections")),
        sa.UniqueConstraint(
            "id", "organization_id", name=op.f("uq_search_gsc_connections_id_organization_id")
        ),
    )
    op.create_index(
        op.f("ix_search_gsc_connections_organization_id"),
        "search_gsc_connections",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "uq_search_gsc_connections_state",
        "search_gsc_connections",
        ["state_hash"],
        unique=True,
        postgresql_where=sa.text("state_hash IS NOT NULL"),
    )
    op.create_table(
        "search_gsc_properties",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("site_url", sa.String(length=2048), nullable=False),
        sa.Column("permission_level", sa.String(length=30), nullable=False),
        sa.Column("selected", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("available", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("synced_from", sa.Date(), nullable=True),
        sa.Column("synced_through", sa.Date(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id", "organization_id"],
            ["search_gsc_connections.id", "search_gsc_connections.organization_id"],
            name="fk_search_gsc_properties_connection",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_gsc_properties_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_gsc_properties")),
        sa.UniqueConstraint(
            "connection_id", "site_url", name=op.f("uq_search_gsc_properties_connection_id_site_url")
        ),
        sa.UniqueConstraint(
            "id", "organization_id", name=op.f("uq_search_gsc_properties_id_organization_id")
        ),
    )
    op.create_index(
        op.f("ix_search_gsc_properties_organization_id"),
        "search_gsc_properties",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "search_projects",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("language", sa.String(length=3), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=True),
        sa.Column(
            "brand_terms", postgresql.ARRAY(sa.String(length=100)), server_default="{}", nullable=False
        ),
        sa.Column("site_url", sa.String(length=2048), nullable=True),
        sa.Column("gsc_property_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "country IS NULL OR country ~ '^[A-Z]{2}$'", name=op.f("ck_search_projects_country")
        ),
        sa.CheckConstraint("language ~ '^[a-z]{2,3}$'", name=op.f("ck_search_projects_language")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_search_projects_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["gsc_property_id", "organization_id"],
            ["search_gsc_properties.id", "search_gsc_properties.organization_id"],
            name="fk_search_projects_gsc_property",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_projects_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_projects")),
        sa.UniqueConstraint("id", "organization_id", name=op.f("uq_search_projects_id_organization_id")),
        sa.UniqueConstraint("organization_id", "name", name=op.f("uq_search_projects_organization_id_name")),
    )
    op.create_index(
        op.f("ix_search_projects_organization_id"), "search_projects", ["organization_id"], unique=False
    )
    op.create_table(
        "search_imports",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("file_name", sa.String(length=200), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("file_format", sa.String(length=4), nullable=False),
        sa.Column("encoding", sa.String(length=20), nullable=True),
        sa.Column("delimiter", sa.String(length=4), nullable=True),
        sa.Column("sheet_name", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("staged_file", sa.LargeBinary(), nullable=True),
        sa.Column("header", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("sample", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("row_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "suggested_mapping", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("column_mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("declared_source", sa.String(length=120), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column(
            "invalid_rows", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(status IN ('staged', 'importing')) = (staged_file IS NOT NULL)",
            name=op.f("ck_search_imports_staged_file"),
        ),
        sa.CheckConstraint("file_format IN ('csv', 'xlsx')", name=op.f("ck_search_imports_file_format")),
        sa.CheckConstraint(
            "status IN ('staged', 'importing', 'committed', 'failed', 'cancelled', 'expired')",
            name=op.f("ck_search_imports_status"),
        ),
        sa.CheckConstraint(
            "period_start IS NULL OR (period_end IS NOT NULL AND period_start <= period_end)",
            name=op.f("ck_search_imports_period"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_imports_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_imports_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name=op.f("fk_search_imports_uploaded_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_imports")),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "project_id",
            name=op.f("uq_search_imports_id_organization_id_project_id"),
        ),
        sa.UniqueConstraint("id", "organization_id", name=op.f("uq_search_imports_id_organization_id")),
    )
    op.create_index(
        op.f("ix_search_imports_organization_id"), "search_imports", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_search_imports_project_created", "search_imports", ["project_id", "created_at"], unique=False
    )
    op.create_table(
        "search_keyword_lists",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_search_keyword_lists_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_keyword_lists_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_keyword_lists_project",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_keyword_lists")),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "project_id",
            name=op.f("uq_search_keyword_lists_id_organization_id_project_id"),
        ),
        sa.UniqueConstraint("project_id", "name", name=op.f("uq_search_keyword_lists_project_id_name")),
    )
    op.create_index(
        op.f("ix_search_keyword_lists_organization_id"),
        "search_keyword_lists",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "search_keywords",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.String(length=300), nullable=False),
        sa.Column("normalized", sa.String(length=300), nullable=False),
        sa.Column("variant_key", sa.String(length=300), nullable=False),
        sa.Column("country", sa.String(length=2), server_default="", nullable=False),
        sa.Column("language", sa.String(length=3), nullable=False),
        sa.Column("word_count", sa.SmallInteger(), nullable=False),
        sa.Column("char_count", sa.SmallInteger(), nullable=False),
        sa.Column("origin", sa.String(length=12), nullable=False),
        sa.Column(
            "origin_detail", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("intent", sa.String(length=20), nullable=True),
        sa.Column("intent_method", sa.String(length=10), nullable=True),
        sa.Column("intent_ruleset", sa.SmallInteger(), nullable=True),
        sa.Column("intent_detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("intent_margin", sa.Float(), nullable=True),
        sa.Column("intent_note", sa.String(length=300), nullable=True),
        sa.Column("intent_set_by", sa.Uuid(), nullable=True),
        sa.Column("intent_set_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "intent IS NULL OR intent IN ('informational', 'navigational', 'commercial', 'transactional', 'unknown', 'ambiguous')",
            name=op.f("ck_search_keywords_intent"),
        ),
        sa.CheckConstraint(
            "intent_method <> 'manual' OR intent_set_at IS NOT NULL",
            name=op.f("ck_search_keywords_manual_intent_dated"),
        ),
        sa.CheckConstraint(
            "intent_method IS NULL OR intent_method IN ('rules', 'manual')",
            name=op.f("ck_search_keywords_intent_method"),
        ),
        sa.CheckConstraint(
            "origin IN ('user', 'generated', 'import', 'gsc')", name=op.f("ck_search_keywords_origin")
        ),
        sa.CheckConstraint(
            "(intent IS NULL) = (intent_method IS NULL)", name=op.f("ck_search_keywords_intent_has_method")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_search_keywords_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["intent_set_by"],
            ["users.id"],
            name=op.f("fk_search_keywords_intent_set_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_keywords_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_keywords_project",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_keywords")),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "project_id",
            name=op.f("uq_search_keywords_id_organization_id_project_id"),
        ),
        sa.UniqueConstraint(
            "project_id",
            "normalized",
            "country",
            "language",
            name=op.f("uq_search_keywords_project_id_normalized_country_language"),
        ),
    )
    op.create_index(
        "ix_search_keywords_org_normalized",
        "search_keywords",
        ["organization_id", "normalized"],
        unique=False,
    )
    op.create_index(
        op.f("ix_search_keywords_organization_id"), "search_keywords", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_search_keywords_project_created",
        "search_keywords",
        ["project_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_search_keywords_project_intent", "search_keywords", ["project_id", "intent"], unique=False
    )
    op.create_index(
        "ix_search_keywords_project_text", "search_keywords", ["project_id", "normalized", "id"], unique=False
    )
    op.create_index(
        "ix_search_keywords_project_variant", "search_keywords", ["project_id", "variant_key"], unique=False
    )
    op.create_table(
        "search_opportunities",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("subject", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("sources", postgresql.ARRAY(sa.String(length=120)), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("calculation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("limitations", sa.Text(), nullable=False),
        sa.Column("suggested_action", sa.Text(), nullable=False),
        sa.Column("evidence_class", sa.String(length=10), nullable=False),
        sa.Column("impressions", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="open", nullable=False),
        sa.Column("status_reason", sa.String(length=300), nullable=True),
        sa.Column("status_changed_by", sa.Uuid(), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_run_id", sa.Uuid(), nullable=True),
        sa.Column("last_run_id", sa.Uuid(), nullable=True),
        sa.Column(
            "first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "evidence_class IN ('measured', 'imported', 'mapping')",
            name=op.f("ck_search_opportunities_evidence_class"),
        ),
        sa.CheckConstraint(
            "kind IN ('unmapped_keyword', 'unmapped_cluster', 'thin_topic', 'duplicate_mapping', 'multiple_pages', 'low_ctr', 'page_two', 'missing_query', 'topic_no_visibility')",
            name=op.f("ck_search_opportunities_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'accepted', 'dismissed', 'resolved')",
            name=op.f("ck_search_opportunities_status"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_opportunities_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_opportunities_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["status_changed_by"],
            ["users.id"],
            name=op.f("fk_search_opportunities_status_changed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_opportunities")),
        sa.UniqueConstraint(
            "project_id", "fingerprint", name=op.f("uq_search_opportunities_project_id_fingerprint")
        ),
    )
    op.create_index(
        op.f("ix_search_opportunities_organization_id"),
        "search_opportunities",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_search_opportunities_project_status",
        "search_opportunities",
        ["project_id", "status"],
        unique=False,
    )
    op.create_table(
        "search_runs",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("property_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("algorithm", sa.String(length=40), nullable=True),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("progress", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", sa.String(length=80), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(kind = 'gsc_sync') = (property_id IS NOT NULL)", name=op.f("ck_search_runs_sync_has_property")
        ),
        sa.CheckConstraint(
            "kind = 'gsc_sync' OR project_id IS NOT NULL", name=op.f("ck_search_runs_has_project")
        ),
        sa.CheckConstraint(
            "kind IN ('discovery', 'intent', 'clustering', 'opportunities', 'gsc_sync', 'import')",
            name=op.f("ck_search_runs_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name=op.f("ck_search_runs_status"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_runs_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_runs_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["property_id", "organization_id"],
            ["search_gsc_properties.id", "search_gsc_properties.organization_id"],
            name="fk_search_runs_property",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_search_runs_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_runs")),
        sa.UniqueConstraint(
            "id", "organization_id", "project_id", name=op.f("uq_search_runs_id_organization_id_project_id")
        ),
        sa.UniqueConstraint("id", "organization_id", name=op.f("uq_search_runs_id_organization_id")),
    )
    op.create_index(
        "ix_search_runs_org_created", "search_runs", ["organization_id", "created_at"], unique=False
    )
    op.create_index(op.f("ix_search_runs_organization_id"), "search_runs", ["organization_id"], unique=False)
    op.create_index(
        "ix_search_runs_project_kind", "search_runs", ["project_id", "kind", "created_at"], unique=False
    )
    op.create_index(
        "ix_search_runs_waiting",
        "search_runs",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        "uq_search_runs_one_active_per_project",
        "search_runs",
        ["project_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running') AND project_id IS NOT NULL"),
    )
    op.create_index(
        "uq_search_runs_one_active_per_property",
        "search_runs",
        ["property_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running') AND property_id IS NOT NULL"),
    )
    op.create_table(
        "search_topics",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("origin", sa.String(length=10), nullable=False),
        sa.Column("locked", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("origin IN ('generated', 'manual')", name=op.f("ck_search_topics_origin")),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id", name=op.f("ck_search_topics_not_own_parent")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_search_topics_created_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_topics_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id", "organization_id", "project_id"],
            ["search_topics.id", "search_topics.organization_id", "search_topics.project_id"],
            name="fk_search_topics_parent",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_topics_project",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_topics")),
        sa.UniqueConstraint(
            "id", "organization_id", "project_id", name=op.f("uq_search_topics_id_organization_id_project_id")
        ),
    )
    op.create_index(
        op.f("ix_search_topics_organization_id"), "search_topics", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_search_topics_project_parent", "search_topics", ["project_id", "parent_id"], unique=False
    )
    op.create_index(
        "uq_search_topics_project_name",
        "search_topics",
        ["project_id", "name"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_table(
        "search_clusters",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("topic_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("name_origin", sa.String(length=10), nullable=False),
        sa.Column("lead_keyword_id", sa.Uuid(), nullable=True),
        sa.Column("size", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "name_origin IN ('generated', 'manual')", name=op.f("ck_search_clusters_name_origin")
        ),
        sa.ForeignKeyConstraint(
            ["lead_keyword_id", "organization_id", "project_id"],
            ["search_keywords.id", "search_keywords.organization_id", "search_keywords.project_id"],
            name="fk_search_clusters_lead_keyword",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_clusters_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "organization_id", "project_id"],
            ["search_runs.id", "search_runs.organization_id", "search_runs.project_id"],
            name="fk_search_clusters_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id", "organization_id", "project_id"],
            ["search_topics.id", "search_topics.organization_id", "search_topics.project_id"],
            name="fk_search_clusters_topic",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_clusters")),
        sa.UniqueConstraint(
            "id",
            "organization_id",
            "project_id",
            name=op.f("uq_search_clusters_id_organization_id_project_id"),
        ),
    )
    op.create_index("ix_search_clusters_lead_keyword", "search_clusters", ["lead_keyword_id"], unique=False)
    op.create_index(
        op.f("ix_search_clusters_organization_id"), "search_clusters", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_search_clusters_project_topic", "search_clusters", ["project_id", "topic_id"], unique=False
    )
    op.create_index("ix_search_clusters_run", "search_clusters", ["run_id"], unique=False)
    op.create_table(
        "search_keyword_list_members",
        sa.Column("list_id", sa.Uuid(), nullable=False),
        sa.Column("keyword_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("added_by", sa.Uuid(), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["added_by"],
            ["users.id"],
            name=op.f("fk_search_keyword_list_members_added_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["keyword_id", "organization_id", "project_id"],
            ["search_keywords.id", "search_keywords.organization_id", "search_keywords.project_id"],
            name="fk_search_keyword_list_members_keyword",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["list_id", "organization_id", "project_id"],
            [
                "search_keyword_lists.id",
                "search_keyword_lists.organization_id",
                "search_keyword_lists.project_id",
            ],
            name="fk_search_keyword_list_members_list",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_keyword_list_members_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("list_id", "keyword_id", name=op.f("pk_search_keyword_list_members")),
    )
    op.create_index(
        "ix_search_keyword_list_members_keyword", "search_keyword_list_members", ["keyword_id"], unique=False
    )
    op.create_index(
        op.f("ix_search_keyword_list_members_organization_id"),
        "search_keyword_list_members",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "search_metric_observations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("keyword_id", sa.Uuid(), nullable=False),
        sa.Column("import_id", sa.Uuid(), nullable=False),
        sa.Column("metric", sa.String(length=20), nullable=False),
        sa.Column("value_low", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("value_high", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("value_text", sa.String(length=60), nullable=True),
        sa.Column("unit", sa.String(length=20), nullable=True),
        sa.Column("source_kind", sa.String(length=10), server_default="import", nullable=False),
        sa.Column("source_label", sa.String(length=120), nullable=True),
        sa.Column("source_row", sa.Integer(), nullable=False),
        sa.Column("observed_on", sa.Date(), nullable=True),
        sa.Column(
            "collected_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "metric IN ('search_volume', 'keyword_difficulty', 'cpc', 'competition', 'intent_label')",
            name=op.f("ck_search_metric_observations_metric"),
        ),
        sa.CheckConstraint("source_kind = 'import'", name=op.f("ck_search_metric_observations_source_kind")),
        sa.CheckConstraint(
            "(value_low IS NULL) = (value_high IS NULL)",
            name=op.f("ck_search_metric_observations_range_complete"),
        ),
        sa.CheckConstraint(
            "value_low IS NOT NULL OR value_text IS NOT NULL",
            name=op.f("ck_search_metric_observations_has_value"),
        ),
        sa.CheckConstraint(
            "value_low IS NULL OR value_low <= value_high",
            name=op.f("ck_search_metric_observations_range_order"),
        ),
        sa.ForeignKeyConstraint(
            ["import_id", "organization_id", "project_id"],
            ["search_imports.id", "search_imports.organization_id", "search_imports.project_id"],
            name="fk_search_metric_observations_import",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["keyword_id", "organization_id", "project_id"],
            ["search_keywords.id", "search_keywords.organization_id", "search_keywords.project_id"],
            name="fk_search_metric_observations_keyword",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_metric_observations_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_metric_observations")),
    )
    op.create_index(
        "ix_search_metric_observations_import", "search_metric_observations", ["import_id"], unique=False
    )
    op.create_index(
        "ix_search_metric_observations_keyword",
        "search_metric_observations",
        ["keyword_id", "metric"],
        unique=False,
    )
    op.create_index(
        op.f("ix_search_metric_observations_organization_id"),
        "search_metric_observations",
        ["organization_id"],
        unique=False,
    )
    op.create_table(
        "search_page_mappings",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("keyword_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("url_hash", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by", sa.Uuid(), nullable=True),
        sa.Column("removal_reason", sa.String(length=10), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "removal_reason IS NULL OR removal_reason IN ('changed', 'removed')",
            name=op.f("ck_search_page_mappings_removal_reason"),
        ),
        sa.CheckConstraint("role IN ('primary', 'secondary')", name=op.f("ck_search_page_mappings_role")),
        sa.CheckConstraint(
            "(removed_at IS NULL) = (removal_reason IS NULL)",
            name=op.f("ck_search_page_mappings_removal_complete"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_search_page_mappings_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["keyword_id", "organization_id", "project_id"],
            ["search_keywords.id", "search_keywords.organization_id", "search_keywords.project_id"],
            name="fk_search_page_mappings_keyword",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_page_mappings_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["search_projects.id", "search_projects.organization_id"],
            name="fk_search_page_mappings_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["removed_by"],
            ["users.id"],
            name=op.f("fk_search_page_mappings_removed_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_page_mappings")),
    )
    op.create_index(
        "ix_search_page_mappings_keyword", "search_page_mappings", ["keyword_id", "removed_at"], unique=False
    )
    op.create_index(
        op.f("ix_search_page_mappings_organization_id"),
        "search_page_mappings",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_search_page_mappings_url_history",
        "search_page_mappings",
        ["project_id", "url_hash", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_search_page_mappings_active_pair",
        "search_page_mappings",
        ["project_id", "url_hash", "keyword_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(
        "uq_search_page_mappings_active_primary",
        "search_page_mappings",
        ["project_id", "url_hash"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL AND role = 'primary'"),
    )
    op.create_table(
        "search_performance_rows",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("source_kind", sa.String(length=10), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=True),
        sa.Column("sync_run_id", sa.Uuid(), nullable=True),
        sa.Column("import_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("grouping", sa.String(length=12), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("query", sa.String(length=500), nullable=True),
        sa.Column("query_normalized", sa.String(length=500), nullable=True),
        sa.Column("page", sa.String(length=2048), nullable=True),
        sa.Column("page_hash", sa.String(length=64), nullable=True),
        sa.Column("country", sa.String(length=3), nullable=True),
        sa.Column("device", sa.String(length=10), nullable=True),
        sa.Column("clicks", sa.Integer(), nullable=True),
        sa.Column("impressions", sa.Integer(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("ctr_reported", sa.Float(), nullable=True),
        sa.Column("data_state", sa.String(length=10), nullable=True),
        sa.CheckConstraint(
            "(grouping = 'country') = (country IS NOT NULL)", name=op.f("ck_search_performance_rows_country")
        ),
        sa.CheckConstraint(
            "(grouping = 'device') = (device IS NOT NULL)", name=op.f("ck_search_performance_rows_device")
        ),
        sa.CheckConstraint(
            "(grouping IN ('page', 'query_page')) = (page IS NOT NULL)",
            name=op.f("ck_search_performance_rows_page"),
        ),
        sa.CheckConstraint(
            "(grouping IN ('query', 'query_page')) = (query IS NOT NULL)",
            name=op.f("ck_search_performance_rows_query"),
        ),
        sa.CheckConstraint(
            "(source_kind = 'gsc' AND property_id IS NOT NULL AND sync_run_id IS NOT NULL AND import_id IS NULL) AND project_id IS NULL OR (source_kind = 'import' AND import_id IS NOT NULL AND project_id IS NOT NULL AND property_id IS NULL)",
            name=op.f("ck_search_performance_rows_source_refs"),
        ),
        sa.CheckConstraint(
            "grouping IN ('total', 'query', 'page', 'country', 'device', 'query_page')",
            name=op.f("ck_search_performance_rows_grouping"),
        ),
        sa.CheckConstraint(
            "source_kind IN ('gsc', 'import')", name=op.f("ck_search_performance_rows_source_kind")
        ),
        sa.CheckConstraint("clicks IS NULL OR clicks >= 0", name=op.f("ck_search_performance_rows_clicks")),
        sa.CheckConstraint(
            "impressions IS NULL OR impressions >= 0", name=op.f("ck_search_performance_rows_impressions")
        ),
        sa.CheckConstraint("period_start <= period_end", name=op.f("ck_search_performance_rows_period")),
        sa.ForeignKeyConstraint(
            ["import_id", "organization_id", "project_id"],
            ["search_imports.id", "search_imports.organization_id", "search_imports.project_id"],
            name="fk_search_performance_rows_import",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_performance_rows_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["property_id", "organization_id"],
            ["search_gsc_properties.id", "search_gsc_properties.organization_id"],
            name="fk_search_performance_rows_property",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sync_run_id", "organization_id"],
            ["search_runs.id", "search_runs.organization_id"],
            name="fk_search_performance_rows_sync_run",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_performance_rows")),
    )
    op.create_index(
        "ix_search_performance_rows_import", "search_performance_rows", ["import_id"], unique=False
    )
    op.create_index(
        op.f("ix_search_performance_rows_organization_id"),
        "search_performance_rows",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_search_performance_rows_page",
        "search_performance_rows",
        ["property_id", "grouping", "page_hash", "period_start"],
        unique=False,
        postgresql_where=sa.text("page_hash IS NOT NULL"),
    )
    op.create_index(
        "ix_search_performance_rows_property",
        "search_performance_rows",
        ["property_id", "grouping", "period_start"],
        unique=False,
    )
    op.create_index(
        "ix_search_performance_rows_query",
        "search_performance_rows",
        ["property_id", "grouping", "query_normalized", "period_start"],
        unique=False,
        postgresql_where=sa.text("query_normalized IS NOT NULL"),
    )
    op.create_index(
        "ix_search_performance_rows_sync_run", "search_performance_rows", ["sync_run_id"], unique=False
    )
    op.create_table(
        "search_cluster_members",
        sa.Column("cluster_id", sa.Uuid(), nullable=False),
        sa.Column("keyword_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("similarity", sa.Float(), nullable=True),
        sa.Column("assigned", sa.String(length=10), nullable=False),
        sa.Column("assigned_by", sa.Uuid(), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "assigned = 'manual' OR similarity IS NOT NULL",
            name=op.f("ck_search_cluster_members_algorithm_similarity"),
        ),
        sa.CheckConstraint(
            "assigned IN ('algorithm', 'manual')", name=op.f("ck_search_cluster_members_assigned")
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by"],
            ["users.id"],
            name=op.f("fk_search_cluster_members_assigned_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["cluster_id", "organization_id", "project_id"],
            ["search_clusters.id", "search_clusters.organization_id", "search_clusters.project_id"],
            name="fk_search_cluster_members_cluster",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["keyword_id", "organization_id", "project_id"],
            ["search_keywords.id", "search_keywords.organization_id", "search_keywords.project_id"],
            name="fk_search_cluster_members_keyword",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_search_cluster_members_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "organization_id", "project_id"],
            ["search_runs.id", "search_runs.organization_id", "search_runs.project_id"],
            name="fk_search_cluster_members_run",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cluster_id", "keyword_id", name=op.f("pk_search_cluster_members")),
        sa.UniqueConstraint("run_id", "keyword_id", name=op.f("uq_search_cluster_members_run_id_keyword_id")),
    )
    op.create_index(
        "ix_search_cluster_members_keyword", "search_cluster_members", ["keyword_id"], unique=False
    )
    op.create_index(
        op.f("ix_search_cluster_members_organization_id"),
        "search_cluster_members",
        ["organization_id"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    grants = bind.execute(
        sa.text("SELECT count(*) FROM source_grants WHERE source_kind = 'search_console'")
    ).scalar()
    if grants:
        raise RuntimeError(
            f"{grants} Search Console grant(s) exist. Disconnect Search Console and remove them before "
            "downgrading."
        )
    op.drop_index(op.f("ix_search_cluster_members_organization_id"), table_name="search_cluster_members")
    op.drop_index("ix_search_cluster_members_keyword", table_name="search_cluster_members")
    op.drop_table("search_cluster_members")
    op.drop_index("ix_search_performance_rows_sync_run", table_name="search_performance_rows")
    op.drop_index(
        "ix_search_performance_rows_query",
        table_name="search_performance_rows",
        postgresql_where=sa.text("query_normalized IS NOT NULL"),
    )
    op.drop_index("ix_search_performance_rows_property", table_name="search_performance_rows")
    op.drop_index(
        "ix_search_performance_rows_page",
        table_name="search_performance_rows",
        postgresql_where=sa.text("page_hash IS NOT NULL"),
    )
    op.drop_index(op.f("ix_search_performance_rows_organization_id"), table_name="search_performance_rows")
    op.drop_index("ix_search_performance_rows_import", table_name="search_performance_rows")
    op.drop_table("search_performance_rows")
    op.drop_index(
        "uq_search_page_mappings_active_primary",
        table_name="search_page_mappings",
        postgresql_where=sa.text("removed_at IS NULL AND role = 'primary'"),
    )
    op.drop_index(
        "uq_search_page_mappings_active_pair",
        table_name="search_page_mappings",
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.drop_index("ix_search_page_mappings_url_history", table_name="search_page_mappings")
    op.drop_index(op.f("ix_search_page_mappings_organization_id"), table_name="search_page_mappings")
    op.drop_index("ix_search_page_mappings_keyword", table_name="search_page_mappings")
    op.drop_table("search_page_mappings")
    op.drop_index(
        op.f("ix_search_metric_observations_organization_id"), table_name="search_metric_observations"
    )
    op.drop_index("ix_search_metric_observations_keyword", table_name="search_metric_observations")
    op.drop_index("ix_search_metric_observations_import", table_name="search_metric_observations")
    op.drop_table("search_metric_observations")
    op.drop_index(
        op.f("ix_search_keyword_list_members_organization_id"), table_name="search_keyword_list_members"
    )
    op.drop_index("ix_search_keyword_list_members_keyword", table_name="search_keyword_list_members")
    op.drop_table("search_keyword_list_members")
    op.drop_index("ix_search_clusters_run", table_name="search_clusters")
    op.drop_index("ix_search_clusters_project_topic", table_name="search_clusters")
    op.drop_index(op.f("ix_search_clusters_organization_id"), table_name="search_clusters")
    op.drop_index("ix_search_clusters_lead_keyword", table_name="search_clusters")
    op.drop_table("search_clusters")
    op.drop_index(
        "uq_search_topics_project_name",
        table_name="search_topics",
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.drop_index("ix_search_topics_project_parent", table_name="search_topics")
    op.drop_index(op.f("ix_search_topics_organization_id"), table_name="search_topics")
    op.drop_table("search_topics")
    op.drop_index(
        "uq_search_runs_one_active_per_property",
        table_name="search_runs",
        postgresql_where=sa.text("status IN ('queued', 'running') AND property_id IS NOT NULL"),
    )
    op.drop_index(
        "uq_search_runs_one_active_per_project",
        table_name="search_runs",
        postgresql_where=sa.text("status IN ('queued', 'running') AND project_id IS NOT NULL"),
    )
    op.drop_index(
        "ix_search_runs_waiting",
        table_name="search_runs",
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_index("ix_search_runs_project_kind", table_name="search_runs")
    op.drop_index(op.f("ix_search_runs_organization_id"), table_name="search_runs")
    op.drop_index("ix_search_runs_org_created", table_name="search_runs")
    op.drop_table("search_runs")
    op.drop_index("ix_search_opportunities_project_status", table_name="search_opportunities")
    op.drop_index(op.f("ix_search_opportunities_organization_id"), table_name="search_opportunities")
    op.drop_table("search_opportunities")
    op.drop_index("ix_search_keywords_project_variant", table_name="search_keywords")
    op.drop_index("ix_search_keywords_project_text", table_name="search_keywords")
    op.drop_index("ix_search_keywords_project_intent", table_name="search_keywords")
    op.drop_index("ix_search_keywords_project_created", table_name="search_keywords")
    op.drop_index(op.f("ix_search_keywords_organization_id"), table_name="search_keywords")
    op.drop_index("ix_search_keywords_org_normalized", table_name="search_keywords")
    op.drop_table("search_keywords")
    op.drop_index(op.f("ix_search_keyword_lists_organization_id"), table_name="search_keyword_lists")
    op.drop_table("search_keyword_lists")
    op.drop_index("ix_search_imports_project_created", table_name="search_imports")
    op.drop_index(op.f("ix_search_imports_organization_id"), table_name="search_imports")
    op.drop_table("search_imports")
    op.drop_index(op.f("ix_search_projects_organization_id"), table_name="search_projects")
    op.drop_table("search_projects")
    op.drop_index(op.f("ix_search_gsc_properties_organization_id"), table_name="search_gsc_properties")
    op.drop_table("search_gsc_properties")
    op.drop_index(
        "uq_search_gsc_connections_state",
        table_name="search_gsc_connections",
        postgresql_where=sa.text("state_hash IS NOT NULL"),
    )
    op.drop_index(op.f("ix_search_gsc_connections_organization_id"), table_name="search_gsc_connections")
    op.drop_table("search_gsc_connections")
    op.drop_constraint(op.f("ck_source_grants_source_kind"), "source_grants", type_="check")
    op.create_check_constraint(
        op.f("ck_source_grants_source_kind"), "source_grants", "source_kind IN ('owned_site', 'public_site')"
    )
