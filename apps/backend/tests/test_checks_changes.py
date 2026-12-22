"""Findings across two crawls, on synthetic crawl data built in memory (no database, no network):
new, persisting and changed findings, and why a finding of the previous crawl is gone.

The previous crawl is judged by the current rules, as a run does; the database side (which crawl is
compared, storage, organizations) is tested in test_checks_changes_runs.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import app.checks.rules  # noqa: F401 - registers the rules
from app.checks import changes
from app.checks.engine import RULES, evaluate, fingerprint
from tests.test_checks_engine import ORIGIN
from tests.test_checks_rules import DE, DE_TITLE, HOME_TITLE, Site

BEFORE = uuid.UUID("00000000-0000-4000-8000-00000000000a")
AFTER = uuid.UUID("00000000-0000-4000-8000-00000000000b")
FIRST = uuid.UUID("00000000-0000-4000-8000-000000000001")
BEFORE_AT = datetime(2026, 12, 1, tzinfo=UTC)
AFTER_AT = datetime(2026, 12, 8, tzinfo=UTC)
FIRST_AT = datetime(2026, 11, 1, tzinfo=UTC)


def compared(before: Site, after: Site, stored=None):
    previous = changes.evaluated(BEFORE, BEFORE_AT, evaluate(before.context()), stored or {})
    context = after.context()
    evaluations = evaluate(context)
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    return changes.compare(crawl, context, evaluations, previous), evaluations


def findings(evaluations, rule_id):
    return next(ev for ev in evaluations if ev.rule.id == rule_id).findings


def page_fp(rule_id, path):
    return fingerprint(rule_id, "page", ORIGIN + path)


def gone(comparison, rule_id):
    return {
        (r.earlier.url, r.state, r.reason) for r in comparison.resolutions if r.earlier.rule_id == rule_id
    }


def no_title(site, path="/de/"):
    site.set_page(path, title=None, title_count=0)
    return site


def drop(site, path):
    address = site.find(path)
    site.addresses.remove(address)
    site.pages.pop(address.id, None)
    return site


# The same site twice


def test_an_unchanged_site_has_only_persisting_findings():
    before, after = no_title(Site()), no_title(Site())
    comparison, evaluations = compared(before, after)
    assert comparison.changes, "the site has findings to compare"
    assert {c.change for c in comparison.changes.values()} == {"persisting"}
    assert comparison.resolutions == []
    # Not reported before this pair, so the previous crawl is the first known to report it.
    change = comparison.changes[page_fp("meta.title_missing", "/de/")]
    assert (change.first_seen_crawl_id, change.first_seen_at) == (BEFORE, BEFORE_AT)
    assert change.previous_outcome is None and change.detail is None
    summary = comparison.summary()
    assert summary["findings"]["new"] == 0 and summary["findings"]["changed"] == 0
    assert sum(summary["gone"].values()) == 0 and summary["evidenceCompared"] is True


def test_the_first_crawl_known_to_report_a_finding_is_carried_forward():
    before, after = no_title(Site()), no_title(Site())
    fp = page_fp("meta.title_missing", "/de/")
    stored = {fp: _earlier("meta.title_missing", fp, first_seen=(FIRST, FIRST_AT))}
    comparison, _ = compared(before, after, stored)
    change = comparison.changes[fp]
    assert (change.change, change.first_seen_crawl_id, change.first_seen_at) == (
        "persisting",
        FIRST,
        FIRST_AT,
    )
    # Even when the first crawl was since deleted (its id is gone), its date stays.
    stored = {fp: _earlier("meta.title_missing", fp, first_seen=(None, FIRST_AT))}
    comparison, _ = compared(no_title(Site()), no_title(Site()), stored)
    assert (comparison.changes[fp].first_seen_crawl_id, comparison.changes[fp].first_seen_at) == (
        None,
        FIRST_AT,
    )


# New findings say what their subject was before


def test_a_new_finding_on_a_page_that_passed_before():
    comparison, _ = compared(Site(), no_title(Site()))
    change = comparison.changes[page_fp("meta.title_missing", "/de/")]
    assert (change.change, change.previous_outcome) == ("new", "passed")
    assert (change.first_seen_crawl_id, change.first_seen_at) == (AFTER, AFTER_AT)
    assert comparison.summary()["findings"]["new"] >= 1


def test_a_new_finding_on_a_page_the_previous_crawl_did_not_have():
    after = Site()
    after.good_page("/fr/", "Thé vert des collines", "Thé vert en vrac, cueilli à la main.", "fr")
    no_title(after, "/fr/")
    comparison, _ = compared(Site(), after)
    change = comparison.changes[page_fp("meta.title_missing", "/fr/")]
    assert (change.change, change.previous_outcome) == ("new", "not_seen")


def test_a_new_finding_on_a_page_that_could_not_be_checked_before():
    before = drop(Site(), "/de/")
    before.address("/de/", "failed", "timeout", http=None)
    comparison, _ = compared(before, no_title(Site()))
    change = comparison.changes[page_fp("meta.title_missing", "/de/")]
    assert change.change == "new" and change.previous_outcome == "not_checked"


def test_a_new_group_says_what_its_pages_were():
    after = Site()
    after.set_page("/de/", title=HOME_TITLE)
    comparison, evaluations = compared(Site(), after)
    [group] = findings(evaluations, "meta.title_duplicate")
    assert set(group.members) == {ORIGIN + "/", DE}
    change = comparison.changes[group.fingerprint]
    assert (change.change, change.previous_outcome) == ("new", "passed")


# Persisting findings that changed


def test_a_finding_whose_evidence_changed():
    before, after = Site(), Site()
    before.set_page("/de/", title="Tee")
    after.set_page("/de/", title="Grün")
    comparison, _ = compared(before, after)
    change = comparison.changes[page_fp("meta.title_length", "/de/")]
    assert change.change == "changed"
    assert set(change.detail) == {"evidence"}
    assert "Tee" in str(change.detail["evidence"]["from"])
    assert (change.first_seen_crawl_id, change.first_seen_at) == (BEFORE, BEFORE_AT)


def test_a_finding_whose_severity_changed():
    """The home page's severity is higher: a finding of the rule that moves onto the home page is
    another subject (a new finding), so severity is checked against a stored finding instead."""
    before, after = no_title(Site()), no_title(Site())
    fp = page_fp("meta.title_missing", "/de/")
    previous = changes.evaluated(BEFORE, BEFORE_AT, evaluate(before.context()), {})
    previous.findings[fp].severity = "low"
    previous.findings[fp].kind = "warning"
    context = after.context()
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    comparison = changes.compare(crawl, context, evaluate(context), previous)
    change = comparison.changes[fp]
    assert change.change == "changed"
    assert change.detail["severity"]["from"] == "low" and change.detail["kind"] == {
        "from": "warning",
        "to": "error",
    }
    assert "evidence" not in change.detail


def test_values_that_differ_in_every_crawl_are_not_a_change():
    a = {"pages": {"items": [{"url": "a", "crawlUrlId": 1}, {"url": "b", "crawlUrlId": 2}], "total": 2},
         "fetchedAt": "2026-12-01", "elapsedMs": 900}  # fmt: skip
    b = {"pages": {"items": [{"url": "b", "crawlUrlId": 7}, {"url": "a", "crawlUrlId": 8}], "total": 2},
         "fetchedAt": "2026-12-08", "elapsedMs": 400}  # fmt: skip
    assert changes.comparable(a) == changes.comparable(b)
    b["pages"]["items"].append({"url": "c", "crawlUrlId": 9})
    assert changes.comparable(a) != changes.comparable(b)


def test_a_group_whose_pages_changed_is_changed():
    before, after = Site(), Site()
    before.set_page("/de/", title=HOME_TITLE)
    after.set_page("/de/", title=HOME_TITLE)
    after.good_page("/fr/", HOME_TITLE, "Thé vert en vrac, cueilli à la main.", "fr")
    comparison, evaluations = compared(before, after)
    [group] = findings(evaluations, "meta.title_duplicate")
    assert comparison.changes[group.fingerprint].change == "changed"


# Findings that are gone, and why


def test_a_fixed_page_is_resolved():
    comparison, _ = compared(no_title(Site()), Site())
    assert gone(comparison, "meta.title_missing") == {(DE, "resolved", None)}
    [resolution] = [r for r in comparison.resolutions if r.earlier.rule_id == "meta.title_missing"]
    assert resolution.earlier.severity == "high" and resolution.earlier.kind == "error"
    assert comparison.summary()["gone"]["resolved"] >= 1


def test_a_page_not_in_this_crawl_is_not_rechecked():
    comparison, _ = compared(no_title(Site()), drop(Site(), "/de/"))
    assert gone(comparison, "meta.title_missing") == {(DE, "not_rechecked", "not_in_crawl")}


def test_a_page_that_could_not_be_read_is_not_rechecked():
    after = drop(Site(), "/de/")
    after.address("/de/", "failed", "timeout", http=None)
    comparison, _ = compared(no_title(Site()), after)
    [(url, state, reason)] = gone(comparison, "meta.title_missing")
    assert (url, state) == (DE, "not_rechecked") and reason


def test_a_page_the_rule_no_longer_applies_to():
    """The page now redirects: a rule about a page's title does not apply to a redirect."""
    after = drop(Site(), "/de/")
    after.redirect("/de/", 301, ORIGIN + "/")
    comparison, _ = compared(no_title(Site()), after)
    [(url, state, reason)] = gone(comparison, "meta.title_missing")
    assert (url, state) == (DE, "no_longer_applies") and reason


