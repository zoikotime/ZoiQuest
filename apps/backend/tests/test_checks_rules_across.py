"""The rules on crawl records, extractor version 3 data and across pages, beyond the single cases
per rule in test_checks_rules: robots.txt for each search engine, evidence, older crawls, partial
crawls, and their cost on 1,000 pages. Synthetic data built in memory (no database, no network)."""

import dataclasses
import time

import pytest

from app.checks.context import RobotsCopy, SitemapRecord
from app.checks.engine import RULES, evaluate
from tests.test_checks_rules import (
    COPY,
    DE,
    DE_DESCRIPTION,
    ORIGIN,
    Site,
    hreflang,
    link_header,
    quiet,
    run,
)

HOME = ORIGIN + "/"


def robots_site(text: str) -> Site:
    site = Site()
    site.robots_copy = RobotsCopy("stored", text)
    return site


def blocked(ev) -> set[tuple[str, str, str]]:
    [finding] = ev.findings
    return {(b["crawler"], b["group"], b["rule"]) for b in finding.evidence["blocked"]}


def reported_urls(ev) -> list[str]:
    return sorted(f.url for f in ev.findings)


# robots.txt for each search engine: group selection (RFC 9309)


def test_a_crawler_with_its_own_group_ignores_the_star_group():
    site = robots_site("User-agent: *\nDisallow: /\n\nUser-agent: Googlebot\nAllow: /\n")
    assert blocked(run("index.robots_disallow_all", site)) == {
        ("Bingbot", "*", "Disallow: /"),
        ("Other crawlers (*)", "*", "Disallow: /"),
    }  # Googlebot follows its own group, which allows everything


def test_one_group_can_name_several_crawlers_and_names_ignore_case():
    site = robots_site("User-agent: Slurp\nUSER-AGENT: BingBot\nDisallow: /\n\nUser-agent: *\nDisallow:\n")
    assert blocked(run("index.robots_disallow_all", site)) == {("Bingbot", "bingbot", "Disallow: /")}


def test_groups_for_the_same_crawler_are_merged():
    site = robots_site(
        "User-agent: googlebot\nDisallow: /cart/\n\n"
        "User-agent: *\nDisallow:\n\n"
        "User-agent: Googlebot\nDisallow: /de/\n"
    )
    ev = run("index.robots_blocked_linked", site)
    assert reported_urls(ev) == [DE, COPY]
    for finding in ev.findings:
        assert finding.evidence["blocked"] == [
            {"crawler": "Googlebot", "group": "googlebot", "rule": "Disallow: /de/"}
        ]


def test_a_group_for_a_more_specific_crawler_does_not_apply():
    site = robots_site("User-agent: Googlebot-Image\nDisallow: /\n\nUser-agent: bingbot-media\nDisallow: /\n")
    for rule_id in ("index.robots_disallow_all", "index.robots_home_blocked", "index.robots_blocked_linked"):
        ev = run(rule_id, site)
        assert quiet(ev) and ev.state(True) in ("passed", "not_applicable"), rule_id


def test_blocked_only_for_zoiquestbot_is_not_blocked_for_search_engines():
    site = robots_site("User-agent: ZoiQuestBot\nDisallow: /\n")
    for rule_id in ("index.robots_disallow_all", "index.robots_blocked_linked", "sitemap.entry_blocked"):
        ev = run(rule_id, site)
        assert quiet(ev) and ev.state(True) == "passed", rule_id


# robots.txt: precedence and patterns


def test_the_longest_matching_rule_wins():
    site = robots_site("User-agent: *\nDisallow: /de/\nAllow: /de/$\n")
    assert reported_urls(run("index.robots_blocked_linked", site)) == [COPY]  # /de/ itself is allowed


def test_allow_wins_a_tie_of_equal_length():
    site = robots_site("User-agent: *\nDisallow: /de/\nAllow: /de/\n")
    assert quiet(run("index.robots_blocked_linked", site))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("User-agent: *\nDisallow: /*?ref=\n", [COPY]),
        ("User-agent: *\nDisallow: /de/$\n", [DE]),
        ("User-agent: *\nDisallow: /DE/\n", []),  # paths are case-sensitive
        # The shared parser compares percent-encoded characters decoded, so an encoded "?" matches the
        # query's "?". Google's parser keeps them apart; this edge case is a known limitation.
        ("User-agent: *\nDisallow: /de/%3Fref\n", [COPY]),
    ],
)
def test_wildcards_end_anchors_and_case(text, expected):
    assert reported_urls(run("index.robots_blocked_linked", robots_site(text))) == expected


