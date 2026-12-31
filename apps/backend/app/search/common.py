"""Helpers every Search Intelligence service uses: the project a request may see, cursors, audit
records and the shapes of values that carry their source."""

import base64
import json
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta

from psycopg import sql
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record
from app.auth.identity import OrgAccess, require_admin
from app.core.errors import ApiError
from app.core.turns import waits_for
from app.models import SearchProject, SearchRun

# with_for_update(**KEY_SHARE), FOR NO KEY UPDATE: a row's lock that others changing it wait for, while
# rows that refer to it can be written. A plain lock would wait until a running import ends, and block it.
KEY_SHARE = {"key_share": True}


def now() -> datetime:
    return datetime.now(UTC)


def mistyped_year(day: date) -> str | None:
    """Why a day cannot have figures, or None. Where a file comes from it can already be tomorrow."""
    if day > now().date() + timedelta(days=1):
        return "in the future: check the year"
    return "before the year 2000: check the year" if day.year < 2000 else None


def not_found() -> ApiError:
    # The same answer for a missing record and another organization's: nothing is revealed.
    return ApiError(404, "not_found", "Not found.")


def get_project(session: Session, access: OrgAccess, project_id: uuid.UUID) -> SearchProject:
    project = session.scalar(
        select(SearchProject).where(
            SearchProject.id == project_id, SearchProject.organization_id == access.organization.id
        )
    )
    if project is None:
        raise not_found()
    return project


def waits(session: Session, run: SearchRun) -> dict:
    """What a job that could start now waits for (app.core.turns.waits_for). Nothing for any other: one
    that has started or ended, or a sync postponed to a later time (its lease time is "not before")."""
    postponed = run.lease_expires_at is not None and run.lease_expires_at > now()
    return waits_for(session, "search") if run.status == "queued" and not postponed else {}


def admin_only(access: OrgAccess) -> None:
    require_admin(access)


def audit(
    session: Session,
    access: OrgAccess | None,
    action: str,
    *,
    project_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: uuid.UUID | str | None = None,
    detail: dict | None = None,
    outcome: str = "succeeded",
    actor_user_id: uuid.UUID | None = None,
) -> None:
    """An audit event "search.<action>". The project is kept in the detail, so a project's history
    can be read back. Details hold identifiers and counts only: never tokens or file contents.
    Without access (the worker), the organization and the user who asked for the work are given."""
    full = {"projectId": str(project_id)} if project_id else {}
    full.update(detail or {})
    record(
        session,
        action=f"search.{action}",
        outcome=outcome,
        organization_id=access.organization.id if access else organization_id,
        actor_user_id=access.principal.user.id if access else actor_user_id,
        target_type=target_type,
        target_id=target_id,
        detail=full,
    )


# Bulk reads -------------------------------------------------------------------------------------


def read_rows(session: Session, statement) -> list[tuple]:
    """Runs a SQLAlchemy statement through the driver, in the session's transaction, and returns plain
    tuples. For many rows SQLAlchemy's row objects cost more than the query itself (measured on 23
    December 2026: 450,000 texts in 1.9 s through the session, 0.75 s through the driver)."""
    compiled = statement.compile(
        dialect=session.get_bind().dialect, compile_kwargs={"render_postcompile": True}
    )
    driver = session.connection().connection.driver_connection
    with driver.cursor() as cursor:
        cursor.execute(str(compiled), compiled.params)
        return cursor.fetchall()


# Bulk writes ------------------------------------------------------------------------------------
# Many rows go through PostgreSQL's COPY, in the session's transaction. A multi-row INSERT is slow
# here: its statement text, about 14,000 placeholders for 1,000 keywords, is parsed again by the
# driver for every 1,000 rows (measured: 7 s of 12 s for 5,000 keywords).


def _names(columns: Sequence[str]) -> sql.Composed:
    return sql.SQL(", ").join(map(sql.Identifier, columns))


def copy_rows(session: Session, table: str, columns: Sequence[str], rows: Iterable[tuple]) -> None:
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table), _names(columns))
    driver = session.connection().connection.driver_connection
    with driver.cursor() as cursor, cursor.copy(statement) as copy:
        for values in rows:
            copy.write_row(values)


def copy_insert(
    session: Session,
    table: str,
    columns: Sequence[str],
    rows: Iterable[tuple],
    *,
    conflict: Sequence[str],
    returning: Sequence[str],
) -> list[tuple]:
    """Inserts the rows that do not conflict with existing ones (on the unique key of the conflict
    columns), through a temporary table, and returns the returning columns of the rows inserted."""
    load = sql.Identifier(f"zq_load_{table}")
    names = _names(columns)
    driver = session.connection().connection.driver_connection
    with driver.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE TEMP TABLE {} (LIKE {} INCLUDING DEFAULTS) ON COMMIT DROP").format(
                load, sql.Identifier(table)
            )
        )
        with cursor.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(load, names)) as copy:
            for values in rows:
                copy.write_row(values)
        cursor.execute(
            sql.SQL(
                "INSERT INTO {table} ({names}) SELECT {names} FROM {load} "
                "ON CONFLICT ({conflict}) DO NOTHING RETURNING {returning}"
            ).format(
                table=sql.Identifier(table),
                names=names,
                load=load,
                conflict=_names(conflict),
                returning=_names(returning),
            )
        )
        inserted = cursor.fetchall()
        cursor.execute(sql.SQL("DROP TABLE {}").format(load))
    return inserted


def latest_run(session: Session, project_id: uuid.UUID, kind: str) -> SearchRun | None:
    """The project's most recent completed run of a kind: the one whose results are current."""
    return session.scalar(
        select(SearchRun)
        .where(SearchRun.project_id == project_id, SearchRun.kind == kind, SearchRun.status == "completed")
        .order_by(SearchRun.finished_at.desc(), SearchRun.id.desc())
        .limit(1)
    )


def _plain(value):
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def encode_cursor(values: list) -> str:
    raw = json.dumps([_plain(v) for v in values])
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None, size: int) -> list | None:
    if cursor is None:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if not isinstance(values, list) or len(values) != size:
            raise ValueError
        return values
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        raise ApiError(
            422, "invalid_cursor", "The cursor is not valid. Use nextCursor from the previous page."
        ) from None


def iso(value: datetime | date | None) -> str | None:
    """A date as it is; a time in UTC, whatever time zone the database session uses."""
    if value is None:
        return None
    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(UTC)
    return value.isoformat()


def number(value) -> float | int | None:
    """A database number as JSON: integers stay integers; None stays None (never 0)."""
    if value is None:
        return None
    as_float = float(value)
    return int(as_float) if as_float.is_integer() else round(as_float, 4)


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
