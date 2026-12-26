"""What a finished crawl's stored pages, links and text show, beyond the technical check findings.

Computed only from what the crawl stored (addresses, pages, signals, links, main text), never from a
crawler's internals, so the crawlers can change without changing the analysis:

- overview: what was fetched, HTTP answers, indexability, https, response times, page sizes,
  structured data types and main-text length;
- links: link importance by PageRank over the followed internal links between the pages read, the
  most and least linked pages, the distribution of inbound links, and pages that link out most;
- content: topics (TF-IDF terms of each page's main text, template text removed), topics that have
  no page of their own, titles that miss their page's main topic, related pages that do not link
  to each other, and readability;
- opportunities: improvements these show, each with the pages concerned and the evidence. They are
  a separate kind of evidence from the rule findings (app.checks), and never repeat them.

A figure that cannot be computed is None, with the reason, never 0. Link figures count only links
between the pages read: on a partial crawl they say so (certain is false).
"""

import math
import statistics
from collections import Counter
from collections.abc import Iterable

import networkx as nx

from app.analysis import VERSION
from app.analysis.text import Analyser, cosine, is_english, weights
from app.checks.content_text import READABILITY_MIN_WORDS, MainText, flesch_reading_ease, load_texts
from app.checks.context import Address, CrawlContext, normal, refresh_target
from app.checks.rules.common import directive_for
from app.crawling.definitions import LIMIT_REASONS, RESOURCE_REASONS, UNREAD_REASONS
from app.structure import service as structure

# Link importance
DAMPING = 0.85  # PageRank's usual damping factor
IMPORTANT_SHOWN = 15
WEAK_SHOWN = 25
HUBS_SHOWN = 10
# Content
VECTOR_TERMS = 40  # each page's strongest terms compared between pages
KEYWORDS_SHOWN = 8
TOPICS_SHOWN = 30
MIN_WORDS = 150  # main-text words a page needs before its topic is judged
RELATED_MIN = 0.30  # cosine similarity at which two pages are about the same topic
RELATED_MAX = 0.90  # at or above, the pages are near duplicates (content.near_duplicate), not related
RELATED_SHOWN = 50
RELATED_PER_PAGE = 3
RELATED_COMMON_SHARE = 0.5  # terms on more than this share of pages do not suggest related pages
TOPIC_MIN_PAGES = 3
TOPIC_MIN_SHARE = 0.1
# A topic without a page is among the ten strongest terms of at least TOPIC_MIN_PAGES pages (and
# TOPIC_MIN_SHARE of them), but of at most TOPIC_MAX_SHARE: a term strong on most pages is the
# site's own vocabulary. It is judged only with at least TOPIC_MIN_DOCUMENTS English pages, so the
# site-wide term statistics mean something, and when titles describe pages (at least
# DISTINCT_TITLES_MIN of the pages have a title no other page has): where most pages share a title,
# that no title names a term says nothing.
TOPIC_PAGE_TERMS = 10
TOPIC_MAX_SHARE = 0.5
TOPIC_MIN_DOCUMENTS = 10
DISTINCT_TITLES_MIN = 0.5
TOPICS_WITHOUT_PAGE_SHOWN = 10
TITLE_TERMS = 5
# A title misses its page's topic only when the page confirms the topic itself: its strongest
# main-text term is used at least this often and named in its main (first-level) heading. Without
# that, a listing page (jobs, events, products) would be judged by the items it lists, which its
# lower headings name.
TITLE_LEAD_MIN_COUNT = 3
EXAMPLES = 3

STATUS_CLASSES = ("2xx", "3xx", "4xx", "5xx")
INDEXABILITY = (
    "indexable",
    "noindex",
    "canonicalised",
    "redirect",
    "client_error",
    "server_error",
    "blocked_by_robots",
    "not_html",
    "unreachable",
)
TIME_BUCKETS = ((0, 200, "under 200 ms"), (200, 500, "200-499 ms"), (500, 1000, "500-999 ms"),
                (1000, 2000, "1-2 s"), (2000, None, "2 s or more"))  # fmt: skip
SIZE_BUCKETS = ((0, 50_000, "under 50 KB"), (50_000, 100_000, "50-99 KB"), (100_000, 250_000, "100-249 KB"),
                (250_000, 500_000, "250-499 KB"), (500_000, None, "500 KB or more"))  # fmt: skip
