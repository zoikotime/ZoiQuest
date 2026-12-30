"""Conditional requests: ETag and Last-Modified validators, 304 answers that reuse the stored copy,
changed pages, pages without validators, invalid validators and damaged stored copies.
Local test website only; all content is synthetic test data.
"""

import os
from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.fetching.fetcher import SafeFetcher
from app.fetching.validators import Validators, http_date, valid_etag, valid_last_modified
from app.models import ContentBlob, PageLink, PageSnapshot, StorageUsage
from app.processing.html import EXTRACTOR_VERSION
from tests.support.coverage import recorded_coverage
from tests.test_crawl_storage import (
    assert_usage_matches_references,
    blob_files,
    blob_hash,
    client,
    get,
    row_for,
    run,
    setup,
    snapshot_for,
    start,
    start_as,
    store,
    two_organizations,
)
from tests.test_crawls import ADMIN

__all__ = ["client", "setup", "store"]  # fixtures shared with the other crawl tests

VALIDATED = ("etag", "lastmod", "both", "weak", "nofollow-header")
UNVALIDATED = ("none", "invalid", "future")
CONDITIONAL = ("if-none-match", "if-modified-since")


def conditional_site(shop) -> None:
    shop.state.home_mode = "conditional"
    shop.state.sitemap_mode = "missing"


def sent(shop, path: str) -> list[dict]:
    """The headers of each request for `path`, oldest first."""
    return [h for r, h in zip(shop.state.requests, shop.state.headers_seen, strict=True) if r == path]


def asked(headers: dict) -> dict:
    return {k: v for k, v in headers.items() if k in CONDITIONAL}


def crawl(client, org, site, settings, store, **overrides) -> dict:
    started = start(client, org, site)
    assert run(settings, store, **overrides)
    return get(client, org, started["id"])


# Validators


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('"abc"', '"abc"'),
        ('W/"abc"', 'W/"abc"'),
        ('""', '""'),
        ("abc", None),  # not quoted
        ('"a"b"', None),
        ('"a b"', None),  # a space is not allowed
        ('"caf\u00e9"', None),
        ('w/"abc"', None),
        ('"' + "a" * 600 + '"', None),
        (None, None),
    ],
)
def test_entity_tags_must_be_well_formed(value, expected):
    assert valid_etag(value) == expected


NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Thu, 01 Jan 2026 12:00:00 GMT", datetime(2026, 1, 1, 12, 0, tzinfo=UTC)),
        ("Mon, 21 Dec 2026 12:04:00 GMT", datetime(2026, 12, 21, 12, 4, tzinfo=UTC)),  # within clock skew
        ("Mon, 21 Dec 2026 13:00:00 GMT", None),  # in the future
        ("Thu, 01 Jan 2026 12:00:00", None),  # no zone
        ("yesterday", None),
        ("", None),
        (None, None),
    ],
)
def test_last_modified_must_be_a_past_http_date(value, expected):
    assert valid_last_modified(value, NOW) == expected


def test_conditional_headers_use_http_date_format():
    headers = Validators('W/"x"', datetime(2026, 1, 1, 12, 0, tzinfo=UTC)).request_headers()
    assert headers == {"If-None-Match": 'W/"x"', "If-Modified-Since": "Thu, 01 Jan 2026 12:00:00 GMT"}
    assert Validators().request_headers() == {} and not Validators()


def test_http_dates_are_in_gmt_whatever_time_zone_the_database_answers_in():
    india = timezone(timedelta(hours=5, minutes=30))
    assert http_date(datetime(2026, 1, 1, 17, 30, tzinfo=india)) == "Thu, 01 Jan 2026 12:00:00 GMT"
    assert http_date(datetime(2026, 1, 1, 12, 0, tzinfo=UTC)) == "Thu, 01 Jan 2026 12:00:00 GMT"


