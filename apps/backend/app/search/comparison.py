"""Comparing two imported files: what changed between, say, last month's keyword export and this one's.

Both files must be committed imports of the same project. For each keyword and metric the comparison
reads the values each file stated (search_metric_observations) and says what happened:

- added: only the compared file states a value; removed: only the base file does. A keyword missing
  from a file says nothing about search demand: the file may simply not include it.
- increased, decreased or unchanged: both files state one value each, with the same unit and source.
  Ranges are compared by their ends: a range that lies wholly above the other increased; ranges that
  overlap but differ are "changed", because the files do not say which way the value moved.
- changed: text values (for example "Low" and "High"), or a number in one file and text in the other.
- not comparable, with the reason: a file states several values for the keyword (different dates or
  pages), the units differ (USD and EUR, a 0-1 scale and a 0-100 index), or the files name different
  sources. Values from different sources are shown side by side and never turned into a change.

A difference is calculated only between two single numbers; a percentage only when the base value is
not 0. Values are as the files state them and are not verified. Nothing here estimates or fills in a
value: a value a file does not have stays missing.
"""

import re
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import SearchImport, SearchProject
from app.search.common import decode_cursor, encode_cursor, escape_like, iso, number
from app.search.imports import get_import

METRICS = ("search_volume", "keyword_difficulty", "cpc", "competition", "intent_label")
CHANGES = ("added", "removed", "increased", "decreased", "unchanged", "changed", "not_comparable")
SORTS = ("keyword", "change")
REASONS = {
    "several_values": "A file states more than one value for this keyword (different dates or pages).",
    "unit": "The files use different units, so the values cannot be compared.",
    "source": "The files name different sources; their values are shown side by side, not as a change.",
}

# One row per keyword and metric found in either file. "side" groups each file's values, so a file
# with several values for a keyword is seen as such rather than one of them being picked.
_PAIRS = """
WITH side AS (
    SELECT o.import_id, o.keyword_id, o.metric,
           count(*) AS n,
           min(o.value_low) AS lo,
           max(o.value_high) AS hi,
           min(o.value_text) AS txt,
           min(o.unit) AS unit,
           count(DISTINCT o.unit) AS units,
           min(o.source_label) AS src,
           min(o.observed_on) AS observed,
           min(o.source_row) AS source_row
    FROM search_metric_observations o
    WHERE o.project_id = :project AND o.import_id IN (:base, :target)
      AND (CAST(:metric AS text) IS NULL OR o.metric = :metric)
    GROUP BY o.import_id, o.keyword_id, o.metric
),
pair AS (
    SELECT coalesce(b.keyword_id, t.keyword_id) AS keyword_id,
           coalesce(b.metric, t.metric) AS metric,
           b.n AS b_n, b.lo AS b_lo, b.hi AS b_hi, b.txt AS b_txt, b.unit AS b_unit, b.src AS b_src,
           b.observed AS b_observed, b.source_row AS b_row,
           t.n AS t_n, t.lo AS t_lo, t.hi AS t_hi, t.txt AS t_txt, t.unit AS t_unit, t.src AS t_src,
           t.observed AS t_observed, t.source_row AS t_row,
           CASE
               WHEN b.n IS NULL OR t.n IS NULL THEN NULL
               WHEN b.n > 1 OR t.n > 1 OR b.units > 1 OR t.units > 1 THEN 'several_values'
               WHEN b.unit IS DISTINCT FROM t.unit THEN 'unit'
               WHEN b.src IS NOT NULL AND t.src IS NOT NULL AND b.src <> t.src THEN 'source'
           END AS reason
    FROM (SELECT * FROM side WHERE import_id = :base) b
    FULL JOIN (SELECT * FROM side WHERE import_id = :target) t
        ON t.keyword_id = b.keyword_id AND t.metric = b.metric
),
judged AS (
    SELECT p.*,
           CASE
               WHEN p.b_n IS NULL THEN 'added'
               WHEN p.t_n IS NULL THEN 'removed'
               WHEN p.reason IS NOT NULL THEN 'not_comparable'
               WHEN p.b_lo IS NULL AND p.t_lo IS NULL THEN
                   CASE WHEN p.b_txt = p.t_txt THEN 'unchanged' ELSE 'changed' END
               WHEN p.b_lo IS NULL OR p.t_lo IS NULL THEN 'changed'
               WHEN p.b_lo = p.t_lo AND p.b_hi = p.t_hi THEN 'unchanged'
               WHEN p.t_lo >= p.b_hi THEN 'increased'
               WHEN p.t_hi <= p.b_lo THEN 'decreased'
               ELSE 'changed'
           END AS change,
           CASE
               WHEN p.reason IS NULL AND p.b_lo = p.b_hi AND p.t_lo = p.t_hi THEN p.t_lo - p.b_lo
           END AS delta
    FROM pair p
)
"""

