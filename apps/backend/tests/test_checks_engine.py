"""The technical checks engine and its first rules, on crawl data built in memory (no database).

Every address of the crawl is either a subject of a rule (passed, error, warning or not checked)
or not applicable, and the counts always add up.
"""

import time
import uuid
from datetime import UTC, datetime

import pytest

import app.checks.rules  # noqa: F401 - registers the rules
from app.checks.context import Address, CrawlContext, Page
from app.checks.engine import (
    EVIDENCE_MAX_CHARS,
    RULES,
    Evaluation,
    Finding,
    cap_evidence,
    evaluate,
    fingerprint,
    note_for,
    rule,
    sample,
)

ORIGIN = "https://shop.example"
FETCHED = datetime(2026, 12, 21, tzinfo=UTC)


class Crawl:
    """Builds a crawl's addresses and pages."""

    def __init__(self, coverage: str = "complete", coverage_reason: str | None = None) -> None:
        self.addresses: list[Address] = []
        self.pages: dict[int, Page] = {}
        self.coverage, self.coverage_reason = coverage, coverage_reason
        self.pages_removed = False

    def address(self, path, status="completed", reason=None, http=200, source="link") -> Address:
        address = Address(
            id=len(self.addresses) + 1,
            url=ORIGIN + path,
            status=status,
            reason=reason,
            http_status=http,
            source=source,
            fetched_at=FETCHED if http is not None else None,
            message=None,
        )
        self.addresses.append(address)
        return address

    def page(
        self,
        path,
        title="A page",
        *,
        title_count=None,
        http=200,
        canonical=None,
        robots_meta=None,
        x_robots_tag=None,
        javascript="unlikely",
        extraction="ok",
        source="link",
    ) -> Address:
        address = self.address(path, http=http, source=source)
        self.pages[address.id] = Page(
            snapshot_id=address.id,
            crawl_url_id=address.id,
            http_status=http,
            extraction=extraction,
            extractor_version="2",
            title=title,
            title_count=(1 if title is not None else 0) if title_count is None else title_count,
            canonical=canonical,
            signals={
                "robots_meta": robots_meta or {},
                "x_robots_tag": x_robots_tag,
                "javascript": {"dependence": javascript},
            },
        )
        return address

    def context(self) -> CrawlContext:
        return CrawlContext(
            crawl_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            mode="owned",
            site_id=uuid.uuid4(),
            coverage=self.coverage,
            coverage_reason=self.coverage_reason,
            pages_removed=self.pages_removed,
            addresses=self.addresses,
            pages=self.pages,
        )


def run_rule(rule_id: str, crawl: Crawl) -> Evaluation:
    [evaluation] = evaluate(crawl.context(), {rule_id: RULES[rule_id]})
    assert evaluation.subjects == (
        evaluation.passed + evaluation.errors + evaluation.warnings + evaluation.not_checked
    )
    if evaluation.rule.counts == "addresses":
        assert evaluation.subjects + evaluation.not_applicable == len(crawl.addresses)
    elif evaluation.rule.counts == "site":
        assert evaluation.subjects + evaluation.not_applicable == 1
    assert sum(evaluation.not_checked_reasons.values()) == evaluation.not_checked
    assert sum(evaluation.not_applicable_reasons.values()) == evaluation.not_applicable
    return evaluation


def every_kind_of_address(crawl: Crawl) -> None:
    """One address for each way a crawl can leave it, other than a page that was read."""
    crawl.address("/moved", "completed", "redirect", http=301)
    crawl.address("/missing", "failed", "http_error", http=404)
    crawl.address("/loop", "failed", "redirect_loop", http=302)
    crawl.address("/slow", "failed", "timeout", http=None)
    crawl.address("/broken-html", "failed", "extraction_failed", http=200)
    crawl.address("/unsaved", "failed", "storage_failed", http=200)
    crawl.address("/private", "skipped", "robots", http=None)
    crawl.address("/late", "skipped", "page_limit", http=None)
    crawl.address("/deep", "skipped", "depth_limit", http=None)
    crawl.address("/stopped", "skipped", "cancelled", http=None)
    crawl.address("/variant", "skipped", "site_variant", http=None)
    crawl.address("/file.pdf", "skipped", "not_html", http=200)