WORD_BUCKETS = ((0, 100, "under 100"), (100, 300, "100-299"), (300, 600, "300-599"), (600, 1000, "600-999"),
                (1000, 2000, "1,000-1,999"), (2000, None, "2,000 or more"))  # fmt: skip
INBOUND_BUCKETS = ((0, 1, "0"), (1, 2, "1"), (2, 6, "2-5"), (6, 21, "6-20"), (21, 101, "21-100"),
                   (101, None, "more than 100"))  # fmt: skip
# Flesch reading ease bands (higher is easier).
READING_BUCKETS = ((None, 30, "very difficult (under 30)"), (30, 50, "difficult (30-49)"),
                   (50, 60, "fairly difficult (50-59)"), (60, 70, "plain (60-69)"),
                   (70, None, "easy (70+)"))  # fmt: skip


def analyse(context: CrawlContext) -> dict:
    """The analysis of a finished crawl whose pages are stored."""
    view = structure._build(context)
    texts: dict[int, str]
    if context.main_texts_loaded is not None and context.main_joined_loaded is not None:
        # The rules read them on this context (a live update evaluates the rules first).
        mains, texts = context.main_texts_loaded, context.main_joined_loaded
    else:
        texts = {}
        mains = load_texts(context, keep=texts.__setitem__)
        context.main_texts_loaded, context.main_joined_loaded = mains, texts
    nodes = {n.address_id: n for n in view.pages}
    by_id = {a.id: a for a in context.addresses}
    # Only pages search engines may index are suggested for more links or for linking together: a
    # page that is noindex, names another page as its canonical, or did not answer 200 is not.
    indexable = {i for i in nodes if i in by_id and indexability(context, by_id[i]) == "indexable"}
    edges = _edges(context, nodes)
    ranks = _ranks(nodes, edges)
    links = _links(view, nodes, edges, ranks, indexable)
    content, page_terms = _content(context, nodes, mains, texts, edges, indexable)
    return {
        "version": VERSION,
        "certain": view.certain,
        "overview": _overview(context, view, mains),
        "links": links,
        "content": content,
        "opportunities": _opportunities(links, content, view.certain),
        "pages": _pages(context, view, mains, ranks, page_terms),
    }


# Overview


def indexability(context: CrawlContext, address: Address) -> str | None:
    """Whether search engines may index the address, from what the crawl saw; None when it is not
    known (not fetched, a supporting file, or its page no longer stored)."""
    if address.reason in RESOURCE_REASONS:
        return None
    status = address.http_status
    if address.status == "skipped":
        if address.reason == "robots":
            return "blocked_by_robots"
        if address.reason == "not_html":
            return "not_html"
        if status is not None and 300 <= status < 400:
            return "redirect"  # it redirected to another site
        return None
    if address.status == "failed":
        if address.reason == "http_error" and status is not None:
            if 300 <= status < 400:
                return "redirect"  # the address redirected; where it led answered with an error
            if status == 429:
                return None  # the server limited the crawl's requests: not known
            return "client_error" if status < 500 else "server_error"
        return "unreachable" if address.reason in UNREAD_REASONS else None
    if address.status != "completed":
        return None
    if address.reason == "redirect":
        return "redirect"
    page = context.pages.get(address.id)
    if page is None:
        return None
    if refresh_target(address, page):
        return "redirect"  # an immediate meta refresh, which search engines treat as a redirect
    if directive_for(page, "noindex"):
        return "noindex"
    canonical = normal(page.canonical_in_use)
    if canonical and canonical not in (address.url, normal(address.final_url)):
        return "canonicalised"
    return "indexable"


