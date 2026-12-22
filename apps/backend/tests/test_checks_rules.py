"""Every technical rule on synthetic crawl data built in memory (no database, no network).

A clean site passes every rule. Each rule then has: a case that makes it report (error or warning,
at the rule's severity); cases it cannot check, with their reason; and cases that look like a
problem but are not, where it must stay quiet. Tables at the end confirm that every registered rule
has all three.
"""

import dataclasses
from collections import Counter

import pytest

import app.checks.rules  # noqa: F401 - registers the rules
from app.checks.content_text import MainText, main_text
from app.checks.context import CrawlContext, FollowedSources, Image, LinkSources, RobotsCopy, SitemapRecord
from app.checks.engine import RULES, evaluate
from app.checks.languages import ISO_639_1, ISO_3166_1, check_tag
from app.crawling.runner import ROBOTS_BLOCKED
from app.crawling.sitemaps import MAX_LOCS
from app.processing.html import DECODING_PROBLEM, process_page
from app.structure.graph import LinkGraph
from tests.support.local_site import hard_text, simple_text
from tests.test_checks_engine import ORIGIN, Crawl

HOME_TITLE = "Green tea from the hills"
HOME_DESCRIPTION = "Loose-leaf green tea, picked by hand in the hills and shipped within a week."
DE_TITLE = "Grüner Tee aus den Bergen"
DE_DESCRIPTION = "Grüner Tee aus den Bergen, von Hand gepflückt und innerhalb einer Woche versandt."
LOGO = ORIGIN + "/logo.png"


def hreflang(*pairs) -> list[dict]:
    return [{"lang": lang, "url": url} for lang, url in pairs]


HREFLANG = hreflang(("en", ORIGIN + "/"), ("de", ORIGIN + "/de/"), ("x-default", ORIGIN + "/"))
ROBOTS_TXT = "User-agent: *\nDisallow: /private/\n\nSitemap: https://shop.example/sitemap.xml\n"
ORGANIZATION = {
    "block": 1,
    "types": ["Organization"],
    "context": {"kind": "string", "value": "https://schema.org"},
    "properties": ["logo", "name", "url"],
    "properties_total": 3,
}


def json_ld(*items, blocks=1, invalid=0, oversized=0, items_total=None) -> dict:
    """Structured-data facts as extractor version 3 records them."""
    states = [{"state": "valid", "chars": 400}] * (blocks - invalid - oversized)
    states += [{"state": "invalid", "chars": 40}] * invalid + [
        {"state": "oversized", "chars": 1_000_001}
    ] * oversized
    return {
        "blocks": blocks,
        "invalid": invalid,
        "oversized": oversized,
        "types": sorted({t for item in items for t in item.get("types", [])}),
        "states": states,
        "items": list(items),
        "items_total": len(items) if items_total is None else items_total,
    }


def link_header(*canonicals, hreflang_entries=()) -> dict:
    return {"canonicals": list(canonicals), "hreflang": list(hreflang_entries), "entries": 0, "unreadable": 0,
            "raw": None}  # fmt: skip


class Site(Crawl):
    """A small, healthy synthetic site, crawled with the current extractor and crawl records; tests
    change one fact at a time.

    It has a home page and a German page that name each other in hreflang, a copy of the German page
    with a parameter whose canonical names the German page, and an old address that redirects home
    (found by following a redirect; nothing links to it)."""

    def __init__(self, coverage: str = "complete", coverage_reason: str | None = None) -> None:
        super().__init__(coverage, coverage_reason)
        self.site_origin = ORIGIN
        self.robots_status, self.robots_http_status = "found", 200
        self.records_version: int | None = 1
        self.robots_copy = RobotsCopy("stored", ROBOTS_TXT)
        self.sitemaps_done = True
        self.sitemaps = [SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None, 0, [], 0)]
        self.images: dict[int, list[Image]] = {}
        self.variant_links: dict[int, list[str]] = {}
        self.links: dict[str, LinkSources] = {}
        self.nofollow_links: dict[str, tuple[int, ...]] = {}  # target -> pages linking with rel="nofollow"
        self.texts: dict[int, MainText | str] = {}  # main text by address id, or why it is not available
        home = self.good_page("/", HOME_TITLE, HOME_DESCRIPTION, "en", source="seed")
        german = self.good_page("/de/", DE_TITLE, DE_DESCRIPTION, "de")
        self.good_page("/de/?ref=nav", DE_TITLE, DE_DESCRIPTION, "de", in_sitemap=False)
        self.set_page("/de/?ref=nav", canonical=DE, signals={"canonicals": [DE], "hreflang": []})
        self.set_page("/", signals={"http_link": link_header(ORIGIN + "/")})
        self.link(ORIGIN + "/", german)
        self.link(DE, home)
        self.link(DE + "?ref=nav", german)
        self.redirect("/old", 301, ORIGIN + "/", source="redirect")
        self.set_address("/old", redirect_chain=[{"url": ORIGIN + "/old", "status": 301},
                                                 {"url": ORIGIN + "/", "status": 200}])  # fmt: skip

    def link(self, target_url, *sources):
        """Stored internal links to target_url from the pages of the given addresses."""
        before = self.links.get(target_url, LinkSources(0))
        ids = tuple(sorted({*before.first, *(a.id for a in sources)}))
        self.links[target_url] = LinkSources(before.pages + len(sources), ids)

    def link_nofollow(self, target_url, *sources):
        """Stored internal links to target_url with rel="nofollow" from the given addresses' pages."""
        before = self.nofollow_links.get(target_url, ())
        self.nofollow_links[target_url] = tuple(sorted({*before, *(a.id for a in sources)}))

    def followed(self) -> dict[str, FollowedSources]:
        """The stored links as the followed-link view gives them: pages linking by a followed link,
        and pages linking only with rel="nofollow"."""
        view = {url: FollowedSources(s.pages, s.first) for url, s in self.links.items()}
        for url, ids in self.nofollow_links.items():
            before = view.get(url, FollowedSources())
            only = tuple(i for i in ids if i not in before.followed_first)
            view[url] = dataclasses.replace(before, nofollow=len(only), nofollow_first=only)
        return view

    def good_page(self, path, title, description, language, *, source="link", in_sitemap=True):
        address = self.page(path, title, canonical=self.url(path), source=source)
        address = self.set_address(path, elapsed_ms=200, in_sitemap=in_sitemap)
        self.set_page(
            path,
            extractor_version="3",
            html_blob_id=1000 + address.id,
            description=description,
            description_count=1,
            language=language,
            raw_bytes=20_000,
            links_total=5,
            links_stored=5,
            images_total=1,
            images_stored=1,
            signals={
                "viewport": "width=device-width, initial-scale=1",
                "social": {"og:title": title, "og:image": LOGO},
                "headings": {"h1": [title], "h2": ["Brewing"]},
                "canonicals": [self.url(path)],
                "hreflang": HREFLANG,
                "meta_refresh": None,
                "json_ld": json_ld(ORGANIZATION),
                "problems": [],
                "heading_order": {"levels": [1, 2], "total": 2},
                "insecure_resources": {"checked": 2, "items": [], "total": 0},
                "image_links": {"total": 1, "unjudged": 0, "unnamed": [], "unnamed_total": 0},
                "http_link": link_header(),
            },
        )
        self.images[address.id] = [Image(LOGO, "Logo", True, False)]
        self.texts[address.id] = text_of(simple_text(200, address.id))
        return address

    def redirect(
        self, path, http, final_url, *, status="completed", reason="redirect", steps=1, source="link", **extra
    ):
        self.address(path, status, reason, http=http, source=source)
        return self.set_address(path, final_url=final_url, redirects=steps, elapsed_ms=100, **extra)

    @staticmethod
    def url(path: str) -> str:
        return path if path.startswith("http") else ORIGIN + path

    def address(self, path, status="completed", reason=None, http=200, source="link"):
        address = super().address(path, status, reason, http, source)
        # A crawl with records knows each address's sitemap membership; false until a test says so.
        address = dataclasses.replace(
            address, url=self.url(path), in_sitemap=False if self.records_version else None
        )
        self.addresses[-1] = address
        return address

    def find(self, path):
        return next(a for a in self.addresses if a.url == self.url(path))

    def set_address(self, path, **fields):
        address = self.find(path)
        changed = dataclasses.replace(address, **fields)
        self.addresses[self.addresses.index(address)] = changed
        return changed

    def set_page(self, path, signals=None, **facts):
        address = self.find(path)
        page = self.pages[address.id]
        merged = {**page.signals, **(signals or {})}
        self.pages[address.id] = dataclasses.replace(page, signals=merged, **facts)

    def set_images(self, path, *images, total=None):
        address = self.find(path)
        self.images[address.id] = list(images)
        stored = len(images)
        self.set_page(path, images_total=stored if total is None else total, images_stored=stored)

    def context(self) -> CrawlContext:
        context = super().context()
        context.site_origin = self.site_origin
        context.robots_status, context.robots_http_status = self.robots_status, self.robots_http_status
        context.sitemaps_done, context.sitemaps = self.sitemaps_done, list(self.sitemaps)
        context.images_by_snapshot = self.images
        context.site_variant_links_by_snapshot = self.variant_links
        context.records_version = self.records_version
        context.robots_copy_loaded = self.robots_copy
        context.internal_links_loaded = self.links
        context.followed_links_loaded = self.followed()
        graph = LinkGraph()
        for url, sources in self.links.items():
            for source in sources.first:
                graph.followed.setdefault(source, set()).add(url)
        for url, ids in self.nofollow_links.items():
            for source in ids:
                graph.nofollow.setdefault(source, set()).add(url)
        context.link_graph_loaded = graph
        context.main_texts_loaded = dict(self.texts)
        return context


