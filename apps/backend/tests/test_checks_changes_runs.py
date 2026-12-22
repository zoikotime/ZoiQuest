"""Findings across real crawls of the local test website: which crawl a run is compared with, what
is stored, and the database's own guards. The comparison itself is tested in test_checks_changes."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.models import Crawl, Organization, TechnicalFinding, TechnicalFindingResolution, User
from app.storage import retention
from app.worker import run_once
from tests.support.factories import make_authorized_site
from tests.test_checks_runs import check, findings_of, run_of
from tests.test_crawls import OUTSIDER, client, crawl_and_run, make_runner, rows, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls


def resolutions_of(db, run_id) -> list[TechnicalFindingResolution]:
    return list(
        db.scalars(
            select(TechnicalFindingResolution)
            .where(TechnicalFindingResolution.run_id == run_id)
            .order_by(TechnicalFindingResolution.id)
        )
    )


def by_rule(items, rule_id):
    return [item for item in items if item.rule_id == rule_id]


def path(url: str) -> str:
    return "/" + url.split("/", 3)[3]


def crawl_id(crawl) -> uuid.UUID:
    return uuid.UUID(crawl["id"])


def test_the_first_crawl_is_compared_with_nothing(client, setup, settings, db):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    run = run_of(db, first["id"])
    assert (run.compared_crawl_id, run.comparison) == (None, None)
    assert run.summary["changes"] is None
    found = findings_of(db, run.id)
    assert found
    # Never compared, so never called new.
    assert {(f.change, f.previous_outcome, f.first_seen_at) for f in found} == {(None, None, None)}
    assert resolutions_of(db, run.id) == []


def test_the_same_site_again_persists(client, setup, settings, db):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    second = crawl_and_run(client, org, site, settings)
    run = run_of(db, second["id"])
    assert (run.compared_crawl_id, run.comparison) == (crawl_id(first), "evaluated")
    found = findings_of(db, run.id)
    assert {f.change for f in found} == {"persisting"}, [
        (f.rule_id, f.change, f.change_detail) for f in found if f.change != "persisting"
    ]
    started = db.get(Crawl, crawl_id(first)).started_at
    assert {(f.first_seen_crawl_id, f.first_seen_at) for f in found} == {(crawl_id(first), started)}
    assert resolutions_of(db, run.id) == []
    assert run.summary["changes"]["findings"] == {"new": 0, "persisting": len(found), "changed": 0}
    assert run.summary["changes"]["evidenceCompared"] is True

    # A third crawl carries the first crawl forward, through the second's stored findings.
    third = crawl_and_run(client, org, site, settings)
    run = run_of(db, third["id"])
    assert run.compared_crawl_id == crawl_id(second)
    assert {f.first_seen_crawl_id for f in findings_of(db, run.id)} == {crawl_id(first)}


def test_failing_pages_are_new_and_resolved_once_they_answer(client, setup, settings, db, shop):
    org, site = setup
    crawl_and_run(client, org, site, settings)
    shop.state.pages_fail = True
    failing = crawl_and_run(client, org, site, settings)
    run = run_of(db, failing["id"])
    errors = by_rule(findings_of(db, run.id), "http.server_error")
    # Every page the crawl reached now answers 503, and passed before.
    assert {(f.change, f.previous_outcome) for f in errors} == {("new", "passed")}
    assert {f.first_seen_crawl_id for f in errors} == {crawl_id(failing)}
    gone = resolutions_of(db, run.id)
    # Nothing is resolved: the crawl did not reach /error, and the pages it reached could not be
    # read, so what was found in their content was not rechecked.
    assert {r.state for r in gone} <= {"not_rechecked", "no_longer_applies"}
    assert not [r for r in gone if r.state == "resolved"]
    [server_error] = by_rule(gone, "http.server_error")
    assert (path(server_error.url), server_error.state, server_error.reason) == (
        "/error",
        "not_rechecked",
        "not_in_crawl",
    )
    assert server_error.crawl_url_id is None
    [alt] = by_rule(gone, "images.alt_missing")
    assert (path(alt.url), alt.state, alt.reason) == ("/", "not_rechecked", "http_error")
    assert alt.crawl_url_id == rows(db, failing["id"])[""].id
    assert alt.previous_crawl_id == run.compared_crawl_id
    assert alt.evidence["images"]["items"] == [site.origin + "/images/logo.png"]
    # No finding about content says it no longer applies because a page failed.
    assert not [r for r in gone if r.state == "no_longer_applies" and r.reason == "http_error"]

    shop.state.pages_fail = False
    healthy = crawl_and_run(client, org, site, settings)
    run = run_of(db, healthy["id"])
    assert run.compared_crawl_id == crawl_id(failing)
    gone = by_rule(resolutions_of(db, run.id), "http.server_error")
    assert {path(r.url) for r in gone} == {path(f.url) for f in errors}
    assert {(r.state, r.reason) for r in gone} == {("resolved", None)}
    assert run.summary["changes"]["gone"]["resolved"] >= len(gone)
    # The alt text was not checked by the failing crawl, so it is new again: what came before was
    # not checked, and the chain to the first crawl is broken, as stated.
    [alt] = by_rule(findings_of(db, run.id), "images.alt_missing")
    assert (alt.change, alt.previous_outcome) == ("new", "not_checked")


def test_only_completed_crawls_of_the_same_site_and_organization_are_compared(
    client, setup, settings, db, other_origin
):
    org, site = setup
    # Another organization's crawl of the same address, finished first.
    outsider = db.scalar(select(User).where(User.email == OUTSIDER))
    other_org = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    other_site = make_authorized_site(db, other_org, outsider, site.origin)
    response = client.post(
        f"/v1/orgs/{other_org.id}/sites/{other_site.id}/crawls",
        json={},
        headers={"X-ZoiQuest-Test-User": OUTSIDER},
    )
    assert response.status_code == 202, response.text
    assert run_once(make_runner(settings))
    first = crawl_and_run(client, org, site, settings)
    assert run_of(db, first["id"]).comparison is None

    # A cancelled crawl is never the base: what it did not reach would look resolved.
    db.execute(update(Crawl).where(Crawl.id == crawl_id(first)).values(status="cancelled"))
    db.commit()
    second = crawl_and_run(client, org, site, settings)
    assert run_of(db, second["id"]).comparison is None
    # Checking the first crawl again never compares it with a later crawl.
    db.execute(update(Crawl).where(Crawl.id == crawl_id(first)).values(status="completed"))
    db.commit()
    assert check(first["id"]).status == "completed"
    assert run_of(db, first["id"]).comparison is None
    for run_crawl in (first, second):
        run = run_of(db, run_crawl["id"])
        assert all(f.organization_id == org.id for f in findings_of(db, run.id))


def test_when_the_previous_crawl_lost_its_pages_its_stored_findings_are_compared(client, setup, settings, db):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    removed = retention.remove_pages(
        db, retention.PagesToRemove(crawl_id(first), org.id, "owned", "beyond_kept"), datetime.now(UTC)
    )
    assert removed is not None
    second = crawl_and_run(client, org, site, settings)
    run = run_of(db, second["id"])
    assert (run.compared_crawl_id, run.comparison) == (crawl_id(first), "stored_findings")
    found = findings_of(db, run.id)
    assert {f.change for f in found} == {"persisting"}
    assert resolutions_of(db, run.id) == []


def test_without_pages_or_a_run_nothing_is_compared(client, setup, settings, db):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    db.delete(run_of(db, first["id"]))
    db.commit()
    retention.remove_pages(
        db, retention.PagesToRemove(crawl_id(first), org.id, "owned", "beyond_kept"), datetime.now(UTC)
    )
    second = crawl_and_run(client, org, site, settings)
    run = run_of(db, second["id"])
    assert (run.compared_crawl_id, run.comparison) == (crawl_id(first), "unavailable")
    assert run.summary["changes"] is None
    assert {f.change for f in findings_of(db, run.id)} == {None}


def test_deleting_an_earlier_crawl_keeps_what_was_compared(client, setup, settings, db, shop):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    shop.state.pages_fail = True
    second = crawl_and_run(client, org, site, settings)
    run_id = run_of(db, second["id"]).id
    db.delete(db.get(Crawl, crawl_id(first)))
    db.commit()
    db.expire_all()
    run = run_of(db, second["id"])
    assert run.id == run_id and (run.compared_crawl_id, run.comparison) == (None, "evaluated")
    persisting = [f for f in findings_of(db, run_id) if f.change != "new"]
    assert persisting and all(f.first_seen_crawl_id is None and f.first_seen_at for f in persisting)
    gone = resolutions_of(db, run_id)
    assert gone and all(r.previous_crawl_id is None and r.first_seen_at for r in gone)


def test_the_database_refuses_inconsistent_changes(client, setup, settings, db):
    org, site = setup
    crawl_and_run(client, org, site, settings)
    second = crawl_and_run(client, org, site, settings)
    run = run_of(db, second["id"])
    outsider = db.scalar(select(User).where(User.email == OUTSIDER))
    other_org = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    other_site = make_authorized_site(db, other_org, outsider, site.origin)
    other_crawl = Crawl(
        organization_id=other_org.id, site_id=other_site.id, requested_by=outsider.id, status="completed",
        host=other_site.host, max_pages=10, max_depth=2, delay_ms=0, page_timeout_seconds=5,
        max_page_bytes=1000,
    )  # fmt: skip
    db.add(other_crawl)
    db.commit()
    now = datetime.now(UTC)
    finding = {
        "run_id": run.id, "organization_id": org.id, "mode": "owned", "crawl_id": run.crawl_id,
        "rule_id": "test", "severity": "low", "kind": "error", "subject": "site", "url": None,
        "fingerprint": "b" * 64, "evidence": {}, "change": "new", "previous_outcome": "passed",
        "first_seen_crawl_id": run.crawl_id, "first_seen_at": now,
    }  # fmt: skip
    resolution = {
        "run_id": run.id, "organization_id": org.id, "mode": "owned", "crawl_id": run.crawl_id,
        "previous_crawl_id": run.compared_crawl_id, "rule_id": "test", "severity": "low", "kind": "error",
        "subject": "site", "url": None, "fingerprint": "c" * 64, "state": "resolved", "reason": None,
        "evidence": {}, "first_seen_at": now,
    }  # fmt: skip
    bad = {
        "a new finding without what came before": (TechnicalFinding, finding | {"previous_outcome": None}),
        "a persisting finding with what came before": (TechnicalFinding, finding | {"change": "persisting"}),
        "a change without a first sighting": (TechnicalFinding, finding | {"first_seen_at": None}),
        "an unknown change": (TechnicalFinding, finding | {"change": "moved"}),
        "detail on a new finding": (TechnicalFinding, finding | {"change_detail": {"evidence": {}}}),
        "a first sighting in another organization": (
            TechnicalFinding,
            finding | {"first_seen_crawl_id": other_crawl.id},
        ),
        "a resolved finding with a reason": (TechnicalFindingResolution, resolution | {"reason": "x"}),
        "an unresolved finding without a reason": (
            TechnicalFindingResolution,
            resolution | {"state": "not_rechecked"},
        ),
        "an unknown state": (TechnicalFindingResolution, resolution | {"state": "fixed", "reason": "x"}),
        "a previous crawl of another organization": (
            TechnicalFindingResolution,
            resolution | {"previous_crawl_id": other_crawl.id},
        ),
        "another organization": (TechnicalFindingResolution, resolution | {"organization_id": other_org.id}),
    }
    for name, (table, values) in bad.items():
        try:
            db.execute(insert(table).values(**values))
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        pytest.fail(f"The database accepted {name}.")
    db.execute(insert(TechnicalFinding).values(**finding))
    db.execute(insert(TechnicalFindingResolution).values(**resolution))
    db.commit()
    assert db.scalar(select(func.count()).select_from(TechnicalFindingResolution)) >= 1


# Findings stored by an older rule set


def test_a_gone_finding_of_a_revised_rule_is_not_called_resolved(client, setup, settings, db, shop):
    """The previous crawl's pages were removed, so only its stored findings can be compared. They
    were made by an older rule set: a finding of a rule revised since then is not rechecked
    (rule_changed), never resolved."""
    from app.checks.changes import RULE_CHANGED
    from app.models import TechnicalCheckRun
    from tests.test_checks_api import base, get
    from tests.test_crawl_resources import resources_site

    resources_site(shop)
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    first_run = run_of(db, first["id"])
    db.execute(
        update(TechnicalCheckRun).where(TechnicalCheckRun.id == first_run.id).values(ruleset_version="2")
    )
    listed = rows(db, first["id"])["res/noindex-listed"]
    db.execute(
        insert(TechnicalFinding).values(
            run_id=first_run.id, organization_id=org.id, mode="owned", crawl_id=first_run.crawl_id,
            rule_id="index.noindex_conflict", severity="high", kind="error", subject="page",
            crawl_url_id=listed.id, url=listed.url, fingerprint="f" * 64, evidence={"inSitemap": True},
        )
    )  # fmt: skip
    db.execute(update(Crawl).where(Crawl.id == first_run.crawl_id).values(pages_removed_at=datetime.now(UTC)))
    db.commit()

    second = crawl_and_run(client, org, site, settings)
    run = run_of(db, second["id"])
    assert run.comparison == "stored_findings" and run.summary["changes"]["evidenceCompared"] is False
    path = f"{base(org)}/crawls/{second['id']}/checks/resolutions"
    [gone] = get(client, path, rule="index.noindex_conflict").json()["items"]
    assert (gone["state"], gone["reason"]) == ("not_rechecked", RULE_CHANGED)