def _overview(context: CrawlContext, view, mains: dict) -> dict:
    addresses = context.addresses
    fetched = Counter()
    for a in addresses:
        if a.reason in RESOURCE_REASONS:
            fetched["supporting_files"] += 1
        elif a.status == "completed":
            fetched["redirects" if a.reason == "redirect" else "pages_read"] += 1
        elif a.status == "failed":
            fetched["http_errors" if a.reason == "http_error" else "unread"] += 1
        elif a.status == "skipped":
            fetched["not_fetched" if a.reason in LIMIT_REASONS else "excluded"] += 1
        else:
            fetched["queued"] += 1
    answered = [a for a in addresses if a.http_status is not None and a.reason not in RESOURCE_REASONS]
    codes = Counter(a.http_status for a in answered)
    classes = Counter(f"{a.http_status // 100}xx" for a in answered)
    states = Counter(s for a in addresses if (s := indexability(context, a)) is not None)
    read = [a for a in addresses if a.status == "completed" and a.reason is None]
    pages = [context.pages[a.id] for a in read if a.id in context.pages]
    times = [a.elapsed_ms for a in read if a.elapsed_ms is not None]
    sizes = [p.raw_bytes for p in pages if p.raw_bytes]
    words = [m.words for m in mains.values() if isinstance(m, MainText)]
    schemes = Counter(a.url.split(":", 1)[0] for a in read)
    types: Counter = Counter()
    with_json_ld = invalid_json_ld = with_microdata = with_rdfa = with_any = 0
    # Microdata and RDFa are recorded by extractor version 4 onwards: unknown while any page lacks them.
    items_recorded = all(isinstance(p.signal("structured_data"), dict) for p in pages)
    for page in pages:
        data = page.signal("json_ld") or {}
        data = data if isinstance(data, dict) else {}
        items = page.signal("structured_data") or {}
        items = items if isinstance(items, dict) else {}
        if data.get("blocks"):
            with_json_ld += 1
        if data.get("invalid"):
            invalid_json_ld += 1
        with_microdata += bool(items.get("microdata"))
        with_rdfa += bool(items.get("rdfa"))
        with_any += bool(data.get("blocks") or items.get("microdata") or items.get("rdfa"))
        found = [t for t in [*(data.get("types") or []), *(items.get("types") or [])] if isinstance(t, str)]
        types.update(dict.fromkeys(found, 1))  # each type once a page
    # Recorded on https pages only (None on http pages, and on pages read by an older extractor).
    resources = [r for p in pages if isinstance(r := p.signal("insecure_resources"), dict)]
    mixed = sum(1 for r in resources if r.get("total"))
    return {
        "addresses": len(addresses),
        "fetched": {
            k: fetched.get(k, 0)
            for k in (
                "pages_read",
                "redirects",
                "http_errors",
                "unread",
                "not_fetched",
                "excluded",
                "supporting_files",
                "queued",
            )
        },  # fmt: skip
        "status": {
            "answered": len(answered),
            "classes": [{"class": c, "addresses": classes.get(c, 0)} for c in STATUS_CLASSES],
            "codes": [{"status": s, "addresses": n} for s, n in sorted(codes.items())],
        },
        "indexability": {
            "known": sum(states.values()),
            "states": [{"state": s, "addresses": states.get(s, 0)} for s in INDEXABILITY],
        },
        "https": {
            "site": context.site_origin.split(":", 1)[0] if context.site_origin else None,
            "pages_https": schemes.get("https", 0),
            "pages_http": schemes.get("http", 0),
            "pages_with_insecure_resources": mixed if resources else None,
        },
        "response_time": _distribution(times, TIME_BUCKETS, "pages")
        | {
            "basis": "Time to download each page's HTML from where ZoiQuest runs, redirects included. "
            "It is not a page-load time or a Core Web Vitals measurement."
        },  # fmt: skip
        "html_size": _distribution(sizes, SIZE_BUCKETS, "pages")
        | {"basis": "Size of each page's HTML as sent."},
        "main_text_words": _distribution(words, WORD_BUCKETS, "pages")
        | {
            "basis": "Words of each page's main text, without the navigation and footer text that most "
            "pages repeat.",
            "not_available": sum(1 for m in mains.values() if not isinstance(m, MainText)),
        },  # fmt: skip
        "structured_data": {
            "pages_read": len(pages),
            "pages_with_structured_data": with_any if pages and items_recorded else None,
            "pages_with_json_ld": with_json_ld if pages else None,
            "pages_with_invalid_json_ld": invalid_json_ld if pages else None,
            "pages_with_microdata": with_microdata if pages and items_recorded else None,
            "pages_with_rdfa": with_rdfa if pages and items_recorded else None,
            "types": [{"type": t, "pages": n} for t, n in types.most_common(20)],
            "basis": "JSON-LD, microdata and RDFa in the HTML as downloaded. JSON-LD is also checked "
            "for errors; microdata and RDFa are counted but not validated.",
        },
        "rendering": context.rendering,
        "verification": _verification(context.verification),
        "depth": structure.summary(view)["depth"],
    }