def text_of(text: str) -> MainText:
    words = [w.casefold().strip(".") for w in text.split()]
    return main_text(words, max(text.count("."), 1), 1)


def assert_tracked(ev, addresses) -> None:
    """Every count names its subject, so a later crawl can tell what was checked: the tracked
    outcomes add up to the counts, and a rule about addresses tracks each address once, by its own
    address."""
    tracked = Counter(outcome for outcome, _ in ev.outcomes.values())
    assert tracked["passed"] == ev.passed, (ev.rule.id, "passed")
    assert tracked["not_checked"] == ev.not_checked, (ev.rule.id, "not checked")
    assert tracked["not_applicable"] == ev.not_applicable, (ev.rule.id, "not applicable")
    assert tracked["reported"] == ev.errors + ev.warnings, (ev.rule.id, "reported")
    for (subject, _key), (outcome, reason) in ev.outcomes.items():
        if outcome == "not_checked":
            assert ev.not_checked_reasons[reason] >= 1, ev.rule.id
        if outcome == "group":
            assert subject == "group", ev.rule.id
    if ev.rule.counts == "addresses":
        pages = {key for (subject, key) in ev.outcomes if subject == "page"}
        assert pages == {a.url for a in addresses}, ev.rule.id


def run(rule_id: str, site: Site):
    [ev] = evaluate(site.context(), {rule_id: RULES[rule_id]})
    assert_tracked(ev, site.addresses)
    assert ev.subjects == ev.passed + ev.errors + ev.warnings + ev.not_checked
    assert sum(ev.not_checked_reasons.values()) == ev.not_checked
    assert sum(ev.not_applicable_reasons.values()) == ev.not_applicable
    counts = RULES[rule_id].counts
    if counts == "addresses":
        assert ev.subjects + ev.not_applicable == len(site.addresses), rule_id
    elif counts == "site":
        assert ev.subjects + ev.not_applicable == 1, rule_id
    return ev


def quiet(ev) -> bool:
    return not ev.findings and ev.errors == ev.warnings == 0


# The clean site


def test_a_healthy_site_passes_every_rule():
    site = Site()
    for ev in evaluate(site.context()):
        assert_tracked(ev, site.addresses)
        assert ev.findings == [], (ev.rule.id, ev.findings)
        assert ev.state(True) == "passed", (ev.rule.id, ev.not_checked_reasons, ev.not_applicable_reasons)


def test_a_rule_across_the_site_is_not_passed_on_a_partial_crawl():
    site = Site(coverage="partial", coverage_reason="page_limit")
    site_wide = [ev for ev in evaluate(site.context()) if ev.rule.site_wide]
    assert {ev.rule.id for ev in site_wide} == {
        "meta.title_duplicate", "meta.description_duplicate", "page.exact_duplicate",
        "index.noindex_conflict", "links.sitemap_only", "links.deep_page", "links.nofollow_internal",
        "content.thin", "content.near_duplicate",
    }  # fmt: skip
    for ev in site_wide:
        if ev.rule.id in ("links.sitemap_only", "links.nofollow_internal"):
            # It judges nothing without complete coverage: every page is left not checked.
            assert ev.state(False) == "not_checked" and set(ev.not_checked_reasons) == {"coverage_incomplete"}
        else:
            assert ev.state(False) == "incomplete", ev.rule.id


# Cases that must be reported. Each change makes the rule report one finding of the given kind.


def _add(path, status, reason, http, **extra):
    def change(site):
        site.address(path, status, reason, http=http)
        site.set_address(path, **extra)

    return change


def _page(path="/de/", signals=None, **facts):
    return lambda site: site.set_page(path, signals=signals, **facts)


def _images(*images):
    return lambda site: site.set_images("/de/", *images)


def _context(**fields):
    def change(site):
        for name, value in fields.items():
            setattr(site, name, value)

    return change


def _sitemap(*records):
    return _context(sitemaps=list(records))


def _variant_links(site):
    site.variant_links[site.find("/de/").id] = ["http://shop.example/de/"]