# How addresses are classified


def test_each_kind_of_address_is_classified_once():
    crawl = Crawl()
    every_kind_of_address(crawl)
    crawl.page("/read")
    context = crawl.context()
    found = {a.url.removeprefix(ORIGIN): context.classify(a) for a in context.addresses}
    assert {path: (c.kind, c.reason) for path, c in found.items()} == {
        "/moved": ("not_applicable", "redirect"),
        "/missing": ("not_applicable", "http_error"),
        "/loop": ("not_applicable", "redirect"),
        "/slow": ("not_checked", "fetch_failed"),
        "/broken-html": ("not_checked", "extraction_failed"),
        "/unsaved": ("not_checked", "not_stored"),
        "/private": ("not_checked", "blocked_by_robots"),
        "/late": ("not_checked", "not_crawled"),
        "/deep": ("not_checked", "not_crawled"),
        "/stopped": ("not_checked", "not_crawled"),
        "/variant": ("not_applicable", "excluded"),
        "/file.pdf": ("not_applicable", "not_html"),
        "/read": ("page", None),
    }


def test_a_page_without_its_stored_facts_is_not_checked():
    crawl = Crawl()
    crawl.address("/read")  # completed, but no stored page
    context = crawl.context()
    assert context.classify(context.addresses[0]).reason == "not_stored"
    crawl.pages_removed = True
    context = crawl.context()
    assert context.classify(context.addresses[0]).reason == "pages_removed"


def test_canonical_comparison_uses_the_crawler_normal_form():
    crawl = Crawl()
    page = crawl.page("/tea")
    context = crawl.context()
    facts = context.pages[page.id]

    def elsewhere(canonical):
        return context.canonical_elsewhere(page, Page(**{**facts.__dict__, "canonical": canonical}))

    assert not elsewhere(None)
    assert not elsewhere(ORIGIN + "/tea")
    assert not elsewhere("https://SHOP.example:443/tea#reviews")  # case, default port and fragment
    assert elsewhere(ORIGIN + "/tea?page=2")
    assert elsewhere("https://other.example/tea")
    assert not elsewhere("javascript:void(0)")  # unreadable: ignored, as search engines ignore it


# Counting and state


def test_state_follows_the_counts():
    definition = RULES["meta.title_missing"]
    site_wide = RULES["meta.title_duplicate"]

    def state(passed=0, errors=0, not_checked=0, definition=definition, complete=True):
        ev = Evaluation(definition)
        ev.pass_(passed) if passed else None
        for i in range(errors):
            ev.error(Finding("", "site", f"k{i}", {}))
        if not_checked:
            ev.skip("not_crawled", not_checked)
        return ev.state(complete)

    assert state(passed=3) == "passed"
    assert state(passed=3, errors=1) == "issues"
    assert state(passed=3, not_checked=1) == "incomplete"
    assert state(not_checked=2) == "not_checked"
    assert state() == "not_applicable"
    # A rule across the whole site is never "passed" when the crawl did not reach everything.
    assert state(passed=3, definition=site_wide, complete=False) == "incomplete"
    assert state(passed=3, definition=site_wide, complete=True) == "passed"
    assert state(passed=3, definition=definition, complete=False) == "passed"