def test_a_resolved_group_and_a_superseded_group():
    before = Site()
    before.set_page("/de/", title=HOME_TITLE)
    comparison, _ = compared(before, Site())
    assert {s for _, s, _ in gone(comparison, "meta.title_duplicate")} == {"resolved"}
    # Both pages now share another title: the old group is replaced by a new one.
    after = Site()
    after.set_page("/", title=DE_TITLE)
    comparison, evaluations = compared(before, after)
    assert {(s, r) for _, s, r in gone(comparison, "meta.title_duplicate")} == {
        ("superseded", "part_of_another_finding")
    }
    [group] = findings(evaluations, "meta.title_duplicate")
    assert comparison.changes[group.fingerprint].previous_outcome == "reported"


def test_a_group_with_a_page_not_checked_again_is_not_rechecked():
    before = Site()
    before.set_page("/de/", title=HOME_TITLE)
    comparison, _ = compared(before, drop(Site(), "/de/"))
    assert {(s, r) for _, s, r in gone(comparison, "meta.title_duplicate")} == {
        ("not_rechecked", "not_in_crawl")
    }


def test_a_rule_across_the_site_is_not_resolved_on_a_partial_crawl():
    """A noindex page that other pages name; then it no longer says noindex. On a partial crawl a
    single page's finding of a rule across the whole site is not taken as resolved: the rule
    compared only the pages the crawl read."""
    before = Site()
    before.set_page("/de/", signals={"robots_meta": {"robots": ["noindex"]}})
    assert findings(evaluate(before.context()), "index.noindex_conflict")
    comparison, _ = compared(before, Site("partial", "page_limit"))
    assert gone(comparison, "index.noindex_conflict") == {(DE, "not_rechecked", "coverage_incomplete")}
    comparison, _ = compared(before, Site())
    assert gone(comparison, "index.noindex_conflict") == {(DE, "resolved", None)}


