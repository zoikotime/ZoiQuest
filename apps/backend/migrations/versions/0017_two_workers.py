"""One worker for each part of ZoiQuest: website analyses and Search work no longer share one.

- worker_turns: the workers running now, one row each, with what they do, the memory their job needs
  and holds, and since when. The workers on one computer use it to share its memory in turns
  (app.core.turns). It holds no customer data and no organization, and a stopped worker's row goes.
- search_imports: status may also be 'reading': a large workbook is kept as it was uploaded until the
  Search worker has read it (app.search.imports).
- search_runs: two kinds of helper job, 'import_read' (read an uploaded workbook) and 'import_check'
  (check a large file against its column mapping). Every job about a file is connected to it by
  import_id, filled in here for the imports already stored; a file has one unfinished job at a time.
  Helper jobs do not count as the project's one unfinished import.

No stored record is changed otherwise.

Downgrading refuses while a workbook still waits to be read, because the version before cannot read it
and it would be lost. Finished helper jobs are deleted: what they found is on the file's own record, or
was a preview only.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-30 16:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = "status IN ('queued', 'running')"
HELPERS = "('import_read', 'import_check')"
KINDS_BEFORE = "'discovery', 'intent', 'clustering', 'opportunities', 'gsc_sync', 'import'"
IMPORT_STATUSES_BEFORE = "'staged', 'importing', 'committed', 'failed', 'cancelled', 'expired'"


def _import_statuses(statuses: str, kept: str) -> None:
    """The statuses of an uploaded file, and those in which the file itself is kept."""
    for name in ("status", "staged_file"):
        op.drop_constraint(op.f(f"ck_search_imports_{name}"), "search_imports", type_="check")
    op.create_check_constraint(
        op.f("ck_search_imports_status"), "search_imports", f"status IN ({statuses})"
    )
    op.create_check_constraint(
        op.f("ck_search_imports_staged_file"),
        "search_imports",
        f"(status IN ({kept})) = (staged_file IS NOT NULL)",
    )


def _run_kinds(kinds: str, one_per_project: str) -> None:
    """The kinds of job, and which of them a project may have only one unfinished of."""
    op.drop_constraint(op.f("ck_search_runs_kind"), "search_runs", type_="check")
    op.create_check_constraint(op.f("ck_search_runs_kind"), "search_runs", f"kind IN ({kinds})")
    op.drop_index("uq_search_runs_one_active_per_project", table_name="search_runs")
    op.create_index(
        "uq_search_runs_one_active_per_project",
        "search_runs",
        ["project_id", "kind"],
        unique=True,
        postgresql_where=sa.text(one_per_project),
    )


def upgrade() -> None:
    op.create_table(
        "worker_turns",
        sa.Column("worker", sa.String(length=80), nullable=False),
        sa.Column("computer", sa.String(length=100), nullable=False),
        sa.Column("module", sa.String(length=20), nullable=False),
        sa.Column("state", sa.String(length=8), nullable=False),
        sa.Column("job", sa.String(length=20), nullable=True),
        sa.Column("needs_mb", sa.Integer(), server_default="0", nullable=False),
        sa.Column("uses_mb", sa.Integer(), server_default="0", nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("turn_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("served_seconds", sa.Float(), server_default="0", nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('idle', 'waiting', 'working')", name=op.f("ck_worker_turns_state")),
        sa.PrimaryKeyConstraint("worker", name=op.f("pk_worker_turns")),
    )
    op.create_index(op.f("ix_worker_turns_computer"), "worker_turns", ["computer"], unique=False)

    _import_statuses(f"'reading', {IMPORT_STATUSES_BEFORE}", "'reading', 'staged', 'importing'")

    op.add_column("search_runs", sa.Column("import_id", sa.Uuid(), nullable=True))
    # The queued and finished imports of the version before name their file in their parameters only.
    op.execute(
        """
        UPDATE search_runs r SET import_id = i.id FROM search_imports i
        WHERE r.kind = 'import' AND i.id::text = r.params->>'importId'
          AND i.organization_id = r.organization_id AND i.project_id = r.project_id
        """
    )
    op.create_foreign_key(
        "fk_search_runs_import",
        "search_runs",
        "search_imports",
        ["import_id", "organization_id", "project_id"],
        ["id", "organization_id", "project_id"],
        ondelete="CASCADE",
    )
    _run_kinds(
        f"{KINDS_BEFORE}, 'import_read', 'import_check'",
        f"{ACTIVE} AND project_id IS NOT NULL AND kind NOT IN {HELPERS}",
    )
    op.create_check_constraint(
        op.f("ck_search_runs_import_file"),
        "search_runs",
        f"CASE WHEN kind IN {HELPERS} THEN import_id IS NOT NULL ELSE import_id IS NULL OR kind = 'import' END",
    )
    op.create_index(
        "uq_search_runs_one_active_per_import",
        "search_runs",
        ["import_id"],
        unique=True,
        postgresql_where=sa.text(f"{ACTIVE} AND import_id IS NOT NULL"),
    )


def downgrade() -> None:
    waiting = op.get_bind().scalar(sa.text("SELECT count(*) FROM search_imports WHERE status = 'reading'"))
    if waiting:
        raise RuntimeError(
            f"{waiting} uploaded file(s) still wait to be read. Downgrading would lose them. Let the Search "
            "worker read them, or discard them, and try again."
        )
    op.execute(f"DELETE FROM search_runs WHERE kind IN {HELPERS}")
    op.drop_index("uq_search_runs_one_active_per_import", table_name="search_runs")
    op.drop_constraint(op.f("ck_search_runs_import_file"), "search_runs", type_="check")
    _run_kinds(KINDS_BEFORE, f"{ACTIVE} AND project_id IS NOT NULL")
    op.drop_constraint("fk_search_runs_import", "search_runs", type_="foreignkey")
    op.drop_column("search_runs", "import_id")
    _import_statuses(IMPORT_STATUSES_BEFORE, "'staged', 'importing'")
    op.drop_index(op.f("ix_worker_turns_computer"), table_name="worker_turns")
    op.drop_table("worker_turns")