def _verification(summary: dict | None) -> dict | None:
    if not summary:
        return None
    keep = ("status", "targets", "external_link", "image", "hosts", "timedOut", "durationSeconds", "problem")
    return {k: summary[k] for k in keep if k in summary}


def _distribution(values: list, buckets, unit: str) -> dict:
    if not values:
        return {"count": 0, "median": None, "p90": None, "max": None, "buckets": []}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "median": round(statistics.median(ordered)),
        "p90": ordered[min(len(ordered) - 1, math.ceil(0.9 * len(ordered)) - 1)],
        "max": ordered[-1],
        "buckets": [
            {"label": label, unit: sum(1 for v in ordered if v >= low and (high is None or v < high))}
            for low, high, label in buckets
        ],
    }


# Links


def _target(context: CrawlContext, url: str) -> Address | None:
    """The address a link leads to, following its recorded redirect within the site."""
    address = context.address_at(url)
    for _ in range(5):
        if address is None or not address.is_redirect:
            return address
        address = context.address_at(normal(address.final_url))
    return address


def _edges(context: CrawlContext, nodes: dict) -> set[tuple[int, int]]:
    """Followed internal links between the pages read, after redirects, without self-links. Pages
    whose robots directives say nofollow give none (as for click depth)."""
    graph = context.link_graph()
    blocked = structure.nofollow_pages(context)
    edges = set()
    for source, urls in graph.followed.items():
        if source not in nodes or source in blocked:
            continue
        for url in urls:
            target = _target(context, url)
            if target is not None and target.id in nodes and target.id != source:
                edges.add((source, target.id))
    return edges


def _ranks(nodes: dict, edges: set) -> dict[int, float]:
    if not nodes:
        return {}
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes)
    graph.add_edges_from(edges)
    return nx.pagerank(graph, alpha=DAMPING)


def _link_item(node, ranks: dict, top: float, indexable: set) -> dict:
    rank = ranks.get(node.address_id, 0.0)
    return {
        "page_id": node.page_id,
        "url": node.url,
        "title": node.title,
        "http_status": node.http_status,
        "score": round(100 * rank / top, 1) if top else None,
        "share": round(100 * rank, 3),
        "inbound": node.inbound_followed,
        "outbound": node.outbound_internal,
        "depth": node.depth,
        "depth_status": node.depth_status,
        "indexable": node.address_id in indexable,
    }


def _links(view, nodes: dict, edges: set, ranks: dict, indexable: set) -> dict:
    top = max(ranks.values(), default=0.0)
    ordered = sorted(nodes.values(), key=lambda n: (-ranks.get(n.address_id, 0.0), n.url))
    candidates = [n for n in nodes.values() if not n.is_home and n.address_id in indexable]
    weak = sorted(
        (n for n in candidates if n.inbound_followed <= 1),
        key=lambda n: (n.inbound_followed, -ranks.get(n.address_id, 0.0), n.url),
    )
    inbound = [n.inbound_followed for n in nodes.values() if not n.is_home]
    summary = structure.summary(view)
    return {
        "certain": view.certain,
        "pages": len(nodes),
        "links_between_pages": len(edges),
        "basis": "PageRank over the followed internal links between the pages read (damping 0.85). "
        "score: 100 for the most linked page; share: percent of all link value.",
        "important": [_link_item(n, ranks, top, indexable) for n in ordered[:IMPORTANT_SHOWN]],
        "weak": {
            "total": len(weak),
            "items": [_link_item(n, ranks, top, indexable) for n in weak[:WEAK_SHOWN]],
        },
        "hubs": [
            _link_item(n, ranks, top, indexable)
            for n in sorted(nodes.values(), key=lambda n: (-n.outbound_internal, n.url))[:HUBS_SHOWN]
            if n.outbound_internal
        ],
        "inbound_distribution": [
            {"label": label, "pages": sum(1 for v in inbound if v >= low and (high is None or v < high))}
            for low, high, label in INBOUND_BUCKETS
        ],
        "totals": summary["links"],
        "inbound": summary["inbound"],
        "sections": summary["sections"],
        "sections_total": summary["sections_total"],
    }


# Content


def _headings(page, levels: tuple[str, ...] = ("h1",)) -> list[str]:
    headings = page.signal("headings") or {}
    if not isinstance(headings, dict):
        return []
    return [h for level in levels for h in headings.get(level) or [] if isinstance(h, str)]