DE = ORIGIN + "/de/"
REPORTED = {
    "canonical.missing": (_page(canonical=None, signals={"canonicals": []}), "warning"),
    "canonical.invalid": (
        _page(canonical="ftp://shop.example/de/", signals={"canonicals": ["ftp://shop.example/de/"]}),
        "error",
    ),
    "canonical.conflicting": (_page(signals={"canonicals": [DE, DE + "?page=2"]}), "error"),
    "canonical.duplicate_tag": (_page(signals={"canonicals": [DE, DE]}), "warning"),
    "canonical.insecure": (
        _page(canonical="http://shop.example/de/", signals={"canonicals": ["http://shop.example/de/"]}),
        "error",
    ),
    "canonical.other_host": (
        _page(canonical="https://other.example/de/", signals={"canonicals": ["https://other.example/de/"]}),
        "warning",
    ),
    "headings.h1_missing": (_page(signals={"headings": {"h2": ["Brewing"]}}), "error"),
    "headings.h1_empty": (_page(signals={"headings": {"h1": [""]}}), "warning"),
    "headings.h1_multiple": (_page(signals={"headings": {"h1": ["Tee", "Mehr Tee"]}}), "warning"),
    "http.server_error": (_add("/broken", "failed", "http_error", 500), "error"),
    "http.client_error": (_add("/gone", "failed", "http_error", 404), "error"),
    "http.rate_limited": (_add("/busy", "failed", "http_error", 429), "warning"),
    "http.unreachable": (
        _add("/slow", "failed", "timeout", None, message="The site took too long to respond."),
        "warning",
    ),
    "http.too_large": (_add("/huge", "failed", "too_large", 200), "warning"),
    "http.slow": (lambda site: site.set_address("/de/", elapsed_ms=4_500), "warning"),
    "http.large_html": (_page(raw_bytes=2_500_000), "warning"),
    "images.alt_missing": (
        _images(Image(LOGO, "Logo", True, False), Image(ORIGIN + "/a.png", None, True, False)),
        "error",
    ),
    "images.no_src": (_images(Image(None, "Tea", True, False)), "error"),
    "images.missing_size": (_images(Image(LOGO, "Logo", False, False)), "warning"),
    "images.insecure": (_images(Image("http://cdn.example/a.png", "Tea", True, False)), "error"),
    "index.noindex": (_page(signals={"robots_meta": {"robots": ["noindex, follow"]}}), "warning"),
    "index.nofollow_page": (_page(signals={"x_robots_tag": "nofollow"}), "warning"),
    "index.robots_unreachable": (_context(robots_status="unreachable", robots_http_status=503), "error"),
    "index.robots_missing": (_context(robots_status="none", robots_http_status=404), "warning"),
    "index.site_http": (_context(site_origin="http://shop.example"), "warning"),
    "hreflang.invalid_code": (
        _page(signals={"hreflang": hreflang(("en-UK", ORIGIN + "/"), ("de", DE))}),
        "error",
    ),
    "hreflang.invalid_url": (
        _page(signals={"hreflang": hreflang(("de", DE), ("fr", "ftp://shop.example/fr/"))}),
        "error",
    ),
    "hreflang.duplicate_code": (
        _page(signals={"hreflang": hreflang(("de", DE), ("de", ORIGIN + "/de-de/"))}),
        "error",
    ),
    "hreflang.missing_self": (
        _page(signals={"hreflang": hreflang(("en", ORIGIN + "/"), ("fr", ORIGIN + "/fr/"))}),
        "warning",
    ),
    "hreflang.missing_x_default": (
        _page(signals={"hreflang": hreflang(("en", ORIGIN + "/"), ("de", DE))}),
        "warning",
    ),
    "hreflang.on_non_canonical": (
        _page(canonical=ORIGIN + "/", signals={"canonicals": [ORIGIN + "/"]}),
        "warning",
    ),
    "hreflang.lang_mismatch": (_page(language="fr"), "warning"),
    "links.site_variant": (_variant_links, "warning"),
    "meta.title_missing": (_page(title=None, title_count=0), "error"),
    "meta.title_empty": (_page(title=None, title_count=1), "error"),
    "meta.title_multiple": (_page(title_count=2), "error"),
    "meta.title_length": (_page(title="Tee"), "warning"),
    "meta.title_duplicate": (_page(title=HOME_TITLE.upper()), "error"),
    "meta.description_missing": (_page(description=None, description_count=0), "warning"),
    "meta.description_empty": (_page(description=None, description_count=1), "warning"),
    "meta.description_multiple": (_page(description_count=2), "error"),
    "meta.description_length": (_page(description="Grüner Tee."), "warning"),
    "meta.description_duplicate": (_page(description=HOME_DESCRIPTION), "warning"),
    "meta.lang_missing": (_page(language=None), "warning"),
    "meta.lang_invalid": (_page(language="de_DE"), "error"),
    "meta.viewport_missing": (_page(signals={"viewport": None}), "error"),
    "meta.viewport_invalid": (_page(signals={"viewport": "width=1024"}), "warning"),
    "meta.encoding_problem": (
        _page(signals={"problems": [DECODING_PROBLEM + "utf-8 and were replaced."]}),
        "error",
    ),
    "meta.social_missing": (_page(signals={"social": {"og:title": DE_TITLE}}), "warning"),
    "page.javascript_likely": (
        _page(signals={"javascript": {"dependence": "likely", "reasons": ["app root"], "text_words": 3}}),
        "warning",
    ),
    "redirect.loop": (_add("/round", "failed", "redirect_loop", 302, redirects=3), "error"),
    "redirect.limit": (_add("/far", "failed", "redirect_limit", 301, redirects=10), "error"),
    "redirect.chain": (lambda site: site.set_address("/old", redirects=2), "error"),
    "redirect.to_error": (
        _add("/to-gone", "failed", "http_error", 301, final_url=ORIGIN + "/gone", redirects=1),
        "error",
    ),
    "redirect.temporary": (lambda site: site.set_address("/old", http_status=302), "warning"),
    "redirect.not_followed": (
        _add("/away", "skipped", "outside_site", 301, final_url="https://elsewhere.example/"),
        "warning",
    ),
    "redirect.meta_refresh": (
        _page(signals={"meta_refresh": {"raw": "0; url=/", "delay": 0, "url": ORIGIN + "/"}}),
        "warning",
    ),
    "sitemap.none": (
        _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "default", "failed", 404, 0, "Not found.")),
        "warning",
    ),
    "sitemap.failed": (
        _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "failed", 500, 0, "Server error.")),
        "error",
    ),
    "sitemap.invalid": (
        _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "invalid", 200, 0, "Not XML.")),
        "error",
    ),
    "sitemap.not_in_robots": (
        _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "default", "read", 200, 2, None)),
        "warning",
    ),
    "sitemap.truncated": (
        _sitemap(
            SitemapRecord(
                ORIGIN + "/sitemap.xml",
                "robots",
                "read",
                200,
                MAX_LOCS,
                "Only the first addresses were read.",
            )
        ),
        "warning",
    ),
    "sitemap.other_host": (
        _sitemap(
            SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None),
            SitemapRecord("https://cdn.example/sitemap.xml", "robots", "skipped", None, 0, None),
        ),
        "warning",
    ),
    "schema.invalid_json": (
        _page(signals={"json_ld": {"blocks": 2, "invalid": 1, "types": ["Product"]}}),
        "error",
    ),
}


# Helpers for the rules on crawl records, extractor version 3 data, and across pages.

COPY = ORIGIN + "/de/?ref=nav"  # the healthy site's copy of the German page, canonical to it


def _listed(path, status="completed", reason=None, http=200, **extra):
    """An address listed in a sitemap."""

    def change(site):
        site.address(path, status, reason, http=http)
        site.set_address(path, in_sitemap=True, **extra)

    return change


def _robots(text):
    return _context(robots_copy=RobotsCopy("stored", text))


def _noindex(path="/de/", agent="robots"):
    return lambda site: site.set_page(path, signals={"robots_meta": {agent: ["noindex"]}})


def _canonical(url, path=COPY):
    return lambda site: site.set_page(path, canonical=url, signals={"canonicals": [url]})


def _both(*changes):
    def change(site):
        for one in changes:
            one(site)

    return change


def _linked_from_home(path, status, reason, http, **extra):
    def change(site):
        _add(path, status, reason, http, **extra)(site)
        site.link(site.url(path), site.find("/"))

    return change


def _copy_of_german_page(site):
    site.good_page(
        "/de/kopie", "Eine Kopie", "Eine Kopie der deutschen Seite, lang genug für die Regel.", "de"
    )
    site.set_page("/de/kopie", html_blob_id=site.pages[site.find("/de/").id].html_blob_id)