def test_the_home_page_can_be_blocked_without_blocking_the_whole_site():
    site = robots_site("User-agent: Bingbot\nDisallow: /$\n\nUser-agent: *\nDisallow:\n")
    assert blocked(run("index.robots_home_blocked", site)) == {("Bingbot", "bingbot", "Disallow: /$")}
    assert quiet(run("index.robots_disallow_all", site))


def test_a_group_that_allows_some_addresses_does_not_block_the_whole_site():
    site = robots_site("User-agent: *\nDisallow: /\nAllow: /de/\n")
    assert quiet(run("index.robots_disallow_all", site))
    crawlers = ("Googlebot", "Bingbot", "Other crawlers (*)")
    assert blocked(run("index.robots_home_blocked", site)) == {(c, "*", "Disallow: /") for c in crawlers}


@pytest.mark.parametrize("pattern", ["/", "/*", "*"])
def test_the_whole_site_is_blocked_and_the_home_page_rule_leaves_it_to_that_finding(pattern):
    site = robots_site(f"User-agent: *\nDisallow: {pattern}\n")
    assert run("index.robots_disallow_all", site).errors == 1
    ev = run("index.robots_home_blocked", site)
    assert quiet(ev) and ev.not_applicable_reasons["whole_site_blocked"] == 1


@pytest.mark.parametrize("pattern", ["/", "/*", "*"])
def test_addresses_blocked_only_by_a_whole_site_rule_are_left_to_that_finding(pattern):
    """One cause, one finding: the whole-site rule reports the block; the address rules add nothing."""
    site = robots_site(f"User-agent: *\nDisallow: {pattern}\n")
    site.set_address(DE, in_sitemap=True)
    assert run("index.robots_disallow_all", site).errors == 1
    for rule_id in ("index.robots_blocked_linked", "sitemap.entry_blocked"):
        ev = run(rule_id, site)
        assert quiet(ev) and ev.not_applicable_reasons["whole_site_blocked"] >= 1, rule_id
        assert ev.state(True) == "not_applicable", rule_id


def test_an_address_also_blocked_by_a_narrower_rule_is_still_reported_with_every_block():
    # Bingbot may request nothing; the "*" group, which Googlebot follows too, blocks only /de/.
    site = robots_site("User-agent: Bingbot\nDisallow: /\n\nUser-agent: *\nDisallow: /de/\n")
    site.set_address(DE, in_sitemap=True)
    site.set_address("/", in_sitemap=True)
    expected = [
        {"crawler": "Googlebot", "group": "*", "rule": "Disallow: /de/"},
        {"crawler": "Bingbot", "group": "bingbot", "rule": "Disallow: /"},
        {"crawler": "Other crawlers (*)", "group": "*", "rule": "Disallow: /de/"},
    ]
    linked = run("index.robots_blocked_linked", site)
    assert reported_urls(linked) == [DE, COPY]
    assert all(f.evidence["blocked"] == expected for f in linked.findings)
    assert linked.not_applicable_reasons["whole_site_blocked"] >= 1  # pages only Bingbot may not request
    listed = run("sitemap.entry_blocked", site)
    assert reported_urls(listed) == [DE]  # the home page is blocked for Bingbot only
    assert listed.findings[0].evidence["blocked"] == expected
    assert listed.not_applicable_reasons["whole_site_blocked"] == 1


def test_no_robots_txt_allows_everything_and_an_unreachable_one_is_not_checked():
    site = Site()
    site.robots_status, site.robots_http_status = "none", 404
    site.robots_copy = RobotsCopy("no_file")
    for rule_id in ("index.robots_disallow_all", "index.robots_home_blocked", "sitemap.entry_blocked"):
        assert run(rule_id, site).state(True) == "passed", rule_id
    site.robots_status, site.robots_http_status = "unreachable", 503
    for rule_id in ("index.robots_disallow_all", "sitemap.entry_blocked", "canonical.target_blocked"):
        ev = run(rule_id, site)
        assert quiet(ev) and ev.not_checked_reasons["robots_unreachable"] >= 1, rule_id


