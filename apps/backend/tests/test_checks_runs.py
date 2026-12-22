"""Technical check runs on real crawls of the local test website: storage, replacement,
refusals, failures, pending crawls, the worker, the command, and the database's own guards."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.exc import IntegrityError

import app.checks.runs as runs
from app.checks.engine import RULES, RULESET_VERSION
from app.cli import run_technical_checks
from app.crawling.service import claim_next
from app.db.session import _factory
from app.models import Crawl, CrawlUrl, PageSnapshot, TechnicalCheckRun, TechnicalFinding, TechnicalRuleResult
from app.worker import run_once
from tests.support.factories import make_authorized_site
from tests.test_crawls import OUTSIDER, client, crawl_and_run, make_runner, rows, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls


def run_of(db, crawl_id) -> TechnicalCheckRun | None:
    db.expire_all()
    return db.scalar(select(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == uuid.UUID(str(crawl_id))))


def results_of(db, run_id) -> dict[str, TechnicalRuleResult]:
    return {
        r.rule_id: r
        for r in db.scalars(select(TechnicalRuleResult).where(TechnicalRuleResult.run_id == run_id))
    }


def findings_of(db, run_id, rule_id=None) -> list[TechnicalFinding]:
    query = select(TechnicalFinding).where(TechnicalFinding.run_id == run_id)
    if rule_id:
        query = query.where(TechnicalFinding.rule_id == rule_id)
    return list(db.scalars(query.order_by(TechnicalFinding.id)))


def assert_counts_add_up(db, crawl_id, run_id) -> None:
    """For every rule, subjects = passed + errors + warnings + not checked. For a rule about addresses,
    subjects plus not-applicable addresses cover the crawl's addresses exactly once; a rule about the
    site has one subject (or none), and a rule about files such as sitemaps has its own."""
    addresses = db.scalar(select(func.count()).select_from(CrawlUrl).where(CrawlUrl.crawl_id == crawl_id))
    results = results_of(db, run_id)
    assert set(results) == set(RULES)
    for r in results.values():
        assert r.subjects == r.passed + r.errors + r.warnings + r.not_checked, r.rule_id
        counts = RULES[r.rule_id].counts
        if counts == "addresses":
            assert r.subjects + r.not_applicable == addresses, r.rule_id
        elif counts == "site":
            assert r.subjects + r.not_applicable == 1, r.rule_id
        assert sum(r.not_checked_reasons.values()) == r.not_checked, r.rule_id
        assert sum(r.not_applicable_reasons.values()) == r.not_applicable, r.rule_id
        assert r.findings == len(findings_of(db, run_id, r.rule_id)), r.rule_id


def crawl_without_checks(settings, crawl_id) -> str:
    """Claims and runs a crawl as the worker does, without the checks that follow."""
    runner = make_runner(settings)
    with runner.sessions() as session:
        assert claim_next(session, runner.worker_id, runner.settings) == uuid.UUID(str(crawl_id))
    return runner.run(uuid.UUID(str(crawl_id)))


def check(crawl_id):
    with _factory()() as session:
        return runs.run_checks(session, uuid.UUID(str(crawl_id)))


# A crawl is checked when it finishes


def test_a_finished_crawl_is_checked_and_stored(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)  # the worker runs the checks after the crawl
    run = run_of(db, crawl["id"])
    assert run is not None and run.status == "completed"
    assert run.ruleset_version == RULESET_VERSION
    assert (run.organization_id, run.mode, run.site_id) == (org.id, "owned", site.id)
    assert run.crawl_coverage == crawl["coverage"]["state"]
    assert_counts_add_up(db, run.crawl_id, run.id)

    # /error answered 500; the home page is fine.
    errors = findings_of(db, run.id, "http.server_error")
    assert [f.url.rsplit("/", 1)[1] for f in errors] == ["error"]
    [error] = errors
    assert (error.severity, error.kind, error.subject) == ("high", "error", "page")
    assert error.evidence["httpStatus"] == 500
    assert error.crawl_url_id == rows(db, crawl["id"])["error"].id
    assert (error.organization_id, error.mode, error.crawl_id) == (org.id, "owned", run.crawl_id)

    # robots.txt kept ZoiQuestBot out of three addresses: not checked, never passed. The fourth,
    # /redirect-to-private, was requested and answered 302 before its target was found blocked.
    server = results_of(db, run.id)["http.server_error"]
    assert server.not_checked_reasons["blocked_by_robots"] == 3
    assert rows(db, crawl["id"])["redirect-to-private"].http_status == 302
    assert server.state == "issues"
    assert run.summary["findings"]["high"]["errors"] >= 1
    assert run.summary["rulesTotal"] == len(RULES)


def test_findings_on_the_local_test_site_match_its_pages(client, setup, settings, db):
    """Checked against the test site's own HTML: only the home page has a viewport and a canonical;
    its logo has no alt text and no size; /products has two H1s, no lang and an image with alt=""
    (decorative, so not missing) but no size. The site is served over http."""
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])

    def paths(rule_id):
        return sorted("/" + f.url.split("/", 3)[3] for f in findings_of(db, run.id, rule_id))

    assert paths("images.alt_missing") == ["/"]
    assert paths("images.missing_size") == ["/", "/products"]
    assert paths("headings.h1_multiple") == ["/products"]
    assert paths("meta.lang_missing") == ["/products"]
    assert "/" not in paths("meta.viewport_missing") and "/about" in paths("meta.viewport_missing")
    assert "/" not in paths("canonical.missing")
    assert paths("redirect.not_followed") == ["/redirect-to-private", "/to-other-site"]
    assert paths("sitemap.invalid") == ["/sitemaps/broken.xml"]
    [image] = findings_of(db, run.id, "images.alt_missing")
    assert image.evidence["images"]["items"] == [site.origin + "/images/logo.png"]
    [other_host] = findings_of(db, run.id, "sitemap.other_host")
    assert other_host.subject == "resource" and "other.zoiquest.test" in other_host.url
    [http_site] = findings_of(db, run.id, "index.site_http")
    assert http_site.subject == "site"
    results = results_of(db, run.id)
    # An http site: rules about https pages do not apply to any address, read or not.
    for rule_id in ("images.insecure", "canonical.insecure"):
        assert results[rule_id].state == "not_applicable" and results[rule_id].not_checked == 0
    # robots.txt was read and lists the sitemap index.
    assert results["index.robots_unreachable"].state == "passed"
    assert results["sitemap.not_in_robots"].state == "passed"
    # Its "*" group disallows everything, and Googlebot and Bingbot have no group of their own; only
    # ZoiQuestBot does. So the whole site is blocked for search engines, and the home page rule
    # leaves it to that finding.
    [blocked] = findings_of(db, run.id, "index.robots_disallow_all")
    assert blocked.severity == "critical" and blocked.evidence["blocked"] == [
        {"crawler": "Googlebot", "group": "*", "rule": "Disallow: /"},
        {"crawler": "Bingbot", "group": "*", "rule": "Disallow: /"},
        {"crawler": "Other crawlers (*)", "group": "*", "rule": "Disallow: /"},
    ]
    assert results["index.robots_home_blocked"].state == "not_applicable"
    # /missing-page (404) is linked from the home page, and /error (500) from /products.
    broken = {
        f.url.split("/", 3)[3]: f.evidence["linkedFrom"]
        for f in findings_of(db, run.id, "links.broken_internal")
    }
    assert broken == {
        "missing-page": {"items": [site.origin + "/"], "total": 1},
        "error": {"items": [site.origin + "/products"], "total": 1},
    }
    # The sitemap entries, /private/in-sitemap among them, are blocked only by that whole-site rule,
    # so the entry rule leaves them to the finding above instead of repeating it for each entry.
    assert paths("sitemap.entry_blocked") == []
    assert results["sitemap.entry_blocked"].not_applicable_reasons["whole_site_blocked"] >= 2
    assert paths("index.robots_blocked_linked") == []
    assert_counts_add_up(db, run.crawl_id, run.id)


def test_duplicate_titles_are_found_among_the_pages_read(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    stored = db.scalars(select(PageSnapshot).where(PageSnapshot.crawl_id == run.crawl_id))
    snapshots = {s.crawl_url_id: s for s in stored}
    for finding in findings_of(db, run.id, "meta.title_duplicate"):
        members = finding.evidence["pages"]["items"]
        titles = {" ".join(snapshots[m["crawlUrlId"]].title.split()).casefold() for m in members}
        assert len(members) >= 2 and len(titles) == 1
        assert finding.subject == "group" and finding.crawl_url_id is None


def test_a_partial_crawl_never_reports_a_site_wide_rule_as_passed(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, max_pages=3)
    assert crawl["coverage"]["state"] == "partial"
    run = run_of(db, crawl["id"])
    assert run.crawl_coverage == "partial" and run.summary["coverageComplete"] is False
    duplicate = results_of(db, run.id)["meta.title_duplicate"]
    assert duplicate.state in ("incomplete", "issues")
    assert duplicate.not_checked_reasons.get("not_crawled", 0) > 0
    assert "partial (page_limit)" in duplicate.note
    missing = results_of(db, run.id)["meta.title_missing"]
    assert missing.state != "passed" and missing.not_checked_reasons["not_crawled"] > 0
    assert_counts_add_up(db, run.crawl_id, run.id)


def test_a_failing_home_page_is_critical(client, setup, settings, db, shop):
    org, site = setup
    shop.state.pages_fail = True
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    assert run.crawl_coverage == "none"
    # Every page answered 503: the home page is critical, the others high.
    errors = findings_of(db, run.id, "http.server_error")
    [home] = [f for f in errors if f.crawl_url_id == rows(db, crawl["id"])[""].id]
    assert home.severity == "critical" and home.evidence["httpStatus"] == 503
    assert all(f.severity == "high" for f in errors if f is not home)
    # The other critical finding is real: the test site's robots.txt blocks every crawler but
    # ZoiQuestBot ("User-agent: *" with "Disallow: /"), so Googlebot and Bingbot fall back to it.
    critical = {f.rule_id for f in findings_of(db, run.id) if f.severity == "critical"}
    assert critical == {"http.server_error", "index.robots_disallow_all"}
    assert run.summary["findings"]["critical"]["errors"] == 2
    # Nothing was read, so the content rules could check nothing.
    assert results_of(db, run.id)["meta.title_missing"].state in ("not_checked", "not_applicable")


# Running again, refusals and failures


def test_running_again_replaces_the_run(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    first = run_of(db, crawl["id"])
    first_findings = {f.fingerprint for f in findings_of(db, first.id)}
    result = check(crawl["id"])
    assert result.status == "completed" and result.run_id != first.id
    assert db.scalar(select(func.count()).select_from(TechnicalCheckRun)) == 1
    assert db.scalar(select(func.count()).select_from(TechnicalRuleResult)) == len(RULES)
    second = run_of(db, crawl["id"])
    assert {f.fingerprint for f in findings_of(db, second.id)} == first_findings


def test_only_finished_crawls_with_their_pages_are_checked(client, setup, settings, db):
    org, site = setup
    queued = start(client, org, site)
    with pytest.raises(runs.ChecksRefused) as refused:
        check(queued["id"])
    assert refused.value.code == "crawl_not_finished"
    with pytest.raises(runs.ChecksRefused) as refused:
        check(uuid.uuid4())
    assert refused.value.code == "not_found"

    assert crawl_without_checks(settings, queued["id"]) == "completed"
    check(queued["id"])
    kept = run_of(db, queued["id"])
    db.execute(update(Crawl).where(Crawl.id == kept.crawl_id).values(pages_removed_at=datetime.now(UTC)))
    db.commit()
    with pytest.raises(runs.ChecksRefused) as refused:
        check(queued["id"])
    assert refused.value.code == "pages_removed"
    assert run_of(db, queued["id"]).id == kept.id  # the earlier result is kept


def test_a_crawl_being_checked_is_not_checked_twice(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    with _factory()() as holder:
        holder.execute(
            text("SELECT pg_advisory_xact_lock(CAST(:n AS integer), hashtext(:c))"),
            {"n": runs.CHECKS_LOCK_NAMESPACE, "c": crawl["id"]},
        )
        with pytest.raises(runs.ChecksRefused) as refused:
            check(crawl["id"])
        assert refused.value.code == "busy"
        holder.rollback()
    assert check(crawl["id"]).status == "completed"


def broken_rules():
    def explode(context, ev):
        raise RuntimeError("a rule failed")

    definition = RULES["meta.title_missing"].__class__(
        id="test.broken", group="test", title="t", severity="low", site_wide=False,
        why="", detection="", fix="", limits="", evaluate=explode,
    )  # fmt: skip
    return {**RULES, "test.broken": definition}


def test_a_failure_is_recorded_and_never_leaves_part_of_a_run(client, setup, settings, db):
    org, site = setup
    crawl = start(client, org, site)
    crawl_without_checks(settings, crawl["id"])
    assert run_of(db, crawl["id"]) is None
    with _factory()() as session:
        result = runs.run_checks(session, uuid.UUID(crawl["id"]), rules=broken_rules())
    assert result.status == "failed"
    failed = run_of(db, crawl["id"])
    assert failed.status == "failed" and "RuntimeError" in failed.message
    assert results_of(db, failed.id) == {} and findings_of(db, failed.id) == []
    # A failed run of the current rule set is not retried by itself.
    assert uuid.UUID(crawl["id"]) not in runs.pending(db)


def test_a_failed_run_again_keeps_a_good_result(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    good = run_of(db, crawl["id"])
    with _factory()() as session:
        assert runs.run_checks(session, good.crawl_id, rules=broken_rules()).status == "failed"
    kept = run_of(db, crawl["id"])
    assert kept.id == good.id and kept.status == "completed"
    assert len(findings_of(db, kept.id)) == good.summary["findingsTotal"]


def test_a_run_of_an_older_rule_set_is_pending_and_replaced(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    assert runs.pending(db) == []
    db.execute(update(TechnicalCheckRun).where(TechnicalCheckRun.id == run.id).values(ruleset_version="0"))
    db.commit()
    assert runs.pending(db) == [run.crawl_id]
    [result] = runs.run_pending(_factory())
    assert result.status == "completed"
    assert run_of(db, crawl["id"]).ruleset_version == RULESET_VERSION
    assert runs.pending(db) == []


def test_crawls_finished_before_checks_existed_are_checked_when_idle(client, setup, settings, db):
    org, site = setup
    first = start(client, org, site)
    crawl_without_checks(settings, first["id"])
    assert runs.pending(db) == [uuid.UUID(first["id"])]
    from app.worker import check_pending

    assert check_pending(make_runner(settings)) is True
    assert run_of(db, first["id"]).status == "completed"
    assert check_pending(make_runner(settings)) is False


# The command


def test_the_command_checks_a_crawl(client, setup, settings, db, capsys):
    org, site = setup
    crawl = start(client, org, site)
    crawl_without_checks(settings, crawl["id"])
    run_technical_checks(crawl["id"], pending_only=False)
    out = capsys.readouterr().out
    # High errors on the test site: /error (500) and /missing-page (404), each also a broken internal
    # link, and a sitemap that is not XML. Its sitemap entries are blocked for search engines only by
    # robots.txt blocking the whole site ("*" disallows everything; only ZoiQuestBot has a group of its
    # own), which is one critical error, not one high error for each entry.
    assert f"Crawl {crawl['id']}: completed" in out
    assert "critical: 1 errors" in out and "high: 5 errors" in out
    with pytest.raises(SystemExit, match="Give --crawl"):
        run_technical_checks("not-an-id", pending_only=False)
    with pytest.raises(SystemExit, match="Refused: The crawl does not exist"):
        run_technical_checks(str(uuid.uuid4()), pending_only=False)
    run_technical_checks(None, pending_only=True)
    assert "0 crawls checked." in capsys.readouterr().out


# The database's own guards


def test_the_database_keeps_findings_with_their_own_crawl_and_organization(client, setup, settings, db):
    org, site = setup
    first = crawl_and_run(client, org, site, settings)
    run = run_of(db, first["id"])
    # A second organization with its own crawl of its own site.
    from app.models import Organization, User

    outsider = db.scalar(select(User).where(User.email == OUTSIDER))
    other_org = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    other_site = make_authorized_site(db, other_org, outsider, site.origin)
    other_crawl = Crawl(
        organization_id=other_org.id, site_id=other_site.id, requested_by=outsider.id, status="completed",
        host=other_site.host, max_pages=10, max_depth=2, delay_ms=0, page_timeout_seconds=5,
        max_page_bytes=1000,
    )  # fmt: skip
    db.add(other_crawl)
    db.flush()
    other_url = CrawlUrl(
        crawl_id=other_crawl.id, organization_id=other_org.id, url=site.origin + "/", url_hash="0" * 64,
        depth=0, source="seed", status="completed",
    )  # fmt: skip
    db.add(other_url)
    db.commit()

    def add_finding(**overrides):
        values = {
            "run_id": run.id, "organization_id": org.id, "mode": "owned", "crawl_id": run.crawl_id,
            "rule_id": "test", "severity": "low", "kind": "error", "subject": "page",
            "crawl_url_id": rows(db, first["id"])["error"].id, "url": None, "fingerprint": "a" * 64,
            "evidence": {},
        } | overrides  # fmt: skip
        db.execute(insert(TechnicalFinding).values(**values))
        db.commit()

    cases = {
        "an address of another crawl": {"crawl_url_id": other_url.id},
        "another organization": {"organization_id": other_org.id},
        "public mode": {"mode": "public"},
        "another crawl": {"crawl_id": other_crawl.id},
        "a page finding without its page": {"crawl_url_id": None},
        "an unknown severity": {"severity": "major"},
        "an unknown kind": {"kind": "note"},
    }
    for name, overrides in cases.items():
        try:
            add_finding(**overrides)
        except IntegrityError:
            db.rollback()
            continue
        pytest.fail(f"The database accepted a finding with {name}.")


def test_the_database_refuses_counts_that_do_not_add_up(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    good = {
        "run_id": run.id, "organization_id": org.id, "rule_id": "test.rule", "severity": "low",
        "site_wide": False, "state": "passed", "subjects": 3, "passed": 3, "errors": 0, "warnings": 0,
        "not_checked": 0, "not_applicable": 1, "findings": 0, "not_checked_reasons": {},
        "not_applicable_reasons": {},
    }  # fmt: skip
    bad = {
        "subjects that do not add up": {"subjects": 4},
        "passed with something not checked": {"subjects": 4, "not_checked": 1},
        "issues without errors": {"state": "issues"},
        "passed with errors": {"subjects": 4, "errors": 1, "findings": 1},
        "errors without findings": {"state": "issues", "subjects": 4, "errors": 1},
        "not checked with something checked": {"state": "not_checked"},
        "not applicable with subjects": {"state": "not_applicable"},
        "incomplete with everything checked": {"state": "incomplete"},
    }
    for name, overrides in bad.items():
        try:
            db.execute(insert(TechnicalRuleResult).values(**(good | overrides)))
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        pytest.fail(f"The database accepted {name}.")
    # A rule across the whole site may be incomplete with everything it saw checked.
    db.execute(insert(TechnicalRuleResult).values(**(good | {"site_wide": True, "state": "incomplete"})))
    db.commit()


def test_findings_go_with_their_crawl(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    assert findings_of(db, run.id)
    db.delete(db.get(Crawl, run.crawl_id))
    db.commit()
    assert db.scalar(select(func.count()).select_from(TechnicalCheckRun)) == 0
    assert db.scalar(select(func.count()).select_from(TechnicalRuleResult)) == 0
    assert db.scalar(select(func.count()).select_from(TechnicalFinding)) == 0


def test_each_organization_gets_only_its_own_results(client, setup, settings, db, other_origin):
    org, site = setup
    from app.models import Organization, User

    outsider = db.scalar(select(User).where(User.email == OUTSIDER))
    other_org = db.scalar(select(Organization).where(Organization.name == "Another test organization"))
    other_site = make_authorized_site(db, other_org, outsider, other_origin)
    response = client.post(
        f"/v1/orgs/{other_org.id}/sites/{other_site.id}/crawls",
        json={},
        headers={"X-ZoiQuest-Test-User": OUTSIDER},
    )
    assert response.status_code == 202, response.text
    crawl_and_run(client, org, site, settings)
    assert run_once(make_runner(settings))  # the other organization's crawl, then its checks

    checked = list(db.scalars(select(TechnicalCheckRun)))
    assert {r.organization_id for r in checked} == {org.id, other_org.id}
    for run in checked:
        own_addresses = set(db.scalars(select(CrawlUrl.id).where(CrawlUrl.crawl_id == run.crawl_id)))
        for finding in findings_of(db, run.id):
            assert finding.organization_id == run.organization_id
            assert finding.crawl_id == run.crawl_id
            assert finding.crawl_url_id is None or finding.crawl_url_id in own_addresses
            for member in (finding.evidence.get("pages") or {}).get("items", []):
                assert member["crawlUrlId"] in own_addresses
        for result in results_of(db, run.id).values():
            assert result.organization_id == run.organization_id


# A failed re-check keeps the last successful result


def _older(db, run_id) -> None:
    """Makes the run look as if the previous rule set produced it."""
    db.execute(update(TechnicalCheckRun).where(TechnicalCheckRun.id == run_id).values(ruleset_version="2"))
    db.commit()


def test_a_failed_recheck_with_a_new_rule_set_keeps_the_last_successful_result(client, setup, settings, db):
    from app.models import AuditEvent
    from tests.test_checks_api import base, get, post

    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    good = run_of(db, crawl["id"])
    _older(db, good.id)
    findings = {f.fingerprint for f in findings_of(db, good.id)}
    results = {r.rule_id: r.state for r in results_of(db, good.id).values()}
    assert runs.pending(db) == [good.crawl_id]

    with _factory()() as session:
        result = runs.run_checks(session, good.crawl_id, rules=broken_rules())
    assert result.status == "failed" and result.run_id == good.id
    kept = run_of(db, crawl["id"])
    # The same run, its findings and rule results, unchanged; the failure is noted beside them.
    assert (kept.id, kept.status, kept.ruleset_version) == (good.id, "completed", "2")
    assert {f.fingerprint for f in findings_of(db, kept.id)} == findings
    assert {r.rule_id: r.state for r in results_of(db, kept.id).values()} == results
    assert kept.recheck_failed_ruleset == RULESET_VERSION and kept.recheck_failed_at is not None
    assert "RuntimeError" in kept.recheck_failed_message
    assert db.scalar(select(func.count()).select_from(TechnicalCheckRun)) == 1
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "checks.recheck_failed"))
    assert event.detail["runId"] == good.id and event.detail["rulesetVersion"] == RULESET_VERSION
    # No automatic retry loop with this rule set.
    assert runs.pending(db) == []
    assert runs.run_pending(_factory()) == []

    body = get(client, f"{base(org)}/crawls/{crawl['id']}/checks").json()
    assert body["state"] == "outdated" and body["run"]["id"] == good.id
    assert body["run"]["recheckFailed"]["rulesetVersion"] == RULESET_VERSION
    assert len(body["rules"]) == len(results)
    listed = get(client, f"{base(org)}/crawls/{crawl['id']}/checks/findings").json()
    assert listed["runId"] == good.id and listed["total"] == len(findings)

    # An admin runs it again; a completed check replaces the run, and the note goes with it.
    body = post(client, f"{base(org)}/crawls/{crawl['id']}/checks/run").json()
    assert body["state"] == "completed" and body["run"]["recheckFailed"] is None
    current = run_of(db, crawl["id"])
    assert current.ruleset_version == RULESET_VERSION and current.recheck_failed_at is None


def test_the_database_keeps_a_failure_note_whole_and_on_completed_runs_only(client, setup, settings, db):
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    run = run_of(db, crawl["id"])
    now = datetime.now(UTC)
    cases = {
        "a time without the rule set": {"recheck_failed_at": now, "recheck_failed_message": "m"},
        "a rule set without the time": {"recheck_failed_ruleset": "3"},
        "a note on a failed run": {
            "status": "failed", "recheck_failed_at": now, "recheck_failed_ruleset": "3",
            "recheck_failed_message": "m",
        },
    }  # fmt: skip
    for name, values in cases.items():
        try:
            db.execute(update(TechnicalCheckRun).where(TechnicalCheckRun.id == run.id).values(**values))
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        pytest.fail(f"The database accepted {name}.")