REPORTED |= {
    "redirect.https_downgrade": (
        lambda site: site.redirect(
            "/moved",
            301,
            DE,
            steps=2,
            redirect_chain=[
                {"url": ORIGIN + "/moved", "status": 301},
                {"url": "http://shop.example/de/", "status": 301},
                {"url": DE, "status": 200},
            ],
        ),
        "error",
    ),  # fmt: skip
    "index.robots_disallow_all": (_robots("User-agent: Googlebot\nDisallow: /\n"), "error"),
    "index.robots_home_blocked": (_robots("User-agent: *\nDisallow: /\nAllow: /de/\n"), "error"),
    "index.robots_blocked_linked": (
        _robots("User-agent: bingbot\nDisallow: /de/$\n\nUser-agent: *\nDisallow: /private/\n"),
        "warning",
    ),
    "index.noindex_conflict": (_noindex(), "error"),
    # Only a rel="nofollow" link reaches the German page.
    "links.sitemap_only": (
        _both(lambda site: site.links.pop(DE), lambda site: site.link_nofollow(DE, site.find("/"))),
        "warning",
    ),
    "headings.skipped_level": (
        _page(signals={"heading_order": {"levels": [1, 2, 4], "total": 3}}),
        "warning",
    ),
    "images.linked_no_name": (
        _page(
            signals={
                "image_links": {
                    "total": 2,
                    "unjudged": 0,
                    "unnamed_total": 1,
                    "unnamed": [{"href": DE, "images": [LOGO]}],
                }
            }
        ),
        "error",
    ),  # fmt: skip
    "resources.mixed_content": (
        _page(
            signals={
                "insecure_resources": {
                    "checked": 3,
                    "total": 1,
                    "items": [{"kind": "script", "url": "http://cdn.example/a.js"}],
                }
            }
        ),
        "error",
    ),  # fmt: skip
    "schema.over_limits": (
        _page(signals={"json_ld": json_ld(ORGANIZATION, blocks=2, oversized=1)}),
        "warning",
    ),
    "schema.missing_context": (
        _page(signals={"json_ld": json_ld({**ORGANIZATION, "context": {"kind": None, "value": None}})}),
        "warning",
    ),
    "schema.missing_type": (_page(signals={"json_ld": json_ld({**ORGANIZATION, "types": []})}), "warning"),
    "schema.incomplete": (
        _page(
            signals={
                "json_ld": json_ld(
                    {**ORGANIZATION, "types": ["Product"], "properties": ["name"], "properties_total": 1}
                )
            }
        ),
        "warning",
    ),  # fmt: skip
    "sitemap.entry_invalid": (
        _sitemap(
            SitemapRecord(
                ORIGIN + "/sitemap.xml",
                "robots",
                "read",
                200,
                2,
                None,
                2,
                [
                    {"url": "ftp://shop.example/a", "reason": "unreadable"},
                    {"url": "https://elsewhere.example/", "reason": "outside_site"},
                ],
                0,
            )
        ),
        "error",
    ),  # fmt: skip
    "sitemap.entry_error": (_listed("/gone", "failed", "http_error", 404), "error"),
    "sitemap.entry_redirect": (lambda site: site.set_address("/old", in_sitemap=True), "error"),
    "sitemap.entry_blocked": (_listed("/private/page", "skipped", "robots", None), "error"),
    "sitemap.entry_noindex": (_noindex(), "error"),
    "sitemap.entry_not_canonical": (lambda site: site.set_address(COPY, in_sitemap=True), "error"),
    "sitemap.page_missing": (lambda site: site.set_address("/de/", in_sitemap=False), "warning"),
    "canonical.target_error": (
        _both(_add("/gone", "failed", "http_error", 404), _canonical(ORIGIN + "/gone")),
        "error",
    ),
    "canonical.target_redirect": (_canonical(ORIGIN + "/old"), "error"),
    "canonical.target_noindex": (_noindex(), "error"),
    "canonical.target_blocked": (_canonical(ORIGIN + "/private/de/"), "error"),
    "canonical.chain": (_canonical(ORIGIN + "/", path="/de/"), "error"),
    "canonical.header_conflict": (_page("/", signals={"http_link": link_header(ORIGIN + "/en/")}), "error"),
    "hreflang.missing_return": (_page(signals={"hreflang": hreflang(("de", DE))}), "error"),
    "hreflang.target_error": (
        _both(
            _add("/fr/", "failed", "http_error", 404),
            _page("/", signals={"hreflang": [*HREFLANG, *hreflang(("fr", ORIGIN + "/fr/"))]}),
        ),
        "error",
    ),
    "hreflang.target_noindex": (_noindex(), "error"),
    "hreflang.target_not_canonical": (_canonical(COPY, path="/de/"), "error"),
    "links.broken_internal": (_linked_from_home("/gone", "failed", "http_error", 404), "error"),
    "links.to_redirect": (lambda site: site.link(ORIGIN + "/old", site.find("/")), "warning"),
    "page.exact_duplicate": (_copy_of_german_page, "error"),
    "links.deep_page": (lambda site: _chain(site), "warning"),
    # The German page is also linked with rel="nofollow" from its own parameter address.
    "links.nofollow_internal": (lambda site: site.link_nofollow(DE, site.find("/de/?ref=nav")), "warning"),
    "content.thin": (lambda site: _text(site, "/de/", text_of(simple_text(20, 9))), "warning"),
    "content.near_duplicate": (lambda site: _text(site, "/de/", site.texts[site.find("/").id]), "warning"),
    "content.readability": (lambda site: _text(site, "/", text_of(hard_text(160))), "warning"),
}


@pytest.mark.parametrize("rule_id", sorted(REPORTED))
def test_each_rule_reports_its_problem(rule_id):
    change, kind = REPORTED[rule_id]
    site = Site()
    change(site)
    ev = run(rule_id, site)
    assert len(ev.findings) == 1, ev.findings
    [finding] = ev.findings
    assert finding.kind == kind
    assert finding.severity == RULES[rule_id].severity  # not the home page: the rule's own severity
    assert finding.evidence and finding.fingerprint
    assert ev.state(True) == "issues"
    expected_subject = {"addresses": ("page", "group"), "site": ("site",), "resources": ("resource",)}
    assert finding.subject in expected_subject[RULES[rule_id].counts]


@pytest.mark.parametrize(
    ("rule_id", "change"),
    [
        ("http.server_error", lambda site: site.set_address("/", http_status=503)),
        (
            "http.client_error",
            lambda site: site.set_address("/", status="failed", reason="http_error", http_status=404),
        ),
        ("index.noindex", lambda site: site.set_page("/", signals={"x_robots_tag": "noindex"})),
        (
            "redirect.loop",
            lambda site: site.set_address("/", status="failed", reason="redirect_loop", http_status=301),
        ),
        (
            "redirect.to_error",
            lambda site: site.set_address("/", status="failed", reason="http_error", http_status=301),
        ),
    ],
)
def test_problems_on_the_home_page_are_critical(rule_id, change):
    site = Site()
    change(site)
    [finding] = run(rule_id, site).findings
    assert finding.severity == "critical" and finding.kind == "error"
    assert finding.url == ORIGIN + "/"


def test_evidence_names_what_was_found():
    site = Site()
    REPORTED["index.noindex"][0](site)
    [finding] = run("index.noindex", site).findings
    assert finding.evidence == {
        "appliesTo": ["all crawlers", "Googlebot", "Bingbot"],
        "metaTags": {"robots": ["noindex, follow"]},
        "xRobotsTag": None,
    }
    site = Site()
    REPORTED["hreflang.invalid_code"][0](site)
    [finding] = run("hreflang.invalid_code", site).findings
    assert finding.evidence["codes"]["items"] == [
        {"hreflang": "en-UK", "problem": "'UK' is not an ISO 3166-1 region code (the United Kingdom is GB)."}
    ]
    site = Site()
    REPORTED["redirect.to_error"][0](site)
    [finding] = run("redirect.to_error", site).findings
    assert finding.evidence["finalUrl"] == ORIGIN + "/gone" and finding.evidence["httpStatus"] == 301


def test_duplicate_groups_count_every_page_in_the_group():
    site = Site()
    site.good_page("/de/teil-2", DE_TITLE, "Another description long enough to be within the range.", "de")
    ev = run("meta.title_duplicate", site)
    [group] = ev.findings
    assert group.subject == "group" and group.evidence["pages"]["total"] == 2
    assert (ev.errors, ev.passed) == (2, 1)


