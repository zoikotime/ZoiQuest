"""The content rules on the local test site's "content" variant: a long simple page, two near-copies
that differ in their last word, a thin page, a page of one very long sentence of long words, and a
French page, all sharing a navigation and footer that must not count as their text."""

import os
import random
import subprocess
import sys
import time

from app.checks.content_text import (
    COUNTED_WORD,
    MAX_WORDS,
    SENTENCE_END,
    SKETCH_SIZE,
    WORD,
    _blocks,
    flesch_reading_ease,
    main_text,
    running_text,
    similarity,
    sketch,
    smallest,
    summarize,
    syllables,
)
from app.checks.rules.content import NEAR_DUPLICATE_SIMILARITY, READABILITY_HARD, _groups
from tests.support.local_site import simple_text
from tests.test_checks_rules import Site, run
from tests.test_checks_runs import findings_of, results_of, run_of
from tests.test_crawls import client, crawl_and_run, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls


def content_site(shop) -> None:
    shop.state.home_mode = "content"
    shop.state.sitemap_mode = "missing"


def path_of(url: str) -> str:
    return "/" + url.split("/", 3)[3]


def test_content_rules_find_exactly_the_planted_cases(client, setup, settings, db, shop):
    content_site(shop)
    org, site = setup
    crawl = crawl_and_run(client, org, site, settings)
    assert crawl["coverage"]["state"] == "complete"
    run = run_of(db, crawl["id"])
    results = results_of(db, run.id)

    thin = {path_of(f.url): f.evidence for f in findings_of(db, run.id, "content.thin")}
    assert sorted(thin) == ["/ct/copy-a", "/ct/copy-b", "/ct/thin"]
    # The navigation, footer and the line on every page are not counted as the page's text.
    assert thin["/ct/thin"]["mainTextWords"] == 21  # 20 words and the heading
    assert results["content.thin"].passed == 4  # /, /ct/long, /ct/hard, /ct/fr

    groups = findings_of(db, run.id, "content.near_duplicate")
    assert len(groups) == 1 and groups[0].subject == "group"
    members = groups[0].evidence["pages"]["items"]
    assert sorted(path_of(m["url"]) for m in members) == ["/ct/copy-a", "/ct/copy-b"]
    assert all(0.9 <= m["similarity"] < 1 for m in members)
    near = results["content.near_duplicate"]
    assert (near.warnings, near.passed) == (2, 4)
    assert near.not_applicable_reasons["too_little_text"] == 1  # /ct/thin

    hard = findings_of(db, run.id, "content.readability")
    assert [path_of(f.url) for f in hard] == ["/ct/hard"]
    assert hard[0].evidence["fleschReadingEase"] < 30
    readable = results["content.readability"]
    assert readable.passed == 4  # /, /ct/long and the two copies
    assert readable.not_applicable_reasons["not_english"] == 1
    assert readable.not_applicable_reasons["too_little_text"] == 1


def test_a_page_whose_html_is_not_available_is_not_checked(client, setup, settings, db, shop, monkeypatch):
    """When the stored HTML cannot be read, the content rules say so instead of passing the page."""
    from app.storage import content_store as store_module

    content_site(shop)
    org, site = setup

    def unreadable(self, mode, organization, sha256):
        raise store_module.BlobMissing("gone")

    crawl = crawl_and_run(client, org, site, settings, maxPages=1)
    monkeypatch.setattr(store_module.ContentStore, "get", unreadable)
    response = client.post(
        f"/v1/orgs/{org.id}/crawls/{crawl['id']}/checks/run",
        headers={"X-ZoiQuest-Test-User": "admin@zoiquest.test"},
    )
    assert response.status_code == 200
    run = run_of(db, crawl["id"])
    thin = results_of(db, run.id)["content.thin"]
    assert thin.passed == 0 and thin.warnings == 0
    assert thin.not_checked_reasons.get("content_unavailable") == 1


def test_main_text_leaves_out_navigation_and_scripts():
    html = (
        "<html><body><nav><a href='/'>Menu words here</a></nav><script>var hidden = 1;</script>"
        "<main><h1>Title</h1><p>Hello <strong>bold</strong> world.</p><ul><li>One item</li></ul></main>"
        "<footer>Footer text</footer></body></html>"
    )
    assert _blocks(html) == ["Title", "Hello bold world.", "One item"]


