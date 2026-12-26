"""What crawls record for technical checks (extractor version 3 and crawl records version 1):
heading order, the HTTP Link header (also after a 304), JSON-LD block detail, insecure resources,
image-only links, redirect chains, sitemap membership and refused entries, and the stored copy of
robots.txt. Older crawls keep these as unknown. Local test website only; all content is synthetic.
"""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.checks.context import NOT_RECORDED, OLDER_EXTRACTOR, CrawlContext, Page, RobotsCopy, load
from app.crawling import definitions
from app.crawling.runner import SITEMAP_REJECTS_KEPT, SitemapEntries, page_facts, redirect_chain
from app.fetching.fetcher import FetchResult, Hop
from app.models import (
    ContentBlob,
    Crawl,
    CrawlSitemap,
    CrawlUrl,
    PageSnapshot,
    TechnicalCheckRun,
    TechnicalFinding,
    TechnicalRuleResult,
)
from app.processing import details
from app.processing.html import EXTRACTOR_VERSION, process_html
from app.storage import accounting, retention
from app.storage.content_store import BlobRef
from tests.test_crawl_storage import (
    assert_usage_matches_references,
    blob_files,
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

__all__ = ["client", "setup", "store"]  # fixtures shared with the other crawl tests

PAGE = "https://shop.example/tea/"


def page(body: str, head: str = "", url: str = PAGE):
    return process_html(url, f"<html><head><title>T</title>{head}</head><body>{body}</body></html>")


# Heading order


def test_headings_are_kept_in_page_order():
    found = page("<h2>B</h2><div><h1>A</h1><section><h4>D</h4></section></div><h2>E</h2>").heading_order
    assert found == {"levels": [2, 1, 4, 2], "total": 4}


def test_heading_order_survives_malformed_html_and_is_capped():
    malformed = page("<h1>Open<h3>Never closed<p><h2>After</div></span>").heading_order
    assert malformed["levels"][0] == 1 and set(malformed["levels"]) == {1, 2, 3}
    many = page("<h2>x</h2>" * (details.HEADING_ORDER_MAX + 5)).heading_order
    assert len(many["levels"]) == details.HEADING_ORDER_MAX and many["total"] == details.HEADING_ORDER_MAX + 5


# The HTTP Link header


def test_link_header_canonical_and_hreflang_are_resolved_against_the_page():
    raw = (
        '</tea/>; rel="canonical", <https://shop.example/de/tee/>; rel=alternate; hreflang="de", '
        '</fr/the/>; REL="Alternate"; HrefLang=fr-FR, <https://cdn.example/a.css>; rel=preload'
    )
    found = details.link_header(raw, "https://shop.example/tea/?x=1")
    assert found["canonicals"] == ["https://shop.example/tea/"]
    assert found["hreflang"] == [
        {"lang": "de", "url": "https://shop.example/de/tee/"},
        {"lang": "fr-FR", "url": "https://shop.example/fr/the/"},
    ]
    assert found["entries"] == 4 and found["unreadable"] == 0 and found["raw"] == raw


def test_link_header_commas_inside_addresses_and_quotes_do_not_split_entries():
    raw = '<https://shop.example/a,b>; rel="canonical"; title="one, two", <x>; rel="alternate canonical"'
    found = details.link_header(raw, PAGE)
    assert found["canonicals"] == ["https://shop.example/a,b", "https://shop.example/tea/x"]
    assert found["entries"] == 2


def test_a_malformed_or_missing_link_header_reports_nothing_invented():
    assert details.link_header(None, PAGE) == {
        "canonicals": [], "hreflang": [], "entries": 0, "unreadable": 0, "raw": None,
    }  # fmt: skip
    broken = details.link_header('https://no-angle-brackets.example; rel="canonical", <>; rel=next', PAGE)
    assert broken["canonicals"] == [] and broken["unreadable"] == 1 and broken["entries"] == 2
    huge = details.link_header("<" + "a" * 20_000 + '>; rel="canonical"', PAGE)
    assert len(huge["raw"]) == details.LINK_HEADER_MAX_CHARS and huge["canonicals"] == []


def test_the_link_header_is_unknown_when_a_304_left_it_out_of_an_older_copy():
    processed = page("<p>x</p>")
    known = page_facts(processed, {"link": '</a>; rel="canonical"'})["signals"]["http_link"]
    assert known["canonicals"] == ["https://shop.example/a"]
    assert page_facts(processed, {})["signals"]["http_link"]["canonicals"] == []  # known: no header
    assert page_facts(processed, {}, link_header_known=False)["signals"]["http_link"] is None


# Structured data


def test_json_ld_blocks_are_told_apart_valid_invalid_empty_and_oversized():
    oversized = "{" + '"a": 1,' * 200_000 + '"b": 2}'
    assert len(oversized) > details.JSON_LD_MAX_CHARS
    found = page(
        '<script type=\'application/ld+json\'>{"@context": "https://schema.org", "@type": "Product",'
        ' "name": "Sencha", "offers": {"@type": "Offer"}}</script>'
        "<script type='application/ld+json'>{broken</script>"
        "<script type='application/ld+json'>   </script>"
        f"<script type='application/ld+json'>{oversized}</script>"
    ).json_ld
    assert (found.blocks, found.invalid, found.oversized) == (4, 2, 1)
    assert [s["state"] for s in found.states] == ["valid", "invalid", "empty", "oversized"]
    assert found.types == ["Product", "Offer"]
    [item] = found.items
    assert item == {
        "block": 1,
        "types": ["Product"],
        "context": {"kind": "string", "value": "https://schema.org"},
        "properties": ["name", "offers"],
        "properties_total": 2,
    }


def test_json_ld_items_from_graphs_and_lists_with_missing_context_or_type():
    found = page(
        '<script type=\'application/ld+json\'>{"@context": {"@vocab": "https://schema.org/"}, "@graph": ['
        '{"@type": "Organization", "name": "Fernway"}, {"name": "No type"}]}</script>'
        '<script type=\'application/ld+json\'>[{"@type": ["Article", "NewsArticle"], "headline": "H"}]'
        "</script>"
    ).json_ld
    assert [(i["types"], i["context"]["kind"]) for i in found.items] == [
        (["Organization"], "object"),
        ([], "object"),  # no @type: recorded as such, for the rules to judge
        (["Article", "NewsArticle"], None),  # no @context at all
    ]
    assert found.invalid == 0 and found.oversized == 0 and found.items_total == 3


def test_json_ld_items_and_properties_are_capped_with_totals():
    many = ", ".join(f'{{"@type": "Thing", "p{n}": 1}}' for n in range(details.JSON_LD_MAX_ITEMS + 7))
    wide = ", ".join(f'"p{n:03}": 1' for n in range(details.JSON_LD_MAX_PROPERTIES + 3))
    found = page(
        f"<script type='application/ld+json'>[{many}]</script>"
        f'<script type=\'application/ld+json\'>{{"@type": "Thing", {wide}}}</script>'
    ).json_ld
    assert (
        len(found.items) == details.JSON_LD_MAX_ITEMS and found.items_total == details.JSON_LD_MAX_ITEMS + 8
    )
    narrow = process_html(
        PAGE, f'<script type=\'application/ld+json\'>{{"@type": "T", {wide}}}</script>'
    ).json_ld
    [item] = narrow.items
    assert len(item["properties"]) == details.JSON_LD_MAX_PROPERTIES
    assert item["properties_total"] == details.JSON_LD_MAX_PROPERTIES + 3


# Insecure resources


def test_insecure_scripts_stylesheets_and_frames_on_an_https_page():
    found = page(
        "<script src='http://cdn.example/app.js'></script><script src='https://cdn.example/ok.js'></script>"
        "<script src='//cdn.example/relative-scheme.js'></script><script>inline()</script>"
        "<iframe src='http://video.example/embed'></iframe><img src='http://cdn.example/i.png'>"
        "<script src='data:text/javascript,1'></script>",
        "<link rel='stylesheet' href='http://cdn.example/a.css'><link rel='preload' href='http://cdn.example/p.css'>"
        "<link rel='alternate stylesheet' href='/local.css'>",
    ).insecure_resources
    assert found["items"] == [
        {"kind": "script", "url": "http://cdn.example/app.js"},
        {"kind": "stylesheet", "url": "http://cdn.example/a.css"},
        {"kind": "iframe", "url": "http://video.example/embed"},
    ]
    assert found["total"] == 3 and found["checked"] == 6  # images are another rule; data: is skipped


def test_a_base_address_on_http_makes_relative_resources_insecure_and_http_pages_are_not_judged():
    found = page(
        "<script src='app.js'></script>", "<base href='http://shop.example/static/'>"
    ).insecure_resources
    assert found["items"] == [{"kind": "script", "url": "http://shop.example/static/app.js"}]
    assert (
        page("<script src='http://x.example/a.js'></script>", url="http://shop.example/").insecure_resources
        is None
    )


# Image-only links


def test_image_only_links_without_a_name_are_found():
    found = page(
        "<a href='/a'><img src='/arrow.png' alt=''></a>"  # empty alt: no name
        "<a href='/b'><img src='/b.png'></a>"  # no alt: no name
        "<a href='/c'><img src='/c.png' alt='Catalogue'></a>"
        "<a href='/d' aria-label='Delivery'><img src='/d.png' alt=''></a>"
        "<a href='/e' title='Events'><img src='/e.png'></a>"
        "<a href='/f'><img src='/f.png' aria-labelledby='cap'></a>"
        "<a href='/g'>Gifts <img src='/g.png' alt=''></a>"  # has text: not image-only
        "<a href='/h'><svg><title>Home</title></svg><img src='/h.png' alt=''></a>"  # the SVG title is text
        "<a href='/k'><svg viewBox='0 0 1 1'><path d='M0'/></svg><img src='/k.png' alt=''></a>"  # not judged
        "<a href='/i' aria-hidden='true'><img src='/i.png' alt=''></a>"  # hidden from assistive tech
        "<a href='/j'><img src='/j1.png' alt=''><img src='/j2.png' alt='Jasmine'></a>"
    ).image_links
    assert found["total"] == 7 and found["unjudged"] == 1 and found["unnamed_total"] == 2
    assert found["unnamed"] == [
        {"href": "https://shop.example/a", "images": ["https://shop.example/arrow.png"]},
        {"href": "https://shop.example/b", "images": ["https://shop.example/b.png"]},
    ]


def test_image_links_in_malformed_html_are_still_read():
    found = page("<a href='/x'><img src='/x.png' alt=''><p></a></div>").image_links
    assert found["unnamed_total"] == 1


# Redirect chains


def _result(*hops, final=None, outcome="ok") -> FetchResult:
    steps = [Hop(url=url, status=status) for url, status in hops]
    return FetchResult(
        requested_url=steps[0].url, final_url=final or steps[-1].url, outcome=outcome, message="", hops=steps
    )


def test_redirect_chains_record_every_step():
    assert redirect_chain(_result(("https://s.example/", 200))) is None
    assert redirect_chain(_result(("https://s.example/old", 304))) is None  # not modified: not a redirect
    chain = redirect_chain(
        _result(("https://s.example/a", 301), ("http://s.example/b", 302), ("https://s.example/c", 200))
    )
    assert chain == [
        {"url": "https://s.example/a", "status": 301},
        {"url": "http://s.example/b", "status": 302},  # an https to http step is visible
        {"url": "https://s.example/c", "status": 200},
    ]


def test_a_redirect_that_was_not_followed_ends_without_a_status():
    chain = redirect_chain(
        _result(("https://s.example/out", 302), final="https://elsewhere.example/", outcome="out_of_scope")
    )
    assert chain == [
        {"url": "https://s.example/out", "status": 302},
        {"url": "https://elsewhere.example/", "status": None},
    ]


# Refused sitemap entries


def test_refused_sitemap_entries_are_counted_and_the_first_kept():
    entries = SitemapEntries()
    for n in range(SITEMAP_REJECTS_KEPT + 25):
        entries.refuse(f"https://elsewhere.example/{n}", "outside_site", "Outside the site.")
    assert (
        entries.rejected == SITEMAP_REJECTS_KEPT + 25
        and len(entries.rejected_entries) == SITEMAP_REJECTS_KEPT
    )


# What checks can tell about older data


def test_older_pages_and_crawls_are_recognised():
    snapshot = Page(1, 1, 200, "ok", "2", "T", 1, None, {})
    assert not snapshot.extracted_by(3) and Page(1, 1, 200, "ok", "3", "T", 1, None, {}).extracted_by(3)
    context = CrawlContext(uuid.uuid4(), uuid.uuid4(), "owned", uuid.uuid4(), "complete", None, False, [], {})
    assert not context.recorded(1) and context.robots_copy() == RobotsCopy("not_recorded")
    context = CrawlContext(
        uuid.uuid4(), uuid.uuid4(), "owned", uuid.uuid4(), "complete", None, False, [], {},
        records_version=1, robots_status="none",
    )  # fmt: skip
    assert context.recorded(1) and context.robots_copy().state == "no_file"
    assert (OLDER_EXTRACTOR, NOT_RECORDED) == ("older_extractor", "not_recorded")


def test_search_engine_rules_come_from_the_stored_robots_txt():
    text = (
        "User-agent: *\nDisallow: /private/\n\nUser-agent: Googlebot\nDisallow: /no-google/\n\n"
        "User-agent: Bingbot\nUser-agent: Slurp\nDisallow: /\n\nUser-agent: Googlebot-Image\nDisallow: /\n"
    )
    context = CrawlContext(
        uuid.uuid4(), uuid.uuid4(), "owned", uuid.uuid4(), "complete", None, False, [], {},
        records_version=1, robots_status="found", robots_copy_loaded=RobotsCopy("stored", text),
    )  # fmt: skip
    google, bing, anyone = (
        context.robots_for("googlebot"),
        context.robots_for("bingbot"),
        context.robots_for("*"),
    )
    assert google.group == "googlebot" and not google.allows("/no-google/x") and google.allows("/private/x")
    assert bing.group == "bingbot" and not bing.allows("/")
    assert not anyone.allows("/private/x") and anyone.allows("/no-google/x")
    unknown = CrawlContext(
        uuid.uuid4(), uuid.uuid4(), "owned", uuid.uuid4(), "complete", None, False, [], {},
        robots_copy_loaded=RobotsCopy("not_recorded"),
    )  # fmt: skip
    assert unknown.robots_for("googlebot") is None


# Crawls of the local test website


def records_site(shop, other_origin) -> None:
    shop.state.home_mode = "records"
    shop.state.sitemap_mode = "records"
    shop.state.robots_mode = "search_engines"
    shop.state.other_origin = other_origin


def crawl_records(client, org, site, settings, store, **overrides) -> dict:
    started = start(client, org, site)
    assert run(settings, store, **overrides)
    return get(client, org, started["id"])


def test_a_crawl_records_redirect_chains_sitemap_membership_and_robots(
    client, setup, settings, db, shop, store, other_origin, shop_origin
):
    records_site(shop, other_origin)
    org, site = setup
    body = crawl_records(client, org, site, settings, store)
    assert body["status"] == "completed"
    crawl = db.get(Crawl, uuid.UUID(body["id"]))
    db.refresh(crawl)
    assert crawl.records_version == definitions.RECORDS_VERSION

    chain = row_for(db, body["id"], "/rec/chain-start")
    assert chain.redirects == 2 and chain.redirect_chain == [
        {"url": shop_origin + "/rec/chain-start", "status": 301},
        {"url": shop_origin + "/rec/chain-mid", "status": 302},
        {"url": shop_origin + "/rec/chain-end", "status": 200},
    ]
    outside = row_for(db, body["id"], "/rec/to-outside")
    assert outside.redirect_chain == [
        {"url": shop_origin + "/rec/to-outside", "status": 302},
        {"url": other_origin + "/", "status": None},
    ]
    assert row_for(db, body["id"], "/rec/linked").redirect_chain is None

    # The home page was found first as the seed, then listed in the sitemap: it is marked as listed.
    assert row_for(db, body["id"], "/").source == "seed" and row_for(db, body["id"], "/").in_sitemap is True
    assert row_for(db, body["id"], "/rec/listed-only").in_sitemap is True
    assert row_for(db, body["id"], "/rec/chain-start").in_sitemap is True
    assert row_for(db, body["id"], "/rec/linked").in_sitemap is False
    [sitemap] = db.scalars(select(CrawlSitemap).where(CrawlSitemap.crawl_id == crawl.id)).all()
    assert (sitemap.entries, sitemap.rejected, sitemap.not_recorded) == (6, 3, 0)
    assert sorted(e["reason"] for e in sitemap.rejected_entries) == [
        "outside_site",
        "unreadable",
        "unreadable",
    ]
    assert {"url": "https://elsewhere.example/page", "reason": "outside_site"}.items() <= next(
        e for e in sitemap.rejected_entries if e["reason"] == "outside_site"
    ).items()

    # robots.txt is stored in the organization's own content, and read back for search engines.
    blob = db.get(ContentBlob, crawl.robots_blob_id)
    assert (blob.organization_id, blob.mode) == (org.id, "owned")
    assert blob.sha256 in blob_files(store, org)
    context = load(db, crawl)
    context.store = store
    assert context.robots_copy().state == "stored" and "Googlebot" in context.robots_copy().text
    assert not context.robots_for("googlebot").allows("/no-google/page")
    assert not context.robots_for("bingbot").allows("/rec/linked")
    assert context.robots_for("zoiquestbot").allows("/no-google/page")  # the * group
    by_url = {a.url: a for a in context.addresses}
    assert by_url[shop_origin + "/rec/chain-start"].redirect_chain[1]["status"] == 302
    assert by_url[shop_origin + "/"].in_sitemap is True
    assert context.sitemaps[0].rejected == 3
    assert_usage_matches_references(db, org)


def test_stored_pages_carry_version_3_details_and_the_link_header(
    client, setup, settings, db, shop, store, other_origin
):
    records_site(shop, other_origin)
    org, site = setup
    body = crawl_records(client, org, site, settings, store)
    origin = site.origin

    found = snapshot_for(db, body["id"], "/rec/details")
    assert found.extractor_version == EXTRACTOR_VERSION
    signals = found.signals
    assert signals["heading_order"] == {"levels": [1, 3, 2], "total": 3}
    assert [s["state"] for s in signals["json_ld"]["states"]] == ["valid", "invalid"]
    assert signals["json_ld"]["items"][0]["types"] == ["Product"]
    assert signals["image_links"]["total"] == 2 and signals["image_links"]["unnamed_total"] == 1
    assert signals["image_links"]["unnamed"][0]["images"] == [origin + "/img/arrow.png"]
    assert signals["insecure_resources"] is None  # the test website is served over http
    assert signals["http_link"]["canonicals"] == [] and signals["http_link"]["raw"] is None

    header = snapshot_for(db, body["id"], "/rec/link-header").signals["http_link"]
    assert header["canonicals"] == [origin + "/rec/canonical-target"]
    assert header["hreflang"] == [{"lang": "de", "url": origin + "/rec/de"}]


@pytest.mark.parametrize("link_on_304", [True, False])
def test_a_304_keeps_the_link_header_from_the_answer_or_the_stored_copy(
    client, setup, settings, db, shop, store, other_origin, link_on_304
):
    records_site(shop, other_origin)
    org, site = setup
    crawl_records(client, org, site, settings, store)
    shop.state.link_on_304 = link_on_304
    second = crawl_records(client, org, site, settings, store)
    snapshot = snapshot_for(db, second["id"], "/rec/link-header")
    assert snapshot.not_modified and snapshot.extractor_version == EXTRACTOR_VERSION
    assert snapshot.signals["http_link"]["canonicals"] == [site.origin + "/rec/canonical-target"]


def test_a_304_on_a_copy_stored_before_the_link_header_was_recorded_leaves_it_unknown(
    client, setup, settings, db, shop, store, other_origin
):
    records_site(shop, other_origin)
    org, site = setup
    first = crawl_records(client, org, site, settings, store)
    older = snapshot_for(db, first["id"], "/rec/link-header")
    stored = dict(older.signals)
    stored.pop("http_link")  # as a copy stored by extractor version 2 looks
    db.execute(
        update(PageSnapshot).where(PageSnapshot.id == older.id).values(signals=stored, extractor_version="2")
    )
    db.commit()
    shop.state.link_on_304 = False
    second = crawl_records(client, org, site, settings, store)
    snapshot = snapshot_for(db, second["id"], "/rec/link-header")
    assert snapshot.not_modified and snapshot.signals["http_link"] is None  # unknown, not "no header"
    assert snapshot.extractor_version == EXTRACTOR_VERSION  # read again by the current extractor


def test_entries_left_out_by_the_discovery_limit_are_counted(
    client, setup, settings, db, shop, store, other_origin
):
    records_site(shop, other_origin)
    org, site = setup
    body = crawl_records(client, org, site, settings, store, crawl_max_discovered=2)
    [sitemap] = db.scalars(select(CrawlSitemap).where(CrawlSitemap.crawl_id == uuid.UUID(body["id"]))).all()
    assert sitemap.not_recorded == 1  # three addresses of the site listed, two recorded
    assert sitemap.rejected == 3


def test_a_robots_txt_that_cannot_be_stored_never_stops_the_crawl(
    client, setup, settings, db, shop, store, other_origin
):
    records_site(shop, other_origin)
    org, site = setup
    real_put, puts = store.put, []

    def put(*args, **kwargs):
        puts.append(1)
        if len(puts) == 1:  # robots.txt is stored first
            raise OSError("simulated disk error")
        return real_put(*args, **kwargs)

    store.put = put
    body = crawl_records(client, org, site, settings, store)
    assert body["status"] == "completed"
    crawl = db.get(Crawl, uuid.UUID(body["id"]))
    db.refresh(crawl)
    assert crawl.robots_status == "found" and crawl.robots_blob_id is None
    assert crawl.robots_rules["group"] == "*"  # the rules read at crawl time were kept
    context = load(db, crawl)
    assert context.robots_copy().state == "not_stored"
    assert_usage_matches_references(db, org)


def test_older_crawls_keep_their_records_unknown(client, setup, settings, db, shop, store, other_origin):
    records_site(shop, other_origin)
    org, site = setup
    body = crawl_records(client, org, site, settings, store)
    crawl_id = uuid.UUID(body["id"])
    # As a crawl made before these were recorded: what the upgrade leaves in its rows.
    db.execute(update(Crawl).where(Crawl.id == crawl_id).values(records_version=None, robots_blob_id=None))
    db.execute(
        update(CrawlUrl).where(CrawlUrl.crawl_id == crawl_id).values(redirect_chain=None, in_sitemap=None)
    )
    db.execute(
        update(CrawlSitemap)
        .where(CrawlSitemap.crawl_id == crawl_id)
        .values(rejected=None, rejected_entries=None, not_recorded=None)
    )
    db.commit()
    context = load(db, db.get(Crawl, crawl_id))
    assert not context.recorded(1) and context.robots_copy().state == "not_recorded"
    assert all(a.in_sitemap is None and a.redirect_chain is None for a in context.addresses)
    assert context.sitemaps[0].rejected is None and context.sitemaps[0].not_recorded is None
    from tests.test_checks_runs import check

    assert check(crawl_id).status == "completed"  # the existing rules run unchanged


def test_robots_copies_stay_in_each_organizations_own_content(
    client, db, settings, shop, shop_origin, store, other_origin
):
    records_site(shop, other_origin)
    (email_a, org_a, site_a), (email_b, org_b, site_b) = two_organizations(db, shop_origin)
    crawl_a = start_as(client, email_a, org_a, site_a)
    assert run(settings, store)
    crawl_b = start_as(client, email_b, org_b, site_b)
    assert run(settings, store)
    a, b = db.get(Crawl, uuid.UUID(crawl_a["id"])), db.get(Crawl, uuid.UUID(crawl_b["id"]))
    db.refresh(a)
    db.refresh(b)
    blob_a, blob_b = db.get(ContentBlob, a.robots_blob_id), db.get(ContentBlob, b.robots_blob_id)
    assert (
        blob_a.id != blob_b.id and blob_a.sha256 == blob_b.sha256
    )  # same file, stored once per organization
    assert (blob_a.organization_id, blob_b.organization_id) == (org_a.id, org_b.id)
    assert blob_a.sha256 in blob_files(store, org_a) and blob_b.sha256 in blob_files(store, org_b)

    # The database refuses a crawl pointing at another organization's copy, or at public content.
    with pytest.raises(IntegrityError):
        db.execute(update(Crawl).where(Crawl.id == a.id).values(robots_blob_id=blob_b.id))
    db.rollback()
    accounting.lock_usage(db, org_a.id, "public")
    public = accounting.record_blob(db, org_a.id, "public", BlobRef(blob_a.sha256, 10, 10, True))
    db.commit()
    with pytest.raises(IntegrityError):
        db.execute(update(Crawl).where(Crawl.id == a.id).values(robots_blob_id=public))
    db.rollback()


def test_retention_keeps_the_robots_copy_with_the_summary_and_releases_it_with_the_crawl(
    client, setup, settings, db, shop, store, other_origin
):
    records_site(shop, other_origin)
    org, site = setup
    body = crawl_records(client, org, site, settings, store)
    crawl = db.get(Crawl, uuid.UUID(body["id"]))
    db.refresh(crawl)
    robots_blob = crawl.robots_blob_id

    item = retention.PagesToRemove(crawl.id, org.id, "owned", "expired")
    released = retention.remove_pages(db, item, datetime.now(UTC))
    assert released is not None and released.pages > 0
    assert db.get(ContentBlob, robots_blob) is not None  # kept: it belongs to the crawl's summary
    accounting.lock_usage(db, org.id, "owned")
    assert accounting.release_blobs(db, org.id, "owned") == []  # nothing else is unreferenced
    db.commit()

    assert retention.remove_summary(db, crawl.id)
    accounting.lock_usage(db, org.id, "owned")
    freed = accounting.release_blobs(db, org.id, "owned")
    db.commit()
    assert len(freed) == 1 and db.get(ContentBlob, robots_blob) is None  # released with the crawl
    assert_usage_matches_references(db, org)


# Checks on the recorded data


def check_results(db, crawl_id: str) -> tuple[dict[str, list], dict[str, TechnicalRuleResult]]:
    """The crawl's findings by rule, and its rule results, from the run the worker stored."""
    db.expire_all()
    run = db.scalar(select(TechnicalCheckRun).where(TechnicalCheckRun.crawl_id == uuid.UUID(crawl_id)))
    assert run is not None and run.status == "completed"
    findings: dict[str, list] = {}
    for finding in db.scalars(select(TechnicalFinding).where(TechnicalFinding.run_id == run.id)):
        findings.setdefault(finding.rule_id, []).append(finding)
    results = {
        r.rule_id: r
        for r in db.scalars(select(TechnicalRuleResult).where(TechnicalRuleResult.run_id == run.id))
    }
    return findings, results


def test_checks_on_a_recorded_crawl_use_its_records_and_page_details(
    client, setup, settings, db, shop, store, other_origin, shop_origin
):
    """Checked against the records site: robots.txt blocks everything for Bingbot (and Slurp) only;
    /rec/chain-start redirects twice and is listed in the sitemap; /rec/details skips from h1 to h3,
    has a Product without offers, an invalid JSON-LD block and an image link with an empty alt;
    /rec/link-header sends its canonical only in the HTTP Link header, naming a page the crawl did
    not reach; the sitemap refuses three entries."""
    records_site(shop, other_origin)
    org, site = setup
    body = crawl_records(client, org, site, settings, store)
    findings, results = check_results(db, body["id"])

    def paths(rule_id):
        return sorted("/" + f.url.split("/", 3)[3] for f in findings.get(rule_id, []))

    [disallow] = findings["index.robots_disallow_all"]
    assert disallow.evidence["blocked"] == [{"crawler": "Bingbot", "group": "bingbot", "rule": "Disallow: /"}]
    # Only Bingbot is blocked from these addresses, by its whole-site rule, which the finding above
    # reports once: the address rules leave them out instead of repeating it.
    assert "/rec/linked" not in paths("index.robots_blocked_linked")
    assert results["index.robots_blocked_linked"].not_applicable_reasons["whole_site_blocked"] >= 1
    assert paths("sitemap.entry_blocked") == []
    assert results["sitemap.entry_blocked"].not_applicable_reasons["whole_site_blocked"] == 3
    [chain] = findings["redirect.chain"]
    assert [step["status"] for step in chain.evidence["chain"]] == [301, 302, 200]
    assert results["redirect.https_downgrade"].state == "passed"  # http only: nothing to downgrade
    assert paths("sitemap.entry_redirect") == ["/rec/chain-start"]
    [refused] = findings["sitemap.entry_invalid"]
    assert refused.subject == "resource" and refused.evidence["refused"]["total"] == 3
    assert paths("sitemap.page_missing") == ["/rec/chain-end", "/rec/details", "/rec/linked"]
    assert paths("headings.skipped_level") == ["/rec/details"]
    assert paths("images.linked_no_name") == ["/rec/details"]
    assert paths("schema.invalid_json") == ["/rec/details"]
    [product] = findings["schema.incomplete"]
    assert product.evidence["items"]["items"][0]["missing"] == ["offers or review or aggregateRating"]
    assert "/rec/link-header" not in paths("canonical.missing")  # its canonical is in the header
    assert results["canonical.target_error"].not_checked_reasons == {"target_not_crawled": 1}
    assert results["hreflang.missing_return"].not_checked_reasons == {"target_not_crawled": 1}
    to_redirect = {
        "/" + f.url.split("/", 3)[3]: f.evidence["linkedFrom"] for f in findings["links.to_redirect"]
    }
    assert to_redirect == {
        "/rec/chain-start": {"items": [shop_origin + "/"], "total": 1},
        "/rec/to-outside": {"items": [shop_origin + "/"], "total": 1},
    }
    assert results["links.broken_internal"].not_checked_reasons == {"redirect_not_followed": 1}
    assert results["resources.mixed_content"].state == "not_applicable"  # an http site


def test_an_organization_sees_only_its_own_links_and_findings(
    client, setup, settings, db, shop, store, other_origin, shop_origin
):
    records_site(shop, other_origin)
    (email_a, org_a, site_a), (email_b, org_b, site_b) = two_organizations(db, shop_origin)
    crawl_a = start_as(client, email_a, org_a, site_a)
    assert run(settings, store)
    crawl_b = start_as(client, email_b, org_b, site_b)
    assert run(settings, store)
    a = db.get(Crawl, uuid.UUID(crawl_a["id"]))
    context = load(db, a)
    links = context.internal_links()
    assert links[shop_origin + "/rec/linked"].pages == 2  # the home page and /rec/details, in this crawl
    a_ids = {address.id for address in context.addresses}
    assert all(set(sources.first) <= a_ids for sources in links.values())
    # The same crawl under the other organization's id finds no links: the query is filtered by both.
    context.organization_id, context.internal_links_loaded = org_b.id, None
    assert context.internal_links() == {}
    for crawl, org in ((crawl_a, org_a), (crawl_b, org_b)):
        findings, _ = check_results(db, crawl["id"])
        assert all(f.organization_id == org.id for rule in findings.values() for f in rule)