def test_resource_and_site_findings_carry_their_address():
    site = Site()
    REPORTED["index.robots_unreachable"][0](site)
    [finding] = run("index.robots_unreachable", site).findings
    assert finding.subject == "resource" and finding.url == ORIGIN + "/robots.txt"
    assert finding.evidence["httpStatus"] == 503 and finding.crawl_url_id is None
    site = Site()
    REPORTED["index.site_http"][0](site)
    [finding] = run("index.site_http", site).findings
    assert finding.subject == "site" and finding.url == "http://shop.example"


# Cases that cannot be checked


# Rules that judge an address from the address itself and the stored robots.txt, so an address the
# crawl did not read is judged too.
JUDGED_FROM_THE_ADDRESS = {"index.robots_blocked_linked", "sitemap.entry_blocked"}


def _chain(site):
    """Pages four links deep: home, /a, /b, /c, /d."""
    previous = site.find("/")
    for path in ("/a", "/b", "/c", "/d"):
        address = site.good_page(path, f"Title {path}", f"Description of {path}", "en")
        site.link(site.url(path), previous)
        previous = address


def _text(site, path, text):
    site.texts[site.find(path).id] = text


def _unread(site, path, status, reason):
    """An address the crawl found through a link and a sitemap, but did not read."""
    site.address(path, status, reason, http=None)
    site.set_address(path, in_sitemap=True)


def test_addresses_the_crawl_did_not_read_are_not_checked_by_any_rule_about_addresses():
    site = Site()
    _unread(site, "/private", "skipped", "robots")
    _unread(site, "/late", "skipped", "page_limit")
    _unread(site, "/refused", "failed", "refused")
    for ev in evaluate(site.context()):
        if ev.rule.counts != "addresses":
            continue
        if ev.rule.id in JUDGED_FROM_THE_ADDRESS:
            assert ev.not_checked == 0 and quiet(ev), ev.rule.id  # none of them is blocked for search engines
            continue
        reasons = dict(ev.not_checked_reasons)
        assert reasons.get("blocked_by_robots") == 1 and reasons.get("not_crawled") == 1, ev.rule.id
        assert sum(reasons.values()) >= 3, ev.rule.id  # the refused address is never passed
        assert ev.state(True) == "incomplete", ev.rule.id


def test_a_page_that_timed_out_is_not_checked_except_by_the_rule_that_reports_it():
    site = Site()
    _unread(site, "/slow", "failed", "timeout")
    for ev in evaluate(site.context()):
        if ev.rule.counts != "addresses" or ev.rule.id in JUDGED_FROM_THE_ADDRESS:
            continue
        if ev.rule.id == "http.unreachable":
            assert ev.warnings == 1
        else:
            assert ev.not_checked_reasons["fetch_failed"] == 1, ev.rule.id


def test_rules_about_page_content_do_not_check_pages_that_likely_need_javascript():
    site = Site()
    site.set_page("/de/", signals={"javascript": {"dependence": "likely"}})
    skipped = {
        ev.rule.id for ev in evaluate(site.context()) if ev.not_checked_reasons.get("javascript_likely")
    }
    assert skipped == {
        "meta.title_missing", "meta.title_empty", "meta.title_length", "meta.title_duplicate",
        "meta.description_missing", "meta.description_empty", "meta.description_length",
        "meta.description_duplicate", "meta.social_missing", "headings.h1_missing",
        "headings.h1_empty", "headings.h1_multiple", "canonical.missing", "headings.skipped_level",
        "images.linked_no_name", "content.thin", "content.near_duplicate", "content.readability",
    }  # fmt: skip
    site.set_page("/de/", title=None, title_count=0)
    assert run("meta.title_missing", site).findings == []  # no title, but a script may set it
    assert run("page.javascript_likely", site).warnings == 1


NOT_CHECKED = {
    # Rules about the site or its files, which have their own subjects.
    "index.robots_unreachable": (
        _context(robots_status="not_fetched", robots_http_status=None),
        "robots_not_read",
    ),
    "index.robots_missing": (
        _context(robots_status="unreachable", robots_http_status=503),
        "robots_unreachable",
    ),
    "index.site_http": (_context(site_origin=""), "site_unknown"),
    "sitemap.none": (_context(sitemaps_done=False, sitemaps=[]), "sitemaps_not_read"),
    "sitemap.failed": (
        _sitemap(
            SitemapRecord(ORIGIN + "/sitemap-9.xml", "index", "skipped", None, 0, "Sitemap limit reached.")
        ),
        "sitemap_limit",
    ),
    "sitemap.invalid": (
        _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "failed", 500, 0, "Server error.")),
        "sitemap_unavailable",
    ),
    "sitemap.not_in_robots": (_context(robots_status="not_fetched"), "robots_not_read"),
    "sitemap.truncated": (_context(sitemaps_done=False), "sitemaps_not_read"),
    "sitemap.other_host": (_context(sitemaps_done=False), "sitemaps_not_read"),
    # Rules about addresses with a reason of their own.
    "http.client_error": (_add("/busy", "failed", "http_error", 429), "rate_limited"),
    "http.slow": (lambda site: site.set_address("/de/", elapsed_ms=None), "not_measured"),
    "images.alt_missing": (
        lambda site: site.set_images("/de/", Image(LOGO, "Logo", True, False), total=3),
        "images_truncated",
    ),
    "images.no_src": (
        lambda site: site.set_images("/de/", Image(LOGO, "Logo", True, False), total=3),
        "images_truncated",
    ),
    "images.missing_size": (
        lambda site: site.set_images("/de/", Image(LOGO, "Logo", True, False), total=3),
        "images_truncated",
    ),
    "images.insecure": (
        lambda site: site.set_images("/de/", Image(LOGO, "Logo", True, False), total=3),
        "images_truncated",
    ),
    "links.site_variant": (_page(links_total=900, links_stored=500), "links_truncated"),
    "meta.lang_invalid": (_page(language="x" * 40), "value_shortened"),
    "hreflang.invalid_code": (
        _page(signals={"hreflang": hreflang(("fil", DE), ("de", DE))}),
        "unverified_code",
    ),
    "schema.invalid_json": (  # an older extractor counted blocks too large to read as invalid
        _page(extractor_version="2", raw_bytes=1_500_000, signals={"json_ld": {"blocks": 1, "invalid": 1}}),
        "block_may_be_too_large",
    ),
    "redirect.to_error": (
        _add("/to-slow", "failed", "timeout", 301, final_url=ORIGIN + "/slow"),
        "target_unreadable",
    ),
}