def shown_spellings(spellings: dict[str, Counter]) -> dict[str, str]:
    """The spelling shown for each term: its most common one; when two are used as often, the
    shorter, then the first in alphabetical order (so it does not depend on the order the pages are
    read)."""
    return {
        stem: min(forms.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))[0]
        for stem, forms in spellings.items()
    }


def _content(context: CrawlContext, nodes: dict, mains: dict, texts: dict, edges: set, indexable: set):
    analyser = Analyser()
    english: dict = {}
    languages: Counter = Counter()
    other = 0
    for address_id, text in texts.items():
        page = context.pages[address_id]
        languages[(page.language or "not declared").lower()] += 1
        terms = analyser.terms(text)
        if not is_english(page.language, terms):
            other += 1
            continue
        if terms.counts:
            english[address_id] = terms
    documents = len(english)
    frequencies: Counter = Counter()
    spellings: dict[str, Counter] = {}
    for terms in english.values():
        frequencies.update(terms.counts.keys())
        for stem, forms in terms.spellings.items():
            spellings.setdefault(stem, Counter()).update(forms)
    shown = shown_spellings(spellings)
    vectors = {i: weights(t.counts, frequencies, documents, VECTOR_TERMS) for i, t in english.items()}
    page_terms = {
        i: [shown[t] for t in sorted(v, key=lambda t: (-v[t], t))[:KEYWORDS_SHOWN]]
        for i, v in vectors.items()
    }
    words = {i: m.words for i, m in mains.items() if isinstance(m, MainText)}

    totals: Counter = Counter()
    for vector in vectors.values():
        totals.update(vector)
    topics = []
    for stem, weight in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:TOPICS_SHOWN]:
        best = sorted((i for i in vectors if stem in vectors[i]), key=lambda i: (-vectors[i][stem], i))
        topics.append({
            "term": shown[stem],
            "stem": stem,
            "pages": frequencies[stem],
            "weight": round(weight, 3),
            "examples": [_page_ref(nodes, i) for i in best[:EXAMPLES]],
        })  # fmt: skip

    without_page, without_page_reason = _topics_without_page(
        context, analyser, english, vectors, topics, nodes
    )

    title_misses = []
    for address_id, vector in vectors.items():
        page = context.pages[address_id]
        if words.get(address_id, 0) < MIN_WORDS or not page.title:
            continue
        main = sorted(vector, key=lambda t: (-vector[t], t))[:TITLE_TERMS]
        lead = main[0] if main else None
        headed = set().union(*(analyser.stems_of(h) for h in _headings(page)))
        confirmed = (
            lead is not None and english[address_id].counts[lead] >= TITLE_LEAD_MIN_COUNT and lead in headed
        )
        if confirmed and not analyser.stems_of(page.title) & set(main):
            title_misses.append(_page_ref(nodes, address_id) | {
                "title": page.title, "main_terms": [shown[t] for t in main]})  # fmt: skip

    related = _related(vectors, frequencies, documents, words, nodes, edges, shown, indexable)
    reading = {
        i: score
        for i, m in mains.items()
        if i in english and isinstance(m, MainText) and m.prose_words >= READABILITY_MIN_WORDS
        and (score := flesch_reading_ease(m)) is not None
    }  # fmt: skip
    return {
        "pages_with_text": len(texts),
        "english_pages": documents,
        "other_language_pages": other,
        "languages": [{"language": k, "pages": n} for k, n in languages.most_common(10)],
        "evaluated": documents > 0,
        "not_evaluated_reason": None if documents else ("no_english_text" if texts else "no_text"),
        "few_pages": documents < TOPIC_MIN_PAGES,
        "basis": "Terms of each English page's main text, weighed by TF-IDF across the pages read: a "
        "term counts more where it is frequent on the page and rarer on the site.",
        "topics": [{k: v for k, v in t.items() if k != "stem"} for t in topics],
        "topics_without_page": without_page,
        "topics_without_page_evaluated": without_page_reason is None,
        "topics_without_page_reason": without_page_reason,
        "title_misses": {"total": len(title_misses), "items": title_misses[:RELATED_SHOWN]},
        "related_not_linked": related,
        "readability": _distribution(sorted(reading.values()), READING_BUCKETS_FOR_DIST, "pages")
        | {
            "basis": "Flesch reading ease of the running text of English pages with at least 100 words "
            "of it (paragraphs; headings, dates and short list items are left out); higher is easier. "
            "Most readers manage 60 or more."
        },  # fmt: skip
    }, page_terms


