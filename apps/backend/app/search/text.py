"""Keyword text: normalization, tokens, variant keys, and TF-IDF vectors with cosine similarity.

Everything here is deterministic and runs locally (numpy and scipy, imported where they are used: they
take 40 MB, and most processes never compare keywords). Normalization keeps accents and
inner punctuation ("c++", "node.js", "covid-19") because they change what is searched for.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scipy import sparse

MAX_KEYWORD_CHARS = 300

_QUOTES = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201b": "'", "\u2032": "'", "\u201c": '"', "\u201d": '"'}
)
_DASHES = re.compile(r"[\u2010-\u2015\u2212]")
_SPACES = re.compile(r"\s+")
_EDGE = " \t\"'`.,;:!?()[]{}<>|/\\*"
_TOKEN_EDGE = "\"'`.,;:!?()[]{}<>|/\\*"  # noqa: S105 - punctuation, not a secret

# English stopwords for variant keys and similarity. Question words are kept: they carry intent.
STOPWORDS = {
    "en": frozenset(
        "a an the and or of to in on at for from by with without into onto about as is are was were be been "  # noqa: SIM905
        "being it its this that these those i me my we our you your he she they them their his her "
        "do does did so than then there here very just also too can could should would will shall may might "
        "must not no nor only own same such some any each other more most".split()
    )
}


# Words that change how a search is framed (its intent, price, place or time) rather than what it is
# about. In similarity they weigh MODIFIER_WEIGHT, so "best trail running shoes" and "cheap trail running
# shoes" stay close, and "best camping tent" is not grouped with "best running socks". Singular forms.
MODIFIERS = {
    "en": frozenset(
        "best top cheap cheapest affordable buy free professional review price cost near online beginner "  # noqa: SIM905
        "sale alternative idea tip guide comparison deal discount brand how what where which why when who "
        "much worth vs versus new latest good great".split()
    )
}
_YEAR = re.compile(r"^(19|20)\d\d$")
MODIFIER_WEIGHT = 0.3


def normalize(value: str) -> str:
    """The form keywords are compared and deduplicated in. Empty when nothing is left."""
    text = unicodedata.normalize("NFKC", value).translate(_QUOTES)
    text = _DASHES.sub("-", text).casefold()
    text = _SPACES.sub(" ", text).strip(_EDGE)
    return _SPACES.sub(" ", text).strip()


def tokens(normalized: str) -> list[str]:
    out = []
    for raw in normalized.split(" "):
        token = raw.strip(_TOKEN_EDGE)
        if token:
            out.append(token)
    return out


def stopwords(language: str) -> frozenset[str]:
    return STOPWORDS.get(language, frozenset())


def singular(word: str, language: str) -> str:
    """A light English singular for matching variants only ("shoes" and "shoe"). Other languages
    are left as they are: a wrong rule would merge words that differ."""
    if language != "en" or len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes", "zzes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "os")):
        return word[:-1]
    return word


def content_tokens(normalized: str, language: str) -> list[str]:
    """Tokens without stopwords (all tokens when every one is a stopword)."""
    all_tokens = tokens(normalized)
    stop = stopwords(language)
    kept = [t for t in all_tokens if t not in stop]
    return kept or all_tokens


def variant_key(normalized: str, language: str) -> str:
    """Keywords with the same key differ only in word order, simple plurals or stopwords."""
    words = sorted(singular(t, language) for t in content_tokens(normalized, language))
    return " ".join(words)[:MAX_KEYWORD_CHARS]


def url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def is_modifier(word: str, language: str) -> bool:
    return word in MODIFIERS.get(language, frozenset()) or bool(_YEAR.match(word))


def features(normalized: str, language: str) -> tuple[Counter, Counter]:
    """Two feature sets, on singular forms without stopwords:
    - words: every word, and pairs of neighbouring topic words (modifiers left out of pairs);
    - characters: 3- to 5-grams inside the topic words, which catch spelling variants.
    A keyword made only of modifiers uses all its words as topic words."""
    words = [singular(t, language) for t in content_tokens(normalized, language)]
    topic = [w for w in words if not is_modifier(w, language)] or words
    found: Counter = Counter()
    for word in words:
        found["w:" + word] += 1
    for first, second in zip(topic, topic[1:], strict=False):
        found["b:" + first + " " + second] += 1
    grams: Counter = Counter()
    for word in topic:
        padded = f" {word} "
        for n in (3, 4, 5):
            for i in range(len(padded) - n + 1):
                grams["c:" + padded[i : i + n]] += 1
    return found, grams


# The share of a similarity that comes from character n-grams. Words carry the meaning; n-grams only
# bring spelling variants closer, so a long unusual word cannot outweigh the words two keywords share.
CHAR_SHARE = 0.25


def _factor(name: str, language: str) -> float:
    return MODIFIER_WEIGHT if name.startswith("w:") and is_modifier(name[2:], language) else 1.0


class Vectors:
    """TF-IDF vectors of a keyword set, with cosine similarity in mind.

    Weights: sublinear term frequency times a smoothed idf, log((1 + n) / (1 + df)) + 1, so rarer
    features weigh more but a feature every keyword shares still counts (it is what keeps a seed's
    variations together); modifier words weigh MODIFIER_WEIGHT. Each keyword's word part and character
    part are normalized separately and combined so that the cosine of two keywords is
    (1 - CHAR_SHARE) x word cosine + CHAR_SHARE x character cosine."""

    def __init__(self, texts: Sequence[str], language: str) -> None:
        import numpy as np
        from scipy import sparse

        counted = [features(t, language) for t in texts]
        vocabulary: dict[str, int] = {}
        df: Counter = Counter()
        for parts in counted:
            for part in parts:
                for name in part:
                    if name not in vocabulary:
                        vocabulary[name] = len(vocabulary)
                    df[name] += 1
        n = len(texts)
        idf = {name: math.log((1 + n) / (1 + count)) + 1.0 for name, count in df.items()}
        rows, cols, data = [], [], []
        for row, parts in enumerate(counted):
            for part, share in zip(parts, (1.0 - CHAR_SHARE, CHAR_SHARE), strict=True):
                weights = {
                    name: (1 + math.log(count)) * idf[name] * _factor(name, language)
                    for name, count in part.items()
                }
                norm = math.sqrt(sum(w * w for w in weights.values()))
                if norm == 0:
                    continue
                scale = math.sqrt(share) / norm
                for name, weight in weights.items():
                    rows.append(row)
                    cols.append(vocabulary[name])
                    data.append(weight * scale)
        matrix = sparse.csr_matrix((data, (rows, cols)), shape=(n, len(vocabulary)), dtype=np.float64)
        # Rows have unit length already; normalizing again only removes rounding.
        norms = np.sqrt(np.asarray(matrix.multiply(matrix).sum(axis=1)).ravel())
        self.matrix = sparse.diags(1.0 / np.where(norms == 0, 1.0, norms)) @ matrix
        self.vocabulary = vocabulary
        self.df = df

    def shared_matrix(self) -> sparse.csr_matrix:
        """The same vectors without features only one keyword has: they cannot add to any similarity
        between two keywords, so dropping them leaves every cosine unchanged and the products smaller."""
        import numpy as np

        keep = np.array([self.df[name] > 1 for name in self.vocabulary], dtype=bool)
        return self.matrix[:, np.flatnonzero(keep)].tocsr()


def neighbours(
    vectors: Vectors, threshold: float, limit: int = 50, block: int = 512
) -> list[list[tuple[int, float]]]:
    """For each keyword, the other keywords at least `threshold` similar (cosine), most similar
    first, at most `limit`. Exact: every pair is compared, in blocks of rows to bound memory."""
    return matrix_neighbours(vectors.shared_matrix(), threshold, limit, block)


def matrix_neighbours(
    matrix: sparse.csr_matrix, threshold: float, limit: int = 50, block: int = 512
) -> list[list[tuple[int, float]]]:
    """The same search on any matrix of unit-length rows (keywords, or cluster centroids)."""
    import numpy as np

    transposed = matrix.T.tocsc()
    n = matrix.shape[0]
    found: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    for start in range(0, n, block):
        product = (matrix[start : start + block] @ transposed).tocsr()
        for offset in range(product.shape[0]):
            row = start + offset
            begin, end = product.indptr[offset], product.indptr[offset + 1]
            columns = product.indices[begin:end]
            values = product.data[begin:end]
            mask = (values >= threshold) & (columns != row)
            if not mask.any():
                continue
            columns, values = columns[mask], values[mask]
            order = np.lexsort((columns, -values))[:limit]
            found[row] = [(int(columns[i]), round(float(values[i]), 4)) for i in order]
    return found


def pair_similarity(a: str, b: str, language: str) -> float:
    """Cosine similarity of two keywords on their own features, combined as in Vectors but without a
    keyword set's idf weights. Explains manual cluster edits, discovery candidates and similar keywords."""
    total = 0.0
    for part_a, part_b, share in zip(
        features(a, language), features(b, language), (1.0 - CHAR_SHARE, CHAR_SHARE), strict=True
    ):

        def weight(name: str, count: int) -> float:
            return (1 + math.log(count)) * _factor(name, language)

        dot = sum(weight(k, part_a[k]) * weight(k, part_b[k]) for k in part_a.keys() & part_b.keys())
        na = math.sqrt(sum(weight(k, v) ** 2 for k, v in part_a.items()))
        nb = math.sqrt(sum(weight(k, v) ** 2 for k, v in part_b.items()))
        if na and nb:
            total += share * dot / (na * nb)
    return round(total, 4)


def jaccard(first: Iterable[str], second: Iterable[str]) -> float:
    a, b = set(first), set(second)
    return len(a & b) / len(a | b) if a | b else 0.0