NOT_CHECKED |= {
    "index.robots_disallow_all": (
        _context(records_version=None, robots_copy=RobotsCopy("not_recorded")),
        "not_recorded",
    ),
    "index.robots_home_blocked": (_context(robots_copy=RobotsCopy("not_stored")), "robots_copy_not_stored"),
    "index.robots_blocked_linked": (_context(robots_copy=RobotsCopy("unreadable")), "robots_copy_unreadable"),
    "sitemap.entry_invalid": (
        _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None)),  # not recorded
        "not_recorded",
    ),
    "sitemap.entry_blocked": (_context(robots_copy=RobotsCopy("not_recorded")), "not_recorded"),
    "redirect.https_downgrade": (_context(records_version=None), "not_recorded"),
    # Since rule set 3 the conflict rule does not read the sitemap records; what it cannot check is a
    # page the crawl did not read, which another page may name.
    "index.noindex_conflict": (
        lambda site: _unread(site, "/de/later", "skipped", "page_limit"),
        "not_crawled",
    ),
    "links.sitemap_only": (lambda site: site.set_address("/de/", in_sitemap=None), "not_recorded"),
    "headings.skipped_level": (_page(extractor_version="2"), "older_extractor"),
    "images.linked_no_name": (
        _page(signals={"image_links": {"total": 0, "unjudged": 1, "unnamed": [], "unnamed_total": 0}}),
        "image_links_not_judged",
    ),
    "resources.mixed_content": (_page(extractor_version="2"), "older_extractor"),
    "schema.over_limits": (_page(extractor_version="2"), "older_extractor"),
    "schema.missing_context": (
        _page(signals={"json_ld": json_ld(ORGANIZATION, items_total=60)}),
        "items_truncated",
    ),
    "schema.missing_type": (_page(extractor_version="2"), "older_extractor"),
    "schema.incomplete": (
        _page(
            signals={
                "json_ld": json_ld({**ORGANIZATION, "properties": ["name", "url"], "properties_total": 50})
            }
        ),
        "items_truncated",
    ),
    "sitemap.entry_error": (_listed("/late", "skipped", "page_limit", None), "not_crawled"),
    "sitemap.entry_redirect": (_listed("/late", "skipped", "page_limit", None), "not_crawled"),
    "sitemap.entry_noindex": (_listed("/late", "skipped", "page_limit", None), "not_crawled"),
    "sitemap.entry_not_canonical": (_listed("/late", "skipped", "page_limit", None), "not_crawled"),
    "sitemap.page_missing": (
        _sitemap(
            SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None, 0, [], 0),
            SitemapRecord(ORIGIN + "/sitemap-2.xml", "robots", "failed", 500, 0, "Server error.", 0, [], 0),
        ),
        "sitemap_unavailable",
    ),
    "canonical.target_error": (_canonical(ORIGIN + "/never-seen"), "target_not_crawled"),
    "canonical.target_redirect": (_canonical("https://other.example/de/"), "target_outside_site"),
    "canonical.target_noindex": (
        _both(_add("/late", "skipped", "page_limit", None), _canonical(ORIGIN + "/late")),
        "not_crawled",
    ),
    "canonical.target_blocked": (_context(robots_copy=RobotsCopy("unreadable")), "robots_copy_unreadable"),
    "canonical.chain": (_canonical(ORIGIN + "/never-seen"), "target_not_crawled"),
    "canonical.header_conflict": (_page("/", signals={"http_link": None}), "link_header_unknown"),
    "hreflang.missing_return": (
        _page(extractor_version="2", signals={"hreflang": hreflang(("de", DE))}),
        "older_extractor",
    ),
    "hreflang.target_error": (
        _page("/", signals={"hreflang": [*HREFLANG, *hreflang(("fr", ORIGIN + "/fr/"))]}),
        "target_not_crawled",
    ),
    "hreflang.target_noindex": (
        _page("/", signals={"hreflang": [*HREFLANG, *hreflang(("fr", "https://other.example/fr/"))]}),
        "target_outside_site",
    ),
    "hreflang.target_not_canonical": (
        _both(
            _add("/fr/", "skipped", "robots", None),
            _page("/", signals={"hreflang": [*HREFLANG, *hreflang(("fr", ORIGIN + "/fr/"))]}),
        ),
        "blocked_by_robots",
    ),  # fmt: skip
    "links.broken_internal": (_context(pages_removed=True), "pages_removed"),
    "links.to_redirect": (_context(pages_removed=True), "pages_removed"),
    "page.exact_duplicate": (_page(html_blob_id=None), "html_not_stored"),
    "links.deep_page": (_both(_chain, _context(coverage="partial")), "coverage_incomplete"),
    "links.nofollow_internal": (_context(coverage="partial"), "coverage_incomplete"),
    "content.thin": (lambda site: _text(site, "/de/", "content_unavailable"), "content_unavailable"),
    "content.near_duplicate": (
        lambda site: _text(site, "/de/", "content_unavailable"),
        "content_unavailable",
    ),
    "content.readability": (_page("/", language=None), "language_unknown"),
}


@pytest.mark.parametrize("rule_id", sorted(NOT_CHECKED))
def test_rules_say_what_they_could_not_check(rule_id):
    change, reason = NOT_CHECKED[rule_id]
    site = Site()
    change(site)
    ev = run(rule_id, site)
    assert ev.not_checked_reasons[reason] >= 1, dict(ev.not_checked_reasons)
    assert quiet(ev), ev.findings
    assert ev.state(True) in ("not_checked", "incomplete")


@pytest.mark.parametrize("rule_id", ["canonical.insecure", "images.insecure"])
def test_rules_about_https_pages_do_not_apply_to_http_addresses_even_unread(rule_id):
    site = Site()
    site.address("http://shop.example/late", "skipped", "page_limit", http=None)
    ev = run(rule_id, site)
    assert ev.not_applicable_reasons["page_not_https"] == 1 and ev.not_checked == 0


def test_unverifiable_language_codes_are_not_checked():
    site = Site()
    site.set_page("/de/", language="fil")
    ev = run("meta.lang_invalid", site)
    assert ev.not_checked_reasons["unverified_code"] == 1 and quiet(ev)


def test_an_unreadable_robots_txt_leaves_sitemap_listing_unknown():
    site = Site()
    site.robots_status = "unreachable"
    ev = run("sitemap.not_in_robots", site)
    assert ev.not_checked_reasons["robots_not_read"] == 1 and ev.state(True) == "not_checked"


# Cases that look like problems but are not


def _no_canonical_noindex(site):
    site.set_page("/de/", canonical=None, signals={"canonicals": [], "robots_meta": {"robots": ["noindex"]}})


def _http_page(site):
    site.good_page("http://shop.example/plain", "A plain page on http", DE_DESCRIPTION + " Plain.", "de")
    site.set_page("http://shop.example/plain", canonical="http://shop.example/plain",
                  signals={"canonicals": ["http://shop.example/plain"], "hreflang": []})  # fmt: skip
    site.set_images("http://shop.example/plain", Image("http://shop.example/a.png", "Tea", True, False))