def _topics_without_page(context, analyser, english: dict, vectors: dict, topics: list, nodes: dict):
    """(topics, None), or ([], why they were not judged)."""
    documents = len(english)
    if documents < TOPIC_MIN_DOCUMENTS:
        return [], "too_few_pages"
    titles = Counter((context.pages[i].title or "").strip().casefold() for i in english)
    if sum(1 for i in english if titles[(context.pages[i].title or "").strip().casefold()] == 1) < (
        DISTINCT_TITLES_MIN * documents
    ):
        return [], "titles_not_descriptive"
    named: set[str] = set()
    for address_id in english:
        page = context.pages[address_id]
        named |= analyser.stems_of(page.title)
        for heading in _headings(page):
            named |= analyser.stems_of(heading)
    strong: dict[str, list[int]] = {}
    for address_id, vector in vectors.items():
        for stem in sorted(vector, key=lambda t: (-vector[t], t))[:TOPIC_PAGE_TERMS]:
            strong.setdefault(stem, []).append(address_id)
    low = max(TOPIC_MIN_PAGES, math.ceil(TOPIC_MIN_SHARE * documents))
    high = TOPIC_MAX_SHARE * documents
    found = []
    for topic in topics:
        pages = strong.get(topic["stem"], [])
        if topic["stem"] in named or not low <= len(pages) <= high:
            continue
        best = sorted(pages, key=lambda i: (-vectors[i][topic["stem"]], i))
        examples = [_page_ref(nodes, i) for i in best[:EXAMPLES]]
        found.append({"term": topic["term"], "pages": len(pages), "examples": examples})
    return found[:TOPICS_WITHOUT_PAGE_SHOWN], None


# Flesch bands as (low, high) with None meaning unbounded, for _distribution.
READING_BUCKETS_FOR_DIST = tuple(
    (-math.inf if low is None else low, high, label) for low, high, label in READING_BUCKETS
)


def _related(vectors, frequencies, documents, words, nodes, edges, shown, indexable) -> dict:
    """Pairs of pages about the same topic (cosine of their TF-IDF terms) where neither page links to
    the other, strongest first, at most RELATED_PER_PAGE per page."""
    linked = {frozenset(e) for e in edges}
    eligible = {i for i in vectors if words.get(i, 0) >= MIN_WORDS and i in nodes and i in indexable}
    common = RELATED_COMMON_SHARE * documents
    index: dict[str, list[int]] = {}
    for i in eligible:
        for term in vectors[i]:
            if frequencies[term] <= common or documents < 4:
                index.setdefault(term, []).append(i)
    pairs: dict[frozenset, float] = {}
    for members in index.values():
        for x, a in enumerate(members):
            for b in members[x + 1 :]:
                key = frozenset((a, b))
                if key not in pairs:
                    pairs[key] = cosine(vectors[a], vectors[b])
    found = sorted(
        ((score, sorted(key)) for key, score in pairs.items()
         if RELATED_MIN <= score < RELATED_MAX and key not in linked),
        key=lambda item: (-item[0], item[1]),
    )  # fmt: skip
    per_page: Counter = Counter()
    items = []
    for score, (a, b) in found:
        if per_page[a] >= RELATED_PER_PAGE or per_page[b] >= RELATED_PER_PAGE:
            continue
        per_page[a] += 1
        per_page[b] += 1
        # Equally strong terms in alphabetical order: a set's order changes from one process to the next.
        common_terms = set(vectors[a]) & set(vectors[b])
        shared = sorted(common_terms, key=lambda t: (-min(vectors[a][t], vectors[b][t]), t))
        items.append({
            "similarity": round(score, 2),
            "pages": [_page_ref(nodes, a), _page_ref(nodes, b)],
            "shared_terms": [shown[t] for t in shared[:5]],
        })  # fmt: skip
        if len(items) >= RELATED_SHOWN:
            break
    return {"total": len(found), "items": items, "compared_pages": len(eligible)}


def _page_ref(nodes: dict, address_id: int) -> dict:
    node = nodes.get(address_id)
    if node is None:
        return {"page_id": None, "url": None, "title": None}
    return {"page_id": node.page_id, "url": node.url, "title": node.title}


# Opportunities


