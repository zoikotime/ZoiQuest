"""When every database connection is in use: the answer says that ZoiQuest is busy, and soon."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_engine, get_session
from app.main import create_app
from tests.support.factories import make_identity
from tests.support.search import as_user


@pytest.fixture
def one_connection(settings):
    """A pool with a single connection, which gives up after a moment."""
    engine = create_engine(settings.database_url, pool_size=1, max_overflow=0, pool_timeout=0.2)
    yield engine
    engine.dispose()


def test_a_request_that_finds_no_free_connection_is_told_to_try_again(db, one_connection):
    make_identity(db, "busy@zoiquest.test")
    app = create_app()

    def sessions():
        with sessionmaker(bind=one_connection)() as session:
            yield session

    app.dependency_overrides[get_session] = sessions
    client = TestClient(app, raise_server_exceptions=False)
    headers = as_user("busy@zoiquest.test")
    assert client.get("/v1/me", headers=headers).status_code == 200
    with one_connection.connect():  # somebody else uses the only one
        refused = client.get("/v1/me", headers=headers)
    assert refused.status_code == 503 and refused.headers["Retry-After"] == "5"
    error = refused.json()["error"]
    assert error["code"] == "busy" and "busy at the moment" in error["message"] and error["requestId"]
    assert client.get("/v1/me", headers=headers).status_code == 200


def test_a_request_waits_for_a_connection_for_less_time_than_the_console_waits_for_an_answer():
    # The console gives up on an answer after 30 seconds; before that, it can still show this reason.
    assert get_engine().pool.timeout() == get_settings().database_pool_timeout_seconds == 10
    assert Settings.model_fields["database_pool_timeout_seconds"].default == 10