FALSE_ALARMS = {
    "canonical.missing": _no_canonical_noindex,  # a noindex page needs no canonical
    "canonical.invalid": _page(signals={"canonicals": ["https://SHOP.example:443/de/#top"]}),
    "canonical.conflicting": _page(signals={"canonicals": [DE, "https://SHOP.EXAMPLE/de/#reviews"]}),
    "canonical.duplicate_tag": _page(
        signals={"canonicals": [DE, DE + "?page=2"]}
    ),  # reported as conflicting only
    "canonical.insecure": _http_page,  # an http page may name an http canonical
    "canonical.other_host": _page(signals={"canonicals": ["https://SHOP.example:443/de/"]}),
    "headings.h1_missing": _page(signals={"headings": {"h1": ["Tee"]}}),  # h2 missing is fine
    "headings.h1_empty": _page(signals={"headings": {"h1": ["", "Tee"]}}),
    "headings.h1_multiple": _page(signals={"headings": {"h2": ["Tee"]}}),  # no H1 is another rule
    "http.server_error": _add("/to-broken", "failed", "http_error", 301, final_url=ORIGIN + "/broken"),
    "http.client_error": _add("/members", "failed", "http_error", 403),  # a warning, not an error
    "http.rate_limited": _add("/down", "failed", "http_error", 503),
    "http.unreachable": _add("/refused", "failed", "refused", None),
    "http.too_large": _add("/late", "skipped", "page_limit", None),
    "http.slow": lambda site: site.set_address("/de/", elapsed_ms=3_000),
    "http.large_html": _page(raw_bytes=2_000_000),
    "images.alt_missing": _images(Image(ORIGIN + "/divider.png", "", True, False)),  # decorative
    "images.no_src": _images(Image(None, "Tea", True, True)),  # sources in srcset or <picture>
    "images.missing_size": _page(images_total=0),
    "images.insecure": _http_page,
    "index.noindex": _page(signals={"x_robots_tag": "otherbot: noindex"}),
    "index.nofollow_page": _page(signals={"robots_meta": {"otherbot": ["nofollow"]}}),
    "index.robots_unreachable": _context(robots_status="none", robots_http_status=404),
    "index.robots_missing": _context(robots_status="found", robots_http_status=200),
    "index.site_http": _variant_links,  # links to http pages do not make the site http
    "hreflang.invalid_code": _page(
        signals={
            "hreflang": hreflang(
                ("X-Default", ORIGIN + "/"),
                ("zh-Hant-TW", ORIGIN + "/tw/"),
                ("es-419", ORIGIN + "/la/"),
                ("EN-gb", ORIGIN + "/uk/"),
                ("de", DE),
            )
        }
    ),  # fmt: skip
    "hreflang.invalid_url": _page(
        signals={"hreflang": hreflang(("de", DE + "#top"), ("en", "https://SHOP.example/"))}
    ),
    "hreflang.duplicate_code": _page(
        signals={"hreflang": hreflang(("de", DE), ("DE", "https://SHOP.example/de/#x"))}
    ),
    "hreflang.missing_self": _page(
        signals={"hreflang": hreflang(("de", "https://shop.EXAMPLE:443/de/"), ("en", ORIGIN + "/"))}
    ),
    "hreflang.missing_x_default": _page(signals={"hreflang": hreflang(("de", DE))}),  # one language
    "hreflang.on_non_canonical": _page(signals={"canonicals": [DE + "#top"]}, canonical=DE + "#top"),
    "hreflang.lang_mismatch": _page(
        language="de-AT", signals={"hreflang": hreflang(("de-DE", DE), ("en", ORIGIN + "/"))}
    ),
    "links.site_variant": _page(links_total=0, links_stored=0),
    "meta.title_missing": _page(title=None, title_count=1),  # empty, not missing: another rule
    "meta.title_empty": _page(title=None, title_count=0),  # missing, not empty
    "meta.title_multiple": _page(title=None, title_count=0),
    "meta.title_length": _page(title="x" * 60),
    "meta.title_duplicate": _page(title=HOME_TITLE, signals={"robots_meta": {"robots": ["noindex"]}}),
    "meta.description_missing": _page(
        description=None, description_count=0, signals={"robots_meta": {"robots": ["noindex"]}}
    ),
    "meta.description_empty": _page(description=None, description_count=0),
    "meta.description_multiple": _page(description=None, description_count=0),
    "meta.description_length": _page(description="x" * 50),
    "meta.description_duplicate": _page(description=HOME_DESCRIPTION, canonical=ORIGIN + "/"),
    "meta.lang_missing": _page(language="de-CH"),
    "meta.lang_invalid": _page(language="zh-Hant"),
    "meta.viewport_missing": _page(signals={"viewport": "initial-scale=1"}),
    "meta.viewport_invalid": _page(signals={"viewport": "WIDTH = device-width; initial-scale=1"}),
    "meta.encoding_problem": _page(signals={"problems": ["The page has more than one <title>."]}),
    "meta.social_missing": _page(signals={"social": {"og:title": DE_TITLE, "og:image": LOGO}}),
    "page.javascript_likely": _page(signals={"javascript": {"dependence": "possible"}}),
    "redirect.loop": lambda site: site.address("/unchanged", "completed", None, http=304),  # not a redirect
    "redirect.limit": _add("/round", "failed", "redirect_loop", 302),
    "redirect.chain": _add("/round", "failed", "redirect_loop", 302, redirects=5),
    "redirect.to_error": _add("/away", "skipped", "outside_site", 301),
    "redirect.temporary": lambda site: site.set_address("/old", http_status=308),
    "redirect.not_followed": lambda site: site.set_address("/old", http_status=307),
    "redirect.meta_refresh": _page(
        signals={"meta_refresh": {"raw": "30", "delay": 30, "url": "https://SHOP.example/de/#top"}}
    ),
    "sitemap.none": _sitemap(
        SitemapRecord(ORIGIN + "/sitemap.xml", "default", "failed", 404, 0, None),
        SitemapRecord(ORIGIN + "/sitemap-news.xml", "robots", "read", 200, 3, None),
    ),  # fmt: skip
    "sitemap.failed": _sitemap(SitemapRecord(ORIGIN + "/sitemap.xml", "default", "failed", 404, 0, None)),
    "sitemap.invalid": _sitemap(
        SitemapRecord(ORIGIN + "/private.xml", "robots", "skipped", None, 0, ROBOTS_BLOCKED)
    ),
    "sitemap.not_in_robots": _context(robots_status="none", robots_http_status=404),
    "sitemap.truncated": _sitemap(
        SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, MAX_LOCS, None)
    ),
    "sitemap.other_host": _sitemap(
        SitemapRecord(ORIGIN + "/private.xml", "robots", "skipped", None, 0, ROBOTS_BLOCKED)
    ),
    "schema.invalid_json": _page(signals={"json_ld": {"blocks": 0, "invalid": 0}}),
}