def test_reading_ease_is_high_for_plain_text_and_low_for_dense_text():
    plain = main_text(["the", "cat", "sat", "on", "the", "mat", "and", "the", "sun", "was", "warm"], 1, 1)
    dense = main_text(["institutionalisation", "characteristically"] * 20, 1, 1)
    assert flesch_reading_ease(plain) > 80
    assert flesch_reading_ease(dense) < 0
    assert syllables("cat") == 1 and syllables("garden") == 2 and syllables("make") == 1


# Listings as real sites have them: job titles, and dated news items, without end marks.
JOBS = [f"Senior Python Developer, Engineering Department, Location {n}" for n in range(30)]
NEWS = [
    "Latest News",
    "More news",
    *(f"2026-12-{day:02} Python 3.{day}.0 is now available" for day in range(1, 21)),
]


def _page_of(blocks: list[str]):
    return summarize(" ".join(blocks), len(blocks), running=blocks)


def test_readability_is_judged_on_running_text_not_on_headings_and_lists():
    """Headings, dates and short list items have no end marks. Read with the page's paragraphs as
    one text, they joined them into a few very long sentences, and a listing scored as very hard to
    read; only running text is judged now, and each block ends a sentence."""
    intro = "Find a job or post one. We list openings at companies using Python."
    jobs = _page_of([intro, *JOBS])
    assert (jobs.prose_words, jobs.prose_sentences) == (13, 2)
    joined = main_text(WORD.findall(" ".join([intro, *JOBS])), jobs.sentences, len(JOBS) + 1)
    assert flesch_reading_ease(joined) < 0  # as the whole text was read before
    site = Site()
    site.texts[site.find("/").id] = jobs
    ev = run("content.readability", site)
    assert ev.findings == [] and ev.not_applicable_reasons["too_little_text"] == 1  # 13 words of running text

    # A news listing beside a paragraph of plain sentences is judged by the paragraph alone.
    paragraph = simple_text(120, 1)
    news = _page_of([*NEWS, paragraph])
    alone = summarize(paragraph, 1)
    assert (news.prose_words, news.prose_sentences) == (alone.prose_words, alone.prose_sentences) == (120, 20)
    assert flesch_reading_ease(news) == flesch_reading_ease(alone) > 60
    site.texts[site.find("/").id] = news
    assert run("content.readability", site).passed == 1

    # Hard running text is still hard, whatever lists surround it.
    hard = _page_of([*NEWS, " ".join(["institutionalisation characteristically"] * 60) + "."])
    assert flesch_reading_ease(hard) < READABILITY_HARD
    site.texts[site.find("/").id] = hard
    assert run("content.readability", site).warnings == 1

    # A page with no running text has no score.
    assert _page_of(NEWS).prose_words == 0 and flesch_reading_ease(_page_of(NEWS)) is None


def test_running_text_ends_a_sentence_at_the_end_of_each_block():
    assert running_text(["One two three four five six seven eight."])[:2] == (8, 1)
    assert running_text(["One two three four. Five six seven eight"])[:2] == (8, 2)
    assert running_text(["“One two three four. Five six seven eight.”"])[:2] == (8, 2)  # a quoted end
    assert running_text(["One two three four five six seven."])[:2] == (0, 0)  # seven words: a label
    assert running_text(["One two three four five six seven eight"])[:2] == (0, 0)  # no end mark


# Near-duplicate comparison on sketches, in memory. Synthetic words only.

VOCABULARY = [f"w{i}" for i in range(400)]


def _words(seed: int, count: int) -> list[str]:
    rng = random.Random(seed)  # noqa: S311 - synthetic test words, not security
    return [rng.choice(VOCABULARY) for _ in range(count)]


def _changed(words: list[str], share: float, seed: int) -> list[str]:
    """A copy with about `share` of its words replaced."""
    rng = random.Random(seed)  # noqa: S311 - synthetic test words, not security
    return [f"x{rng.randrange(10**9)}" if rng.random() < share else w for w in words]


def _exact(a: list[str], b: list[str]) -> float:
    def runs(words):
        return {tuple(words[k : k + 5]) for k in range(len(words) - 4)}

    x, y = runs(a), runs(b)
    return len(x & y) / len(x | y)