_SELECT = (
    _PAIRS
    + """
SELECT j.*, k.text AS keyword, k.normalized, k.country, k.language,
       CASE WHEN j.delta IS NOT NULL AND j.b_lo <> 0 THEN j.delta / j.b_lo * 100 END AS percent
FROM judged j
JOIN search_keywords k ON k.id = j.keyword_id
WHERE (CAST(:change AS text) IS NULL OR j.change = :change)
  AND (CAST(:q AS text) IS NULL OR k.normalized LIKE :q ESCAPE '\\')
ORDER BY {order}
LIMIT :limit OFFSET :offset
"""
)

_ORDERS = {
    "keyword": "k.normalized, k.country, k.language, j.metric",
    # The largest relative change first; changes without a percentage after them, by keyword.
    "change": "abs(CASE WHEN j.delta IS NOT NULL AND j.b_lo <> 0 THEN j.delta / j.b_lo END) DESC NULLS LAST, "
    "k.normalized, k.country, k.language, j.metric",
}

_SUMMARY = (
    _PAIRS
    + """
SELECT metric, change, reason, count(*) AS n FROM judged GROUP BY metric, change, reason
"""
)

_KEYWORDS = (
    _PAIRS  # noqa: S608 - fixed SQL text; every value is a bound parameter
    + """
SELECT count(*) FILTER (WHERE b > 0 AND t > 0) AS both_files,
       count(*) FILTER (WHERE b > 0 AND t = 0) AS base_only,
       count(*) FILTER (WHERE b = 0 AND t > 0) AS target_only
FROM (
    SELECT keyword_id, count(b_n) AS b, count(t_n) AS t FROM judged GROUP BY keyword_id
) per_keyword
"""
)


# Where a file's figures come from: the source a row names itself, or the one given for the whole file
# when it was imported. A figure with neither has none.
_SOURCES = """
SELECT o.import_id, o.source_label
FROM search_metric_observations o
WHERE o.project_id = :project AND o.import_id IN (:base, :target)
GROUP BY o.import_id, o.source_label
ORDER BY o.source_label NULLS LAST
"""


def _committed(session: Session, project: SearchProject, import_id: uuid.UUID) -> SearchImport:
    row = get_import(session, project, import_id)
    if row.status != "committed":
        raise ApiError(
            409, "not_committed", f"{row.file_name} has not been imported, so it has no values yet."
        )
    return row


def pair(
    session: Session, project: SearchProject, base_id: uuid.UUID, target_id: uuid.UUID
) -> tuple[SearchImport, SearchImport]:
    if base_id == target_id:
        raise ApiError(422, "invalid_request", "Choose two different files to compare.")
    return _committed(session, project, base_id), _committed(session, project, target_id)


def _params(project, base, target, metric=None, change=None, q=None) -> dict:
    if metric is not None and metric not in METRICS:
        raise ApiError(422, "invalid_request", f"The metric is one of: {', '.join(METRICS)}.")
    if change is not None and change not in CHANGES:
        raise ApiError(422, "invalid_request", f"The change is one of: {', '.join(CHANGES)}.")
    pattern = None
    if q and q.strip():
        pattern = f"%{escape_like(' '.join(q.lower().split()))}%"
    return {
        "project": project.id,
        "base": base.id,
        "target": target.id,
        "metric": metric,
        "change": change,
        "q": pattern,
    }


def _sources(session: Session, params: dict) -> tuple[list[str | None], list[str | None]]:
    """The sources the figures of the base file and of the compared file name, None standing for
    figures without one."""
    found: dict[uuid.UUID, list[str | None]] = {params["base"]: [], params["target"]: []}
    for import_id, label in _run(session, _SOURCES, params):
        found[import_id].append(label)
    return found[params["base"]], found[params["target"]]


def source_words(sources: list[str | None]) -> str | None:
    """A file's sources in words: up to three by name. None when it names none."""
    names = [s for s in sources if s]
    if not names:
        return None
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _file(row: SearchImport, sources: list[str | None]) -> dict:
    return {
        "id": str(row.id),
        "fileName": row.file_name,
        "declaredSource": row.declared_source,
        "source": source_words(sources) or row.declared_source,
        "committedAt": iso(row.committed_at),
        "periodStart": iso(row.period_start),
        "periodEnd": iso(row.period_end),
        "rowCount": row.row_count,
    }


def _value(n, low, high, txt, unit, src, observed, row) -> dict | None:
    if n is None:
        return None
    return {
        "values": n,
        "valueLow": number(low) if n == 1 else None,
        "valueHigh": number(high) if n == 1 else None,
        "valueText": txt if n == 1 else None,
        "unit": unit,
        "sourceLabel": src,
        "observedOn": iso(observed) if n == 1 else None,
        "sourceRow": row if n == 1 else None,
    }


def _limitations(
    base: SearchImport, target: SearchImport, sources: tuple[list[str | None], list[str | None]]
) -> list[str]:
    notes = [
        "Values are as each file states them; ZoiQuest has not verified them.",
        "A keyword missing from a file means the file does not include it, not that nobody searches for it.",
    ]
    if any(None in side for side in sources):
        notes.append(
            "At least one file does not say where all of its figures come from; changes may come from a "
            "different tool or method rather than from the market."
        )
    named = [{s for s in side if s} for side in sources]
    if all(named) and named[0] != named[1]:
        notes.append(
            f'The files name different sources: "{source_words(sources[0])}" in the base file and '
            f'"{source_words(sources[1])}" in the compared file. Values from different sources are not '
            "compared."
        )
    if base.committed_at and target.committed_at and base.committed_at > target.committed_at:
        notes.append("The base file was imported after the compared file.")
    return notes