def test_a_rule_that_looked_at_pages_is_incomplete_not_unchecked_when_others_were_not_read():
    """A rule that read pages and found nothing on them to judge (no canonical tag, say), while other
    addresses were not read, was checked where it could be: it is incomplete, not "not checked"."""

    def outcome(*pages, unread=0):
        crawl = Crawl(coverage="partial", coverage_reason="page_limit")
        for add in pages:
            add(crawl)
        for n in range(unread):
            crawl.address(f"/unread/{n}", status="skipped", reason="page_limit", http=None)
        return run_rule("canonical.target_error", crawl).state(False)

    def no_canonical(crawl):
        crawl.page(f"/page/{len(crawl.addresses)}")

    def server_error(crawl):
        crawl.address(f"/down/{len(crawl.addresses)}", status="failed", reason="http_error", http=503)

    assert outcome(no_canonical, no_canonical, unread=11) == "incomplete"
    assert outcome(no_canonical, no_canonical) == "not_applicable"
    assert outcome(unread=11) == "not_checked"  # nothing was looked at
    # No page was read: an address that answered with an error gave the rule nothing to look at.
    assert outcome(server_error, server_error, unread=11) == "not_checked"
    assert outcome(server_error, server_error) == "not_applicable"


def test_a_rule_that_could_judge_none_of_the_pages_it_read_is_not_checked():
    """Pages the rule read but could not judge (it needs complete coverage, or evidence an older
    extractor did not record) leave it not checked, even beside pages it did not apply to."""

    def state(reason):
        ev = Evaluation(RULES["links.sitemap_only"])
        ev.exclude("home_page")
        ev.exclude("not_in_sitemap", 2)
        ev.looked_at = 3
        ev.skip(reason)
        ev.skip("not_crawled", 11)
        return ev.state(False)

    assert state("coverage_incomplete") == "not_checked"
    assert state("older_extractor") == "not_checked"
    assert state("not_crawled") == "incomplete"  # only addresses that were not read are left


def test_a_partial_crawl_is_named_in_the_result_of_a_rule_across_the_site():
    context = Crawl(coverage="partial", coverage_reason="page_limit").context()
    assert "partial (page_limit)" in note_for(RULES["meta.title_duplicate"], context)
    assert note_for(RULES["meta.title_missing"], context) is None
    assert note_for(RULES["meta.title_duplicate"], Crawl().context()) is None


def test_fingerprints_are_stable_and_distinct():
    a = fingerprint("meta.title_missing", "page", ORIGIN + "/a")
    assert a == fingerprint("meta.title_missing", "page", ORIGIN + "/a")
    assert len({a, fingerprint("meta.title_missing", "page", ORIGIN + "/b"),
                fingerprint("http.server_error", "page", ORIGIN + "/a")}) == 3  # fmt: skip


def test_evidence_is_shortened_but_keeps_its_totals():
    items = [{"url": f"{ORIGIN}/{'x' * 500}/{n}"} for n in range(500)]  # 50 of them: over the limit
    capped = cap_evidence({"title": "Tea", "pages": sample(items)})
    assert capped["pages"]["total"] == 500
    assert len(capped["pages"]["items"]) < 50 and capped["shortened"] is True
    assert len(str(capped)) < EVIDENCE_MAX_CHARS * 1.2
    small = {"pages": sample(items[:3])}
    assert cap_evidence(small) is small


def test_a_rule_reporting_the_same_finding_twice_is_an_error():
    def twice(context, ev):
        for _ in range(2):
            ev.error(Finding("", "site", "site", {}))

    definition = RULES["meta.title_missing"].__class__(
        id="test.twice", group="test", title="t", severity="low", site_wide=False,
        why="", detection="", fix="", limits="", evaluate=twice,
    )  # fmt: skip
    with pytest.raises(ValueError, match="same finding twice"):
        evaluate(Crawl().context(), {"test.twice": definition})