def test_robots_rules_for_a_page_on_another_host_are_not_judged():
    site = Site()
    site.set_page(
        COPY, canonical="https://other.example/de/", signals={"canonicals": ["https://other.example/de/"]}
    )
    ev = run("canonical.target_blocked", site)
    assert quiet(ev) and ev.not_checked_reasons["target_outside_site"] == 1


# Evidence


def test_a_redirect_chain_names_every_step():
    site = Site()
    chain = [
        {"url": ORIGIN + "/a", "status": 301},
        {"url": "http://shop.example/b", "status": 302},
        {"url": DE, "status": 200},
    ]
    site.redirect("/a", 301, DE, steps=2, redirect_chain=chain)
    [finding] = run("redirect.chain", site).findings
    assert finding.evidence["chain"] == chain
    [downgrade] = run("redirect.https_downgrade", site).findings
    assert downgrade.evidence["downgrades"] == [
        {"from": ORIGIN + "/a", "to": "http://shop.example/b", "status": 301}
    ]


def test_a_redirect_that_ends_outside_the_site_is_still_judged_on_its_steps():
    site = Site()
    chain = [{"url": ORIGIN + "/away", "status": 301}, {"url": "http://elsewhere.example/", "status": None}]
    site.redirect("/away", 301, "http://elsewhere.example/", status="skipped", reason="outside_site",
                  redirect_chain=chain)  # fmt: skip
    [finding] = run("redirect.https_downgrade", site).findings
    assert finding.evidence["downgrades"][0]["to"] == "http://elsewhere.example/"


def test_a_broken_link_names_the_pages_linking_to_it():
    site = Site()
    site.address("/gone", "failed", "http_error", http=404)
    site.link(ORIGIN + "/gone", site.find("/"), site.find("/de/"))
    site.address("/also-gone", "failed", "http_error", http=410)  # found through a link no stored page shows
    ev = run("links.broken_internal", site)
    by_url = {f.url: f.evidence["linkedFrom"] for f in ev.findings}
    assert by_url == {
        ORIGIN + "/gone": {"items": [HOME, DE], "total": 2},
        ORIGIN + "/also-gone": {"items": [], "total": None},
    }
    assert ev.errors == 2 and all(f.subject == "page" for f in ev.findings)


def test_a_link_to_a_redirect_that_ends_in_an_error_is_a_broken_link_not_a_redirect():
    site = Site()
    site.redirect("/moved", 301, ORIGIN + "/gone", status="failed", reason="http_error")
    site.link(ORIGIN + "/moved", site.find("/"))
    assert run("links.broken_internal", site).errors == 1
    ev = run("links.to_redirect", site)
    assert quiet(ev) and ev.not_applicable_reasons["broken"] == 1


def test_a_link_to_a_redirect_that_was_not_followed_is_not_judged_broken():
    site = Site()
    site.redirect("/away", 302, "https://elsewhere.example/", status="skipped", reason="outside_site")
    site.link(ORIGIN + "/away", site.find("/"))
    ev = run("links.broken_internal", site)
    assert quiet(ev) and ev.not_checked_reasons["redirect_not_followed"] == 1
    assert run("links.to_redirect", site).warnings == 1


def test_canonical_targets_report_what_the_target_answered():
    site = Site()
    site.address("/gone", "failed", "http_error", http=404)
    site.set_page(COPY, canonical=ORIGIN + "/gone", signals={"canonicals": [ORIGIN + "/gone"]})
    [finding] = run("canonical.target_error", site).findings
    assert finding.url == COPY
    assert finding.evidence["canonical"] == {"url": ORIGIN + "/gone", "httpStatus": 404, "finalUrl": None}


def test_a_canonical_sent_only_in_the_http_header_is_used():
    site = Site()
    site.set_page(COPY, canonical=None, signals={"canonicals": [], "http_link": link_header(ORIGIN + "/old")})
    assert run("canonical.missing", site).state(True) == "passed"
    [finding] = run("canonical.target_redirect", site).findings
    assert finding.url == COPY and finding.evidence["canonical"]["url"] == ORIGIN + "/old"


def test_hreflang_return_links_count_from_tags_and_from_the_header():
    site = Site()
    site.set_page(
        "/de/", signals={"hreflang": [], "http_link": link_header(hreflang_entries=hreflang(("en", HOME)))}
    )
    assert run("hreflang.missing_return", site).state(True) == "passed"
    site.set_page("/de/", signals={"http_link": None})  # a 304 answered from a copy without the header
    ev = run("hreflang.missing_return", site)
    assert quiet(ev) and ev.not_checked_reasons["link_header_unknown"] == 1