# When only the previous crawl's stored findings are left


def _earlier(rule_id, fp, *, subject="page", url=DE, evidence=None, members=None, first_seen=(None, None)):
    return changes.Earlier(
        rule_id=rule_id, severity="high", kind="error", subject=subject, url=url, fingerprint=fp,
        evidence=evidence or {}, members=members, first_seen_crawl_id=first_seen[0],
        first_seen_at=first_seen[1],
    )  # fmt: skip


def stored_only(findings_by_fp, *, comparable=True):
    previous = changes.Previous(BEFORE, BEFORE_AT, "stored_findings", findings=findings_by_fp)
    previous.evidence_comparable = comparable
    return previous


def test_with_stored_findings_only_a_new_findings_past_is_unknown():
    context = no_title(Site()).context()
    evaluations = evaluate(context)
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    comparison = changes.compare(crawl, context, evaluations, stored_only({}))
    change = comparison.changes[page_fp("meta.title_missing", "/de/")]
    assert (change.change, change.previous_outcome) == ("new", "unknown")


def test_with_stored_findings_of_older_rules_evidence_is_not_compared():
    context = no_title(Site()).context()
    fp = page_fp("meta.title_missing", "/de/")
    earlier = {fp: _earlier("meta.title_missing", fp, evidence={"shape": "older"})}
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    comparison = changes.compare(crawl, context, evaluate(context), stored_only(earlier, comparable=False))
    assert comparison.changes[fp].change == "persisting"
    assert comparison.summary()["evidenceCompared"] is False
    comparison = changes.compare(crawl, context, evaluate(context), stored_only(earlier))
    assert comparison.changes[fp].change == "changed"


