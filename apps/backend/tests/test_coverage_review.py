"""Reviewing the coverage of crawls recorded under an older definition of coverage, from their
retained records only (the address list, sitemaps and the robots.txt answer), never their pages.

An older crawl is simulated from a crawl of the local test site's "resources" variant: its linked
sitemap and robots.txt are put back the way the older crawler recorded them (skipped at the page
limit, never fetched), with the end reason and coverage that crawler recorded. The recorded values
are never changed: the review is stored beside them, and the basis says which one is used."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update

from app.cli import review_coverage
from app.crawling import review
from app.models import AuditEvent, Crawl, CrawlUrl
from app.storage import retention
from tests.test_checks_api import base, get
from tests.test_checks_runs import check, run_of
from tests.test_crawl_resources import resources_site
from tests.test_crawls import client, crawl_and_run, rows, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls


def as_recorded_before(db, crawl_id, *, leftover_page: bool = False) -> None:
    """The crawl as the older crawler recorded it: the linked sitemap and robots.txt skipped at the
    page limit, the crawl ended at the limit, coverage partial, under no coverage version. With
    leftover_page, a real page is also left at the limit."""
    urls = rows(db, crawl_id)
    names = ["sitemap.xml", "robots.txt"] + (["res/sitemap-only"] if leftover_page else [])
    ids = [urls[name].id for name in names]
    db.execute(
        update(CrawlUrl)
        .where(CrawlUrl.id.in_(ids))
        .values(status="skipped", reason="page_limit", http_status=None)
    )
    db.execute(
        update(Crawl)
        .where(Crawl.id == uuid.UUID(str(crawl_id)))
        .values(
            end_reason="page_limit", coverage="partial", coverage_reason="page_limit", coverage_version=None
        )
    )
    db.commit()


def crawl_of(db, crawl_id) -> Crawl:
    db.expire_all()
    return db.get(Crawl, uuid.UUID(str(crawl_id)))


@pytest.fixture
def older(client, setup, settings, db, shop):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    as_recorded_before(db, crawl["id"])
    return org, crawl


def test_a_crawl_cut_short_only_by_its_supporting_resources_is_recomputed_complete(client, older, db):
    org, crawl = older
    row = crawl_of(db, crawl["id"])
    assert row.coverage_basis == "not_reviewed" and review.needs_review(row)
    result = review.review_coverage(db, row, datetime.now(UTC))
    db.commit()
    assert result.review == "recomputed"
    assert result.recorded == ("partial", "page_limit") and result.reviewed == ("complete", None)
    assert sorted(u.rsplit("/", 1)[1] for u in result.reclassified) == ["robots.txt", "sitemap.xml"]

    row = crawl_of(db, crawl["id"])
    # What was recorded is kept as it was; the review sits beside it.
    assert (row.coverage, row.coverage_reason, row.end_reason) == ("partial", "page_limit", "page_limit")
    assert row.coverage_version is None
    assert (row.coverage_review, row.reviewed_coverage, row.reviewed_coverage_reason) == (
        "recomputed",
        "complete",
        None,
    )
    assert row.coverage_basis == "recomputed" and row.effective_coverage == "complete"
    assert not review.needs_review(row)
    # The address records are not rewritten either.
    assert rows(db, crawl["id"])["sitemap.xml"].reason == "page_limit"

    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "crawl.coverage_review"))
    assert event.detail["review"] == "recomputed" and event.detail["recorded"]["state"] == "partial"
    assert event.detail["reviewed"] == {"state": "complete", "reason": None}

    coverage = get(client, f"{base(org)}/crawls/{crawl['id']}").json()["coverage"]
    assert coverage["state"] == "complete" and coverage["basis"] == "recomputed"
    assert coverage["recorded"] == {"state": "partial", "reason": "page_limit"}
    assert coverage["reviewedAt"] is not None


def test_coverage_is_recomputed_after_retention_removed_the_pages(client, older, db):
    """The review needs only the records retention keeps."""
    org, crawl = older
    retention.remove_pages(
        db, retention.PagesToRemove(uuid.UUID(crawl["id"]), org.id, "owned", "beyond_kept"), datetime.now(UTC)
    )
    row = crawl_of(db, crawl["id"])
    assert row.pages_removed_at is not None
    result = review.review_coverage(db, row)
    db.commit()
    assert (result.review, result.reviewed) == ("recomputed", ("complete", None))


def test_a_real_page_left_at_the_limit_keeps_the_coverage_partial(client, setup, settings, db, shop):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    as_recorded_before(db, crawl["id"], leftover_page=True)
    result = review.review_coverage(db, crawl_of(db, crawl["id"]))
    db.commit()
    assert result.review == "unchanged" and result.reviewed == ("partial", "page_limit")
    row = crawl_of(db, crawl["id"])
    assert row.coverage_basis == "unchanged" and row.effective_coverage == "partial"


@pytest.mark.parametrize(
    ("damage", "why"),
    [
        ("records_not_kept", "records_not_kept"),
        ("address_list_incomplete", "address_list_incomplete"),
        ("addresses_unfinished", "addresses_unfinished"),
    ],
)
def test_records_that_cannot_settle_it_make_the_coverage_outdated(client, older, db, damage, why):
    org, crawl = older
    crawl_id = uuid.UUID(crawl["id"])
    if damage == "records_not_kept":
        db.execute(update(Crawl).where(Crawl.id == crawl_id).values(records_version=None))
    elif damage == "address_list_incomplete":
        db.execute(update(Crawl).where(Crawl.id == crawl_id).values(discovered=Crawl.discovered + 1))
    else:
        db.execute(
            update(CrawlUrl).where(CrawlUrl.id == rows(db, crawl_id)["res/a"].id).values(status="queued")
        )
    db.commit()
    result = review.review_coverage(db, crawl_of(db, crawl_id))
    db.commit()
    assert (result.review, result.reviewed, result.why) == ("outdated", None, why)
    row = crawl_of(db, crawl_id)
    # Never assumed complete: the recorded value stays in use, labelled outdated.
    assert row.coverage_basis == "outdated" and row.effective_coverage == "partial"
    assert row.reviewed_coverage is None
    coverage = get(client, f"{base(org)}/crawls/{crawl['id']}").json()["coverage"]
    assert (coverage["state"], coverage["basis"]) == ("partial", "outdated")


def test_crawls_recorded_under_the_current_definition_are_not_reviewed(client, setup, settings, db, shop):
    resources_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    row = crawl_of(db, crawl["id"])
    assert row.coverage_basis == "recorded" and not review.needs_review(row)
    assert review.review_coverage(db, row) is None
    assert uuid.UUID(crawl["id"]) not in review.crawls_to_review(db)


def test_checks_review_the_coverage_first_and_use_the_reviewed_value(client, older, db):
    org, crawl = older
    check(crawl["id"])
    row = crawl_of(db, crawl["id"])
    assert row.coverage_basis == "recomputed"
    run = run_of(db, crawl["id"])
    assert (run.crawl_coverage, run.crawl_coverage_reason) == ("complete", None)
    assert run.summary["coverageBasis"] == "recomputed" and run.summary["coverageComplete"] is True
    body = get(client, f"{base(org)}/crawls/{crawl['id']}/checks").json()
    assert body["run"]["coverage"] == {"state": "complete", "reason": None, "basis": "recomputed"}


def test_the_command_is_a_dry_run_unless_applied(client, older, db, capsys):
    org, crawl = older
    review_coverage(None, apply=False)
    out = capsys.readouterr().out
    assert f"{crawl['id']}: recomputed: recorded partial/page_limit, reviewed complete/None" in out
    assert "Dry run, nothing recorded: 1 recomputed" in out
    assert crawl_of(db, crawl["id"]).coverage_review is None
    review_coverage(crawl["id"], apply=True)
    assert "Recorded: 1 recomputed" in capsys.readouterr().out
    assert crawl_of(db, crawl["id"]).coverage_basis == "recomputed"
    review_coverage(crawl["id"], apply=True)
    assert "no review needed (basis recomputed)" in capsys.readouterr().out
