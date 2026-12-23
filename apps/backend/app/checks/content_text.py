"""The main text of a crawl's stored pages, for the content rules.

Each page's stored HTML is decoded as at crawl time and split into text blocks (paragraphs, list
items, headings, table cells and similar). Navigation, headers, footers, asides, forms, scripts and
styles are left out, and so is template text: a block that appears on more than half of the read
pages (and on at least three). What remains is the page's main text, read up to its first
MAX_WORDS words. This is an estimate: a site whose template does not use those elements keeps some
template text, and text that only scripts add is not seen.

Each page keeps a summary, not its words: counts for the readability formula, and a sketch of its
five-word sequences for near-duplicate comparison (the SKETCH_SIZE smallest of their hashes). Word
hashes come from BLAKE2b, so sketches are the same in every process.

Readability is counted on running text only: blocks of at least PROSE_MIN_WORDS words that end at
least one sentence, each block ending a sentence. Headings, dates, labels and short list items are
not sentences; joined with the paragraphs around them they would read as a few very long ones, and
a page that is mostly lists would score as very hard to read.
"""

import hashlib
import re
from array import array
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

import lxml.html
from lxml import etree

from app.checks.context import CrawlContext
from app.core.config import get_settings
from app.models import ContentBlob
from app.processing.encoding import decode_html
from app.storage.content_store import StorageError, content_store

BOILERPLATE_TAGS = (
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "script",
    "style",
    "noscript",
    "template",
    "svg",
)
BLOCK_TAGS = {
    "body", "p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "blockquote", "pre", "dd", "dt",
    "figcaption", "summary", "caption", "div", "section", "article", "main", "ul", "ol", "dl", "table",
    "thead", "tbody", "tfoot", "tr", "figure", "details", "address", "hr", "br",
}  # fmt: skip
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
# Words as word processors count them: each run of characters between spaces that holds a letter or
# digit, so a web address, a hyphenated word or a dotted name is one word where WORD finds each of
# its parts. Only the count uses it: similarity and readability use WORD.
COUNTED_WORD = re.compile(r"\S*[^\W_]\S*", re.UNICODE)
TEMPLATE_SHARE = 0.5
TEMPLATE_MIN_PAGES = 3
# Main text beyond this many words is not read: it bounds the work and memory of a check.
MAX_WORDS = 10_000
PROSE_MIN_WORDS = 8  # a block shorter than this is a heading, label or list item, not running text
READABILITY_MIN_WORDS = 100  # running text a page needs before its readability is judged
SHINGLE_WORDS = 5
SKETCH_SIZE = 1_024


@dataclass(frozen=True)
class Sketch:
    """A page's five-word sequences: how many distinct ones it has, and the smallest SKETCH_SIZE of
    their hashes in ascending order. When count <= SKETCH_SIZE the values are all of them."""

    count: int
    values: array = field(repr=False)

    @property
    def complete(self) -> bool:
        return self.count <= len(self.values)


@dataclass(frozen=True)
class MainText:
    words: int  # words read (counted as COUNTED_WORD counts them), up to MAX_WORDS
    sentences: int  # in the text read
    blocks: int
    syllables: int  # estimated English syllables of the words read
    sketch: Sketch
    truncated: bool = False  # the main text went on beyond MAX_WORDS
    # The running text among the words read (see the module's description), for readability.
    prose_words: int = 0
    prose_sentences: int = 0
    prose_syllables: int = 0


def _drop(element) -> None:
    """Removes an element but keeps the text that follows it (lxml removes an element's tail too)."""
    parent = element.getparent()
    if parent is None:
        return
    if element.tail:
        previous = element.getprevious()
        if previous is not None:
            previous.tail = (previous.tail or "") + element.tail
        else:
            parent.text = (parent.text or "") + element.tail
    parent.remove(element)


def _is_block(element) -> bool:
    return isinstance(element.tag, str) and element.tag in BLOCK_TAGS


def _own_text(element) -> list[str]:
    """The element's text without that of the blocks inside it (they are visited on their own)."""
    parts = [element.text or ""]
    for child in element:
        if not _is_block(child) and isinstance(child.tag, str):
            parts += _own_text(child)
        parts.append(child.tail or "")
    return parts


def _blocks(html: str) -> list[str]:
    try:
        root = lxml.html.document_fromstring(html)
    except (etree.ParserError, ValueError):
        return []
    body = root.find("body")
    if body is None:
        return []
    for element in list(body.iter(*BOILERPLATE_TAGS)):
        _drop(element)
    found: list[str] = []
    for element in body.iter():
        if _is_block(element):
            text = " ".join(" ".join(_own_text(element)).split())
            if text:
                found.append(text)
    return found


def _key(block: str) -> str:
    return hashlib.sha1(block.casefold().encode("utf-8"), usedforsecurity=False).hexdigest()


