"""Every rule's outcomes on fixed crawls of the local test website, compared with a baseline file
recorded before a rule set change. A change of rule set may alter only what it declares: any other
difference in a rule's state, its per-subject outcomes or its findings fails.

Set ZQ_WRITE_RULESET_BASELINE=1 to write the baseline from the code as it is (done once, before the
change it guards)."""

import json
import os
import uuid
from pathlib import Path

import pytest

from app.checks.context import PAGE_NOT_READ, load
from app.checks.engine import RULESET_VERSION, evaluate
from app.db.session import _factory
from app.models import Crawl
from tests.conftest import OTHER, SHOP
from tests.test_crawls import client, crawl_and_run, setup

__all__ = ["client", "setup"]

BASELINE = Path(__file__).parent / "fixtures" / "ruleset_baseline_v2.json"
WRITE = os.environ.get("ZQ_WRITE_RULESET_BASELINE") == "1"
VOLATILE = {"crawlUrlId", "fetchedAt", "elapsedMs"}

# name -> (site state, crawl limits). "partial" was recorded again when the crawl began reading the
# pages that links reach before addresses known only from a sitemap: its three pages changed, not its
# rules (with the earlier order, every scenario still matched the original baseline).
SCENARIOS = {
    "normal": ({}, {}),
    "partial": ({}, {"maxPages": 3}),
    "pages_fail": ({"pages_fail": True}, {}),
    "robots_search_engines": ({"robots_mode": "search_engines"}, {}),
    "robots_missing": ({"robots_mode": "missing"}, {}),
    "sitemap_missing": ({"sitemap_mode": "missing"}, {}),
    "records": ({"home_mode": "records", "sitemap_mode": "records"}, {}),
    "corrections": ({"home_mode": "corrections"}, {}),
    "signals": ({"home_mode": "signals"}, {}),
    "storage": ({"home_mode": "storage"}, {}),
}

# What the rule set change after the baseline is allowed to alter, each checked by its own
# expectation below: an intentional noindex is low instead of medium (the home page stays
# critical); the conflict rule no longer reports a noindex page for being in a sitemap (the sitemap
# rule reports it); and the sitemap-only rule is new.
CHANGED_RULES: frozenset[str] = frozenset(
    {
        "index.noindex",
        "index.noindex_conflict",
        "links.sitemap_only",
        # Rule set 5: addresses blocked only by rules that block the whole site are left to
        # index.robots_disallow_all, which reports the block once.
        "index.robots_blocked_linked",
        "sitemap.entry_blocked",
        # Rule set 9: words are counted as word processors count them, so a word of several parts (a
        # web address, a hyphenated word) counts once.
        "content.thin",
    }
)
# Rules added by later rule sets. Adding them may not change any other rule's outcomes, which the
# comparison below still checks.
ADDED_RULES: frozenset[str] = frozenset(
    {
        "links.deep_page",
        "links.nofollow_internal",
        "content.thin",
        "content.near_duplicate",
        "content.readability",
        # Rule set 6: what rendering with JavaScript shows, and the link and image checks made after
        # the crawl. With rendering and the checks off, as here, each is not checked or not applicable.
        "javascript.content_after_rendering",
        "javascript.links_after_rendering",
        "javascript.indexing_tags_changed",
        "javascript.metadata_changed",
        "javascript.redirect",
        "javascript.scripts_blocked_by_robots",
        "links.broken_external",
        "images.broken",
        "images.large_file",
        # Rule set 10: a site with no structured data on any page read, nor on any page rendered.
        "schema.none",
    }
)


