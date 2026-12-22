"""Resource limits and defaults: the worker's memory guard, database connections, crawl ceilings,
and the generated measurement site (synthetic test data).
"""

import logging
import re

import httpx
import pytest
from pydantic import ValidationError

from app.core import memory
from app.core.config import Settings
from app.crawling import runner as runner_module
from app.db.session import get_engine
from tests.support import measurement_site as generated
from tests.test_crawl_storage import get, post, run, small_site, store
from tests.test_crawls import client, setup, start

__all__ = ["client", "setup", "store"]  # fixtures shared with other test files

MB = 1_000_000


def test_memory_can_be_read_on_this_computer():
    used, peak = memory.rss_bytes(), memory.peak_rss_bytes()
    assert used and peak and 10 * MB < used <= peak


def test_a_worker_using_too_much_memory_pauses_the_crawl_and_it_can_resume(
    client, setup, settings, db, shop, store, monkeypatch
):
    small_site(shop)
    org, site = setup
    reading = {"value": 600 * MB}
    collected = []
    monkeypatch.setattr(runner_module.memory, "rss_bytes", lambda: reading["value"])
    monkeypatch.setattr(runner_module.gc, "collect", lambda: collected.append(1))
    crawl = start(client, org, site)
    assert run(settings, store)
    body = get(client, org, crawl["id"])
    assert (body["status"], body["pauseReason"]) == ("paused", "memory_high")
    assert "600 MB" in body["message"] and collected == [1]
    assert body["progress"]["pagesRequested"] == 0  # paused before any page

    reading["value"] = 100 * MB
    assert post(client, org, crawl["id"], "resume").status_code == 200
    assert run(settings, store)
    assert get(client, org, crawl["id"])["status"] == "completed"


def test_memory_freed_by_collection_lets_the_crawl_go_on(
    client, setup, settings, db, shop, store, monkeypatch
):
    small_site(shop)
    org, site = setup
    readings = iter([600 * MB] + [100 * MB] * 100)
    monkeypatch.setattr(runner_module.memory, "rss_bytes", lambda: next(readings))
    crawl = start(client, org, site)
    assert run(settings, store)
    assert get(client, org, crawl["id"])["status"] == "completed"


def test_memory_above_the_warning_level_is_logged_once(
    client, setup, settings, db, shop, store, monkeypatch, caplog
):
    small_site(shop)
    org, site = setup
    monkeypatch.setattr(runner_module.memory, "rss_bytes", lambda: 400 * MB)
    crawl = start(client, org, site)
    with caplog.at_level(logging.WARNING, logger="zoiquest.crawl"):
        assert run(settings, store)
    assert get(client, org, crawl["id"])["status"] == "completed"
    warnings = [r for r in caplog.records if "above the warning level" in r.getMessage()]
    assert len(warnings) == 1


def test_unreadable_memory_changes_nothing(client, setup, settings, db, shop, store, monkeypatch):
    small_site(shop)
    org, site = setup
    monkeypatch.setattr(runner_module.memory, "rss_bytes", lambda: None)
    crawl = start(client, org, site)
    assert run(settings, store)
    assert get(client, org, crawl["id"])["status"] == "completed"


def test_limits_must_be_consistent(settings):
    values = settings.model_dump()
    with pytest.raises(ValidationError, match="memory warning"):
        Settings(**(values | {"worker_memory_warn_bytes": 500 * MB, "worker_memory_pause_bytes": 500 * MB}))


def test_the_defaults_are_the_measured_ones():
    # Chosen from the run on the generated 1,000-page site; a change here should come with new
    # measurements.
    declared = {name: field.default for name, field in Settings.model_fields.items()}
    assert declared["crawl_default_max_pages"] == 100
    assert declared["crawl_max_pages_limit"] == 1000
    assert declared["crawl_max_duration_minutes"] == 60
    assert declared["worker_memory_warn_bytes"] == 350_000_000
    assert declared["worker_memory_pause_bytes"] == 500_000_000
    assert declared["database_pool_size"] == 2
    assert declared["database_max_overflow"] == 3
    assert declared["crawl_lease_seconds"] == 180


def test_database_connections_follow_the_settings(settings):
    pool = get_engine().pool
    assert pool.size() == settings.database_pool_size
    assert pool._max_overflow == settings.database_max_overflow  # noqa: SLF001 - no public reader


# The generated measurement site


def every_path() -> list[str]:
    return (
        ["/"]
        + [f"/category/{c}" for c in range(generated.CATEGORIES)]
        + [f"/product/{n}" for n in range(generated.PRODUCTS)]
    )


ORIGIN = f"http://{generated.HOST}:1"


def test_the_measurement_site_has_1000_labelled_pages_and_is_the_same_every_time():
    paths = every_path()
    assert len(paths) == generated.PAGES == 1000
    sitemap = generated.sitemap(ORIGIN).decode()
    assert len(re.findall("<loc>", sitemap)) == 1000
    for path in paths[::37]:
        status, body, _headers = generated.page(path, ORIGIN, 1)
        assert status == 200 and generated.LABEL.encode() in body
        assert generated.page(path, ORIGIN, 1)[1] == body  # generated the same way each time
    assert generated.page("/product/979", ORIGIN, 1) is None
    assert generated.page("/missing/3", ORIGIN, 1) is None
    assert generated.page("/moved/2", ORIGIN, 1)[0] == 301


def test_a_new_version_changes_about_a_tenth_of_the_products_and_nothing_else():
    changed = [
        n
        for n in range(generated.PRODUCTS)
        if generated.page(f"/product/{n}", ORIGIN, 2)[1] != generated.page(f"/product/{n}", ORIGIN, 1)[1]
    ]
    assert 50 < len(changed) < 150
    assert all(generated._changed(n, 2) for n in changed)  # noqa: SLF001
    assert generated.page("/", ORIGIN, 2) == generated.page("/", ORIGIN, 1)


def test_the_measurement_site_answers_conditional_requests():
    site = generated.MeasurementSite().start()
    try:
        base = f"http://127.0.0.1:{site.port}"
        host = {"Host": generated.HOST}
        tagged = httpx.get(f"{base}/category/0", headers=host)
        dated = httpx.get(f"{base}/category/1", headers=host)
        assert tagged.status_code == dated.status_code == 200
        assert "etag" in tagged.headers and "last-modified" in dated.headers
        again = httpx.get(f"{base}/category/0", headers=host | {"If-None-Match": tagged.headers["etag"]})
        assert again.status_code == 304 and again.content == b""
        since = httpx.get(
            f"{base}/category/1", headers=host | {"If-Modified-Since": dated.headers["last-modified"]}
        )
        assert since.status_code == 304
        assert httpx.get(f"{base}/robots.txt", headers=host).text == "User-agent: *\nDisallow: /private/\n"
        assert httpx.get(f"{base}/missing/1", headers=host).status_code == 404
    finally:
        site.stop()
