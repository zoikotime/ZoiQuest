"""Terms of a page's main text: words without English function words, reduced to their stems.

The method is deterministic, so the same pages always give the same terms: words of three or more
Latin letters, lower-cased, without the stop words, dates and times below, stemmed with the Snowball
English stemmer (so "crawl", "crawled" and "crawling" count as one term, shown in its most common
form on the site). Words in other scripts on an English page are mostly names of other languages in
a language menu, and are not terms.
Only English text is analysed: other languages would need their own stop words and stemmer, and are
reported as not evaluated instead of giving wrong terms.
"""

import functools
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field

import snowballstemmer

WORD = re.compile(r"[^\W\d_]{3,}(?:['’][^\W\d_]+)*", re.UNICODE)

# Common English function words, and words that only describe the web page itself.
_STOP_WORDS = """
    a about above across after afterwards again against all almost alone along already also although
    always am among amongst an and another any anybody anyhow anyone anything anyway anywhere are
    around as at back be became because become becomes becoming been before beforehand behind being
    below beside besides between beyond both but by can cannot could did do does doing done down due
    during each either else elsewhere enough etc even ever every everybody everyone everything
    everywhere except few first for former formerly from further get gets getting give given gives go
    goes going gone got had has have having he her here hers herself him himself his how however i if
    in indeed instead into is it its itself just keep last latter least less let lets like likely made
    make makes many may me meanwhile might mine more moreover most mostly much must my myself namely
    neither never nevertheless next no nobody none nor not nothing now nowhere of off often on once one
    only onto or other others otherwise our ours ourselves out over own per perhaps please put quite
    rather really said same say says see seem seemed seeming seems several she should since so some
    somehow someone something sometime sometimes somewhere still such than that the their theirs them
    themselves then thence there thereafter thereby therefore therein thereupon these they this those
    though through throughout thru thus to together too toward towards under until up upon us use used
    uses using very via was way we well were what whatever when whence whenever where whereafter
    whereas whereby wherein whereupon wherever whether which while whither who whoever whole whom whose
    why will with within without would yet you your yours yourself yourselves
    can't couldn't didn't doesn't don't hadn't hasn't haven't isn't it's let's shouldn't that's
    there's they're wasn't we're weren't what's won't wouldn't you're you've i'm i've we've
    also new get got two three four five six seven eight nine ten
    click here skip toggle menu javascript browser loading cookie cookies
"""
STOP_WORDS = frozenset(_STOP_WORDS.split())

# Words of dates and times: on news and event listings they are frequent, but never a topic.
_NOT_TERMS = """
    january february march april june july august september october november december
    jan feb mar apr jun jul aug sep sept oct nov dec
    monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri
    utc gmt
"""
NOT_TERMS = frozenset(_NOT_TERMS.split())


def _latin(word: str) -> bool:
    """Basic Latin and the Latin letters with accents (up to Latin Extended-B)."""
    return word.isascii() or all(ch.isascii() or "\u00c0" <= ch <= "\u024f" for ch in word)


# Distinct words whose stems are kept for every analysis in the process: a site's vocabulary is
# usually some tens of thousands of words (a few megabytes); the least recently used go first.
STEM_CACHE_SIZE = 65_536

_local = threading.local()


@functools.lru_cache(maxsize=STEM_CACHE_SIZE)
def stem(word: str) -> str:
    """A word's Snowball English stem, kept for every analysis in the process, so live results,
    which analyse a running crawl's pages again every few seconds, stem each word once. A stemmer
    keeps state while it works, so each thread has its own."""
    stemmer = getattr(_local, "stemmer", None)
    if stemmer is None:
        stemmer = _local.stemmer = snowballstemmer.stemmer("english")
    return stemmer.stemWord(word)


# A page's text counts as English when its language says so, or when it declares none and at
# least this share of its words are English stop words (ordinary English prose is about 40-50%).
ENGLISH_STOP_SHARE = 0.25


@dataclass
class Terms:
    """A text's terms: stem -> count, and each stem's spellings with their counts."""

    counts: Counter = field(default_factory=Counter)
    spellings: dict[str, Counter] = field(default_factory=dict)
    words: int = 0  # words of three or more letters read
    stop_words: int = 0


class Analyser:
    """Splits texts into terms. One per analysis: it looks up the stems of its pages' words once
    (stem keeps them for every analysis)."""

    def __init__(self) -> None:
        self._stems: dict[str, str] = {}

    def stem(self, word: str) -> str:
        found = self._stems.get(word)
        if found is None:
            found = self._stems[word] = stem(word)
        return found

    def terms(self, text: str) -> Terms:
        out = Terms()
        for match in WORD.finditer(text):
            word = match.group(0).casefold().replace("’", "'")
            out.words += 1
            if word in STOP_WORDS:
                out.stop_words += 1
                continue
            if word in NOT_TERMS or not _latin(word):
                continue
            if "'" in word:
                word = word.split("'", 1)[0]
                if len(word) < 3 or word in STOP_WORDS:
                    continue
            root = self.stem(word)
            out.counts[root] += 1
            forms = out.spellings.get(root)
            if forms is None:
                forms = out.spellings[root] = Counter()
            forms[word] += 1
        return out

    def stems_of(self, text: str | None) -> set[str]:
        """The stems of a short text, such as a title or heading."""
        if not text:
            return set()
        return set(self.terms(text).counts)


def is_english(language: str | None, terms: Terms) -> bool:
    if language:
        return language.strip().lower().split("-", 1)[0].split("_", 1)[0] == "en"
    return terms.words > 0 and terms.stop_words / terms.words >= ENGLISH_STOP_SHARE


def idf(documents: int, frequency: int) -> float:
    """Smoothed inverse document frequency: rarer terms across the site weigh more."""
    return math.log((1 + documents) / (1 + frequency)) + 1.0


def weights(counts: Counter, frequencies: Counter, documents: int, top: int) -> dict[str, float]:
    """A page's strongest terms by TF-IDF (count on the page times idf), as a unit-length vector.
    The plain count, not a damped one, keeps a page's own topic, which it repeats, ahead of words
    it uses once that no other page happens to use; pages compared by these vectors are similar
    when they share their main topic."""
    scored = {term: n * idf(documents, frequencies[term]) for term, n in counts.items()}
    best = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))[:top]
    norm = math.sqrt(sum(w * w for _t, w in best)) or 1.0
    return {term: w / norm for term, w in best}


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(w * b[t] for t, w in a.items() if t in b)
