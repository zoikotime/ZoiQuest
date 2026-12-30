"""Test setup.

Tests use only the zoiquest_test database and the local test website on 127.0.0.1. Any attempt to
connect anywhere other than this computer fails the test, so no real website is ever contacted.
"""

import atexit
import json
import os
import shutil
import socket
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from dotenv import dotenv_values

BACKEND = Path(__file__).resolve().parents[1]
_env = dotenv_values(BACKEND / ".env")
TEST_DB = os.environ.get("ZQ_TEST_DATABASE_URL") or _env.get("ZQ_TEST_DATABASE_URL") or ""
# Each name is a test database; copies of the project can each test on their own.
if not TEST_DB.endswith(("/zoiquest_test", "/zoiquest_search_test", "/zoiquest_unified_test")):
    raise SystemExit(
        "ZQ_TEST_DATABASE_URL must point at zoiquest_test, zoiquest_search_test or zoiquest_unified_test."
    )

# Start the two local test sites before any settings are read.
from tests.support.local_site import LocalSite  # noqa: E402

SHOP = LocalSite().start()
OTHER = LocalSite().start()
SHOP_HOST, OTHER_HOST = "shop.zoiquest.test", "other.zoiquest.test"
SHOP.state.other_origin = f"http://{OTHER_HOST}:{OTHER.port}"
SHOP.state.origin = f"http://{SHOP_HOST}:{SHOP.port}"
OTHER.state.origin = f"http://{OTHER_HOST}:{OTHER.port}"

# Stored page content goes to a temporary folder for this test run, never to the real content folder.
CONTENT_ROOT = Path(tempfile.mkdtemp(prefix="zq-test-content-", dir=os.environ.get("TEMP")))
atexit.register(shutil.rmtree, CONTENT_ROOT, ignore_errors=True)


def _code_defaults() -> dict[str, str]:
    """A development .env may change limits and switches for local use. Tests run with the code's own
    defaults for every setting it holds, so they behave the same on every computer; only the database
    settings come from it. Settings without a default value are left as they are."""
    from app.core.config import Settings  # defining the class reads no setting

    defaults = {}
    for key in _env:
        name = key.removeprefix("ZQ_").lower()
        field = Settings.model_fields.get(name)
        if not key.startswith("ZQ_") or field is None or name.endswith("database_url"):
            continue
        value = field.get_default(call_default_factory=True)
        if isinstance(value, bool):
            defaults[key] = "true" if value else "false"
        elif isinstance(value, dict | list):
            defaults[key] = json.dumps(value)
        elif isinstance(value, int | float | str | Path):
            defaults[key] = str(value)
    return defaults


os.environ.update(
    {
        **_code_defaults(),
        "ZQ_ENVIRONMENT": "test",
        "ZQ_CONTENT_ROOT": str(CONTENT_ROOT),
        "ZQ_DATABASE_URL": TEST_DB,
        "ZQ_LOCAL_TEST_SITES": json.dumps({SHOP_HOST: SHOP.port, OTHER_HOST: OTHER.port}),
        "ZQ_READ_TIMEOUT_SECONDS": "1.5",
        "ZQ_TOTAL_TIMEOUT_SECONDS": "4",
        "ZQ_CRAWL_MIN_DELAY_MS": "0",
        "ZQ_CRAWL_DEFAULT_DELAY_MS": "0",
        # Off unless a test turns them on: most tests check the crawl itself, without a browser or
        # link checks. A development .env must not allow real sites in tests either.
        "ZQ_RENDER_MODE": "off",
        "ZQ_VERIFY_ENABLED": "false",
        "ZQ_PUBLIC_ANALYSIS_DEVELOPMENT_REAL_SITES": "false",
    }
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.db.session import _factory, get_engine  # noqa: E402

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
_real_connect = socket.socket.connect


def _guarded_connect(self, address):
    host = address[0] if isinstance(address, tuple) else address
    if host not in LOCAL_HOSTS:
        raise AssertionError(f"Test tried to connect outside this computer: {host}")
    return _real_connect(self, address)


@pytest.fixture(autouse=True)
def _no_outside_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)


@pytest.fixture(scope="session")
def settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


@pytest.fixture(scope="session")
def migrated(settings: Settings) -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.attributes["database_url"] = TEST_DB
    command.upgrade(config, "head")


TABLES = (
    "audit_events",
    "storage_cleanup_runs",
    "crawl_opt_outs",
    "ownership_challenges",
    "source_grants",
    "sites",
    "memberships",
    "users",
    "organizations",
)


@pytest.fixture
def db(migrated) -> Iterator:
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
    session = _factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _reset_site_state() -> None:
    for site in (SHOP, OTHER):
        site.state.well_known = None
        site.state.meta_token = None
        site.state.well_known_redirect = False
        site.state.robots_mode = "normal"
        site.state.crawl_delay = None
        site.state.sitemap_mode = "normal"
        site.state.sitemap_reversed = False
        site.state.pages_fail = False
        site.state.home_mode = "normal"
        site.state.version = 1
        site.state.link_on_304 = True
        site.state.tdm_mode = "none"
        site.state.requests.clear()
        site.state.headers_seen.clear()


@pytest.fixture
def shop() -> LocalSite:
    return SHOP


@pytest.fixture
def shop_origin() -> str:
    return f"http://{SHOP_HOST}:{SHOP.port}"


@pytest.fixture
def other_origin() -> str:
    return f"http://{OTHER_HOST}:{OTHER.port}"
