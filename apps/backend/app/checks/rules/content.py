"""Content rules, on the main text of each stored page (app.checks.content_text): thin content, near-
duplicate content across pages, and hard-to-read English text.

The main text leaves out navigation, headers, footers, forms and text repeated on more than half the
pages, so a page is judged by what is its own. Pages whose content likely needs JavaScript are not
checked, because scripts may add the text.
"""

import math
import operator
from collections import Counter
from itertools import repeat

from app.checks.content_text import (
    MAX_WORDS,
    PROSE_MIN_WORDS,
    READABILITY_MIN_WORDS,
    MainText,
    Sketch,
    flesch_reading_ease,
    similarity,
)
from app.checks.context import JAVASCRIPT_LIKELY, CrawlContext
from app.checks.engine import Evaluation, Finding, page_finding, rule, sample
from app.checks.rules.common import pages

THIN_WORDS = 150
NEAR_DUPLICATE_MIN_WORDS = 50
NEAR_DUPLICATE_SIMILARITY = 0.9
READABILITY_HARD = 30.0
VALUE_BUCKETS = 1 << 16  # how common sketch values are is counted per bucket of values

TEXT_LIMITS = (
    "The main text is estimated from the stored HTML: navigation, headers, footers, asides and forms "
    "are left out, and so is text repeated on at least half of the read pages (and on at least three). "
    f"Text that only scripts add is not seen. Main text is read up to its first {MAX_WORDS:,} words."
)


def _eligible(context: CrawlContext, ev: Evaluation):
    """Pages that can appear in search results, with their main text. Every other address is counted
    with its reason."""
    texts = context.main_texts()
    for address, page in pages(context, ev, exclude_noindex=True, exclude_redirecting=True):
        text = texts.get(address.id)
        if page.http_status != 200:
            ev.exclude("not_200")
        elif context.canonical_elsewhere(address, page):
            ev.exclude("canonical_elsewhere")
        elif page.javascript == "likely":
            ev.skip(JAVASCRIPT_LIKELY)
        elif text is None or isinstance(text, str):
            ev.skip(text or "content_unavailable")
        else:
            yield address, page, text


@rule(
    id="content.thin",
    group="content",
    title="Thin content",
    severity="low",
    site_wide=True,
    why="A page with very little text of its own gives search engines and AI answers little to "
    "understand, quote or rank.",
    detection=f"An HTML page that answered 200, does not ask not to be indexed and is its own canonical, "
    f"whose main text has fewer than {THIN_WORDS} words.",
    fix="Add useful text that answers what visitors come to the page for, or merge the page into a "
    "related one and redirect it.",
    limits=TEXT_LIMITS + " Words are counted as word processors count them: each run of characters "
    "between spaces that holds a letter or digit, so a web address or a hyphenated word is one word. "
    "Short pages can be intended (contact or sign-in pages); the word count is shown so each can "
    "be judged. Template text is worked out across the whole crawl, so a partial crawl may count it "
    "differently.",
    revised=("9",),
)
def thin(context: CrawlContext, ev: Evaluation) -> None:
    for address, _page, text in _eligible(context, ev):
        if text.words < THIN_WORDS:
            ev.warning(page_finding(address, {"mainTextWords": text.words, "limit": THIN_WORDS}))
        else:
            ev.pass_()


@rule(
    id="content.near_duplicate",
    group="content",
    title="Near-duplicate content",
    severity="medium",
    site_wide=True,
    why="Pages whose text is almost the same compete with each other: search engines pick one to show, "
    "and the others add little.",
    detection=f"Two or more HTML pages that answered 200, do not ask not to be indexed and are their own "
    f"canonical, each with at least {NEAR_DUPLICATE_MIN_WORDS} words of main text, whose main texts "
    f"share at least {int(NEAR_DUPLICATE_SIMILARITY * 100)}% of their five-word sequences (Jaccard "
    "similarity). Pages with byte-for-byte identical HTML are reported by the identical-pages rule "
    "instead. Each group is one finding.",
    fix="Make each page's text distinct, or keep one page and redirect the others to it or name it as "
    "their canonical.",
    limits=TEXT_LIMITS + " Only the pages the crawl read are compared, so on a partial crawl a copy "
    "among the pages not read is not found. Similarity is exact for pages with up to 1,024 different "
    "five-word sequences (about 1,000 words); for longer pages it is estimated from a sample of 1,024 of "
    "them (about 0.01 standard error near 90%), and marked as estimated. The 50 words are counted as "
    "word processors count them: each run of characters between spaces that holds a letter or digit.",
    revised=("9",),
)
def near_duplicate(context: CrawlContext, ev: Evaluation) -> None:
    candidates: list[tuple] = []
    seen_html: dict[int, str] = {}
    for address, page, text in _eligible(context, ev):
        if text.words < NEAR_DUPLICATE_MIN_WORDS:
            ev.exclude("too_little_text")
        elif page.html_blob_id in seen_html:
            ev.exclude("identical_html")  # reported by page.exact_duplicate
        else:
            seen_html[page.html_blob_id] = address.url
            candidates.append((address, text.sketch))
    groups = _groups(candidates)
    for members in groups:
        if len(members) == 1:
            ev.at("page", members[0][0].url)
            ev.pass_()
            continue
        members.sort(key=lambda m: m[0].url)
        first = members[0][0]
        ev.warning(
            Finding(
                kind="",
                subject="group",
                key=f"near_duplicate:{first.url}",
                url=first.url,
                evidence={
                    "pages": sample(
                        [
                            {"url": a.url, "crawlUrlId": a.id, "similarity": round(s, 3)}
                            | ({"estimated": True} if estimated else {})
                            for a, s, estimated in members
                        ]
                    ),
                    "threshold": NEAR_DUPLICATE_SIMILARITY,
                },
            ),
            subjects=len(members),
            members=[a.url for a, _, _ in members],
        )


