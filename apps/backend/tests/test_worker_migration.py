"""The migration for the two workers: files read by the Search worker, helper jobs and the workers' table.
It runs on the test database, with synthetic records only."""

import uuid

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

import app.models  # noqa: F401 - registers every table
from app.db.base import Base
from app.db.session import get_engine
from tests.support.factories import make_identity
from tests.test_crawl_storage import alembic_config

BEFORE, THIS = "0016", "0017"


def _version() -> str:
    with get_engine().connect() as connection:
        return connection.scalar(text("SELECT version_num FROM alembic_version"))


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(get_engine()).get_columns(table)}


@pytest.fixture
def records(db):
    """An organization with one project and one file, as SQL: the models describe the latest version
    only, and these tests also write to the version before it."""
    user, org = make_identity(db, "workers@zoiquest.test", "Workers test organization")
    project, file = uuid.uuid4(), uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO search_projects (id, organization_id, name, language, country, created_by) "
            "VALUES (:id, :org, 'Migration test project', 'en', 'GB', :user)"
        ),
        {"id": project, "org": org.id, "user": user.id},
    )
    db.execute(
        text(
            "INSERT INTO search_imports (id, organization_id, project_id, file_name, file_sha256, byte_size, "
            "file_format, status, staged_file) VALUES (:id, :org, :project, 'large.xlsx', :sha, 10, 'xlsx', "
            "'importing', '\\x00')"
        ),
        {"id": file, "org": org.id, "project": project, "sha": "0" * 64},
    )
    db.commit()
    return {"org": org.id, "project": project, "file": file}


def _run(connection, records, kind: str, status: str = "queued", **values) -> uuid.UUID:
    run = uuid.uuid4()
    columns = {
        "id": run,
        "organization_id": records["org"],
        "project_id": records["project"],
        "kind": kind,
        "status": status,
    } | values
    connection.execute(
        text(
            f"INSERT INTO search_runs ({', '.join(columns)}) "  # noqa: S608 - the names are written here
            f"VALUES ({', '.join(':' + c for c in columns)})"
        ),
        columns,
    )
    return run


def test_the_models_describe_the_migrated_database(migrated):
    with get_engine().connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []


def test_going_down_and_up_keeps_queued_imports_and_connects_them_to_their_file(records, db):
    config = alembic_config()
    try:
        command.downgrade(config, BEFORE)
        assert _version() == BEFORE
        assert "import_id" not in _columns("search_runs")
        assert "worker_turns" not in inspect(get_engine()).get_table_names()
        with get_engine().begin() as connection:
            run = _run(
                connection, records, "import", params=f'{{"importId": "{records["file"]}", "commit": {{}}}}'
            )
            # An old run whose file is gone, and one of another kind: neither is connected to a file.
            gone = _run(connection, records, "import", "failed", params=f'{{"importId": "{uuid.uuid4()}"}}')
            other = _run(connection, records, "clustering")
    finally:
        command.upgrade(config, "head")
    assert _version() == THIS
    with get_engine().connect() as connection:
        found = dict(connection.execute(text("SELECT id, import_id FROM search_runs")).all())
    assert found == {run: records["file"], gone: None, other: None}


def test_going_down_is_refused_while_a_file_waits_to_be_read(records, db):
    db.execute(text("UPDATE search_imports SET status = 'reading'"))
    db.commit()
    with pytest.raises(RuntimeError, match="1 uploaded file"):
        command.downgrade(alembic_config(), BEFORE)
    assert _version() == THIS
    assert db.scalar(text("SELECT status FROM search_imports")) == "reading"


def test_going_down_removes_finished_helper_jobs_only(records, db):
    config = alembic_config()
    with get_engine().begin() as connection:
        kept = _run(connection, records, "import", "completed", import_id=records["file"])
        _run(connection, records, "import_check", "completed", import_id=records["file"])
        _run(connection, records, "import_read", "completed", import_id=records["file"])
    try:
        command.downgrade(config, BEFORE)
        with get_engine().connect() as connection:
            assert connection.scalars(text("SELECT id FROM search_runs")).all() == [kept]
    finally:
        command.upgrade(config, "head")


def test_a_project_may_check_a_file_while_another_is_imported_but_a_file_has_one_job(records, db):
    with get_engine().begin() as connection:
        _run(connection, records, "import", import_id=records["file"])
    second = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO search_imports (id, organization_id, project_id, file_name, file_sha256, byte_size, "
            "file_format, status, staged_file) VALUES (:id, :org, :project, 'other.xlsx', :sha, 10, 'xlsx', "
            "'reading', '\\x00')"
        ),
        {"id": second, "org": records["org"], "project": records["project"], "sha": "1" * 64},
    )
    db.commit()
    with get_engine().begin() as connection:
        _run(connection, records, "import_read", import_id=second)
    with pytest.raises(IntegrityError, match="one_active_per_import"), get_engine().begin() as connection:
        _run(connection, records, "import_check", import_id=second)
    with pytest.raises(IntegrityError, match="one_active_per_project"), get_engine().begin() as connection:
        _run(connection, records, "import", import_id=second)


def test_a_helper_job_needs_a_file_of_its_own_project(records, db):
    with pytest.raises(IntegrityError, match="import_file"), get_engine().begin() as connection:
        _run(connection, records, "import_read")
    with pytest.raises(IntegrityError, match="import_file"), get_engine().begin() as connection:
        _run(connection, records, "clustering", import_id=records["file"])
    with pytest.raises(IntegrityError, match="fk_search_runs_import"), get_engine().begin() as connection:
        _run(connection, records, "import_read", import_id=uuid.uuid4())
