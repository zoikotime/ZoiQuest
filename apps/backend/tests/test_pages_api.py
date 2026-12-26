"""Reading stored crawl results through the API: pages, links, images, content, crawl results,
comparisons and storage status. Authorization, tenant separation, pagination, filters, and how
missing, removed, unavailable and failed content are told apart. Local test website and synthetic
test data only.
"""

import gzip
import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select, update

from app.api import pages as pages_api
from app.crawling import service as crawl_service
from app.crawling.definitions import COVERAGE_VERSION
from app.db.session import _factory
from app.models import AuditEvent, Crawl, CrawlUrl, Organization, PageLink, PageSnapshot, SiteUrl, User
from app.storage import accounting, cleanup
from app.storage.cleanup import run_cleanup
from tests.support.coverage import recorded_coverage
from tests.support.factories import make_authorized_site, make_identity
from tests.test_crawl_storage import fetch_direct, run, small_site
from tests.test_crawls import ADMIN, OUTSIDER, client, setup, start
from tests.test_retention import SHARED, add_crawl, new_store, store_blob

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

MEMBER = "member@zoiquest.test"


@pytest.fixture
def store(tmp_path, monkeypatch):
    created = new_store(tmp_path / "content")
    for module in (crawl_service, pages_api, cleanup):
        monkeypatch.setattr(module, "content_store", lambda settings: created)
    return created


def get(client, path, user=ADMIN, **params):
    # params=None, not {}: an empty dict would drop a query string written in the path.
    return client.get(path, headers={"X-ZoiQuest-Test-User": user} if user else {}, params=params or None)


def base(org) -> str:
    return f"/v1/orgs/{org.id}"


def snapshot_ids(db, crawl_id) -> list[int]:
    db.expire_all()
    return list(
        db.scalars(select(PageSnapshot.id).where(PageSnapshot.crawl_id == crawl_id).order_by(PageSnapshot.id))
    )


def walk(client, path, limit, **params) -> tuple[list[dict], int]:
    """Every item, following nextCursor; returns the items and the number of requests."""
    items, cursor, requests = [], None, 0
    while True:
        body = get(client, path, limit=limit, **({"cursor": cursor} if cursor else {}), **params).json()
        requests += 1
        items += body["items"]
        cursor = body["nextCursor"]
        if cursor is None:
            return items, requests


def other_org(db):
    return db.scalar(select(Organization).where(Organization.name == "Another test organization"))


def blob_path(store, org_id, sha):
    return store.root / "owned" / str(org_id) / "blobs" / sha[:2] / sha[2:4] / f"{sha}.gz"


# A real crawl, read back


def test_pages_of_a_real_crawl_are_listed_described_and_downloaded_exactly(
    client, setup, settings, db, shop, store
):
    small_site(shop)
    org, site = setup
    crawl = start(client, org, site)
    assert run(settings, store)
    ids = snapshot_ids(db, crawl["id"])
    path = f"{base(org)}/crawls/{crawl['id']}/pages"

    items, requests = walk(client, path, limit=1)
    assert [i["id"] for i in items] == ids and requests == len(ids) >= 2
    listing = get(client, path).json()
    assert listing["state"] == "stored" and listing["total"] == len(ids) and listing["removedAt"] is None
    home = next(i for i in items if i["url"].endswith(f":{shop.port}/"))
    assert home["html"] is None and home["markdown"]["state"] == "stored"  # lists do not check files

    detail = get(client, f"{path}/{home['id']}").json()
    raw = fetch_direct(shop, "/")
    assert detail["html"] == {"state": "stored", "reason": None, "bytes": len(raw)}
    assert detail["markdown"]["state"] == "stored" and detail["markdown"]["bytes"] > 0
    assert detail["facts"]["title"] and detail["facts"]["title"] in raw.decode()
    assert detail["crawlId"] == crawl["id"] and detail["extraction"] == "ok" and "signals" in detail

    content = get(client, f"{path}/{home['id']}/content")
    assert content.status_code == 200 and content.content == raw  # the exact original bytes
    assert content.headers["content-type"].startswith("text/plain")
    assert content.headers["x-content-type-options"] == "nosniff"
    assert content.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert content.headers["content-disposition"] == f'attachment; filename="page-{home["id"]}.html.txt"'
    assert content.headers["cache-control"] == "private, no-store"
    assert content.headers["x-zoiquest-content-sha256"] == hashlib.sha256(raw).hexdigest()
    markdown = get(client, f"{path}/{home['id']}/content", format="markdown")
    assert markdown.headers["content-type"] == "text/plain; charset=utf-8" and markdown.text.strip()
    reads = db.scalars(select(AuditEvent).where(AuditEvent.action == "page_content.read")).all()
    assert [(e.outcome, e.detail["format"]) for e in reads] == [
        ("succeeded", "html"),
        ("succeeded", "markdown"),
    ]

    results = get(client, f"{base(org)}/crawls/{crawl['id']}/results").json()
    assert results["state"] == "stored" and results["final"] and results["pages"]["stored"] == len(ids)
    assert results["progress"]["pagesStored"] == len(ids)