def test_rule_definitions_are_checked():
    meta = {
        "group": "test", "title": "t", "site_wide": False, "why": "", "detection": "", "fix": "", "limits": ""
    }  # fmt: skip
    with pytest.raises(ValueError, match="defined twice"):
        rule(id="meta.title_missing", severity="low", **meta)(lambda c, e: None)
    with pytest.raises(ValueError, match="unknown severity"):
        rule(id="test.bad_severity", severity="major", **meta)(lambda c, e: None)
    with pytest.raises(ValueError, match="must be higher"):
        rule(id="test.bad_home", severity="high", home_severity="low", **meta)(lambda c, e: None)
    assert "test.bad_severity" not in RULES and "test.bad_home" not in RULES


def test_every_rule_explains_itself():
    for definition in RULES.values():
        assert definition.title and definition.why and definition.detection
        assert definition.fix and definition.limits, definition.id


def test_rule_texts_name_no_internals():
    """Site owners read these texts on every issue page: no extractor versions and no rule ids."""
    for definition in RULES.values():
        for field in ("title", "why", "detection", "fix", "limits"):
            text = getattr(definition, field)
            assert "extractor" not in text.lower(), (definition.id, field)
            assert "this version" not in text, (definition.id, field)
            assert not [other for other in RULES if other in text], (definition.id, field)


def test_rule_texts_do_not_deny_what_the_crawl_does():
    """Links to other sites are checked, by their own rule; a check that fails for a passing reason is
    tried again; links that scripts add are read on the pages rendered; and public sites are analysed
    without anyone verifying them."""
    denied = (
        "never requested",
        "verified address",
        "verified site",
        "scripts are not run), and",
        "add are not seen",
        "Only the home page",
    )
    for definition in RULES.values():
        for field in ("title", "why", "detection", "fix", "limits"):
            text = getattr(definition, field)
            assert not [words for words in denied if words in text], (definition.id, field)
    for rule_id in ("links.broken_internal", "links.to_redirect", "links.sitemap_only", "links.deep_page"):
        assert "rendered in a browser" in RULES[rule_id].limits, rule_id
    for rule_id in ("links.broken_external", "images.broken", "images.large_file"):
        assert "requested once" not in RULES[rule_id].limits, rule_id


# http.server_error


def test_server_errors_are_errors_and_the_home_page_is_critical():
    crawl = Crawl()
    crawl.page("/", source="seed", http=503)
    crawl.address("/error", "failed", "http_error", http=500)
    crawl.address("/moved", "completed", "redirect", http=301)
    crawl.address("/missing", "failed", "http_error", http=404)
    crawl.page("/fine")
    crawl.address("/slow", "failed", "timeout", http=None)
    crawl.address("/private", "skipped", "robots", http=None)
    crawl.address("/late", "skipped", "page_limit", http=None)
    crawl.address("/variant", "skipped", "site_variant", http=None)
    crawl.address("/file.pdf", "skipped", "not_html", http=200)
    ev = run_rule("http.server_error", crawl)
    assert (ev.errors, ev.passed, ev.not_checked, ev.not_applicable) == (2, 4, 3, 1)
    by_url = {f.url.removeprefix(ORIGIN): f for f in ev.findings}
    assert by_url["/"].severity == "critical" and by_url["/error"].severity == "high"
    assert by_url["/error"].evidence == {
        "httpStatus": 500,
        "fetchedAt": FETCHED.isoformat(),
        "foundThrough": "link",
    }
    assert dict(ev.not_checked_reasons) == {"fetch_failed": 1, "blocked_by_robots": 1, "not_crawled": 1}
    assert ev.state(True) == "issues"


def test_no_server_errors_on_a_complete_crawl_is_passed():
    crawl = Crawl()
    crawl.page("/", source="seed")
    crawl.page("/about")
    assert run_rule("http.server_error", crawl).state(True) == "passed"


# meta.title_missing


