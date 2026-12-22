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
TEMPLATE_SHARE = 0.5
TEMPLATE_MIN_PAGES = 3
# Main text beyond this many words is not read: it bounds the work and memory of a check.
MAX_WORDS = 10_000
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
    words: int  # words read, up to MAX_WORDS
    sentences: int  # in the text read
    blocks: int
    syllables: int  # estimated English syllables of the words read
    sketch: Sketch
    truncated: bool = False  # the main text went on beyond MAX_WORDS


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


SENTENCE_END = re.compile(r"[.!?]+(?:\s|$)")


def load_texts(context: CrawlContext) -> dict[int, MainText | str]:
    """Main text by address id, or the reason it is not available: html_not_stored or
    content_unavailable. Only pages the crawl read with a 200 answer are loaded."""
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
    per_page: dict[int, list[str] | str] = {}
    for address_id, page in context.pages.items():
        if page.http_status != 200:
            continue
        if page.html_blob_id is None:
            per_page[address_id] = "html_not_stored"
            continue
        sha = blobs.get(page.html_blob_id)
        if sha is None or store is None:
            per_page[address_id] = "content_unavailable"
            continue
        try:
            data = store.get(context.mode, context.organization_id, sha)
        except (StorageError, OSError):
            per_page[address_id] = "content_unavailable"
            continue
        per_page[address_id] = _blocks(decode_html(data, page.http_charset).text)
    # Template text: blocks repeated across many of the read pages. Each block's key is made once.
    keys: dict[int, list[str]] = {}
    counts: Counter[str] = Counter()
    for address_id, blocks in per_page.items():
        if isinstance(blocks, list):
            keys[address_id] = [_key(b) for b in blocks]
            counts.update(set(keys[address_id]))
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
        texts[address_id] = summarize(" ".join(main), len(main), word_ids)
    return texts


class _WordIds(dict):
    """Word -> a 64-bit number from BLAKE2b: unlike hash() of a string, the same in every process."""

    def __missing__(self, word: str) -> int:
        value = int.from_bytes(hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest(), "big")
        self[word] = value
        return value


def summarize(text: str, blocks: int, ids: _WordIds | None = None) -> MainText:
    """The counts and sketch of a page's main text, read up to MAX_WORDS words. Sentences are
    counted in the same text as the words."""
    found = WORD.findall(text)
    truncated = len(found) > MAX_WORDS
    if truncated:
        del found[MAX_WORDS:]
        # Where the last word read ends. Words are found in order, and nothing between two words can
        # start one, so each word is the next occurrence of its text (quicker than a match per word).
        end = 0
        for word in found:
            end = text.index(word, end) + len(word)
        text = text[:end]
    words = list(map(str.casefold, found))
    sentences = max(len(SENTENCE_END.findall(text)), 1 if words else 0)
    total = sum(syllables(word) * n for word, n in Counter(words).items())
    return MainText(len(words), sentences, blocks, total, sketch(words, ids), truncated)


def main_text(words: Sequence[str], sentences: int, blocks: int) -> MainText:
    """A main text from words already split, as tests build them."""
    words = [w.casefold() for w in words]
    total = sum(syllables(word) * n for word, n in Counter(words).items())
    return MainText(len(words), sentences, blocks, total, sketch(words))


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
    """Flesch reading ease (0-100, higher is easier) of English text; None without words."""
    if not text.words or not text.sentences:
        return None
    words = text.words
    return round(206.835 - 1.015 * (words / text.sentences) - 84.6 * (text.syllables / words), 1)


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