def test_two_crawls_of_an_unchanged_site_compare_as_unchanged(client, setup, settings, db, shop, store):
    small_site(shop)
    org, site = setup
    first = start(client, org, site)
    assert run(settings, store)
    second = start(client, org, site)
    assert run(settings, store)
    body = get(client, f"{base(org)}/sites/{site.id}/comparisons").json()
    assert (body["base"]["id"], body["target"]["id"], body["baseChosen"]) == (
        first["id"],
        second["id"],
        "previous",
    )
    pages = len(snapshot_ids(db, second["id"]))
    assert body["summary"] == {"added": 0, "dropped": 0, "changed": 0, "unchanged": pages}
    assert set(body["fields"].values()) == {0}


# Filters and facts


def _pages(db, crawl) -> list[PageSnapshot]:
    db.expire_all()
    return list(
        db.scalars(select(PageSnapshot).where(PageSnapshot.crawl_id == crawl.id).order_by(PageSnapshot.id))
    )


def varied_crawl(db, store, site) -> tuple[Crawl, list[PageSnapshot]]:
    """Five pages: normal, HTML unreadable, Markdown skipped, unchanged (304) without a title, and
    one at 100% address with a duplicate title and a likely JavaScript dependence."""
    crawl = add_crawl(db, store, site, pages=[f"<p>varied {n}</p>".encode() for n in range(5)])
    p = _pages(db, crawl)
    db.execute(
        update(PageSnapshot)
        .where(PageSnapshot.id == p[0].id)
        .values(title="Home", description="About", canonical="/", word_count=120, title_count=1)
    )
    db.execute(
        update(PageSnapshot)
        .where(PageSnapshot.id == p[1].id)
        .values(extraction="failed", markdown_status="not_attempted", markdown_blob_id=None, http_status=500)
    )
    db.execute(
        update(PageSnapshot)
        .where(PageSnapshot.id == p[2].id)
        .values(markdown_status="skipped_large", markdown_blob_id=None, title="Big", canonical="/big")
    )
    db.execute(update(PageSnapshot).where(PageSnapshot.id == p[3].id).values(not_modified=True, title=None))
    db.execute(
        update(PageSnapshot)
        .where(PageSnapshot.id == p[4].id)
        .values(
            title="Twice",
            title_count=2,
            canonical="/x",
            markdown_status="failed",
            markdown_blob_id=None,
            signals={
                "javascript": {"dependence": "likely"},
                "robots_meta": {"robots": ["noindex"]},
                "headings": {"h1": ["Hello"]},
            },
        )
    )
    url = db.get(SiteUrl, p[4].site_url_id)
    url.url = site.origin + "/100%_off"
    db.commit()
    return crawl, _pages(db, crawl)


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"extraction": "failed"}, [1]),
        ({"markdown": "skipped_large"}, [2]),
        ({"notModified": "true"}, [3]),
        ({"httpStatus": 500}, [1]),
        ({"issue": "missing_title"}, [3]),  # page 1 has no facts at all: not counted as missing
        ({"issue": "multiple_titles"}, [4]),
        ({"issue": "javascript_likely"}, [4]),
        ({"issue": "missing_canonical"}, [3]),
        ({"urlContains": "100%"}, [4]),  # % is matched literally
        ({"urlContains": "page-0"}, [0]),
        ({"urlContains": "_"}, [4]),
    ],
)
def test_page_filters(client, setup, db, store, params, expected):
    org, site = setup
    crawl, p = varied_crawl(db, store, site)
    body = get(client, f"{base(org)}/crawls/{crawl.id}/pages", **params).json()
    assert [i["id"] for i in body["items"]] == [p[n].id for n in expected] and body["total"] == len(expected)