def test_validators_are_sent_only_to_the_address_they_belong_to(settings, shop, shop_origin):
    fetcher = SafeFetcher(settings)
    result = fetcher.fetch(
        f"{shop_origin}/cond/redirect",
        lambda target: None,
        conditional={"If-None-Match": '"etag-v1"', "Cookie": "never-sent"},
    )
    assert result.ok and result.status_code == 200  # the redirect target was asked in full
    assert asked(sent(shop, "/cond/redirect")[0]) == {"if-none-match": '"etag-v1"'}
    assert asked(sent(shop, "/cond/etag")[0]) == {}
    assert all("cookie" not in h for h in shop.state.headers_seen)


def test_a_304_to_a_conditional_request_is_not_modified(settings, shop_origin):
    result = SafeFetcher(settings).fetch(
        f"{shop_origin}/cond/etag", lambda target: None, conditional={"If-None-Match": '"etag-v1"'}
    )
    assert (result.outcome, result.status_code, result.body) == ("not_modified", 304, None)
    assert result.headers["etag"] == '"etag-v1"'


# Crawls


def test_the_first_crawl_sends_no_validators_and_stores_valid_ones(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    body = crawl(client, org, site, settings, store)
    assert body["coverage"] == recorded_coverage("complete", None)
    for name in VALIDATED + UNVALIDATED:
        assert asked(sent(shop, f"/cond/{name}")[0]) == {}
    stored = {name: snapshot_for(db, body["id"], f"/cond/{name}") for name in VALIDATED + UNVALIDATED}
    assert (stored["etag"].etag, stored["etag"].last_modified) == ('"etag-v1"', None)
    assert (stored["lastmod"].etag, stored["lastmod"].last_modified) == (
        None,
        datetime(2026, 1, 1, 12, tzinfo=UTC),
    )
    assert stored["both"].etag == '"both-v1"' and stored["both"].last_modified is not None
    assert stored["weak"].etag == 'W/"weak-v1"'
    for name in UNVALIDATED:  # none, malformed, or a date in the future
        assert (stored[name].etag, stored[name].last_modified) == (None, None)
    assert all(s.http_charset == "utf-8" and not s.not_modified for s in stored.values())
    assert body["progress"]["pagesNotModified"] == 0


def test_unchanged_pages_are_answered_304_and_reuse_the_stored_copy(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    first = crawl(client, org, site, settings, store)
    blobs = db.scalar(select(func.count(ContentBlob.id)))
    usage = db.get(StorageUsage, (org.id, "owned")).stored_bytes
    second = crawl(client, org, site, settings, store)

    assert asked(sent(shop, "/cond/etag")[1]) == {"if-none-match": '"etag-v1"'}
    assert asked(sent(shop, "/cond/lastmod")[1]) == {"if-modified-since": "Thu, 01 Jan 2026 12:00:00 GMT"}
    assert set(asked(sent(shop, "/cond/both")[1])) == set(CONDITIONAL)
    assert asked(sent(shop, "/cond/weak")[1]) == {"if-none-match": 'W/"weak-v1"'}
    for name in UNVALIDATED:
        assert asked(sent(shop, f"/cond/{name}")[1]) == {}

    for name in VALIDATED:
        row = row_for(db, second["id"], f"/cond/{name}")
        assert (row.status, row.reason, row.http_status, row.bytes) == ("completed", None, 304, None)
        before, after = (
            snapshot_for(db, first["id"], f"/cond/{name}"),
            snapshot_for(db, second["id"], f"/cond/{name}"),
        )
        assert after.not_modified and after.html_blob_id == before.html_blob_id
        assert (after.etag, after.last_modified) == (before.etag, before.last_modified)
        assert (after.extraction, after.extractor_version, after.title) == (
            "ok",
            EXTRACTOR_VERSION,
            before.title,
        )
        assert after.links_total == before.links_total
        # The page itself is still a 200 page; only the address's record keeps the 304.
        assert after.http_status == before.http_status == 200
    # So two crawls of the unchanged pages compare as unchanged, not as a status change.
    comparison = client.get(
        f"/v1/orgs/{org.id}/sites/{site.id}/comparisons", headers={"X-ZoiQuest-Test-User": ADMIN}
    ).json()
    assert comparison["fields"]["httpStatus"] == 0
    results = client.get(
        f"/v1/orgs/{org.id}/crawls/{second['id']}/results", headers={"X-ZoiQuest-Test-User": ADMIN}
    ).json()
    assert "304" not in results["pages"]["httpStatus"]
    assert (
        "Not modified since it was last stored (HTTP 304)" in row_for(db, second["id"], "/cond/etag").message
    )
    # Links on unchanged pages are still followed.
    assert row_for(db, second["id"], "/cond/child").status == "completed"

    db.expire_all()
    assert db.scalar(select(func.count(ContentBlob.id))) == blobs
    assert db.get(StorageUsage, (org.id, "owned")).stored_bytes == usage
    assert second["coverage"] == first["coverage"] == recorded_coverage("complete", None)
    assert second["progress"]["pagesAnalysed"] == first["progress"]["pagesAnalysed"]
    assert second["progress"]["pagesNotModified"] == len(VALIDATED)


def test_a_304_without_a_last_modified_date_keeps_the_stored_one(client, setup, settings, db, shop, store):
    # A site may leave Last-Modified out of a 304; the stored date is then used, and the crawl goes on.
    conditional_site(shop)
    shop.state.last_modified_on_304 = False
    org, site = setup
    first = crawl(client, org, site, settings, store)
    second = crawl(client, org, site, settings, store)
    assert (second["status"], second["endReason"]) == ("completed", "finished")
    assert second["progress"]["pagesNotModified"] == len(VALIDATED)
    for name in ("lastmod", "both"):
        assert row_for(db, second["id"], f"/cond/{name}").http_status == 304
        before, after = (
            snapshot_for(db, first["id"], f"/cond/{name}"),
            snapshot_for(db, second["id"], f"/cond/{name}"),
        )
        assert after.last_modified == before.last_modified == datetime(2026, 1, 1, 12, tzinfo=UTC)
    # The third crawl asks with the date the second one kept.
    crawl(client, org, site, settings, store)
    assert asked(sent(shop, "/cond/lastmod")[2]) == {"if-modified-since": "Thu, 01 Jan 2026 12:00:00 GMT"}


def test_changed_pages_are_stored_beside_the_old_copy(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    first = crawl(client, org, site, settings, store)
    shop.state.version = 2
    second = crawl(client, org, site, settings, store)
    for name in ("etag", "lastmod", "both", "weak"):
        assert asked(sent(shop, f"/cond/{name}")[1])  # asked conditionally, answered in full
        row = row_for(db, second["id"], f"/cond/{name}")
        assert (row.status, row.http_status, row.message) == ("completed", 200, None)
        before, after = (
            snapshot_for(db, first["id"], f"/cond/{name}"),
            snapshot_for(db, second["id"], f"/cond/{name}"),
        )
        assert not after.not_modified and after.html_blob_id != before.html_blob_id
        assert b"Version 1" in store.get("owned", org.id, blob_hash(db, before.html_blob_id))  # never lost
        assert b"Version 2" in store.get("owned", org.id, blob_hash(db, after.html_blob_id))
    assert snapshot_for(db, second["id"], "/cond/etag").etag == '"etag-v2"'
    assert snapshot_for(db, second["id"], "/cond/lastmod").last_modified == datetime(
        2026, 1, 2, 12, tzinfo=UTC
    )
    assert second["progress"]["pagesNotModified"] == 0  # every validated page changed version
    assert_usage_matches_references(db, org)


def test_pages_without_validators_are_fetched_in_full_every_time(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    first = crawl(client, org, site, settings, store)
    second = crawl(client, org, site, settings, store)
    for name in UNVALIDATED:
        assert [asked(h) for h in sent(shop, f"/cond/{name}")] == [{}, {}]
        before, after = (
            snapshot_for(db, first["id"], f"/cond/{name}"),
            snapshot_for(db, second["id"], f"/cond/{name}"),
        )
        assert row_for(db, second["id"], f"/cond/{name}").http_status == 200 and not after.not_modified
        assert after.html_blob_id == before.html_blob_id  # identical content is still stored once


def test_a_304_keeps_the_robots_header_of_the_stored_copy(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    crawl(client, org, site, settings, store)
    second = crawl(client, org, site, settings, store)
    row = row_for(db, second["id"], "/cond/nofollow-header")
    assert row.http_status == 304
    assert row.message == "The page asks crawlers not to follow its links (nofollow)."
    assert "/cond/hidden" not in shop.state.requests


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_an_unreadable_stored_copy_is_fetched_again_in_full(client, setup, settings, db, shop, store, damage):
    conditional_site(shop)
    org, site = setup
    first = crawl(client, org, site, settings, store)
    old = snapshot_for(db, first["id"], "/cond/etag")
    path = blob_files(store, org)[blob_hash(db, old.html_blob_id)]
    if damage == "missing":
        os.remove(path)
    else:
        with open(path, "r+b") as f:
            f.seek(20)
            f.write(b"\xff\xff\xff\xff")
    second = crawl(client, org, site, settings, store)
    assert [asked(h) for h in sent(shop, "/cond/etag")] == [{}, {"if-none-match": '"etag-v1"'}, {}]
    row = row_for(db, second["id"], "/cond/etag")
    assert (row.status, row.http_status) == ("completed", 200)
    assert row.message == "The stored copy could not be read, so the page was fetched again in full."
    new = snapshot_for(db, second["id"], "/cond/etag")
    assert not new.not_modified and new.html_blob_id == old.html_blob_id
    assert b"Version 1" in store.get("owned", org.id, blob_hash(db, new.html_blob_id))  # repaired
    assert second["coverage"]["state"] == "complete"
    assert second["progress"]["pagesRequested"] == first["progress"]["pagesRequested"] + 1


def test_an_unexpected_304_is_an_unread_page(client, setup, settings, db, shop, store):
    shop.state.home_mode = "conditional_unexpected"
    shop.state.sitemap_mode = "missing"
    org, site = setup
    body = crawl(client, org, site, settings, store)
    row = row_for(db, body["id"], "/cond/always-304")
    assert (row.status, row.reason, row.http_status) == ("failed", "unexpected_not_modified", 304)
    assert snapshot_for(db, body["id"], "/cond/always-304") is None
    assert body["coverage"] == recorded_coverage("partial", "unread_pages")


def test_conditional_requests_can_be_turned_off(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    crawl(client, org, site, settings, store)
    second = crawl(client, org, site, settings, store, crawl_conditional_requests=False)
    assert all(asked(h) == {} for h in shop.state.headers_seen)
    assert second["progress"]["pagesNotModified"] == 0


def test_another_organizations_validators_are_never_used(client, db, settings, shop, shop_origin, store):
    conditional_site(shop)
    (email_a, org_a, site_a), (email_b, org_b, site_b) = two_organizations(db, shop_origin)
    start_as(client, email_a, org_a, site_a)
    assert run(settings, store)
    crawl_b = start_as(client, email_b, org_b, site_b)
    assert run(settings, store)
    assert asked(sent(shop, "/cond/etag")[1]) == {}  # organization B's first crawl
    snap = snapshot_for(db, crawl_b["id"], "/cond/etag")
    assert not snap.not_modified and db.get(ContentBlob, snap.html_blob_id).organization_id == org_b.id


def test_a_newer_extractor_processes_the_stored_copy_again(client, setup, settings, db, shop, store):
    conditional_site(shop)
    org, site = setup
    first = crawl(client, org, site, settings, store)
    db.execute(update(PageSnapshot).where(PageSnapshot.crawl_id == first["id"]).values(extractor_version="1"))
    db.execute(
        update(PageSnapshot)
        .where(PageSnapshot.crawl_id == first["id"])
        .values(title="Title by an older extractor")
    )
    db.commit()
    second = crawl(client, org, site, settings, store)
    after = snapshot_for(db, second["id"], "/cond/etag")
    assert after.not_modified and after.extractor_version == EXTRACTOR_VERSION
    assert after.title == "Conditional etag v1"
    assert db.scalar(select(func.count()).where(PageLink.snapshot_id == after.id)) == after.links_total == 1