def test_a_noindex_page_names_who_still_points_at_it():
    site = Site()
    site.set_page("/de/", signals={"robots_meta": {"googlebot": ["noindex"]}})
    [finding] = run("index.noindex_conflict", site).findings
    assert finding.evidence["appliesTo"] == ["Googlebot"]
    assert finding.evidence["inSitemap"] is True
    assert finding.evidence["canonicalOf"] == {"items": [COPY], "total": 1}
    assert finding.evidence["hreflangOf"] == {"items": [HOME], "total": 1}


def test_identical_pages_are_grouped_and_canonicalised_copies_are_left_out():
    site = Site()
    blob = site.pages[site.find("/de/").id].html_blob_id
    for path in ("/de/a", "/de/b"):
        site.good_page(path, f"Seite {path}", DE_DESCRIPTION + path, "de", in_sitemap=False)
        site.set_page(path, html_blob_id=blob)
    site.set_page(COPY, html_blob_id=blob)  # its canonical names the German page
    ev = run("page.exact_duplicate", site)
    [group] = ev.findings
    assert group.subject == "group" and group.evidence["pages"] == {
        "items": [
            {"url": DE, "crawlUrlId": site.find("/de/").id},
            {"url": ORIGIN + "/de/a", "crawlUrlId": site.find("/de/a").id},
            {"url": ORIGIN + "/de/b", "crawlUrlId": site.find("/de/b").id},
        ],
        "total": 3,
    }
    assert (ev.errors, ev.not_applicable_reasons["canonical_elsewhere"]) == (3, 1)


def test_skipped_heading_levels_are_listed_in_page_order():
    site = Site()
    site.set_page("/de/", signals={"heading_order": {"levels": [1, 3, 2, 5, 1], "total": 5}})
    [finding] = run("headings.skipped_level", site).findings
    assert finding.evidence["skips"]["items"] == [
        {"position": 1, "from": "h1", "to": "h3"},
        {"position": 3, "from": "h2", "to": "h5"},
    ]


def test_a_page_with_more_headings_than_recorded_and_no_skip_is_not_checked():
    site = Site()
    site.set_page("/de/", signals={"heading_order": {"levels": [1, 2, 3], "total": 1500}})
    ev = run("headings.skipped_level", site)
    assert quiet(ev) and ev.not_checked_reasons["headings_truncated"] == 1


def test_structured_data_blocks_too_large_to_read_are_never_invalid():
    site = Site()
    blocks = {
        "blocks": 2,
        "invalid": 0,
        "oversized": 2,
        "types": [],
        "states": [],
        "items": [],
        "items_total": 0,
    }
    site.set_page("/de/", raw_bytes=3_000_000, signals={"json_ld": blocks})
    assert quiet(run("schema.invalid_json", site))
    assert run("schema.over_limits", site).warnings == 1
    ev = run("schema.missing_type", site)
    assert quiet(ev) and ev.not_applicable_reasons["no_readable_items"] == 1


# Crawls made before the records and extractor version 3


NEEDS_NEW_DATA = {
    "links.sitemap_only",  # whether a page is in a sitemap is recorded only by newer crawls
    "redirect.https_downgrade",
    "index.robots_disallow_all",
    "index.robots_home_blocked",
    "index.robots_blocked_linked",
    "headings.skipped_level",
    "images.linked_no_name",
    "resources.mixed_content",
    "schema.over_limits",
    "schema.missing_context",
    "schema.missing_type",
    "schema.incomplete",
    "sitemap.entry_invalid",
    "sitemap.entry_error",
    "sitemap.entry_redirect",
    "sitemap.entry_blocked",
    "sitemap.entry_noindex",
    "sitemap.entry_not_canonical",
    "sitemap.page_missing",
    "canonical.target_blocked",
    "canonical.header_conflict",
    # A crawl made before pages were rendered and before links and images were checked.
    "javascript.content_after_rendering",
    "javascript.links_after_rendering",
    "javascript.indexing_tags_changed",
    "javascript.metadata_changed",
    "javascript.redirect",
    "javascript.scripts_blocked_by_robots",
    "links.broken_external",
    "images.broken",
    "images.large_file",
}
V3_SIGNALS = ("heading_order", "insecure_resources", "image_links", "http_link")