class BlockCache:
    """The text blocks of stored copies and their keys, by the copy's sha256 and charset, shared by
    the runs over one crawl: its live results while it runs (app.checks.live), then its final checks
    and analysis. A copy's blocks depend only on its bytes and charset, so an entry is exact. At most
    max_chars of text is kept (about 1.5 bytes of memory a character, keys included). When it is
    full, it keeps what it holds and new copies are read each time: every run reads the crawl's pages
    in the same order, so evicting the oldest would make every read a miss. One thread uses it at a
    time."""

    def __init__(self, max_chars: int = 20_000_000) -> None:
        self.max_chars = max_chars
        self.chars = 0
        self.hits = 0
        self.misses = 0
        self._entries: dict[tuple[str, str | None], tuple[list[str], list[str], int]] = {}

    def get(self, key: tuple[str, str | None]) -> tuple[list[str], list[str]] | None:
        entry = self._entries.get(key)
        if entry is None:
            self.misses += 1
            return None
        self.hits += 1
        return entry[0], entry[1]

    def put(self, key: tuple[str, str | None], blocks: list[str], keys: list[str]) -> None:
        size = sum(map(len, blocks))
        if key in self._entries or self.chars + size > self.max_chars:
            return  # full: what it holds stays
        self._entries[key] = (blocks, keys, size)
        self.chars += size

    def __len__(self) -> int:
        return len(self._entries)


SENTENCE_END = re.compile(r"[.!?]+(?:\s|$)")


def load_texts(context: CrawlContext, keep=None) -> dict[int, MainText | str]:
    """Main text by address id, or the reason it is not available: html_not_stored or
    content_unavailable. Only pages the crawl read with a 200 answer are loaded. keep, if given, is
    called with each page's address id and main text (template text removed), as the analysis of the
    crawl reads it (app.analysis)."""
    store = context.store
    if store is None:
        try:
            store = content_store(get_settings())
        except (StorageError, OSError):
            store = None
    blobs: dict[int, str] = {}
    ids = {p.html_blob_id for p in context.pages.values() if p.html_blob_id is not None}
    if ids and context.session is not None:
        from sqlalchemy import select

        for blob_id, sha in context.session.execute(
            select(ContentBlob.id, ContentBlob.sha256).where(
                ContentBlob.id.in_(ids),
                ContentBlob.organization_id == context.organization_id,
                ContentBlob.mode == context.mode,
            )
        ):
            blobs[blob_id] = sha
    cache: BlockCache | None = context.blocks_cache  # type: ignore[assignment]
    per_page: dict[int, list[str] | str] = {}
    keys: dict[int, list[str]] = {}  # each block's key, made once
    for address_id, page in context.pages.items():
        if page.http_status != 200:
            continue
        if page.html_blob_id is None:
            per_page[address_id] = "html_not_stored"
            continue
        sha = blobs.get(page.html_blob_id)
        cached = cache.get((sha, page.http_charset)) if cache is not None and sha is not None else None
        if cached is not None:
            per_page[address_id], keys[address_id] = cached
            continue
        if sha is None or store is None:
            per_page[address_id] = "content_unavailable"
            continue
        try:
            data = store.get(context.mode, context.organization_id, sha)
        except (StorageError, OSError):
            per_page[address_id] = "content_unavailable"
            continue
        blocks = _blocks(decode_html(data, page.http_charset).text)
        per_page[address_id], keys[address_id] = blocks, [_key(b) for b in blocks]
        if cache is not None:
            cache.put((sha, page.http_charset), blocks, keys[address_id])
    # Template text: blocks repeated across many of the read pages.
    counts: Counter[str] = Counter()
    for block_keys in keys.values():
        counts.update(set(block_keys))
    read = len(keys)
    limit = max(TEMPLATE_MIN_PAGES, read * TEMPLATE_SHARE)
    texts: dict[int, MainText | str] = {}
    word_ids = _WordIds()  # shared by the crawl's pages, whose words repeat
    for address_id, blocks in per_page.items():
        if isinstance(blocks, str):
            texts[address_id] = blocks
            continue
        main = [
            block
            for block, key in zip(blocks, keys[address_id], strict=True)
            if counts[key] < limit or read < TEMPLATE_MIN_PAGES
        ]
        joined = " ".join(main)
        if keep is not None:
            keep(address_id, joined)
        texts[address_id] = summarize(joined, len(main), word_ids, running=main)
    return texts


class _WordIds(dict):
    """Word -> a 64-bit number from BLAKE2b: unlike hash() of a string, the same in every process."""

    def __missing__(self, word: str) -> int:
        value = int.from_bytes(hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest(), "big")
        self[word] = value
        return value


def summarize(
    text: str, blocks: int, ids: _WordIds | None = None, *, running: Sequence[str] | None = None
) -> MainText:
    """The counts and sketch of a page's main text, read up to MAX_WORDS words. Sentences are
    counted in the same text as the words. running: the main text's blocks, of which the running text
    is counted for readability; without them the whole text is one block."""
    # The limit is in words as they are counted (COUNTED_WORD): the text is cut where the last word
    # read ends, and its parts (WORD) are read up to there.
    counted, end, truncated = 0, len(text), False
    for match in COUNTED_WORD.finditer(text):
        if counted == MAX_WORDS:
            truncated = True
            break
        counted += 1
        end = match.end()
    if truncated:
        text = text[:end]
    words = list(map(str.casefold, WORD.findall(text)))
    sentences = max(len(SENTENCE_END.findall(text)), 1 if words else 0)
    total = sum(syllables(word) * n for word, n in Counter(words).items())
    prose = running_text([text] if running is None else running)
    return MainText(counted, sentences, blocks, total, sketch(words, ids), truncated, *prose)