def test_missing_facts_are_null_not_zero_and_content_states_are_told_apart(client, setup, db, store):
    org, site = setup
    crawl, p = varied_crawl(db, store, site)
    path = f"{base(org)}/crawls/{crawl.id}/pages"
    items = {i["id"]: i for i in get(client, path).json()["items"]}
    assert items[p[1].id]["facts"] is None and items[p[1].id]["extraction"] == "failed"
    assert items[p[0].id]["facts"]["wordCount"] == 120
    assert items[p[4].id]["facts"]["noindex"] is True and items[p[4].id]["facts"]["h1"] == ["Hello"]
    assert items[p[4].id]["facts"]["javascriptDependence"] == "likely"
    assert items[p[1].id]["markdown"] == {"state": "not_generated", "reason": "not_attempted", "bytes": None}
    assert items[p[2].id]["markdown"] == {"state": "not_generated", "reason": "too_large", "bytes": None}
    assert items[p[4].id]["markdown"]["state"] == "failed"

    skipped = get(client, f"{path}/{p[2].id}/content", format="markdown")
    assert (skipped.status_code, skipped.json()["error"]["code"]) == (404, "content_not_generated")
    assert "larger than the Markdown limit" in skipped.json()["error"]["message"]
    failed = get(client, f"{path}/{p[4].id}/content", format="markdown")
    assert (failed.status_code, failed.json()["error"]["code"]) == (404, "content_failed")
    # The HTML of a page whose HTML could not be read is still stored and can be downloaded.
    assert get(client, f"{path}/{p[1].id}/content").content == b"<p>varied 1</p>"


def test_unavailable_and_corrupt_content_is_never_returned(client, setup, db, store):
    org, site = setup
    crawl = add_crawl(db, store, site, pages=[b"<p>one</p>", b"<p>two</p>"])
    p = _pages(db, crawl)
    path = f"{base(org)}/crawls/{crawl.id}/pages"
    missing_sha = hashlib.sha256(b"<p>one</p>").hexdigest()
    blob_path(store, org.id, missing_sha).unlink()
    assert get(client, f"{path}/{p[0].id}").json()["html"]["state"] == "unavailable"
    gone = get(client, f"{path}/{p[0].id}/content")
    assert (gone.status_code, gone.json()["error"]["code"]) == (503, "content_unavailable")

    corrupt_sha = hashlib.sha256(b"<p>two</p>").hexdigest()
    blob_path(store, org.id, corrupt_sha).write_bytes(gzip.compress(b"<p>tampered</p>"))
    bad = get(client, f"{path}/{p[1].id}/content")
    assert (bad.status_code, bad.json()["error"]["code"]) == (500, "content_integrity_failed")
    assert b"tampered" not in bad.content
    outcomes = db.scalars(
        select(AuditEvent.detail).where(
            AuditEvent.action == "page_content.read", AuditEvent.outcome == "failed"
        )
    ).all()
    assert [d["code"] for d in outcomes] == ["content_unavailable", "content_integrity_failed"]


def test_a_storage_folder_that_cannot_be_used_is_reported_as_unavailable(
    client, setup, db, store, monkeypatch
):
    org, site = setup
    crawl = add_crawl(db, store, site)
    [page] = _pages(db, crawl)

    def broken(settings):
        raise OSError("the drive is gone")

    monkeypatch.setattr(pages_api, "content_store", broken)
    path = f"{base(org)}/crawls/{crawl.id}/pages/{page.id}"
    assert get(client, path).json()["html"]["state"] == "unavailable"
    assert get(client, f"{path}/content").json()["error"]["code"] == "content_unavailable"
    status = get(client, f"{base(org)}/storage").json()
    assert status["disk"]["level"] == "unavailable" and status["modes"][0]["canStartCrawl"] is False