def test_with_stored_findings_gone_findings_are_judged_by_this_crawl():
    context = Site().context()
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    title_fp = page_fp("meta.title_missing", "/de/")
    group_fp = fingerprint("meta.title_duplicate", "group", "title:whatever")
    partial_fp = fingerprint("meta.title_duplicate", "group", "title:partial")
    retired_fp = fingerprint("retired.rule", "site", "site")
    earlier = {
        title_fp: _earlier("meta.title_missing", title_fp),
        group_fp: _earlier("meta.title_duplicate", group_fp, subject="group", members=(ORIGIN + "/", DE)),
        partial_fp: _earlier("meta.title_duplicate", partial_fp, subject="group", members=None),
        retired_fp: _earlier("retired.rule", retired_fp, subject="site", url=None),
    }
    comparison = changes.compare(crawl, context, evaluate(context), stored_only(earlier))
    states = {r.earlier.fingerprint: (r.state, r.reason) for r in comparison.resolutions}
    assert states == {
        title_fp: ("resolved", None),
        group_fp: ("resolved", None),
        partial_fp: ("not_rechecked", "members_unknown"),
        retired_fp: ("not_rechecked", "rule_not_in_ruleset"),
    }


def test_stored_group_members_are_taken_only_when_all_are_listed():
    full = {"pages": {"items": [{"url": "a", "crawlUrlId": 1}, {"url": "b", "crawlUrlId": 2}], "total": 2}}
    short = {"pages": {"items": [{"url": "a", "crawlUrlId": 1}], "total": 60}}
    assert changes._members_from_evidence(full) == ("a", "b")
    assert changes._members_from_evidence(short) is None
    assert changes._members_from_evidence({}) is None


def test_nothing_is_compared_without_a_previous_crawl():
    context = no_title(Site()).context()
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    for previous in (None, changes.Previous(BEFORE, BEFORE_AT, "unavailable")):
        comparison = changes.compare(crawl, context, evaluate(context), previous)
        assert comparison.changes == {} and comparison.resolutions == []
        assert comparison.summary() is None


def test_every_finding_is_classified_once():
    before = no_title(Site())
    after = Site()
    after.set_page("/de/", title=HOME_TITLE)
    comparison, evaluations = compared(before, after)
    reported = {f.fingerprint for ev in evaluations for f in ev.findings}
    assert set(comparison.changes) == reported
    assert not reported & {r.earlier.fingerprint for r in comparison.resolutions}


def test_a_run_of_some_rules_says_nothing_about_the_others():
    before = no_title(Site())
    before.set_page("/de/", title=None, title_count=0, language=None)
    previous = changes.evaluated(BEFORE, BEFORE_AT, evaluate(before.context()), {})
    context = Site().context()
    crawl = SimpleNamespace(id=AFTER, started_at=AFTER_AT, created_at=AFTER_AT)
    only = {"meta.title_missing": RULES["meta.title_missing"]}
    comparison = changes.compare(crawl, context, evaluate(context, only), previous)
    assert {r.earlier.rule_id for r in comparison.resolutions} == {"meta.title_missing"}
