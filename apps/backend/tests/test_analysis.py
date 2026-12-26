"""The analysis of a finished crawl (app.analysis), read through the API, on a small tea shop whose
topics, links and indexability are known (tests.support.local_site.ANALYSIS_PAGES). Missing figures
are null, never zero; a failed analysis is not retried in a loop; other organizations see nothing."""

from collections import Counter
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import select

from app.analysis import VERSION, engine, service
from app.models import Crawl, CrawlAnalysis
from app.worker import analyse_idle
from tests.test_checks_runs import crawl_without_checks
from tests.test_crawls import ADMIN, OUTSIDER, client, crawl_and_run, make_runner, setup, start

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}


def tea_shop(shop) -> None:
    shop.state.home_mode = "analysis"
    shop.state.sitemap_mode = "missing"


def path_of(url: str) -> str:
    return "/" + url.split("/", 3)[3]


def analysis(client, org, crawl_id) -> dict:
    response = client.get(f"/v1/orgs/{org.id}/crawls/{crawl_id}/analysis", headers=H)
    assert response.status_code == 200, response.text
    return response.json()


def all_pages(client, org, crawl_id, **params) -> list[dict]:
    items, offset = [], 0
    while True:
        query = {**params, "offset": offset, "limit": 4}
        body = client.get(
            f"/v1/orgs/{org.id}/crawls/{crawl_id}/analysis/pages", params=query, headers=H
        ).json()
        items += body["items"]
        offset += 4
        if offset >= body["total"]:
            return items