def test_removed_pages_are_reported_as_removed(client, setup, settings, db, store):
    org, site = setup
    crawls = [add_crawl(db, store, site, days_ago=10 - n) for n in range(6)]
    old_page = _pages(db, crawls[0])[0].id
    run_cleanup(settings, _factory(), store=store, dry_run=False)
    path = f"{base(org)}/crawls/{crawls[0].id}"
    listing = get(client, f"{path}/pages").json()
    assert (listing["state"], listing["total"], listing["items"]) == ("removed", None, [])
    assert listing["removedAt"]
    for suffix in ("", "/content", "/links", "/images"):
        response = get(client, f"{path}/pages/{old_page}{suffix}")
        assert (response.status_code, response.json()["error"]["code"]) == (410, "content_removed")
    results = get(client, f"{path}/results").json()
    assert results["state"] == "removed" and results["pages"] is None and results["issues"] is None
    assert results["progress"]["discovered"] == 1  # the summary stays


def test_a_running_crawl_is_shown_as_in_progress(client, setup, db, store):
    org, site = setup
    crawl = add_crawl(db, store, site, status="running")
    assert get(client, f"{base(org)}/crawls/{crawl.id}/pages").json()["state"] == "in_progress"
    results = get(client, f"{base(org)}/crawls/{crawl.id}/results").json()
    assert results["final"] is False and results["state"] == "in_progress" and results["pages"]["stored"] == 1


# Authorization and separation


def test_only_members_of_the_organization_can_read_its_pages(client, setup, db, store, other_origin):
    org, site = setup
    make_identity(db, MEMBER, org=db.get(Organization, org.id), role="member")
    crawl = add_crawl(db, store, site)
    [page] = _pages(db, crawl)
    mine = f"{base(org)}/crawls/{crawl.id}/pages/{page.id}"
    paths = [
        f"{base(org)}/crawls/{crawl.id}/pages",
        mine,
        f"{mine}/content",
        f"{mine}/links",
        f"{mine}/images",
        f"{base(org)}/crawls/{crawl.id}/results",
        f"{base(org)}/sites/{site.id}/comparisons",
        f"{base(org)}/storage",
    ]
    for path in paths:
        assert get(client, path, user=None).status_code == 401
        assert get(client, path, user=OUTSIDER).status_code == 404
        assert get(client, path, user=MEMBER).status_code in (200, 409)  # 409: nothing to compare yet

    # The outsider's own organization path, with this organization's crawl, page or site: not found.
    theirs = other_org(db)
    other_user = db.scalar(select(User).where(User.email == OUTSIDER))
    their_site = make_authorized_site(db, theirs, other_user, other_origin)
    their_crawl = add_crawl(db, store, their_site, pages=[SHARED])
    for path in (
        f"{base(theirs)}/crawls/{crawl.id}/pages",
        f"{base(theirs)}/crawls/{their_crawl.id}/pages/{page.id}",  # a page of another crawl
        f"{base(theirs)}/crawls/{their_crawl.id}/pages/{page.id}/content",
        f"{base(theirs)}/sites/{site.id}/comparisons",
        f"{base(theirs)}/sites/{their_site.id}/comparisons?base={crawl.id}",
    ):
        response = get(client, path, user=OUTSIDER)
        assert response.status_code == 404, path
    # Within one organization, a page is found only through its own crawl.
    second = add_crawl(db, store, site)
    assert get(client, f"{base(org)}/crawls/{second.id}/pages/{page.id}").status_code == 404