def test_missing_titles():
    crawl = Crawl()
    crawl.page("/no-title", title=None)
    crawl.page("/empty-title", title=None, title_count=1)  # empty: a separate rule
    crawl.page("/maybe-app", title=None, javascript="possible")
    crawl.page("/app", title=None, javascript="likely")
    crawl.page("/fine")
    every_kind_of_address(crawl)
    ev = run_rule("meta.title_missing", crawl)
    assert [(f.url.removeprefix(ORIGIN), f.kind) for f in ev.findings] == [
        ("/no-title", "error"),
        ("/maybe-app", "warning"),
    ]
    assert ev.passed == 2
    assert ev.not_checked_reasons["javascript_likely"] == 1
    assert ev.findings[0].severity == "high"
    assert ev.findings[0].evidence == {"titleElements": 0, "javascript": "unlikely"}


# meta.title_duplicate


def test_duplicate_titles_are_grouped_ignoring_case_and_spaces():
    crawl = Crawl()
    crawl.page("/a", "Green tea")
    crawl.page("/b", "green  TEA")
    crawl.page("/c", "Green tea ")
    crawl.page("/d", "Black tea")
    crawl.page("/e", "Oolong")
    crawl.page("/f", "Oolong")
    ev = run_rule("meta.title_duplicate", crawl)
    assert ev.errors == 5 and ev.passed == 1 and len(ev.findings) == 2
    green = next(f for f in ev.findings if f.url.endswith("/a"))
    assert green.subject == "group" and green.crawl_url_id is None
    assert green.evidence["title"] == "Green tea"
    assert green.evidence["pages"]["total"] == 3
    assert [p["url"].removeprefix(ORIGIN) for p in green.evidence["pages"]["items"]] == ["/a", "/b", "/c"]
    assert green.severity == "medium" and green.kind == "error"
    assert ev.state(True) == "issues"


def test_only_pages_that_can_appear_in_results_are_compared():
    crawl = Crawl()
    crawl.page("/a", "Same")
    crawl.page("/noindex", "Same", robots_meta={"robots": ["noindex, follow"]})
    crawl.page("/header-noindex", "Same", x_robots_tag="noindex")
    crawl.page("/googlebot-only", "Same", x_robots_tag="googlebot: noindex")  # still indexable by others
    crawl.page("/canonical-elsewhere", "Same", canonical=ORIGIN + "/a")
    crawl.page("/canonical-self", "Same", canonical=ORIGIN + "/canonical-self#top")
    crawl.page("/gone", "Same", http=404)
    crawl.page("/untitled", None)
    crawl.page("/app", "Same", javascript="likely")
    ev = run_rule("meta.title_duplicate", crawl)
    [group] = ev.findings
    members = [p["url"].removeprefix(ORIGIN) for p in group.evidence["pages"]["items"]]
    assert members == ["/a", "/googlebot-only", "/canonical-self"]
    assert dict(ev.not_applicable_reasons) == {
        "noindex": 2,
        "canonical_elsewhere": 1,
        "not_200": 1,
        "no_title": 1,
    }
    assert dict(ev.not_checked_reasons) == {"javascript_likely": 1}


def test_duplicate_titles_on_a_partial_crawl_are_never_passed():
    crawl = Crawl(coverage="partial", coverage_reason="page_limit")
    crawl.page("/a", "One")
    crawl.page("/b", "Two")
    crawl.address("/c", "skipped", "page_limit", http=None)
    ev = run_rule("meta.title_duplicate", crawl)
    assert ev.state(False) == "incomplete" and ev.passed == 2 and ev.not_checked == 1


def test_all_1000_pages_are_compared_quickly():
    crawl = Crawl()
    for n in range(1000):
        crawl.page(f"/p/{n}", f"Title {n // 4 if n < 400 else n}")  # 100 groups of 4, 600 unique
    started = time.perf_counter()
    ev = run_rule("meta.title_duplicate", crawl)
    assert time.perf_counter() - started < 1.0
    assert ev.subjects == 1000
    assert len(ev.findings) == 100 and ev.errors == 400 and ev.passed == 600
    assert all(f.evidence["pages"]["total"] == 4 for f in ev.findings)