def _expected_change(rule_id: str, before: dict, got: dict) -> None:
    if rule_id == "content.thin":
        # The same outcomes here; a page's count can only fall, and nothing else in a finding changes.
        assert got["outcomes"] == before["outcomes"]
        assert got["state"] == before["state"]
        assert len(got["findings"]) == len(before["findings"])
        for was, now in zip(before["findings"], got["findings"], strict=True):
            assert was[:4] == now[:4]
            old, new = json.loads(was[4]), json.loads(now[4])
            assert new["mainTextWords"] <= old["mainTextWords"]
            assert {**old, "mainTextWords": None} == {**new, "mainTextWords": None}
    elif rule_id == "index.noindex":
        assert got["outcomes"] == before["outcomes"]
        assert got["state"] == before["state"]
        lowered = sorted(
            [subject, key, kind, "low" if severity == "medium" else severity, evidence]
            for subject, key, kind, severity, evidence in before["findings"]
        )
        assert got["findings"] == lowered
    elif rule_id == "index.noindex_conflict":
        # Only findings can go: what it still reports it reported before, and a subject it no
        # longer reports now passes.
        kept = [f for f in got["findings"] if f in before["findings"]]
        assert kept == got["findings"]
        was = {(s, k): (o, r) for s, k, o, r in before["outcomes"]}
        now = {(s, k): (o, r) for s, k, o, r in got["outcomes"]}
        assert was.keys() == now.keys()
        for subject, outcome in now.items():
            if outcome != was[subject]:
                assert (was[subject][0], outcome) == ("reported", ("passed", None)), subject
    elif rule_id in ("index.robots_blocked_linked", "sitemap.entry_blocked"):
        # Only findings can go, each blocked only by whole-site rules, and their subjects are now
        # left out for that reason. Everything else is as before.
        kept = [f for f in got["findings"] if f in before["findings"]]
        assert kept == got["findings"]
        for finding in before["findings"]:
            if finding not in got["findings"]:
                blocked = json.loads(finding[4])["blocked"]
                assert all(b["rule"].removeprefix("Disallow: ").rstrip("*") in ("", "/") for b in blocked)
        was = {(s, k): (o, r) for s, k, o, r in before["outcomes"]}
        now = {(s, k): (o, r) for s, k, o, r in got["outcomes"]}
        assert was.keys() == now.keys()
        left_out = ("not_applicable", "whole_site_blocked")
        for subject, outcome in now.items():
            if outcome != was[subject]:
                assert (was[subject][0], outcome) == ("reported", left_out), subject


def _newly_incomplete(before: dict, got: dict) -> bool:
    """Rule set 10: a rule that found nothing to judge on the pages it read, while the only subjects
    left were not read, is incomplete instead of not checked. Only the state may change for that;
    the comparison after it still requires the same outcomes and findings."""
    kinds = {outcome for _subject, _key, outcome, _reason in got["outcomes"]}
    skipped = [reason for _subject, _key, outcome, reason in got["outcomes"] if outcome == "not_checked"]
    unread = all(reason in PAGE_NOT_READ for reason in skipped)
    return (
        (before["state"], got["state"]) == ("not_checked", "incomplete")
        and "not_applicable" in kinds
        and kinds <= {"not_applicable", "not_checked"}
        and unread
    )


def _plain(value):
    """Evidence without values that differ in every crawl, with the test sites' origins named."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in sorted(value.items()) if k not in VOLATILE}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, str):
        value = value.replace(SHOP.state.origin, "{origin}").replace(OTHER.state.origin, "{other}")
        # Other forms of the sites' addresses (www, https) carry the same random ports.
        return value.replace(f":{SHOP.port}", ":{port}").replace(f":{OTHER.port}", ":{other_port}")
    return value


def snapshot(crawl_id) -> dict:
    with _factory()() as session:
        crawl = session.get(Crawl, uuid.UUID(str(crawl_id)))
        context = load(session, crawl)
        evaluations = evaluate(context)
        rules = {}
        for ev in evaluations:
            rules[ev.rule.id] = {
                "state": ev.state(context.coverage_complete),
                "outcomes": sorted(
                    [subject, _plain(key), outcome, reason]
                    for (subject, key), (outcome, reason) in ev.outcomes.items()
                ),
                "findings": sorted(
                    [
                        f.subject,
                        _plain(f.key),
                        f.kind,
                        f.severity,
                        json.dumps(_plain(f.evidence), sort_keys=True),
                    ]
                    for f in ev.findings
                ),
            }
        return {
            "crawl": {
                "endReason": crawl.end_reason,
                "coverage": crawl.coverage,
                "reason": crawl.coverage_reason,
            },
            "rules": rules,
        }


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_rules_change_only_where_the_rule_set_says(name, client, setup, settings, db, shop):
    org, site = setup
    state, limits = SCENARIOS[name]
    for key, value in state.items():
        setattr(shop.state, key, value)
    crawl = crawl_and_run(client, org, site, settings, **limits)
    got = snapshot(crawl["id"])
    stored = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    if WRITE:
        stored.setdefault("rulesetVersion", RULESET_VERSION)
        stored.setdefault("scenarios", {})[name] = got
        BASELINE.write_text(json.dumps(stored, indent=1, sort_keys=True), encoding="utf-8")
        return
    want = stored["scenarios"][name]
    assert got["crawl"] == want["crawl"], name
    for rule_id, before in want["rules"].items():
        now = got["rules"][rule_id]
        if _newly_incomplete(before, now):
            now = {**now, "state": before["state"]}
        if rule_id in CHANGED_RULES:
            _expected_change(rule_id, before, now)
            continue
        assert now == before, f"{name}: {rule_id} changed"
    assert set(got["rules"]) - set(want["rules"]) <= CHANGED_RULES | ADDED_RULES, name