def test_identical_content_of_two_organizations_is_read_from_each_ones_own_store(
    client, setup, db, store, other_origin
):
    org, site = setup
    theirs = other_org(db)
    other_user = db.scalar(select(User).where(User.email == OUTSIDER))
    their_site = make_authorized_site(db, theirs, other_user, other_origin)
    mine = add_crawl(db, store, site, pages=[SHARED])
    their_crawl = add_crawl(db, store, their_site, pages=[SHARED])
    sha = hashlib.sha256(SHARED).hexdigest()
    blob_path(store, theirs.id, sha).unlink()  # only the other organization's copy is gone
    [my_page] = _pages(db, mine)
    [their_page] = _pages(db, their_crawl)
    assert get(client, f"{base(org)}/crawls/{mine.id}/pages/{my_page.id}/content").content == SHARED
    response = get(
        client, f"{base(theirs)}/crawls/{their_crawl.id}/pages/{their_page.id}/content", user=OUTSIDER
    )
    assert response.json()["error"]["code"] == "content_unavailable"


# Pagination


def test_links_and_images_are_paged_and_filtered(client, setup, db, store):
    org, site = setup
    crawl = add_crawl(db, store, site)
    [page] = _pages(db, crawl)
    target = db.scalar(select(PageLink.target_url_id).where(PageLink.snapshot_id == page.id).limit(1))
    db.execute(
        insert(PageLink),
        [
            {
                "snapshot_id": page.id,
                "organization_id": org.id,
                "position": 2 + n,
                "target_url_id": target,
                "kind": "external" if n % 3 == 0 else "internal",
                "element": "a",
                "text": f"link {n}",
                "nofollow": n % 2 == 0,
                "rel": [],
            }
            for n in range(448)
        ],
    )
    db.execute(
        update(PageSnapshot).where(PageSnapshot.id == page.id).values(links_total=600, links_stored=450)
    )
    db.commit()
    path = f"{base(org)}/crawls/{crawl.id}/pages/{page.id}"
    items, requests = walk(client, f"{path}/links", limit=200)
    assert [i["position"] for i in items] == list(range(450)) and requests == 3
    first = get(client, f"{path}/links", limit=200).json()
    assert (first["linksTotal"], first["linksStored"], first["total"]) == (600, 450, 450)
    external, _ = walk(client, f"{path}/links", limit=50, kind="external")
    assert len(external) == 150 and {i["kind"] for i in external} == {"external"}
    followed = get(client, f"{path}/links", nofollow="false").json()
    assert followed["total"] == 2 + 224
    images = get(client, f"{path}/images").json()
    assert images["total"] == 1 and images["items"][0]["alt"] == ""  # empty alt, not missing
    assert get(client, f"{path}/images", missingAlt="true").json()["total"] == 0


def test_cursors_and_limits_are_checked(client, setup, db, store):
    org, site = setup
    crawl = add_crawl(db, store, site)
    path = f"{base(org)}/crawls/{crawl.id}/pages"
    for cursor in ("abc", "-1", "99999999999999999999", "9223372036854775808"):
        assert get(client, path, cursor=cursor).json()["error"]["code"] == "invalid_cursor"
    assert get(client, path, limit=201).status_code == 422
    assert get(client, path, limit=0).status_code == 422
    assert get(client, f"{path}/99999999999999999999").status_code == 422
    assert get(client, f"{path}/0").status_code == 422
    assert get(client, path, issue="made_up").status_code == 422