FALSE_ALARMS |= {
    "redirect.https_downgrade": lambda site: site.set_address(
        "/old",
        redirect_chain=[
            {"url": "http://shop.example/old", "status": 301},
            {"url": ORIGIN + "/", "status": 200},
        ],
    ),  # from http up to https
    "index.robots_disallow_all": _robots(
        "User-agent: GPTBot\nDisallow: /\n\nUser-agent: *\nDisallow: /private/\n"
    ),
    "index.robots_home_blocked": _robots("User-agent: *\nDisallow: /\nAllow: /$\n"),  # the longer rule wins
    "index.robots_blocked_linked": _robots("User-agent: *\nDisallow: /de\nAllow: /de/\n"),
    "index.noindex_conflict": _noindex(COPY),  # named by no sitemap, canonical or hreflang
    # The German page is reached through a link to an old address that redirects to it.
    "links.sitemap_only": _both(
        lambda site: site.links.pop(DE),
        lambda site: site.redirect("/de-old", 301, DE),
        lambda site: site.link(ORIGIN + "/de-old", site.find("/")),
    ),
    # A page four links deep that the home page also links to directly is one click away.
    "links.deep_page": _both(_chain, lambda site: site.link(site.url("/d"), site.find("/"))),
    # A page's rel="nofollow" link to itself is not a link to another page.
    "links.nofollow_internal": lambda site: site.link_nofollow(DE, site.find("/de/")),
    # A short page that asks not to be indexed is not judged.
    "content.thin": _both(lambda site: _text(site, "/de/", text_of(simple_text(20, 9))), _noindex("/de/")),
    # Identical but very short texts are left to the thin-content rule.
    "content.near_duplicate": _both(
        lambda site: _text(site, "/", text_of(simple_text(30, 9))),
        lambda site: _text(site, "/de/", text_of(simple_text(30, 9))),
    ),
    # Hard text on the German page: only English is judged.
    "content.readability": lambda site: _text(site, "/de/", text_of(hard_text(160))),
    "headings.skipped_level": _page(
        signals={"heading_order": {"levels": [2, 3, 1, 2, 3, 2, 1, 2], "total": 8}}
    ),
    "images.linked_no_name": _page(
        signals={"image_links": {"total": 3, "unjudged": 0, "unnamed": [], "unnamed_total": 0}}
    ),  # three image links, each with a name
    "resources.mixed_content": _http_page,  # http pages are not applicable
    "schema.over_limits": _page(signals={"json_ld": json_ld(ORGANIZATION, blocks=2, invalid=1)}),
    "schema.missing_context": _page(
        signals={"json_ld": json_ld({**ORGANIZATION, "context": {"kind": "list", "value": None}})}
    ),
    "schema.missing_type": _page(
        signals={"json_ld": json_ld({**ORGANIZATION, "types": ["WebPage", "Thing"]})}
    ),
    "schema.incomplete": _page(
        signals={
            "json_ld": json_ld(
                {
                    **ORGANIZATION,
                    "types": ["Product"],
                    "properties": ["aggregateRating", "name"],
                    "properties_total": 2,
                }
            )
        }
    ),  # fmt: skip
    "sitemap.entry_invalid": _sitemap(
        SitemapRecord(ORIGIN + "/sitemap.xml", "robots", "read", 200, 2, None, 0, [], 0),
        SitemapRecord("https://cdn.example/sitemap.xml", "robots", "skipped", None, 0, None),
    ),
    "sitemap.entry_error": _listed("/unchanged", http=304),
    "sitemap.entry_redirect": _listed("/unchanged", http=304),
    "sitemap.entry_blocked": _listed("/privately"),  # Disallow: /private/ does not match it
    "sitemap.entry_noindex": _noindex(agent="otherbot"),
    "sitemap.entry_not_canonical": _page(canonical="https://SHOP.example/de/#top"),
    "sitemap.page_missing": _sitemap(
        SitemapRecord(ORIGIN + "/sitemap.xml", "default", "failed", 404, 0, None, 0, [], 0),
        SitemapRecord(ORIGIN + "/pages.xml", "robots", "read", 200, 2, None, 0, [], 0),
    ),  # a default address that does not exist leaves the sitemaps complete
    "canonical.target_error": _canonical(ORIGIN + "/old"),  # a redirect: its own rule
    "canonical.target_redirect": _canonical("https://SHOP.example/de/#top"),
    "canonical.target_noindex": _noindex(agent="otherbot"),
    "canonical.target_blocked": _robots("User-agent: GPTBot\nDisallow: /\n"),
    "canonical.chain": _page(canonical="https://SHOP.example/de/#top"),
    "canonical.header_conflict": _page("/", signals={"http_link": link_header("https://SHOP.example:443/")}),
    "hreflang.missing_return": _page(
        signals={
            "hreflang": hreflang(("de", DE)),
            "http_link": link_header(hreflang_entries=hreflang(("en", ORIGIN + "/"))),
        }
    ),  # the return link is in the HTTP header
    "hreflang.target_error": _page(
        "/", signals={"hreflang": [*HREFLANG, *hreflang(("fr", ORIGIN + "/old"))]}
    ),
    "hreflang.target_noindex": _noindex(agent="otherbot"),
    "hreflang.target_not_canonical": _page(canonical=DE + "#top"),
    "links.broken_internal": lambda site: site.address(
        "/gone", "failed", "http_error", http=404, source="sitemap"
    ),
    "links.to_redirect": _both(
        _add("/unchanged", "completed", None, 304),
        lambda site: site.link(ORIGIN + "/unchanged", site.find("/")),
    ),
    "page.exact_duplicate": lambda site: site.set_page(
        COPY, html_blob_id=site.pages[site.find("/de/").id].html_blob_id
    ),  # the copy names the German page as its canonical
}


@pytest.mark.parametrize("rule_id", sorted(FALSE_ALARMS))
def test_rules_stay_quiet_when_nothing_is_wrong(rule_id):
    site = Site()
    FALSE_ALARMS[rule_id](site)
    ev = run(rule_id, site)
    if rule_id == "http.client_error":
        assert [f.kind for f in ev.findings] == ["warning"] and ev.errors == 0
        return
    assert quiet(ev), ev.findings


@pytest.mark.parametrize("rule_id", ["meta.title_missing", "headings.h1_missing"])
def test_a_missing_element_a_script_may_add_is_a_warning_not_an_error(rule_id):
    site = Site()
    site.set_page("/de/", title=None, title_count=0, signals={
        "javascript": {"dependence": "possible"}, "headings": {}})  # fmt: skip
    [finding] = run(rule_id, site).findings
    assert finding.kind == "warning"


def test_meta_refresh_without_a_target_is_not_a_redirect():
    site = Site()
    site.set_page("/de/", signals={"meta_refresh": {"raw": "60", "delay": 60, "url": None}})
    assert quiet(run("redirect.meta_refresh", site))


def test_a_default_sitemap_that_does_not_exist_is_not_a_problem_but_a_listed_one_is():
    site = Site()
    FALSE_ALARMS["sitemap.failed"](site)
    ev = run("sitemap.failed", site)
    assert ev.not_applicable_reasons["no_default_sitemap"] == 1
    site.sitemaps = [SitemapRecord(ORIGIN + "/sitemap.xml", "default", "failed", 500, 0, None)]
    [finding] = run("sitemap.failed", site).findings
    assert finding.kind == "warning"  # a default address may simply not be used


def test_a_sitemap_address_that_cannot_be_read_is_an_error_where_it_is_listed():
    site = Site()
    site.sitemaps = [SitemapRecord("ftp://shop.example/sitemap.xml", "robots", "skipped", None, 0, None)]
    assert run("sitemap.failed", site).errors == 1
    assert quiet(run("sitemap.other_host", site))


def test_titles_at_the_limits_are_fine_and_just_outside_are_not():
    for title, warned in (("x" * 9, True), ("x" * 10, False), ("x" * 60, False), ("x" * 61, True)):
        site = Site()
        site.set_page("/de/", title=title)
        assert (run("meta.title_length", site).warnings == 1) is warned, title


# Language tags


def test_language_and_region_code_lists_are_complete():
    assert len(ISO_639_1) == 184 and len(ISO_3166_1) == 249
    assert {"en", "de", "zh", "he"} <= ISO_639_1 and {"GB", "US", "DE", "TW"} <= ISO_3166_1
    assert "UK" not in ISO_3166_1 and "EU" not in ISO_3166_1


@pytest.mark.parametrize(
    ("tag", "state"),
    [
        ("en", "valid"),
        ("EN-gb", "valid"),
        ("zh-Hant-TW", "valid"),
        ("es-419", "valid"),
        ("sr-Latn-RS", "valid"),
        ("de-DE-1996", "valid"),
        ("en-UK", "invalid"),
        ("en_US", "invalid"),
        ("english", "invalid"),
        ("xx", "invalid"),
        ("en-ZX", "invalid"),
        ("", "invalid"),
        ("en-EU", "valid"),
        ("iw", "deprecated"),
        ("in", "deprecated"),
        ("fil", "unverified"),
    ],
)
def test_language_tags(tag, state):
    assert check_tag(tag).state == state


# The extractor's own wording


def test_the_decoding_problem_matches_the_extractor():
    body = b"<html><head><title>Caf\xe9 \xff\xfe</title></head><body>x</body></html>"
    page = process_page(ORIGIN + "/", body, "utf-8")
    assert any(p.startswith(DECODING_PROBLEM) for p in page.problems), page.problems
    site = Site()
    site.set_page("/de/", signals={"problems": page.problems})
    assert run("meta.encoding_problem", site).errors == 1


# Every rule has all three kinds of case


def test_every_rule_has_a_reported_case_and_a_quiet_case():
    assert set(REPORTED) == set(RULES)
    assert set(FALSE_ALARMS) == set(RULES)


def test_every_rule_has_a_not_checked_case():
    about_addresses = {rule_id for rule_id, r in RULES.items() if r.counts == "addresses"}
    # Rules about addresses are all covered by the test of addresses the crawl did not read.
    assert (set(RULES) - about_addresses) | JUDGED_FROM_THE_ADDRESS <= set(NOT_CHECKED)


def test_every_rule_tracks_every_subject_in_every_case():
    changes = [change for change, _ in REPORTED.values()] + [change for change, _ in NOT_CHECKED.values()]
    changes += list(FALSE_ALARMS.values())
    for change in changes:
        site = Site()
        change(site)
        for ev in evaluate(site.context()):
            assert_tracked(ev, site.addresses)
