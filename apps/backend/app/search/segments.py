"""Query segments: brand and non-brand queries from the project's brand terms, and up to ten named
segments of the user's own, each a list of terms with optional exclusions.

Matching (segments-v1) is by whole words. A query is in a segment when one of the segment's terms
appears in it as whole words, in the same order and next to each other, and none of the segment's
exclusions does. Queries and terms are compared in their normalized form (app.search.text): case is
ignored; accents and punctuation inside a word count ("café" is not "cafe", "acme's" is not "acme");
punctuation at either end of a word is ignored. Non-brand queries are those with none of the brand
terms. Nothing is guessed: there are no automatic, learned or AI segments and no user patterns.

Segments are today's definitions, applied to every period shown: a change of terms changes how
earlier periods are split too, and pages say so.

The rule runs in Python only, so every page, filter, export and count uses one implementation. A
filter or a total by segment reads the distinct texts its rows hold that could be in the segment,
matches each text once, and keeps or adds up the rows by their text (see "Filters and totals" below).
"""

import secrets
from collections import defaultdict
from dataclasses import dataclass

from psycopg import sql
from sqlalchemy import and_, or_, select
from sqlalchemy import column as sa_column
from sqlalchemy import table as sa_table
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import SearchKeyword, SearchProject
from app.search.common import KEY_SHARE, audit, copy_rows, escape_like, iso, not_found, now, read_rows
from app.search.schemas import apart
from app.search.text import normalize, tokens

__all__ = ["normalize"]

MATCHING = "segments-v1"
MAX_SEGMENTS = 10
MAX_TERMS = 50
MAX_EXCLUDE = 50
MAX_TERM_CHARS = 100
MAX_NAME_CHARS = 60
BRAND, NON_BRAND, CUSTOM = "brand", "non_brand", "custom"
NAMES = {BRAND: "Brand", NON_BRAND: "Non-brand"}
RESERVED_NAMES = frozenset({"brand", "non-brand", "non brand", "nonbrand"})
RULES = (
    "A query is in a segment when it contains one of the segment's terms as whole words, in the same "
    "order and next to each other, and none of its exclusions. Case is ignored; accents and "
    "punctuation inside a word count, so “café” is not “cafe” and “acme's” is not “acme”; "
    "punctuation at either end of a word is ignored. Brand queries contain one of the project's brand "
    "terms and non-brand queries contain none."
)
TODAY = (
    "Segments use today's definitions for every period shown: changing a segment's terms changes how "
    "earlier periods are split too."
)
NO_BRAND_TERMS = (
    "No brand names are set, so searches are not split into brand and non-brand. "
    "Add your brand names in Settings."
)
OVERLAP = (
    "A query can be in more than one segment, so the segments' figures overlap and are not added together."
)


@dataclass(frozen=True)
class Segment:
    id: str
    name: str
    kind: str  # BRAND, NON_BRAND or CUSTOM
    terms: tuple[str, ...]  # as typed, spaces collapsed
    exclude: tuple[str, ...]
    words: tuple[str, ...]  # each term's words as matched, joined by single spaces
    exclude_words: tuple[str, ...]
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class Match:
    inside: bool
    term: str | None = None  # the first term, in the segment's order, that the query contains
    excluded_by: str | None = None  # the exclusion that took the query out


def term_words(term: str) -> str:
    """A term's words as matched: normalized, edge punctuation removed. Empty when it has none."""
    return " ".join(tokens(normalize(term)))