class Page:
    def __init__(self, url: str) -> None:
        self.url, self.id = url, url


def test_similarity_is_exact_for_pages_a_sketch_holds_whole():
    a = _words(1, 600)
    b = a[:-1] + ["changed"]  # the last five-word run differs
    sa, sb = sketch(a), sketch(b)
    assert sa.complete and sb.complete
    value, estimated = similarity(sa, sb)
    assert not estimated and value == _exact(a, b)


def test_similarity_of_long_pages_is_estimated_close_to_the_exact_value():
    a = _words(2, 6_000)
    for share in (0.005, 0.01, 0.03):
        b = _changed(a, share, seed=int(share * 1000))
        value, estimated = similarity(sketch(a), sketch(b))
        assert estimated and abs(value - _exact(a, b)) < 0.04, share


def test_a_pair_at_exactly_the_threshold_is_grouped():
    # Ten runs against nine of them: similarity 9/10, which floating point can push off the threshold.
    a = _words(3, 14)
    b = a[:-1]
    assert _exact(a, b) == NEAR_DUPLICATE_SIMILARITY
    [group] = _groups([(Page("/a"), sketch(a)), (Page("/b"), sketch(b))])
    assert sorted(p.url for p, _, _ in group) == ["/a", "/b"]


def test_prefix_filtering_finds_every_pair_a_full_comparison_finds():
    """Pages of many sizes and similarities: the groups equal those of comparing every pair exactly."""
    rng = random.Random(7)  # noqa: S311 - synthetic test words, not security
    pages = []
    for base in range(12):
        words = _words(100 + base, rng.choice([60, 300, 900, 1_100, 2_500]))
        pages.append(words)
        for copy in range(3):
            pages.append(_changed(words, rng.choice([0.0, 0.002, 0.01, 0.02, 0.2]), seed=base * 10 + copy))
    sketches = [(Page(f"/p{i}"), sketch(w)) for i, w in enumerate(pages)]
    found = {frozenset(p.url for p, _, _ in g) for g in _groups(sketches) if len(g) > 1}
    # The same groups from every pair, using the same similarity function.
    parent = list(range(len(pages)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for i in range(len(pages)):
        for j in range(i + 1, len(pages)):
            if similarity(sketches[i][1], sketches[j][1])[0] >= NEAR_DUPLICATE_SIMILARITY:
                parent[root(i)] = root(j)
    groups: dict[int, set] = {}
    for i in range(len(pages)):
        groups.setdefault(root(i), set()).add(f"/p{i}")
    assert found == {frozenset(g) for g in groups.values() if len(g) > 1}
    assert found  # the planted copies are found


def test_main_text_is_read_up_to_its_word_limit_with_sentences_counted_in_the_same_text():
    sentence = "the tea is warm and green today. "
    text = summarize(sentence * 2_000, 1)  # 14,000 words in 2,000 sentences
    assert text.truncated and text.words == MAX_WORDS
    # 1,428 whole sentences; the one cut at the limit has no end mark, so, like any text without one,
    # it is not counted.
    assert text.sentences == MAX_WORDS // 7
    assert summarize(sentence * 10, 1) == summarize(sentence * 10, 1)
    assert not summarize(sentence * 10, 1).truncated


def test_words_read_up_to_the_limit_are_those_of_reading_every_word_then_cutting():
    """Matching only up to the limit gives the same words, sentences and sketch as reading the
    whole text and cutting it after the limit's last word."""
    rng = random.Random(7)  # noqa: S311 - test data
    vocabulary = ["tea", "Warm", "it's", "don’t", "café", "naïve", "2026", "Ünïcode", "go."]  # a word each

    def reference(text: str):
        # The limit is in words as word processors count them (see the tests below); the parts that
        # similarity and readability read are those of the text up to the limit's last word.
        ends = [match.end() for match in COUNTED_WORD.finditer(text)]
        if len(ends) > MAX_WORDS:
            text = text[: ends[MAX_WORDS - 1]]
        words = [w.casefold() for w in WORD.findall(text)]
        counted = len(COUNTED_WORD.findall(text))
        return counted, max(len(SENTENCE_END.findall(text)), 1 if words else 0), sketch(words)

    empty = summarize("", 1)
    assert (empty.words, empty.sentences, empty.sketch) == reference("")
    for total in (3, MAX_WORDS - 1, MAX_WORDS, MAX_WORDS + 1, MAX_WORDS + 2, 3 * MAX_WORDS):
        # "x_y" is one word of two parts, "." none and "trailing!" one: the text has `total` words.
        text = "x_y " + " ".join(rng.choice(vocabulary) for _ in range(total - 2)) + " . trailing!"
        assert len(COUNTED_WORD.findall(text)) == total
        read = summarize(text, 1)
        assert (read.words, read.sentences, read.sketch) == reference(text)
        assert read.truncated == (total > MAX_WORDS)


def test_the_word_limit_is_in_words_as_they_are_counted():
    # 6,000 web addresses are 6,000 words to a reader and 30,000 parts: the page is read whole, not
    # cut after 10,000 parts. A longer one is cut after its 10,000th word, so its count is the limit.
    address = "https://example.org/a/b"
    whole = summarize(" ".join([address] * 6_000), 1)
    assert not whole.truncated and whole.words == 6_000
    longer = summarize(" ".join([address] * 12_000), 1)
    assert longer.truncated and longer.words == MAX_WORDS


def test_words_are_counted_as_word_processors_count_them():
    # Each run of characters between spaces that holds a letter or digit is one word: a web address,
    # an email address, a hyphenated word and a dotted name are one word each, and a dash alone is
    # none. Similarity and readability still read each part (WORD).
    text = (
        "Browse https://core.svn.wordpress.org/ or e-mail a.b@example.org — state-of-the-art django.contrib"
    )
    assert summarize(text, 1).words == 7
    assert len(WORD.findall(text)) == 19
    # A page just under the thin limit by a reader's count is thin, however many parts its
    # addresses have.
    page = " ".join(["word"] * 145 + ["https://core.svn.wordpress.org/"] * 4)
    assert summarize(page, 1).words == 149


def test_the_smallest_hashes_are_exact_however_they_are_spread():
    """The cut is a shortcut for evenly spread hashes; any other spread falls back to sorting all."""
    rng = random.Random(11)  # noqa: S311 - test data
    spreads = {
        "even": {rng.randrange(-(2**63), 2**63) for _ in range(20_000)},
        "all high": {2**62 + rng.randrange(2**40) for _ in range(20_000)},
        "few low": {rng.randrange(-(2**63), -(2**63) + 1_000) for _ in range(100)}
        | {2**62 + i for i in range(10_000)},
        "just over the cut size": {rng.randrange(-(2**63), 2**63) for _ in range(2 * SKETCH_SIZE + 1)},
        "at the sketch size": set(range(SKETCH_SIZE)),
        "small": {5, -3, 9},
        "none": set(),
    }
    for name, values in spreads.items():
        assert smallest(values) == sorted(values)[:SKETCH_SIZE], name
        assert smallest(frozenset(values)) == sorted(values)[:SKETCH_SIZE], name


def test_sketches_are_the_same_in_every_process():
    """Python randomizes hash() of strings per process; sketches must not depend on it, or the same
    pages would compare differently in two checks."""
    code = (
        "from app.checks.content_text import sketch;"
        "s = sketch([f'w{i % 97}' for i in range(3000)]);"
        "print(s.count, list(s.values)[:5], sum(s.values))"
    )
    outputs = set()
    for seed in ("1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        command = [sys.executable, "-c", code]  # this interpreter and a fixed script
        done = subprocess.run(command, capture_output=True, text=True, env=env, check=True)  # noqa: S603
        outputs.add(done.stdout)
    assert len(outputs) == 1


def test_near_duplicate_grouping_of_1000_long_pages_is_quick():
    """1,000 pages of 3,000 words from a small vocabulary: many shared runs, no near-copies."""
    pages = [(Page(f"/p{i}"), sketch(_words(i, 3_000))) for i in range(1_000)]
    # The best of up to three runs, so a moment of load on the machine doesn't fail it;
    # a slow implementation is over the limit on every run.
    times = []
    for _ in range(3):
        started = time.perf_counter()
        groups = _groups(pages)
        times.append(time.perf_counter() - started)
        assert all(len(g) == 1 for g in groups)
        if times[-1] < 5:
            break
    assert min(times) < 5, times
    assert len(pages[0][1].values) == SKETCH_SIZE