def test_the_overview_counts_what_the_crawl_fetched(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    body = analysis(client, org, crawl["id"])
    assert (body["state"], body["version"], body["currentVersion"]) == ("completed", VERSION, VERSION)
    assert body["coverage"]["state"] == "complete" and body["data"]["certain"] is True
    o = body["data"]["overview"]
    fetched = o["fetched"]
    assert (fetched["pagesRead"], fetched["redirects"], fetched["httpErrors"], fetched["queued"]) == (
        12,
        1,
        1,
        0,
    )
    assert {c["class"]: c["addresses"] for c in o["status"]["classes"]} == {
        "2xx": 12,
        "3xx": 1,
        "4xx": 1,
        "5xx": 0,
    }
    assert {c["status"]: c["addresses"] for c in o["status"]["codes"]} == {200: 12, 301: 1, 404: 1}
    states = {s["state"]: s["addresses"] for s in o["indexability"]["states"] if s["addresses"]}
    assert states == {"indexable": 10, "noindex": 1, "canonicalised": 1, "redirect": 1, "client_error": 1}
    assert o["indexability"]["known"] == 14
    # An http site's pages record no insecure resources: the question does not arise, so it is not 0.
    assert o["https"] == {
        "site": "http",
        "pagesHttps": 0,
        "pagesHttp": 12,
        "pagesWithInsecureResources": None,
    }
    data = o["structuredData"]
    assert (data["pagesRead"], data["pagesWithJsonLd"], data["pagesWithInvalidJsonLd"]) == (12, 1, 0)
    assert data["types"] == [{"type": "Organization", "pages": 1}]
    assert o["responseTime"]["count"] == 12 and o["htmlSize"]["count"] == 12
    assert sum(b["pages"] for b in o["mainTextWords"]["buckets"]) == o["mainTextWords"]["count"] == 12
    assert "not a page-load time" in o["responseTime"]["basis"]
    # Nothing was rendered or verified in this run: missing, never zero.
    assert o["rendering"] is None and o["verification"] is None


def test_link_importance_and_weakly_linked_pages(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    links = analysis(client, org, crawl["id"])["data"]["links"]
    assert links["certain"] is True and links["pages"] == 12
    top = links["important"][0]
    assert path_of(top["url"]) == "/" and top["score"] == 100.0
    # Every page links home, so home holds the most link value; the rest score below it.
    assert all(i["score"] < 100.0 for i in links["important"][1:])
    weak = {path_of(i["url"]): i["inbound"] for i in links["weak"]["items"]}
    # Indexable pages with one followed internal link: noindex and canonicalised pages are left out.
    assert weak == {"/an/oolong": 1, "/an/story": 1, "/an/gifts": 1, "/an/kiln": 1, "/an/storage": 1}
    assert links["weak"]["total"] == 5
    assert sum(b["pages"] for b in links["inboundDistribution"]) == 11  # every page but home


def test_content_topics_title_misses_and_related_pages(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    content = analysis(client, org, crawl["id"])["data"]["content"]
    assert (content["englishPages"], content["otherLanguagePages"], content["evaluated"]) == (12, 0, True)
    assert content["notEvaluatedReason"] is None

    # Porcelain is among the strongest terms of three pages, and no title or first heading names it.
    assert content["topicsWithoutPageEvaluated"] is True and content["topicsWithoutPageReason"] is None
    topics = {t["term"]: t for t in content["topicsWithoutPage"]}
    assert "porcelain" in topics and topics["porcelain"]["pages"] == 3
    assert {path_of(e["url"]) for e in topics["porcelain"]["examples"]} == {
        "/an/story",
        "/an/teaware",
        "/an/gifts",
    }
    named = {"green", "oolong", "black", "brewing", "storage", "leafline", "teaware", "gift", "kiln"}
    assert not named & set(topics), "a term some title or first heading names is not a topic without a page"

    # Only the kiln page's title misses its topic, which its heading and text confirm. The story and
    # teaware pages are mostly about porcelain, but their own headings do not say so: not flagged.
    misses = content["titleMisses"]
    assert [path_of(m["url"]) for m in misses["items"]] == ["/an/kiln"] and misses["total"] == 1
    assert misses["items"][0]["mainTerms"][0] == "kiln" and misses["items"][0]["title"] == "Visit us"

    related = content["relatedNotLinked"]
    pairs = {frozenset(path_of(p["url"]) for p in item["pages"]): item for item in related["items"]}
    # Teaware and gift sets are both mostly about porcelain, and neither links to the other.
    teaware_gifts = frozenset(("/an/teaware", "/an/gifts"))
    assert teaware_gifts in pairs and "porcelain" in pairs[teaware_gifts]["sharedTerms"]
    # Pages that link to each other are never suggested (story links to teaware); nor are pages too
    # short to judge (storage), nor pages that only share a kind of subject (green tea and oolong).
    for linked in (("/an/story", "/an/teaware"), ("/an/green", "/an/brewing"), ("/an/green", "/an/oolong")):
        assert frozenset(linked) not in pairs
    assert all("/an/storage" not in pair for pair in pairs)
    assert all(0.30 <= item["similarity"] < 0.90 for item in related["items"])
    assert related["comparedPages"] == 8

    readability = content["readability"]
    assert readability["count"] == 9  # pages with at least 100 words of English main text
    assert all(isinstance(b["pages"], int) for b in readability["buckets"])


def test_opportunities_explain_the_page_the_evidence_and_the_fix(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    found = {o["id"]: o for o in analysis(client, org, crawl["id"])["data"]["opportunities"]}
    assert set(found) == {
        "content.link_related_pages",
        "content.topic_without_page",
        "content.title_topic",
        "links.strengthen_weak_pages",
    }
    for item in found.values():
        assert item["affected"] >= 1 and item["items"]
        assert all(item[k] for k in ("title", "priority", "why", "what", "how", "evidence"))
    assert found["links.strengthen_weak_pages"]["evidence"].endswith("pages read.")
    assert path_of(found["content.title_topic"]["items"][0]["url"]) == "/an/kiln"


def test_each_page_with_its_analysis_sorted_filtered_and_paged(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    pages = all_pages(client, org, crawl["id"])
    assert len(pages) == len({p["url"] for p in pages}) == 12
    assert path_of(pages[0]["url"]) == "/" and pages[0]["linkScore"] == 100.0
    by_path = {path_of(p["url"]): p for p in pages}
    assert by_path["/an/private"]["indexability"] == "noindex"
    assert by_path["/an/print"]["indexability"] == "canonicalised"
    assert by_path["/an/storage"]["depth"] == 2 and by_path["/an/green"]["depth"] == 1
    # Main terms by TF-IDF: a term rarer on the site counts more, so the page's own topic need not be
    # first, but it is among its strongest terms.
    assert "green" in by_path["/an/green"]["keywords"][:3]
    assert "oolong" in by_path["/an/oolong"]["keywords"][:3]
    assert by_path["/an/private"]["readability"] is None  # too short to judge: null, never 0
    assert by_path["/an/green"]["words"] >= 150

    words = all_pages(client, org, crawl["id"], sort="words", order="asc")
    counts = [p["words"] for p in words]
    assert counts == sorted(counts)
    only = client.get(
        f"/v1/orgs/{org.id}/crawls/{crawl['id']}/analysis/pages", params={"q": "OOLONG"}, headers=H
    ).json()
    assert [path_of(p["url"]) for p in only["items"]] == ["/an/oolong"] and only["total"] == 1


def test_a_partial_crawl_says_links_from_pages_not_read_are_unknown(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings, maxPages=4)
    assert crawl["coverage"]["state"] == "partial"
    data = analysis(client, org, crawl["id"])["data"]
    assert data["certain"] is False and data["links"]["certain"] is False
    # Four pages are too few for site-wide term statistics: said, not guessed.
    content = data["content"]
    assert (content["topicsWithoutPageEvaluated"], content["topicsWithoutPageReason"]) == (
        False,
        "too_few_pages",
    )
    assert content["topicsWithoutPage"] == []
    weak = [o for o in data["opportunities"] if o["id"] == "links.strengthen_weak_pages"]
    assert not weak or "the crawl was partial" in weak[0]["evidence"]


def test_analysis_states_from_queued_to_completed(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = start(client, org, site)
    body = analysis(client, org, crawl["id"])
    assert (body["state"], body["data"], body["version"]) == ("crawl_not_finished", None, None)

    runner = make_runner(settings)
    crawl_without_checks(settings, crawl["id"])  # the crawl alone: no checks, no analysis yet
    assert analysis(client, org, crawl["id"])["state"] == "pending"
    assert analyse_idle(runner) is True  # the worker analyses it when idle
    assert analysis(client, org, crawl["id"])["state"] == "completed"
    assert analyse_idle(runner) is False  # nothing left to analyse

    # An analysis from an older version is shown until the worker analyses the crawl again.
    row = db.get(CrawlAnalysis, crawl["id"])
    row.version = "0"
    db.commit()
    body = analysis(client, org, crawl["id"])
    assert body["state"] == "outdated" and body["data"]["overview"]["fetched"]["pagesRead"] == 12
    assert service.pending(db, limit=5) == [row.crawl_id]
    assert analyse_idle(runner) is True and analysis(client, org, crawl["id"])["state"] == "completed"


def test_a_failed_analysis_is_recorded_and_not_retried_in_a_loop(
    client, setup, settings, db, shop, monkeypatch
):
    tea_shop(shop)
    org, site = setup
    crawl = start(client, org, site)
    runner = make_runner(settings)
    crawl_without_checks(settings, crawl["id"])

    def broken(context):
        raise RuntimeError("analysis bug")

    monkeypatch.setattr(engine, "analyse", broken)
    assert analyse_idle(runner) is True
    body = analysis(client, org, crawl["id"])
    assert (body["state"], body["data"]) == ("failed", None)
    assert body["message"] == "The analysis could not be completed."
    assert "analysis bug" not in str(body)  # internals stay in the log
    assert service.pending(db, limit=5) == []  # tried again only when VERSION changes
    pages = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/analysis/pages", headers=H).json()
    assert (pages["state"], pages["total"], pages["items"]) == ("failed", 0, [])


def test_pages_removed_before_analysis_mean_none_is_available(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = start(client, org, site)
    crawl_without_checks(settings, crawl["id"])
    row = db.get(Crawl, crawl["id"])
    row.pages_removed_at = datetime.now(UTC)
    db.commit()
    assert service.analyse_crawl(db, row.id) is None
    body = analysis(client, org, crawl["id"])
    assert (body["state"], body["data"]) == ("not_available", None)
    assert db.scalar(select(CrawlAnalysis).where(CrawlAnalysis.crawl_id == row.id)) is None


def test_only_the_organization_reads_its_analysis(client, setup, settings, db, shop):
    tea_shop(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    for path in ("analysis", "analysis/pages"):
        url = f"/v1/orgs/{org.id}/crawls/{crawl['id']}/{path}"
        assert client.get(url).status_code == 401
        assert client.get(url, headers={"X-ZoiQuest-Test-User": OUTSIDER}).status_code == 404
    row = db.get(CrawlAnalysis, crawl["id"])
    assert row.organization_id == org.id and row.mode == "owned"


def test_insecure_resources_count_the_pages_that_load_them_and_unknown_is_not_zero():
    """Each https page records the scripts, stylesheets and frames it loads over http: only pages that
    load one are counted, and pages that record nothing (http pages, older extractors) leave the
    count unknown, not 0."""
    import dataclasses

    from app.structure import service as structure
    from tests.test_checks_rules import Site

    def insecure(site) -> int | None:
        context = site.context()
        return engine._overview(context, structure._build(context), {})["https"][
            "pages_with_insecure_resources"
        ]

    site = Site()  # three https pages, each checked and loading nothing over http
    assert insecure(site) == 0
    script = {"kind": "script", "url": "http://cdn.example/a.js"}
    site.set_page("/de/", signals={"insecure_resources": {"checked": 3, "total": 1, "items": [script]}})
    assert insecure(site) == 1
    for crawl_url_id, page in list(site.pages.items()):
        signals = {k: v for k, v in page.signals.items() if k != "insecure_resources"}
        site.pages[crawl_url_id] = dataclasses.replace(page, signals=signals)
    assert insecure(site) is None


def test_pages_with_structured_data_count_microdata_and_rdfa_and_unknown_is_not_zero():
    """A page with JSON-LD, microdata or RDFa has structured data, each type counted once a page. A
    page read before microdata and RDFa were recorded leaves those counts unknown, not 0."""
    import dataclasses

    from app.structure import service as structure
    from tests.test_checks_rules import Site, _no_structured_data

    def data(site) -> dict:
        context = site.context()
        return engine._overview(context, structure._build(context), {})["structured_data"]

    def counts(site) -> tuple:
        found = data(site)
        return found["pages_with_structured_data"], found["pages_with_microdata"], found["pages_with_rdfa"]

    site = Site()  # three pages read, each with JSON-LD
    assert counts(site) == (3, 0, 0)
    _no_structured_data(site)
    assert counts(site) == (0, 0, 0)
    product = {"microdata": 2, "rdfa": 0, "types": ["Product", "Offer"]}
    site.set_page("/de/", signals={"structured_data": product})
    site.set_page("/de/", signals={"json_ld": {"blocks": 1, "invalid": 0, "types": ["Product"]}})
    assert counts(site) == (1, 1, 0)
    assert data(site)["types"] == [{"type": "Product", "pages": 1}, {"type": "Offer", "pages": 1}]
    assert data(site)["pages_with_json_ld"] == 1
    for crawl_url_id, page in list(site.pages.items()):
        if page.signals["structured_data"] != product:
            signals = {k: v for k, v in page.signals.items() if k != "structured_data"}
            site.pages[crawl_url_id] = dataclasses.replace(page, signals=signals)
            break
    assert counts(site) == (None, None, None)
    assert data(site)["pages_with_json_ld"] == 1  # JSON-LD was recorded on every page


def test_a_page_an_immediate_meta_refresh_sends_elsewhere_is_a_redirect_not_an_indexable_page():
    """Search engines treat an immediate meta refresh as a permanent redirect; one that waits leaves
    the page in place for its visitors first."""
    from tests.test_checks_rules import Site

    def state(delay) -> str | None:
        site = Site()
        refresh = {
            "raw": f"{delay}; URL=https://policies.example/",
            "delay": delay,
            "url": "https://policies.example/",
        }
        site.set_page("/de/", signals={"meta_refresh": refresh})
        return engine.indexability(site.context(), site.find("/de/"))

    assert state(0) == "redirect"
    assert state(5) == "indexable"


def test_a_rate_limited_address_has_no_known_indexability_and_a_redirect_to_an_error_is_a_redirect():
    """429 means the server limited the crawl's requests: whether the page is indexable is not known.
    A redirect that ended at an error is still a redirect, whatever status the end answered."""
    from tests.test_checks_rules import Site

    def state(http_status) -> str | None:
        site = Site()
        site.address("/x", "failed", "http_error", http=http_status)
        return engine.indexability(site.context(), site.find("/x"))

    assert state(429) is None
    assert state(404) == "client_error"
    assert state(503) == "server_error"
    assert state(301) == "redirect"


def test_the_spelling_shown_for_a_term_does_not_depend_on_the_order_pages_are_read():
    # Two spellings used equally often: the one shown is the same whichever page is read first.
    one = engine.shown_spellings({"reader": Counter({"readers": 15, "reader": 15})})
    other = engine.shown_spellings({"reader": Counter({"reader": 15, "readers": 15})})
    assert one == other == {"reader": "reader"}
    assert engine.shown_spellings({"reader": Counter({"reader": 2, "readers": 9})}) == {"reader": "readers"}
    # Then the shorter spelling, then the first in alphabetical order.
    assert engine.shown_spellings({"communiti": Counter({"communities": 2, "community": 2})}) == {
        "communiti": "community"
    }
    assert engine.shown_spellings({"driv": Counter({"drives": 3, "driver": 3})}) == {"driv": "driver"}


def test_the_terms_shown_for_related_pages_do_not_depend_on_the_order_of_pythons_sets():
    # Two pages share eight terms of the same weight: the five shown are the first in alphabetical
    # order, the same in every process, not in whatever order a set of words happens to give.
    shared = ["kettle", "oolong", "teapot", "matcha", "brewing", "leaves", "sencha", "infusion"]
    one = {term: 0.25 for term in shared + [f"first{i}" for i in range(8)]}
    two = {term: 0.25 for term in shared + [f"second{i}" for i in range(8)]}
    frequencies = Counter({term: 1 for term in one | two}) + Counter(shared)
    nodes = {i: SimpleNamespace(page_id=i, url=f"https://tea.test/{i}", title=None) for i in (1, 2)}
    shown = {term: term for term in frequencies}
    related = engine._related({1: one, 2: two}, frequencies, 2, {1: 300, 2: 300}, nodes, set(), shown, {1, 2})
    assert [item["similarity"] for item in related["items"]] == [0.5]
    assert related["items"][0]["shared_terms"] == ["brewing", "infusion", "kettle", "leaves", "matcha"]