def _groups(candidates: list[tuple[object, Sketch]]) -> list[list]:
    """Groups pages whose five-word sequences are similar enough, linking pairs (union-find). A
    member's similarity is its highest with another, and says whether it was estimated.

    Each page is represented by its sketch values R: all its sequences, or the 1,024 smallest of their
    hashes. A similarity of at least t, exact or estimated, needs |R_a & R_b| >= t * max(|R_a|, |R_b|),
    so with every R in one shared order, the two share one of their first |R| - ceil(t * |R|) + 1
    values (prefix filtering): no pair is missed, and pages with little in common are never compared.
    The shared order puts values found in many pages last, so text common to many pages stays out of
    the prefixes. Pages are taken from smallest R to largest, and a pair is kept only when the smaller
    R has at least t times the values of the larger, which the same bound requires."""
    threshold = NEAR_DUPLICATE_SIMILARITY
    # threshold * n in floating point can land just above a whole number (0.9 * 10 is 9.000000000000002):
    # a small margin keeps every prefix at least as long, and every size check at least as wide, as
    # exact arithmetic gives, so rounding can only add candidates, never drop one.
    margin = 1e-9
    # How many pages hold each value, counted per bucket of values (so a rare value can only look
    # more common): with the value itself, an order that is the same for every page, rarest first.
    # Counted and sorted with built-ins written in C: a crawl has up to a million sketch values.
    counts: Counter[int] = Counter()
    for _address, sketch in candidates:
        counts.update(map(operator.mod, sketch.values, repeat(VALUE_BUCKETS)))

    def prefix_of(values, length: int) -> list[int]:
        ranks = map(counts.__getitem__, map(operator.mod, values, repeat(VALUE_BUCKETS)))
        return [value for _rank, value in sorted(zip(ranks, values, strict=True))[:length]]

    order = sorted(range(len(candidates)), key=lambda i: len(candidates[i][1].values))
    index: dict[int, list[int]] = {}
    pairs: set[tuple[int, int]] = set()
    for j in order:
        values = candidates[j][1].values
        size = len(values)
        for value in prefix_of(values, size - math.ceil(threshold * size - margin) + 1):
            for i in index.get(value, ()):
                if len(candidates[i][1].values) >= threshold * size - margin:
                    pairs.add((i, j))
            index.setdefault(value, []).append(j)
    sets: dict[int, frozenset[int]] = {}

    def members(i: int) -> frozenset[int]:
        found = sets.get(i)
        if found is None:
            found = sets[i] = frozenset(candidates[i][1].values)
        return found

    parent = list(range(len(candidates)))
    best = [(0.0, False)] * len(candidates)

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in sorted(pairs):
        value, estimated = similarity(candidates[i][1], candidates[j][1], members(i), members(j))
        if value >= threshold:
            parent[root(i)] = root(j)
            best[i] = max(best[i], (value, estimated))
            best[j] = max(best[j], (value, estimated))
    grouped: dict[int, list] = {}
    for position, (address, _sketch) in enumerate(candidates):
        grouped.setdefault(root(position), []).append((address, *best[position]))
    return list(grouped.values())


@rule(
    id="content.readability",
    group="content",
    title="Hard-to-read text",
    severity="low",
    site_wide=False,
    why="Text that is hard to read loses visitors, and is harder for search engines and AI answers to "
    "summarise accurately.",
    detection=f"An English HTML page (its language starts with en) that answered 200, does not ask not to "
    f"be indexed and is its own canonical, with at least {READABILITY_MIN_WORDS} words of running text "
    f"(blocks of {PROSE_MIN_WORDS} or more words that end a sentence; headings, dates, labels and short "
    "list items are left out), "
    f"whose Flesch reading ease is below {READABILITY_HARD:g} (very difficult: long sentences and long "
    "words).",
    fix="Use shorter sentences and plainer words, and break long paragraphs up with headings and lists.",
    limits=TEXT_LIMITS + " Only English is judged. Syllables are estimated from vowel groups, and "
    "sentences from end punctuation and the ends of paragraphs, so the score is approximate; specialist "
    "audiences may expect harder text.",
)
def readability(context: CrawlContext, ev: Evaluation) -> None:
    for address, page, text in _eligible(context, ev):
        language = (page.language or "").lower()
        if not language:
            ev.skip("language_unknown")
        elif not language.startswith("en"):
            ev.exclude("not_english")
        elif text.prose_words < READABILITY_MIN_WORDS:
            ev.exclude("too_little_text")
        else:
            _judge_readability(address, text, ev)


def _judge_readability(address, text: MainText, ev: Evaluation) -> None:
    score = flesch_reading_ease(text)
    if score is not None and score < READABILITY_HARD:
        ev.warning(
            page_finding(
                address,
                {
                    "fleschReadingEase": score,
                    "limit": READABILITY_HARD,
                    "words": text.prose_words,  # of running text, which the score is made from
                    "mainTextWords": text.words,
                    "wordsPerSentence": round(text.prose_words / text.prose_sentences, 1),
                }
                | ({"readUpTo": MAX_WORDS} if text.truncated else {}),
            )
        )
    else:
        ev.pass_()