def unique_terms(terms: list[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The terms with words, each once (by its words), as typed with spaces collapsed; and their words."""
    kept: list[str] = []
    words: list[str] = []
    for term in terms:
        w = term_words(term)
        if w and w not in words:
            kept.append(" ".join(term.split()))
            words.append(w)
    return tuple(kept), tuple(words)


def brand_segments(brand_terms: list[str]) -> list[Segment]:
    """Brand and non-brand, or none when no brand term has a word."""
    terms, words = unique_terms(list(brand_terms or []))
    if not words:
        return []
    return [Segment(kind, NAMES[kind], kind, terms, (), words, ()) for kind in (BRAND, NON_BRAND)]


def custom_segment(definition: dict) -> Segment:
    terms, words = unique_terms(definition.get("terms") or [])
    exclude, exclude_words = unique_terms(definition.get("exclude") or [])
    return Segment(
        definition["id"],
        definition["name"],
        CUSTOM,
        terms,
        exclude,
        words,
        exclude_words,
        definition.get("createdAt"),
        definition.get("updatedAt"),
    )


def from_definition(definition: dict) -> Segment:
    """A segment from its definition as the API lists it."""
    if definition["kind"] in (BRAND, NON_BRAND):
        return brand_segments(definition["terms"])[0 if definition["kind"] == BRAND else 1]
    return custom_segment(definition)


def project_segments(project: SearchProject) -> list[Segment]:
    return brand_segments(list(project.brand_terms or [])) + [
        custom_segment(d) for d in project.segments or []
    ]


def has_brand(segments: list[Segment]) -> bool:
    return any(s.kind == BRAND for s in segments)


def find(project: SearchProject, segment_id: str | None) -> Segment | None:
    """The segment a filter names, or None for no filter."""
    if not segment_id:
        return None
    for segment in project_segments(project):
        if segment.id == segment_id:
            return segment
    if segment_id in (BRAND, NON_BRAND):
        raise ApiError(422, "unknown_segment", NO_BRAND_TERMS)
    raise ApiError(422, "unknown_segment", "There is no such segment in this project.")


def _padded(normalized: str) -> str:
    return f" {' '.join(tokens(normalized))} "


def match(segment: Segment, normalized: str) -> Match:
    """Whether a normalized query is in the segment, and the term (or exclusion) that decided it."""
    padded = _padded(normalized)
    term = next((t for t, w in zip(segment.terms, segment.words, strict=True) if f" {w} " in padded), None)
    if segment.kind == NON_BRAND:
        return Match(term is None)
    if term is None:
        return Match(False)
    excluded = next(
        (t for t, w in zip(segment.exclude, segment.exclude_words, strict=True) if f" {w} " in padded), None
    )
    return Match(excluded is None, term, excluded)


class Matcher:
    """The segments each of many queries is in. Every run of a query's words, up to the longest term,
    is looked up, rather than every term searched for in every query."""

    def __init__(self, segments: list[Segment]) -> None:
        self.segments = segments
        self.index: dict[str, list[tuple[int, bool]]] = defaultdict(list)
        self.longest = 1
        for i, segment in enumerate(segments):
            for words, excluding in [(w, False) for w in segment.words] + [
                (w, True) for w in segment.exclude_words
            ]:
                self.index[words].append((i, excluding))
                self.longest = max(self.longest, words.count(" ") + 1)

    def inside(self, normalized: str) -> list[int]:
        """The positions, in `segments`, of the segments the query is in."""
        found: set[int] = set()
        excluded: set[int] = set()
        words = tokens(normalized)
        for size in range(1, min(self.longest, len(words)) + 1):
            for start in range(len(words) - size + 1):
                for i, excluding in self.index.get(" ".join(words[start : start + size]), ()):
                    (excluded if excluding else found).add(i)
        out = []
        for i, segment in enumerate(self.segments):
            if segment.kind == NON_BRAND:
                if i not in found:
                    out.append(i)
            elif i in found and i not in excluded:
                out.append(i)
        return out

    def names(self, normalized: str) -> str:
        """The names of the segments the query is in, for an export: "Brand; Running"."""
        return "; ".join(self.segments[i].name for i in self.inside(normalized))


# Filters and totals ------------------------------------------------------------------------------
# A filter by segment keeps the rows whose normalized text the matcher puts in the segment; totals by
# segment add up each segment's rows. A query's words are pieces of its text, so a query can be in a
# segment only if it holds one of the segment's probe words as text (one word of each term; exclusions
# aside). The database returns just the distinct texts that hold one, each is matched here once, and
# those found go to a temporary table, with statistics, that the rows are joined to. Non-brand keeps
# the rows whose text is not among the brand queries found, which are usually fewer.
# Measured on 450,000 distinct Search Console queries, one in ten holding the brand term (23 December
# 2026): reading and matching every text took 2.2 s, and finding the 45,000 brand queries this way
# 0.3 s; looking for 50 words that no query holds took 0.7 to 1.1 s, so up to PREFILTER_WORDS words
# are looked for and with more every text is read. Before: matching every row in SQL took 20 to 30 s
# for a segment of 50 terms, and 405,000 texts sent as a list took 10 s a query, as the database
# expected about 200 and looked each up in turn.

PREFILTER_WORDS = 50  # one segment's terms (MAX_TERMS) are always looked for

_COLUMNS = {("t",): "t text NOT NULL", ("t", "mask"): "t text NOT NULL, mask integer NOT NULL"}


def probe_words(chosen: list[Segment]) -> list[str]:
    """One word of each term the segments are matched by, each word once: the term's longest, which
    the fewest queries hold. A query in one of the segments, or a brand query that non-brand leaves
    out, holds one of these as text."""
    out: list[str] = []
    for segment in chosen:
        for words in segment.words:
            word = max(words.split(" "), key=len)
            if word not in out:
                out.append(word)
    return out


def narrowed(words: list[str]) -> bool:
    """Whether the database looks for these words (candidates) rather than every text being read."""
    return 0 < len(words) <= PREFILTER_WORDS


def candidates(texts, words: list[str]):
    """`texts`, a statement of one column of normalized text, narrowed in the database to the texts
    holding one of `words` as text when there are at most PREFILTER_WORDS of them; otherwise as it is."""
    if not narrowed(words):
        return texts
    inner = texts.subquery("zq_texts")
    column = next(iter(inner.c))
    return select(column).where(or_(*[column.like(f"%{escape_like(w)}%", escape="\\") for w in words]))


def _temporary(session: Session, names: tuple[str, ...], rows: list[tuple]) -> str:
    """A temporary table of `rows` for the rest of the transaction, with statistics; its name."""
    name = f"zq_segment_{secrets.token_hex(8)}"
    driver = session.connection().connection.driver_connection
    with driver.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE TEMP TABLE {} ({}) ON COMMIT DROP").format(
                sql.Identifier(name), sql.SQL(_COLUMNS[names])
            )
        )
    copy_rows(session, name, list(names), rows)
    with driver.cursor() as cursor:
        cursor.execute(sql.SQL("ANALYZE {}").format(sql.Identifier(name)))
    return name


@dataclass(frozen=True)
class Kept:
    """A filter by segment: a temporary table of texts, and whether the rows kept are those whose text
    is in it (the segment's queries) or those whose text is not (non-brand: the brand queries are
    written, as there are fewer)."""

    table: str
    inside: bool


def kept_table(session: Session, texts, segment: Segment) -> Kept:
    """Reads the distinct texts `texts` selects (a statement of one column of normalized text) that
    could be in the segment, matches each, and writes the segment's, or for non-brand the brand
    queries, to a temporary table for the rest of the transaction."""
    matcher = Matcher([segment])
    leaving_out = segment.kind == NON_BRAND
    rows = [
        (t,)
        for (t,) in read_rows(session, candidates(texts, probe_words([segment])))
        if t is not None and bool(matcher.inside(t)) != leaving_out
    ]
    return Kept(_temporary(session, ("t",), rows), inside=not leaving_out)


def kept(column, by: Kept):
    """For SQLAlchemy statements: the rows the filter keeps, by their `column`."""
    t = sa_table(by.table, sa_column("t")).c.t
    if by.inside:
        return column.in_(select(t))
    return and_(column.is_not(None), ~select(t).where(t == column).exists())


def kept_sql(column: str, by: Kept) -> str:
    """The same, for a statement written in SQL."""
    # Fixed names: the column's from the code, the table's from kept_table; no value is written in.
    if by.inside:
        return f"{column} IN (SELECT t FROM {by.table})"  # noqa: S608
    return (
        f"({column} IS NOT NULL AND NOT EXISTS "  # noqa: S608
        f"(SELECT 1 FROM {by.table} zq_kept WHERE zq_kept.t = {column}))"
    )


@dataclass(frozen=True)
class Members:
    """For totals by segment: a temporary table of each text found in a segment other than non-brand,
    with the segments it is in as the bits of a number (bit i for the segment at position i of the
    list); how many texts each segment holds; and how many distinct texts were read, or None when the
    database returned only those that could be in a segment. Non-brand's texts are the listed ones
    less the brand ones."""

    table: str
    queries: list[int]
    read: int | None


def members_table(session: Session, texts, every: list[Segment]) -> Members:
    """Reads the distinct texts `texts` selects that could be in one of the segments, matches each
    once against them all, and writes what it finds to a temporary table for the transaction."""
    matcher = Matcher(every)
    queries = [0] * len(every)
    rows: list[tuple] = []
    named = [s for s in every if s.kind != NON_BRAND]
    words = probe_words(named)
    found = read_rows(session, candidates(texts, words)) if named else []
    for (t,) in found:
        mask = 0
        for i in matcher.inside(t) if t is not None else ():
            if every[i].kind != NON_BRAND:
                mask |= 1 << i
                queries[i] += 1
        if mask:
            rows.append((t, mask))
    read = len(found) if named and not narrowed(words) else None
    return Members(_temporary(session, ("t", "mask"), rows), queries, read)


# Definitions ---------------------------------------------------------------------------------------


def out_segment(segment: Segment, keywords: int | None = None) -> dict:
    out = {
        "id": segment.id,
        "name": segment.name,
        "kind": segment.kind,
        "terms": list(segment.terms),
        "exclude": list(segment.exclude),
        "createdAt": segment.created_at,
        "updatedAt": segment.updated_at,
    }
    if keywords is not None:
        out["keywords"] = keywords
    return out


def keyword_counts(session: Session, project: SearchProject, segments: list[Segment]) -> list[int]:
    """How many of the project's keywords each segment holds."""
    counts = [0] * len(segments)
    if not segments:
        return counts
    matcher = Matcher(segments)
    for normalized in session.scalars(
        select(SearchKeyword.normalized).where(SearchKeyword.project_id == project.id)
    ):
        for i in matcher.inside(normalized):
            counts[i] += 1
    return counts


def limits() -> dict:
    return {
        "segments": MAX_SEGMENTS,
        "terms": MAX_TERMS,
        "exclude": MAX_EXCLUDE,
        "termCharacters": MAX_TERM_CHARS,
        "nameCharacters": MAX_NAME_CHARS,
    }


def list_segments(session: Session, project: SearchProject) -> dict:
    segments = project_segments(project)
    counts = keyword_counts(session, project, segments)
    return {
        "matching": MATCHING,
        "rules": RULES,
        "today": TODAY,
        "brandTerms": list(project.brand_terms or []),
        "brandTermsSet": has_brand(segments),
        "noBrandTerms": None if has_brand(segments) else NO_BRAND_TERMS,
        "segments": [out_segment(s, n) for s, n in zip(segments, counts, strict=True)],
        "limits": limits(),
    }


def _locked(session: Session, project: SearchProject) -> SearchProject:
    """The project row, locked until commit, so two people changing segments at once do not lose a
    change."""
    session.refresh(project, with_for_update=KEY_SHARE)  # not held up by a running import
    return project


def _check(project: SearchProject, name: str, terms: list[str], exclude: list[str], other: str | None):
    for d in project.segments or []:
        if d["id"] != other and d["name"].casefold() == name.casefold():
            raise ApiError(409, "name_taken", f"This project already has a segment named “{d['name']}”.")
    try:
        apart(terms, exclude)
    except ValueError as problem:
        raise ApiError(422, "invalid_request", str(problem)) from None


def _changed_detail(definition: dict) -> dict:
    return {
        "segmentId": definition["id"],
        "name": definition["name"],
        "terms": definition["terms"],
        "exclude": definition["exclude"],
    }


def create_segment(session: Session, access: OrgAccess, project: SearchProject, body) -> dict:
    project = _locked(session, project)
    current = list(project.segments or [])
    if len(current) >= MAX_SEGMENTS:
        raise ApiError(
            409,
            "segment_limit",
            f"A project can have {MAX_SEGMENTS} segments besides brand and non-brand. Delete one first.",
        )
    terms, exclude = list(unique_terms(body.terms)[0]), list(unique_terms(body.exclude)[0])
    _check(project, body.name, terms, exclude, None)
    at = iso(now())
    definition = {
        "id": "s" + secrets.token_hex(6),
        "name": body.name,
        "terms": terms,
        "exclude": exclude,
        "createdAt": at,
        "updatedAt": at,
    }
    project.segments = [*current, definition]
    audit(
        session,
        access,
        "segment.created",
        project_id=project.id,
        target_type="search_segment",
        target_id=definition["id"],
        detail=_changed_detail(definition),
    )
    session.commit()
    segment = custom_segment(definition)
    return out_segment(segment, keyword_counts(session, project, [segment])[0])


def update_segment(session: Session, access: OrgAccess, project: SearchProject, segment_id: str, body):
    project = _locked(session, project)
    current = list(project.segments or [])
    index = next((i for i, d in enumerate(current) if d["id"] == segment_id), None)
    if index is None:
        raise not_found()
    before = current[index]
    name = body.name if body.name is not None else before["name"]
    terms = list(unique_terms(body.terms)[0]) if body.terms is not None else before["terms"]
    exclude = list(unique_terms(body.exclude)[0]) if body.exclude is not None else before["exclude"]
    _check(project, name, terms, exclude, segment_id)
    after = before | {"name": name, "terms": terms, "exclude": exclude}
    changed = [f for f in ("name", "terms", "exclude") if after[f] != before[f]]
    if changed:
        after["updatedAt"] = iso(now())
        current[index] = after
        project.segments = current
        audit(
            session,
            access,
            "segment.updated",
            project_id=project.id,
            target_type="search_segment",
            target_id=segment_id,
            detail=_changed_detail(after)
            | {"changed": changed}
            | ({"previousName": before["name"]} if "name" in changed else {}),
        )
    session.commit()
    segment = custom_segment(after)
    return out_segment(segment, keyword_counts(session, project, [segment])[0])


def delete_segment(session: Session, access: OrgAccess, project: SearchProject, segment_id: str) -> None:
    project = _locked(session, project)
    current = list(project.segments or [])
    gone = next((d for d in current if d["id"] == segment_id), None)
    if gone is None:
        raise not_found()
    project.segments = [d for d in current if d["id"] != segment_id]
    audit(
        session,
        access,
        "segment.deleted",
        project_id=project.id,
        target_type="search_segment",
        target_id=segment_id,
        detail=_changed_detail(gone),
    )
    session.commit()


def keyword_segments(project: SearchProject, normalized: str) -> list[dict]:
    """For a keyword's page: every segment, whether the keyword is in it, and the term that decided it."""
    out = []
    for segment in project_segments(project):
        found = match(segment, normalized)
        out.append(
            {
                "id": segment.id,
                "name": segment.name,
                "kind": segment.kind,
                "inside": found.inside,
                "term": found.term,
                "excludedBy": found.excluded_by,
            }
        )
    return out


def about_rows(project: SearchProject) -> list[list[str]]:
    """The segment definitions for an export's About sheet."""
    segments = project_segments(project)
    rows = [["Segment matching", f"{MATCHING}. {RULES} {TODAY}"]]
    if not has_brand(segments):
        rows.append(["Brand names", NO_BRAND_TERMS])
    for s in segments:
        if s.kind == NON_BRAND:
            value = "Queries that contain none of the brand names."
        else:
            value = "Terms: " + ", ".join(s.terms)
            if s.exclude:
                value += ". Excluding: " + ", ".join(s.exclude)
        rows.append([f"Segment: {s.name}", value])
    return rows