def _run(session: Session, sql: str, params: dict):
    """Runs one of the statements above with the parameters it names. :metric, :change and :q may be
    None; the casts in the SQL keep their type known."""
    names = set(re.findall(r"(?<!:):([a-z]+)", sql))
    return session.execute(text(sql), {k: v for k, v in params.items() if k in names})


def summary(session: Session, project: SearchProject, base_id: uuid.UUID, target_id: uuid.UUID) -> dict:
    base, target = pair(session, project, base_id, target_id)
    params = _params(project, base, target)
    by_metric: dict[str, dict] = {}
    reasons: dict[str, int] = {}
    for metric, change, reason, n in _run(session, _SUMMARY, params):
        counts = by_metric.setdefault(metric, {c: 0 for c in CHANGES})
        counts[change] += n
        if reason:
            reasons[reason] = reasons.get(reason, 0) + n
    keywords = _run(session, _KEYWORDS, params).one()
    sources = _sources(session, params)
    return {
        "base": _file(base, sources[0]),
        "target": _file(target, sources[1]),
        "metrics": [{"metric": m, "counts": by_metric[m]} for m in METRICS if m in by_metric],
        "keywords": {
            "inBoth": keywords.both_files,
            "onlyInBase": keywords.base_only,
            "onlyInTarget": keywords.target_only,
        },
        "notComparable": [
            {"reason": r, "count": n, "explanation": REASONS[r]} for r, n in sorted(reasons.items())
        ],
        "limitations": _limitations(base, target, sources),
        "method": "Per keyword and metric, the value each file states; ranges are compared by their ends.",
    }


def _out(r) -> dict:
    return {
        "keywordId": str(r.keyword_id),
        "keyword": r.keyword,
        "country": r.country or None,
        "language": r.language,
        "metric": r.metric,
        "change": r.change,
        "reason": r.reason,
        "base": _value(r.b_n, r.b_lo, r.b_hi, r.b_txt, r.b_unit, r.b_src, r.b_observed, r.b_row),
        "target": _value(r.t_n, r.t_lo, r.t_hi, r.t_txt, r.t_unit, r.t_src, r.t_observed, r.t_row),
        # Calculated by ZoiQuest from the two stated numbers; None when it cannot be.
        "difference": number(r.delta),
        "percentChange": round(float(r.percent), 2) if r.percent is not None else None,
    }


def rows(
    session: Session,
    project: SearchProject,
    base_id: uuid.UUID,
    target_id: uuid.UUID,
    *,
    metric: str | None = None,
    change: str | None = None,
    q: str | None = None,
    sort: str = "keyword",
    cursor: str | None = None,
    limit: int = 50,
) -> dict:
    """A page of the comparison. Committed imports do not change, so a position in the ordered list
    is a stable cursor."""
    if sort not in SORTS:
        raise ApiError(422, "invalid_request", f"Sort by one of: {', '.join(SORTS)}.")
    base, target = pair(session, project, base_id, target_id)
    raw = decode_cursor(cursor, 1)
    offset = raw[0] if raw is not None else 0
    if not isinstance(offset, int) or offset < 0:
        raise ApiError(
            422, "invalid_cursor", "The cursor is not valid. Use nextCursor from the previous page."
        )
    params = _params(project, base, target, metric, change, q) | {"limit": limit + 1, "offset": offset}
    found = _run(session, _SELECT.format(order=_ORDERS[sort]), params).all()
    more = len(found) > limit
    return {
        "items": [_out(r) for r in found[:limit]],
        "nextCursor": encode_cursor([offset + limit]) if more else None,
    }


def all_rows(
    session: Session,
    project: SearchProject,
    base_id: uuid.UUID,
    target_id: uuid.UUID,
    *,
    metric: str | None,
    change: str | None,
    q: str | None,
    sort: str,
    limit: int,
) -> tuple[SearchImport, SearchImport, list[dict], list[str], tuple[str | None, str | None]]:
    """The rows the table shows, for an export: those its metric, change and search select, in its
    order (up to limit + 1, so a caller can tell when there are more); the limitations; and where
    each file's figures come from."""
    if sort not in SORTS:
        raise ApiError(422, "invalid_request", f"Sort by one of: {', '.join(SORTS)}.")
    base, target = pair(session, project, base_id, target_id)
    params = _params(project, base, target, metric, change, q) | {"limit": limit + 1, "offset": 0}
    found = _run(session, _SELECT.format(order=_ORDERS[sort]), params).all()
    sources = _sources(session, params)
    named = (
        source_words(sources[0]) or base.declared_source,
        source_words(sources[1]) or target.declared_source,
    )
    return base, target, [_out(r) for r in found], _limitations(base, target, sources), named