def older_site() -> Site:
    """The healthy site as a crawl made before crawl records, extractor version 3, rendering and the
    link and image checks saw it."""
    site = Site()
    site.records_version = None
    site.robots_copy = RobotsCopy("not_recorded")
    site.addresses = [dataclasses.replace(a, in_sitemap=None, redirect_chain=None) for a in site.addresses]
    for crawl_url_id, page in list(site.pages.items()):
        signals = {k: v for k, v in page.signals.items() if k not in V3_SIGNALS}
        signals["json_ld"] = {"blocks": 1, "invalid": 0, "types": ["Organization"]}
        site.pages[crawl_url_id] = dataclasses.replace(page, extractor_version="2", signals=signals)
    site.sitemaps = [SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None)]
    site.render_mode, site.rendering, site.renders = None, None, {}
    site.verification, site.checks = None, {}
    return site


def test_an_older_crawl_is_not_checked_by_rules_that_need_the_new_data():
    site = older_site()
    for ev in evaluate(site.context()):
        assert ev.findings == [], (ev.rule.id, ev.findings)
        if ev.rule.id in NEEDS_NEW_DATA:
            assert ev.state(True) == "not_checked", (ev.rule.id, ev.not_checked_reasons)
            assert set(ev.not_checked_reasons) <= {"not_recorded", "older_extractor", "links_not_checked"}, (
                ev.rule.id
            )
        else:  # rules on data older crawls have are unchanged
            assert ev.state(True) == "passed", (ev.rule.id, ev.not_checked_reasons, ev.not_applicable_reasons)


def test_an_older_crawl_with_problems_in_the_new_data_reports_nothing_from_it():
    site = older_site()
    site.set_page("/de/", signals={"heading_order": {"levels": [1, 4], "total": 2}})  # not trusted on v2
    site.set_address("/de/", in_sitemap=None)
    for rule_id in ("headings.skipped_level", "sitemap.page_missing", "sitemap.entry_noindex"):
        assert quiet(run(rule_id, site)), rule_id


# Partial crawls


def test_pages_the_crawl_did_not_reach_leave_targets_and_groups_unknown():
    site = Site(coverage="partial", coverage_reason="page_limit")
    site.address("/de/later", "skipped", "page_limit", http=None)
    site.set_page(COPY, canonical=ORIGIN + "/de/later", signals={"canonicals": [ORIGIN + "/de/later"]})
    for rule_id in ("canonical.target_error", "canonical.target_noindex", "canonical.chain"):
        ev = run(rule_id, site)
        assert quiet(ev) and ev.not_checked_reasons["not_crawled"] >= 1, rule_id
    for rule_id in ("page.exact_duplicate", "index.noindex_conflict"):
        assert run(rule_id, site).state(False) == "incomplete", rule_id


def test_sitemap_pages_missing_are_not_checked_when_a_sitemap_was_cut_short():
    site = Site()
    site.sitemaps = [SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None, 0, [], 4)]
    site.set_address("/de/", in_sitemap=False)
    ev = run("sitemap.page_missing", site)
    assert quiet(ev) and ev.not_checked_reasons["sitemap_entries_not_recorded"] == 2


# Cost on the largest crawl


def test_every_rule_on_1000_pages_is_quick():
    site = Site()
    blob = site.pages[site.find("/de/").id].html_blob_id
    for n in range(1000):
        path = f"/p/{n}"
        site.good_page(path, f"Page {n}", f"Description of page {n}, long enough for the length rule.", "en")
        site.set_page(
            path,
            html_blob_id=blob if n % 10 == 0 else 5000 + n,
            signals={"hreflang": hreflang(("en", ORIGIN + path), ("de", ORIGIN + f"/p/{(n + 1) % 1000}"))},
        )
        site.link(
            ORIGIN + path, site.find("/"), site.find(f"/p/{(n + 999) % 1000}") if n else site.find("/de/")
        )
    context = site.context()
    started = time.perf_counter()
    results = evaluate(context)
    elapsed = time.perf_counter() - started
    assert len(results) == len(RULES)
    assert elapsed < 5, f"{elapsed:.1f} s"  # about 1 s on the development computer
    by_id = {ev.rule.id: ev for ev in results}
    assert by_id["page.exact_duplicate"].errors == 101  # /de/ and every tenth page share their HTML
    assert by_id["hreflang.missing_return"].errors == 1000  # each names the next, which names the one after