def running_text(blocks: Iterable[str]) -> tuple[int, int, int]:
    """Words, sentences and syllables of the running text among the blocks, read up to MAX_WORDS
    of its parts (WORD, as readability counts them; the main text's limit is in counted words, a
    little later for text with web addresses). A block is running text when it has at least
    PROSE_MIN_WORDS words and ends a sentence;
    each block ends a sentence, so a trailing part without an end mark counts as one."""
    words = sentences = total = 0
    for block in blocks:
        if words >= MAX_WORDS:
            break
        found = WORD.findall(block)
        ends = list(SENTENCE_END.finditer(block))
        if len(found) < PROSE_MIN_WORDS or not ends:
            continue
        if words + len(found) > MAX_WORDS:  # the block is read up to the limit
            found = found[: MAX_WORDS - words]
            cut = 0
            for word in found:
                cut = block.index(word, cut) + len(word)
            ends = [end for end in ends if end.start() < cut]
            block = block[:cut]
        words += len(found)
        sentences += len(ends) + (1 if WORD.search(block, ends[-1].end() if ends else 0) else 0)
        total += sum(syllables(word.casefold()) * n for word, n in Counter(found).items())
    return words, sentences, total


def main_text(words: Sequence[str], sentences: int, blocks: int) -> MainText:
    """A main text from words already split, as tests build them: all of it running text."""
    words = [w.casefold() for w in words]
    total = sum(syllables(word) * n for word, n in Counter(words).items())
    return MainText(len(words), sentences, blocks, total, sketch(words), False, len(words), sentences, total)


def sketch(words: Sequence[str], ids: _WordIds | None = None) -> Sketch:
    """The page's distinct five-word sequences, hashed from their words' numbers (a tuple of ints
    hashes alike in every process), and the SKETCH_SIZE smallest hashes."""
    numbers = tuple(map((ids if ids is not None else _WordIds()).__getitem__, words))
    if len(numbers) < SHINGLE_WORDS:
        hashes = {hash(numbers)} if numbers else set()
    else:
        # zip stops at the last full run: the shifted copies are shorter by design.
        hashes = set(map(hash, zip(*(numbers[k:] for k in range(SHINGLE_WORDS)), strict=False)))
    return Sketch(len(hashes), array("q", smallest(hashes)))


def smallest(values: Iterable[int]) -> list[int]:
    """The SKETCH_SIZE smallest of distinct 64-bit hashes, in order. Hashes are spread evenly, so
    only those below a cut expected to keep about twice as many are sorted; when fewer than
    SKETCH_SIZE fall below it, all are sorted. Either way the result is exact."""
    values = values if isinstance(values, set | frozenset) else set(values)
    if len(values) <= 2 * SKETCH_SIZE:
        return sorted(values)[:SKETCH_SIZE]
    cut = -(2**63) + (2**64 // len(values)) * 2 * SKETCH_SIZE
    below = sorted(filter(cut.__gt__, values))
    if len(below) < SKETCH_SIZE:
        below = sorted(values)
    return below[:SKETCH_SIZE]


VOWELS = re.compile(r"[aeiouy]+")


@lru_cache(maxsize=65_536)  # a site's vocabulary repeats, so each word is counted once
def syllables(word: str) -> int:
    """English syllables, estimated from vowel groups (a silent final e removed)."""
    word = word.lower()
    if len(word) <= 3:
        return 1
    if word.endswith("e") and not word.endswith(("le", "ee")):
        word = word[:-1]
    return max(1, len(VOWELS.findall(word)))


def flesch_reading_ease(text: MainText) -> float | None:
    """Flesch reading ease (0-100, higher is easier) of a page's English running text; None without
    any."""
    if not text.prose_words or not text.prose_sentences:
        return None
    words = text.prose_words
    return round(206.835 - 1.015 * (words / text.prose_sentences) - 84.6 * (text.prose_syllables / words), 1)


def similarity(
    a: Sketch, b: Sketch, sa: frozenset[int] | None = None, sb: frozenset[int] | None = None
) -> tuple[float, bool]:
    """Jaccard similarity of two pages' five-word sequences, and whether it is estimated. Exact when
    both sketches hold all of a page's sequences; otherwise estimated from the SKETCH_SIZE smallest
    hashes of their union (the bottom-k estimator; about 0.01 standard error at 0.9). sa and sb are
    the sketches' values as sets, when the caller already has them."""
    sa = sa if sa is not None else frozenset(a.values)
    sb = sb if sb is not None else frozenset(b.values)
    if a.complete and b.complete:
        common = len(sa & sb)
        union = a.count + b.count - common
        return (common / union if union else 0.0), False
    sample = smallest(sa | sb)
    both = sum(1 for value in sample if value in sa and value in sb)
    return both / len(sample), True