def bulk_crawl(db, store, site, pages: int, *, days_ago: float = 0.0) -> Crawl:
    """A completed crawl with many pages, inserted in bulk. All pages share one stored file."""
    ended = datetime.now(UTC) - timedelta(days=days_ago)
    crawl = add_crawl(db, store, site, days_ago=days_ago, pages=[])
    html = store_blob(db, store, site.organization_id, b"<p>bulk page</p>")
    urls = [f"{site.origin}/bulk/{n}" for n in range(pages)]
    hashes = [hashlib.sha256(u.encode()).hexdigest() for u in urls]
    existing = dict(db.execute(select(SiteUrl.url_hash, SiteUrl.id).where(SiteUrl.site_id == site.id)).all())
    new = [
        {"organization_id": site.organization_id, "site_id": site.id, "url": u, "url_hash": h}
        for u, h in zip(urls, hashes, strict=True)
        if h not in existing
    ]
    if new:
        db.execute(insert(SiteUrl), new)
    url_ids = dict(db.execute(select(SiteUrl.url_hash, SiteUrl.id).where(SiteUrl.site_id == site.id)).all())
    rows = db.execute(
        insert(CrawlUrl).returning(CrawlUrl.id, CrawlUrl.url_hash),
        [
            {
                "crawl_id": crawl.id,
                "organization_id": site.organization_id,
                "url": u,
                "url_hash": h,
                "depth": 1,
                "source": "link",
                "status": "completed",
            }
            for u, h in zip(urls, hashes, strict=True)
        ],
    ).all()
    db.execute(
        insert(PageSnapshot),
        [
            {
                "organization_id": site.organization_id,
                "mode": "owned",
                "crawl_id": crawl.id,
                "crawl_url_id": row_id,
                "site_id": site.id,
                "site_url_id": url_ids[h],
                "fetched_at": ended,
                "http_status": 200,
                "raw_bytes": 16,
                "html_blob_id": html,
                "extraction": "ok",
                "extractor_version": "2",
                "markdown_status": "not_attempted",
                "title": f"Bulk {h[:6]}",
                "title_count": 1,
                "signals": {},
            }
            for row_id, h in rows
        ],
    )
    db.commit()
    return crawl


def test_a_large_crawl_is_paged_completely_and_quickly(client, setup, db, store):
    org, site = setup
    crawl = bulk_crawl(db, store, site, 3000)
    path = f"{base(org)}/crawls/{crawl.id}/pages"
    # The best of up to three complete walks, so a moment of load on the machine doesn't
    # fail it; a slow query is over the limit on every walk. Each walk is checked in full.
    per_request = []
    for _ in range(3):
        started = time.perf_counter()
        items, requests = walk(client, path, limit=200)
        per_request.append((time.perf_counter() - started) / requests)
        ids = [i["id"] for i in items]
        assert len(ids) == len(set(ids)) == 3000 and ids == sorted(ids) and requests == 15
        if per_request[-1] < 1.0:
            break
    assert min(per_request) < 1.0, [f"{t:.2f} s a page of 200" for t in per_request]
    filtered = get(client, path, urlContains="/bulk/29", limit=200).json()
    assert filtered["total"] == 111  # 29 and 290-299 and 2900-2999
    started = time.perf_counter()
    results = get(client, f"{base(org)}/crawls/{crawl.id}/results").json()
    assert results["pages"]["stored"] == 3000 and time.perf_counter() - started < 3.0


# Comparisons


def compare_pair(db, store, site):
    """A base and a target crawl: /same unchanged, /title changed, /status changed, /old dropped,
    /new added, /failed unreadable in the target."""

    def crawl(pages: dict[str, tuple[bytes, dict]], days_ago):
        made = add_crawl(db, store, site, days_ago=days_ago, pages=[body for body, _ in pages.values()])
        for snapshot, (path, (_body, values)) in zip(_pages(db, made), pages.items(), strict=True):
            url = site.origin + path
            url_id = db.scalar(select(SiteUrl.id).where(SiteUrl.site_id == site.id, SiteUrl.url == url))
            if url_id is None:
                row = SiteUrl(
                    organization_id=site.organization_id,
                    site_id=site.id,
                    url=url,
                    url_hash=hashlib.sha256(url.encode()).hexdigest(),
                )
                db.add(row)
                db.flush()
                url_id = row.id
            db.execute(
                update(PageSnapshot)
                .where(PageSnapshot.id == snapshot.id)
                .values(site_url_id=url_id, **values)
            )
        db.commit()
        return made

    same = (b"<p>same</p>", {"title": "Same"})
    older = crawl(
        {
            "/same": same,
            "/title": (b"<p>t</p>", {"title": "Before"}),
            "/status": (b"<p>s</p>", {"http_status": 200, "title": "S"}),
            "/old": (b"<p>old</p>", {"title": "Old"}),
            "/failed": (b"<p>f</p>", {"title": "F"}),
        },
        days_ago=5,
    )
    newer = crawl(
        {
            "/same": same,
            "/title": (b"<p>t</p>", {"title": "After"}),
            "/status": (b"<p>s</p>", {"http_status": 404, "title": "S"}),
            "/new": (b"<p>new</p>", {"title": "New"}),
            "/failed": (b"<p>f</p>", {"extraction": "failed", "title": None}),
        },
        days_ago=1,
    )
    return older, newer