def _opportunities(links: dict, content: dict, certain: bool) -> list[dict]:
    """Improvements the analysis shows, each with its basis and pages. Rule findings are not here."""
    found = []
    related = content["related_not_linked"]
    if related["items"]:
        found.append({
            "id": "content.link_related_pages",
            "title": "Link pages that cover the same topic",
            "priority": "medium",
            "affected": related["total"],
            "why": "Pages about the same topic that link to each other help visitors go further and "
                   "help search engines understand which pages belong together.",
            "what": "Add a contextual link between each pair, in the main text, with anchor text that "
                    "names the topic of the page linked to.",
            "how": "Open the first page of a pair, find where it mentions the shared terms, and link "
                   "from there to the second page; then the other way round where it fits.",
            "evidence": "The pairs' main text shares its strongest terms (similarity shown), and "
                        "neither page links to the other among the pages read.",
            "items": related["items"][:10],
        })  # fmt: skip
    if content["topics_without_page"]:
        found.append({
            "id": "content.topic_without_page",
            "title": "Give recurring topics a page of their own",
            "priority": "low",
            "affected": len(content["topics_without_page"]),
            "why": "A topic the site mentions on many pages, but that no page is about, is hard to find "
                   "and has no page search engines can rank for it.",
            "what": "Consider a page dedicated to each topic, and link to it from the pages that "
                    "mention it.",
            "how": "Check whether the term is a real topic for your visitors; if so, write a page about "
                   "it and title it with the term.",
            "evidence": "The term is among the ten strongest main-text terms of each page counted, on "
                        "no more than half the pages read, and in no page's title or first heading.",
            "items": content["topics_without_page"],
        })  # fmt: skip
    if content["title_misses"]["items"]:
        found.append({
            "id": "content.title_topic",
            "title": "Make titles name the page's main topic",
            "priority": "low",
            "affected": content["title_misses"]["total"],
            "why": "The title is the first thing searchers read. A title that does not name what the "
                   "page is about is less likely to be chosen, and may be rewritten by search engines.",
            "what": "Rewrite the title so it includes the page's main topic, in the words visitors use.",
            "how": "Use the page's main terms shown as a guide; keep the title specific and under about "
                   "60 characters.",
            "evidence": "The page's strongest main-text term is used at least three times and named in "
                        "its main heading, but none of its five strongest terms appears in its title.",
            "items": content["title_misses"]["items"][:10],
        })  # fmt: skip
    weak = [i for i in links["weak"]["items"] if i["inbound"] <= 1]
    if weak:
        found.append({
            "id": "links.strengthen_weak_pages",
            "title": "Link to pages that have one internal link or none",
            "priority": "medium",
            "affected": links["weak"]["total"],
            "why": "Pages with few internal links get little of the site's link value and are found "
                   "late, or not at all, by visitors and crawlers.",
            "what": "Link to each page from related pages and from the section page it belongs to.",
            "how": "Start with the pages listed first: they are indexable and have the fewest links. "
                   "Add links in the main text of related pages, not only in footers.",
            "evidence": "Followed internal links counted between the pages read"
                        + ("." if certain else "; the crawl was partial, so pages not read may also "
                                               "link to them."),  # fmt: skip
            "items": weak[:10],
        })  # fmt: skip
    return found


# Pages


def _pages(context: CrawlContext, view, mains: dict, ranks: dict, page_terms: dict) -> list[dict]:
    top = max(ranks.values(), default=0.0)
    out = []
    for node in view.pages:
        main = mains.get(node.address_id)
        address = context.addresses_by_url.get(node.url) if context.addresses_by_url else None
        out.append({
            "page_id": node.page_id,
            "url": node.url,
            "title": node.title,
            "http_status": node.http_status,
            "indexability": indexability(context, address) if address else None,
            "depth": node.depth,
            "depth_status": node.depth_status,
            "inbound": node.inbound_followed,
            "outbound": node.outbound_internal,
            "link_score": round(100 * ranks.get(node.address_id, 0.0) / top, 1) if top else None,
            "words": main.words if isinstance(main, MainText) else None,
            "readability": (
                flesch_reading_ease(main)
                if isinstance(main, MainText) and main.prose_words >= READABILITY_MIN_WORDS
                else None
            ),
            "keywords": page_terms.get(node.address_id, []),
        })  # fmt: skip
    return out


def as_list(values: Iterable) -> list:
    return list(values)
