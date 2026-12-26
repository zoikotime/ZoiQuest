"""Terms of a page's main text (app.analysis.text): stop words and words in other scripts are not
terms, words are reduced to their Snowball stems, and a word's stem is worked out once for every
analysis in the process, from any thread, so live results that analyse the pages again every few
seconds do not stem the same words again."""

import threading
from collections import Counter

import snowballstemmer

from app.analysis import text
from app.analysis.text import Analyser


def test_terms_leave_out_stop_words_and_words_in_other_scripts():
    terms = Analyser().terms(
        "The crawler crawled Москва and café pages in 東京都; naïve crawling isn’t over, "
        "Crawling 2026 Ångström"
    )
    assert terms.counts == Counter({"crawl": 3, "crawler": 1, "café": 1, "page": 1, "naïv": 1, "ångström": 1})
    assert terms.spellings["crawl"] == Counter({"crawling": 2, "crawled": 1})
    assert list(terms.spellings) == ["crawler", "crawl", "café", "page", "naïv", "ångström"]
    # Words of three or more letters are read, in any script; the, and, isn't and over are stop words.
    assert (terms.words, terms.stop_words) == (14, 4)


def test_a_words_stem_is_worked_out_once_for_every_analysis():
    text.stem.cache_clear()
    sentence = "Crawlers crawled the crawling pages"
    first = Analyser().terms(sentence)
    worked_out = text.stem.cache_info().misses
    second = Analyser().terms(sentence)
    assert text.stem.cache_info().misses == worked_out  # the second analysis stems no word again
    assert first.counts == second.counts == Counter({"crawl": 2, "crawler": 1, "page": 1})
    assert text.stem.cache_info().maxsize == text.STEM_CACHE_SIZE  # what is kept has a limit


def test_stems_are_the_same_whichever_thread_works_them_out():
    roots = ("connect", "relat", "generaliz", "hopeful", "formaliz", "sensitiv", "operat", "argu")
    endings = ("ed", "ing", "ion", "ions", "ive", "ively", "er", "ers", "ness", "ization")
    words = [root + ending for root in roots for ending in endings]
    expected = {word: snowballstemmer.stemmer("english").stemWord(word) for word in words}
    text.stem.cache_clear()
    results: list[dict] = []
    start = threading.Barrier(8)

    def work(order: list[str]) -> None:
        start.wait()
        results.append({word: text.stem(word) for word in order})

    threads = [threading.Thread(target=work, args=(words[i:] + words[:i],)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 8
    assert all(result == expected for result in results)