def test_comparing_two_crawls(client, setup, db, store):
    org, site = setup
    older, newer = compare_pair(db, store, site)
    path = f"{base(org)}/sites/{site.id}/comparisons"
    body = get(client, path).json()
    assert (body["base"]["id"], body["target"]["id"], body["baseChosen"]) == (
        str(older.id),
        str(newer.id),
        "previous",
    )
    assert body["summary"] == {"added": 1, "dropped": 1, "changed": 3, "unchanged": 1}
    assert body["complete"] is True and body["notes"] == []
    by_path = {i["url"].removeprefix(site.origin): i for i in body["items"]}
    assert by_path["/same"]["change"] == "unchanged" and by_path["/same"]["fields"] == []
    assert by_path["/title"]["fields"] == ["title"]
    assert by_path["/title"]["base"]["title"] == "Before" and by_path["/title"]["target"]["title"] == "After"
    assert by_path["/status"]["fields"] == ["httpStatus"]
    # An unreadable page is a change in extraction, not a lost title.
    assert by_path["/failed"]["fields"] == ["extraction"]
    assert by_path["/new"]["change"] == "added" and by_path["/new"]["base"] is None
    assert by_path["/old"]["change"] == "dropped" and by_path["/old"]["target"] is None
    assert (
        body["fields"]["title"] == 1
        and body["fields"]["httpStatus"] == 1
        and body["fields"]["extraction"] == 1
    )

    changed, requests = walk(client, path, limit=1, change="changed")
    assert len(changed) == 3 and requests == 3 and {i["change"] for i in changed} == {"changed"}
    assert get(client, path, change="added").json()["total"] == 1


def test_the_pinned_baseline_is_the_default_base(client, setup, db, store):
    org, site = setup
    pinned = add_crawl(db, store, site, days_ago=30, pages=[SHARED])
    add_crawl(db, store, site, days_ago=2, pages=[SHARED])
    latest = add_crawl(db, store, site, days_ago=1, pages=[SHARED, b"<p>new</p>"])
    assert (
        client.post(
            f"{base(org)}/crawls/{pinned.id}/pin", headers={"X-ZoiQuest-Test-User": ADMIN}
        ).status_code
        == 200
    )
    body = get(client, f"{base(org)}/sites/{site.id}/comparisons").json()
    assert (body["base"]["id"], body["base"]["pinned"], body["baseChosen"]) == (
        str(pinned.id),
        True,
        "pinned",
    )
    assert body["target"]["id"] == str(latest.id)
    # Comparing the pinned crawl with itself is refused; an older target picks it as base anyway.
    assert get(client, f"{base(org)}/sites/{site.id}/comparisons", target=str(pinned.id)).json()["error"][
        "code"
    ] == ("no_comparison_available")


def test_comparison_refusals(client, setup, db, store, settings, shop_origin):
    org, site = setup
    path = f"{base(org)}/sites/{site.id}/comparisons"
    assert get(client, path).json()["error"]["code"] == "no_comparison_available"
    only = add_crawl(db, store, site, days_ago=20)
    assert get(client, path).json()["error"]["code"] == "no_comparison_available"
    assert (
        get(client, path, base=str(only.id), target=str(only.id)).json()["error"]["code"]
        == "crawls_not_comparable"
    )
    running = add_crawl(db, store, site, status="running")
    response = get(client, path, target=str(running.id), base=str(only.id))
    assert (response.status_code, response.json()["error"]["code"]) == (409, "crawl_not_finished")
    assert get(client, path, base=str(uuid.uuid4())).status_code == 404

    user = db.scalar(select(User).where(User.email == ADMIN))
    other_site = make_authorized_site(
        db, db.get(Organization, org.id), user, shop_origin.replace("shop.", "blog.")
    )
    elsewhere = add_crawl(db, store, other_site)
    response = get(client, path, base=str(elsewhere.id))
    assert (response.status_code, response.json()["error"]["code"]) == (422, "crawls_not_comparable")

    db.execute(
        update(Crawl).where(Crawl.id == running.id).values(status="completed", finished_at=datetime.now(UTC))
    )
    db.commit()
    for n in range(5):
        add_crawl(db, store, site, days_ago=10 - n)
    run_cleanup(settings, _factory(), store=store, dry_run=False)
    response = get(client, path, base=str(only.id))
    assert (response.status_code, response.json()["error"]["code"]) == (410, "content_removed")


def test_comparison_notes_partial_coverage_and_different_extractors(client, setup, db, store):
    org, site = setup
    older = add_crawl(db, store, site, days_ago=2, pages=[SHARED])
    newer = add_crawl(db, store, site, days_ago=1, pages=[SHARED])
    # The crawl recorded its coverage when it ended, under the current definition of coverage.
    db.execute(
        update(Crawl)
        .where(Crawl.id == newer.id)
        .values(coverage="partial", coverage_reason="page_limit", coverage_version=COVERAGE_VERSION)
    )
    db.execute(update(PageSnapshot).where(PageSnapshot.crawl_id == older.id).values(extractor_version="1"))
    db.commit()
    body = get(client, f"{base(org)}/sites/{site.id}/comparisons").json()
    assert body["complete"] is False and len(body["notes"]) == 2
    assert "not certain" in body["notes"][0] and "page reader changed" in body["notes"][1]
    assert not any("extractor" in note.lower() for note in body["notes"])
    assert body["target"]["coverage"] == recorded_coverage("partial", "page_limit")


def test_comparing_large_crawls_is_quick(client, setup, db, store):
    org, site = setup
    bulk_crawl(db, store, site, 3000, days_ago=2)
    bulk_crawl(db, store, site, 3000, days_ago=1)
    started = time.perf_counter()
    body = get(client, f"{base(org)}/sites/{site.id}/comparisons", limit=200).json()
    assert time.perf_counter() - started < 3.0
    assert body["summary"] == {"added": 0, "dropped": 0, "changed": 0, "unchanged": 3000}


# Storage status


def test_storage_status_shows_only_the_organizations_own_usage(
    client, setup, settings, db, store, other_origin, monkeypatch
):
    org, site = setup
    make_identity(db, MEMBER, org=db.get(Organization, org.id), role="member")
    add_crawl(db, store, site, pages=[b"<p>mine</p>"])
    theirs = other_org(db)
    other_user = db.scalar(select(User).where(User.email == OUTSIDER))
    add_crawl(
        db, store, make_authorized_site(db, theirs, other_user, other_origin), pages=[b"<p>theirs</p>" * 500]
    )
    body = get(client, f"{base(org)}/storage", user=MEMBER).json()
    owned, public = body["modes"]
    mine = accounting.usage(db, org.id, "owned")
    assert owned["storedBytes"] == mine.organization_bytes > 0 and owned["items"] == 2
    assert (
        owned["budgetBytes"] == store.budgets.organization_bytes["owned"] and owned["canStartCrawl"] is True
    )
    # Outside production, configured local test sites stand in for public sites, so public crawls of
    # them can start while Public Website Analysis itself stays switched off.
    assert (public["enabled"], public["canStartCrawl"], public["refusedReason"], public["storedBytes"]) == (
        True,
        True,
        None,
        0,
    )
    monkeypatch.setattr(settings, "local_test_sites", {})
    off = get(client, f"{base(org)}/storage", user=MEMBER).json()["modes"][1]
    assert (off["enabled"], off["canStartCrawl"], off["refusedReason"], off["storedBytes"]) == (
        False,
        False,
        "not_enabled",
        0,
    )
    monkeypatch.undo()
    assert body["disk"] == {"level": "ok"} and body["crawls"] == {
        "withStoredPages": 1,
        "pagesRemoved": 0,
        "pinned": 0,
    }
    assert "freeBytes" not in str(body) and "modeBytes" not in str(body)
    assert body["lastCleanupAt"] is None
    run_cleanup(settings, _factory(), store=store, dry_run=False)
    assert get(client, f"{base(org)}/storage").json()["lastCleanupAt"]
