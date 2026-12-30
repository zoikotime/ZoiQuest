"""Comparing two periods of search performance: what changed between, say, the last 28 days and the
28 days before, query by query, page by page, or by country or device.

Both periods come from one source. Search Console: two periods of the project's linked property,
within the days synced. Imported files: two committed performance files of the project, or two
periods of one file. Search Console figures are never compared with a file's, files that name
different sources are not compared with each other, and the periods may not overlap. Files are
compared only when their rows are cut the same way: a row per query, or a row per query and page (a
search that showed two of a site's pages is one row of the first and two of the second, so the two
count impressions in different units). A file naming a page on some rows only is not compared.

A file's row may cover several days (a month, say). A row is read only when the period holds every
day it covers: a row that crosses the period's edge cannot be split, so it is left out, and the
result names it with its figures. A period whose rows cover only some of its days says so; the days
without rows are not read as days without clicks.

For each query, page, country or device, each period's rows are summed. Clicks and impressions are
as Search Console measured them or as a file states them; CTR (clicks divided by impressions) and the
average position (weighted by impressions) are calculated by ZoiQuest. A figure is used only when
every row of the period states it: a sum over some of the rows would read as a smaller figure, so the
figure is not comparable instead. A difference is calculated only between two figures that both
exist, for a row large enough to compare (below), and a percentage only when the base figure is not 0.

A row is in both periods or in one only. A row missing from a period's data is shown as not in that
period's data, never as 0: Search Console sends no row for a query without impressions and leaves
rare queries out, and a file may simply not include it.

A minimum number of impressions, stated with every result, keeps small rows from reading as changes.
A row counts as appeared, disappeared or changed only when it had at least that many impressions in
one of the periods; below that it is too small to compare. When impressions are not stated on every
row and the stated ones stay below the minimum, the rule cannot be checked, and the row says so. It is
a fixed rule, not a statistical test: no difference here is claimed to be significant.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import String, text
from sqlalchemy import column as sa_column
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import SearchGscProperty, SearchImport, SearchProject
from app.search import segments
from app.search.common import decode_cursor, encode_cursor, escape_like, iso
from app.search.imports import get_import
from app.search.performance import (
    DEFAULT_DAYS,
    imports_with_performance,
    keyword_ids,
    linked_property,
    row_shapes,
    stated_figures,
)
from app.search.settings import get_search_settings
from app.search.text import normalize

GROUPINGS = ("query", "page", "country", "device")
METRICS = ("clicks", "impressions", "ctr", "position")
CHANGES = (
    "appeared",
    "disappeared",
    "increased",
    "decreased",
    "unchanged",
    "not_comparable",
    "small",
    "unchecked",
)
SORTS = ("change", "impressions", "key")
DEFAULT_MIN_IMPRESSIONS = 10
MAX_MIN_IMPRESSIONS = 1_000_000

UNAVAILABLE = {
    "not_linked": "No Search Console property is linked to this project.",
    "no_data": "The linked Search Console property has no synced days yet.",
    "too_little_data": "Only one day of Search Console data is synced, so there are not two periods to "
    "compare.",
    "no_import": "No imported file of this project has clicks, impressions, CTR or position.",
    "one_import": "Only one imported file has performance figures. Import a second file, or choose two "
    "periods of this file.",
    "grouping_unavailable": "Imported files are read by query and page only, so they cannot be compared by "
    "country or device.",
}
# Why one period's figure cannot be compared.
NOT_COMPARABLE = {
    "not_stated": "not stated",
    "partly_stated": "not stated on every row",
    "no_impressions": "no impressions to calculate it from",
}

# Every name below is fixed text chosen from these tables; every value is a bound parameter.
_KEY = {"query": "query_normalized", "page": "page", "country": "country", "device": "device"}
_SHOWN = {"query": "query", "page": "page", "country": "country", "device": "device"}
_OWNER = {
    "gsc": "r.property_id = :{side}_owner",
    "import": "r.import_id = :{side}_owner AND r.project_id = :project",
}
# The rows each grouping reads. A file's rows are a query each, with or without its page (a file
# names pages on all its rows, some or none): its queries are all its rows, its pages those naming one.
_ROWS = {
    ("gsc", "query"): ("query", "query"),
    ("gsc", "page"): ("page", "page"),
    ("gsc", "country"): ("country", "country"),
    ("gsc", "device"): ("device", "device"),
    ("import", "query"): ("query", "query_page"),
    ("import", "page"): ("query_page", "query_page"),
}
_TOTAL_ROWS = {"gsc": ("total", "total"), "import": ("query", "query_page")}


@dataclass(frozen=True)
class Request:
    """What to compare: the source, the grouping, the two sides and the minimum impressions."""

    source: str = "gsc"
    grouping: str = "query"
    base_import: uuid.UUID | None = None
    target_import: uuid.UUID | None = None
    base_start: date | None = None
    base_end: date | None = None
    target_start: date | None = None
    target_end: date | None = None
    min_impressions: int = DEFAULT_MIN_IMPRESSIONS
    segment: str | None = None  # by query only: brand, non_brand or a named segment's id


@dataclass
class _Side:
    name: str  # "base" or "target"
    owner: uuid.UUID  # the property or the import the rows come from
    start: date
    end: date
    file: SearchImport | None = None
    file_range: tuple[date, date] | None = None
    shape: str | None = None  # a file's rows: performance.ROW_SHAPES
    totals: dict | None = None  # filled in by _read_totals
    left_out: dict | None = None  # a file's rows crossing the period's edge, filled in by _read_totals


@dataclass
class _Plan:
    request: Request
    project: SearchProject
    prop: SearchGscProperty | None
    base: _Side
    target: _Side
    segment: segments.Segment | None = None  # only the queries of this segment are compared
    kept: segments.Kept | None = None  # the segment's filter over both sides' rows
    only: str | None = None  # one query, normalized: its row alone is read


LABEL = {"base": "base", "target": "compared"}


def _run(session: Session, sql: str, params: dict):
    """Runs a statement with the parameters it names."""
    names = set(re.findall(r"(?<!:):([a-z_]+)", sql))
    return session.execute(text(sql), {k: v for k, v in params.items() if k in names})


def _invalid(message: str) -> ApiError:
    return ApiError(422, "invalid_request", message)


def _period(start: date | None, end: date | None, side: str) -> tuple[date, date] | None:
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise _invalid(f"Give both the first and the last day of the {LABEL[side]} period.")
    if start > end:
        raise _invalid(f"The {LABEL[side]} period ends before it starts.")
    return start, end


def _days(start: date, end: date) -> int:
    return (end - start).days + 1


def _overlap(a: tuple[date, date], b: tuple[date, date]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def _unavailable(request: Request, reason: str, prop: SearchGscProperty | None = None) -> dict:
    return {
        "source": request.source,
        "grouping": request.grouping,
        "available": False,
        "reason": reason,
        "message": UNAVAILABLE[reason],
        "property": {"id": str(prop.id), "siteUrl": prop.site_url} if prop else None,
        "dataRange": _data_range(prop),
    }


def _data_range(prop: SearchGscProperty | None) -> dict | None:
    if prop is None or prop.synced_from is None or prop.synced_through is None:
        return None
    return {"start": iso(prop.synced_from), "end": iso(prop.synced_through)}


# Choosing the two sides ---------------------------------------------------------------------------


def _gsc_sides(request: Request, prop: SearchGscProperty) -> tuple[_Side, _Side] | str:
    first, last = prop.synced_from, prop.synced_through
    base = _period(request.base_start, request.base_end, "base")
    target = _period(request.target_start, request.target_end, "target")
    if base is not None and target is None:
        raise _invalid("Give the compared period as well as the base period.")
    if target is None:
        # By default the last days synced, against as many days just before them.
        length = min(DEFAULT_DAYS, _days(first, last) // 2)
        if length < 1:
            return "too_little_data"
        target = (last - timedelta(days=length - 1), last)
    if base is None:
        length = _days(*target)
        base = (target[0] - timedelta(days=length), target[0] - timedelta(days=1))
        if base[0] < first:
            raise _invalid(
                f"Search Console data is synced from {iso(first)}, so there is no earlier period of "
                f"{length} days before {iso(target[0])}. Choose the base period."
            )
    for side, (start, end) in (("base", base), ("target", target)):
        if start < first or end > last:
            raise _invalid(
                f"Search Console data is synced from {iso(first)} to {iso(last)}; the {LABEL[side]} "
                "period must fall within it."
            )
    if _overlap(base, target):
        raise _invalid("The two periods overlap. Choose periods that do not share any day.")
    return _Side("base", prop.id, *base), _Side("target", prop.id, *target)


def _performance_file(session: Session, project: SearchProject, import_id: uuid.UUID) -> SearchImport:
    row = get_import(session, project, import_id)
    if row.status != "committed" or not (row.result or {}).get("performanceRows"):
        raise ApiError(
            409,
            "no_performance",
            f"{row.file_name} has no clicks, impressions, CTR or position, so it cannot be compared.",
        )
    return row


def _source_name(row: SearchImport) -> str | None:
    return " ".join((row.declared_source or "").split()).casefold() or None


def _names(base: SearchImport, target: SearchImport) -> str:
    return base.file_name if base.id == target.id else f"{base.file_name} and {target.file_name}"


def _same_shape(session: Session, request: Request, base: SearchImport, target: SearchImport) -> str:
    """The files' row shape, when both files are cut the same way and the grouping can read them."""
    shapes = row_shapes(session, [(base.id, base.result), (target.id, target.result)])
    for file in (base, target):
        if shapes[file.id] == "mixed":
            raise ApiError(
                409,
                "mixed_row_shapes",
                f"{file.file_name} names a page on some rows and not on others. A row with a page counts "
                "a search once for each of the site's pages it showed, a row without one counts it once, "
                "so its rows do not add up to one kind of total. Import a file that names a page on every "
                "row, or on none.",
            )
    if shapes[base.id] != shapes[target.id]:
        paged, other = (base, target) if shapes[base.id] == "query_page" else (target, base)
        raise ApiError(
            409,
            "different_row_shapes",
            f"{paged.file_name} has a row for each query and page, {other.file_name} a row for each "
            "query. A search that showed two of the site's pages counts twice in the first and once in "
            "the second, so their figures are not compared. Compare files cut the same way.",
        )
    if request.grouping == "page" and shapes[base.id] == "query":
        raise ApiError(
            409, "no_pages", f"{_names(base, target)} name no pages, so they cannot be compared by page."
        )
    return shapes[base.id]


def _import_sides(session: Session, request: Request, project: SearchProject) -> tuple[_Side, _Side] | str:
    if request.grouping not in ("query", "page"):
        return "grouping_unavailable"
    base_period = _period(request.base_start, request.base_end, "base")
    target_period = _period(request.target_start, request.target_end, "target")
    if (request.base_import is None) != (request.target_import is None):
        raise _invalid("Choose the base file and the compared file.")
    if request.base_import is None:
        files = imports_with_performance(session, project)  # newest first
        if not files:
            return "no_import"
        if len(files) == 1 and (base_period is None or target_period is None):
            return "one_import"
        newest = uuid.UUID(files[0]["id"])
        base_id, target_id = (newest, newest) if len(files) == 1 else (uuid.UUID(files[1]["id"]), newest)
    else:
        base_id, target_id = request.base_import, request.target_import
    base_file = _performance_file(session, project, base_id)
    target_file = _performance_file(session, project, target_id)
    named = _source_name(base_file), _source_name(target_file)
    if named[0] and named[1] and named[0] != named[1]:
        raise ApiError(
            409,
            "different_sources",
            f'{base_file.file_name} names its source "{base_file.declared_source}" and '
            f'{target_file.file_name} names "{target_file.declared_source}". Figures from different sources '
            "are not compared.",
        )
    shape = _same_shape(session, request, base_file, target_file)
    sides = []
    for name, file, period in (("base", base_file, base_period), ("target", target_file, target_period)):
        whole = session.execute(
            text(
                "SELECT min(period_start), max(period_end) FROM search_performance_rows "
                "WHERE import_id = :owner AND project_id = :project"
            ),
            {"owner": file.id, "project": project.id},
        ).one()
        start, end = period or whole
        sides.append(
            _Side(name, file.id, start, end, file=file, file_range=(whole[0], whole[1]), shape=shape)
        )
    base, target = sides
    if _overlap((base.start, base.end), (target.start, target.end)):
        raise _invalid(
            f"The two sides cover overlapping days ({iso(base.start)} to {iso(base.end)} and "
            f"{iso(target.start)} to {iso(target.end)}). "
            + (
                "Choose two periods of the file that do not overlap."
                if base.owner == target.owner
                else "A comparison of two periods needs periods that do not share any day."
            )
        )
    return base, target


def _plan(session: Session, project: SearchProject, request: Request) -> _Plan | dict:
    if request.source not in ("gsc", "import"):
        raise _invalid("The source is gsc or import.")
    if request.grouping not in GROUPINGS:
        raise _invalid(f"Group by one of: {', '.join(GROUPINGS)}.")
    if not 0 <= request.min_impressions <= MAX_MIN_IMPRESSIONS:
        raise _invalid(f"The minimum of impressions is between 0 and {MAX_MIN_IMPRESSIONS:,}.")
    chosen = None
    if request.segment is not None:
        if request.grouping != "query":
            raise _invalid(
                "Segments are groups of queries, so only a comparison by query can be limited to one segment."
            )
        chosen = segments.find(project, request.segment)
    prop = None
    if request.source == "gsc":
        prop = linked_property(session, project)
        if prop is None:
            return _unavailable(request, "not_linked")
        if prop.synced_from is None or prop.synced_through is None:
            return _unavailable(request, "no_data", prop)
        sides = _gsc_sides(request, prop)
    else:
        sides = _import_sides(session, request, project)
    if isinstance(sides, str):
        return _unavailable(request, sides, prop)
    plan = _Plan(request, project, prop, *sides, segment=chosen)
    _read_totals(session, plan)
    if request.source == "import":
        for side in (plan.base, plan.target):
            if side.totals["rows"]:
                continue
            period = f"{iso(side.start)} to {iso(side.end)}"
            left = side.left_out
            if left:
                raise _invalid(
                    f"{side.file.file_name} has no rows within the {LABEL[side.name]} period ({period}): "
                    f"its {_plural(left['rows'], 'row')} there cover {left['start']} to {left['end']}, "
                    "beyond the period's edge, and a row is read only when the period holds every day it "
                    "covers. Choose a period that holds them."
                )
            first, last = side.file_range
            raise _invalid(
                f"{side.file.file_name} has no rows within the {LABEL[side.name]} period ({period}): its "
                f"rows cover {iso(first)} to {iso(last)}."
            )
    if plan.segment is not None:
        plan.kept = _segment_table(session, plan)
        _segment_totals(session, plan)
    return plan


# Reading the figures ------------------------------------------------------------------------------


def _params(plan: _Plan, groupings: tuple[str, str]) -> dict:
    return {
        "project": plan.project.id,
        "base_owner": plan.base.owner,
        "target_owner": plan.target.owner,
        "base_start": plan.base.start,
        "base_end": plan.base.end,
        "target_start": plan.target.start,
        "target_end": plan.target.end,
        "grouping_a": groupings[0],
        "grouping_b": groupings[1],
        "minimum": plan.request.min_impressions,
        "only": plan.only,
    }


def _where(source: str, side: str) -> str:
    return (
        f"{_OWNER[source].format(side=side)} AND r.grouping IN (:grouping_a, :grouping_b)"
        f" AND r.period_start >= :{side}_start AND r.period_end <= :{side}_end"
    )


_TOTALS = """
SELECT count(*) AS n, sum(r.clicks) AS c, count(r.clicks) AS cn,
       sum(r.impressions) AS i, count(r.impressions) AS im,
       sum(r.position * r.impressions) AS w, count(r.position) AS pn,
       min(r.period_start) AS first, max(r.period_end) AS last,
       count(DISTINCT r.period_start) AS days,
       count(DISTINCT r.period_start) FILTER (WHERE r.data_state = 'all') AS recent,
       count(*) FILTER (WHERE r.position IS NOT NULL AND r.impressions IS NULL) AS unweighted
FROM search_performance_rows r
WHERE {where}
"""

# The days of the period a file's rows cover (a row may cover a month). The few distinct spans are
# expanded, not each row.
_COVERED = """
SELECT count(DISTINCT d) FROM (
    SELECT DISTINCT r.period_start, r.period_end FROM search_performance_rows r WHERE {where}
) spans, generate_series(
    CAST(spans.period_start AS timestamp), CAST(spans.period_end AS timestamp), interval '1 day'
) d
"""

# A file's rows that cover days both inside and outside the period: they cannot be split between
# periods, so neither period reads them.
_LEFT_OUT = """
SELECT count(*) AS n, sum(r.clicks) AS c, count(r.clicks) AS cn,
       sum(r.impressions) AS i, count(r.impressions) AS im,
       min(r.period_start) AS first, max(r.period_end) AS last
FROM search_performance_rows r
WHERE {owner} AND r.grouping IN (:grouping_a, :grouping_b)
  AND r.period_start <= :{side}_end AND r.period_end >= :{side}_start
  AND NOT (r.period_start >= :{side}_start AND r.period_end <= :{side}_end)
"""

# The days on which Search Console returned as many rows of a grouping as a sync reads a day.
_FULL_DAYS = """
SELECT count(*) FROM (
    SELECT r.period_start FROM search_performance_rows r
    WHERE {where}
    GROUP BY r.period_start HAVING count(*) >= :row_limit
) full_days
"""


def _read_totals(session: Session, plan: _Plan) -> None:
    source = plan.request.source
    params = _params(plan, _TOTAL_ROWS[source])
    for side in (plan.base, plan.target):
        where = _where(source, side.name)
        r = _run(session, _TOTALS.format(where=where), params).one()
        side.totals = stated_figures(r.n, r.c, r.cn, r.i, r.im, r.w, r.pn) | {
            "first": r.first,
            "last": r.last,
            "days": r.days,
            # Search Console's rows are a day each; a file's may each cover several days.
            "covered": r.days
            if source == "gsc"
            else _run(session, _COVERED.format(where=where), params).scalar_one(),
            "recent": r.recent,
            "unweighted": r.unweighted,
        }
        if source == "import":
            owner = _OWNER[source].format(side=side.name)
            left = _run(session, _LEFT_OUT.format(owner=owner, side=side.name), params).one()
            side.left_out = _left_out(left)


def _segment_table(session: Session, plan: _Plan) -> segments.Kept:
    """The segment's queries among the rows either side may read (a file's every row, those at the
    period's edge too; the property's rows within the period), each matched once (segments-v1), in a
    temporary table (segments.kept_table); for non-brand, the brand queries it leaves out."""
    source = plan.request.source
    params = _params(plan, _ROWS[(source, "query")])
    scopes = []
    for side in ("base", "target"):
        where = (
            _where(source, side)
            if source == "gsc"
            else f"{_OWNER[source].format(side=side)} AND r.grouping IN (:grouping_a, :grouping_b)"
        )
        scopes.append(f"SELECT r.query_normalized FROM search_performance_rows r WHERE {where}")  # noqa: S608
    statement = " UNION ".join(scopes)
    names = set(re.findall(r"(?<!:):([a-z_]+)", statement))
    texts = (
        text(statement)
        .bindparams(**{k: v for k, v in params.items() if k in names})
        .columns(sa_column("query_normalized", String))
    )
    return segments.kept_table(session, texts, plan.segment)


def _segment_totals(session: Session, plan: _Plan) -> None:
    """With a segment, each period's figures are the sums of the segment's query rows, and a file's
    rows left out at the period's edge are the segment's. The period's days and dates stay the
    source's: a day without one of the segment's queries is a day of data all the same."""
    source = plan.request.source
    params = _params(plan, _ROWS[(source, "query")])
    matched = segments.kept_sql("r.query_normalized", plan.kept)
    for side in (plan.base, plan.target):
        where = f"{_where(source, side.name)} AND {matched}"
        r = _run(session, _TOTALS.format(where=where), params).one()
        side.totals |= stated_figures(r.n, r.c, r.cn, r.i, r.im, r.w, r.pn) | {"unweighted": r.unweighted}
        if source == "import":
            owner = f"{_OWNER[source].format(side=side.name)} AND {matched}"
            left = _run(session, _LEFT_OUT.format(owner=owner, side=side.name), params).one()
            side.left_out = _left_out(left)


def _left_out(left) -> dict | None:
    if not left.n:
        return None
    return {
        "rows": left.n,
        "clicks": int(left.c) if left.cn == left.n else None,
        "impressions": int(left.i) if left.im == left.n else None,
        "start": iso(left.first),
        "end": iso(left.last),
    }


def _figures_sql(side: str) -> str:
    s = side
    return f"""
           CASE WHEN p.{s}_cn = p.{s}_n THEN p.{s}_c END AS {s}_clicks,
           CASE WHEN p.{s}_im = p.{s}_n THEN p.{s}_i END AS {s}_impressions,
           CASE WHEN p.{s}_cn = p.{s}_n AND p.{s}_im = p.{s}_n AND p.{s}_i > 0
                THEN round(CAST(p.{s}_c AS numeric) / p.{s}_i, 5) END AS {s}_ctr,
           CASE WHEN p.{s}_pn = p.{s}_n AND p.{s}_im = p.{s}_n AND p.{s}_i > 0
                THEN round(CAST(p.{s}_w / p.{s}_i AS numeric), 2) END AS {s}_position"""


def _side_sql(plan: _Plan, side: str, key: str, shown: str) -> str:
    matched = f" AND {segments.kept_sql('r.query_normalized', plan.kept)}" if plan.kept else ""
    if plan.only is not None:
        matched += " AND r.query_normalized = :only"
    return f"""
    SELECT r.{key} AS key, max(r.{shown}) AS shown, count(*) AS n,
           sum(r.clicks) AS c, count(r.clicks) AS cn,
           sum(r.impressions) AS i, count(r.impressions) AS im,
           sum(r.position * r.impressions) AS w, count(r.position) AS pn
    FROM search_performance_rows r
    WHERE {_where(plan.request.source, side)}{matched}
    GROUP BY r.{key}"""  # noqa: S608 - fixed names from the tables above; every value is bound


def _figured(plan: _Plan) -> str:
    """Each row's figures in both periods, and whether it is large enough to compare ("size")."""
    key, shown = _KEY[plan.request.grouping], _SHOWN[plan.request.grouping]
    columns = ", ".join(
        f"{s}.{c} AS {s[0]}_{c}" for s in ("b", "t") for c in ("n", "c", "cn", "i", "im", "w", "pn")
    )
    return f"""
WITH b AS ({_side_sql(plan, "base", key, shown)}
),
t AS ({_side_sql(plan, "target", key, shown)}
),
pair AS (
    SELECT coalesce(t.key, b.key) AS key, coalesce(t.shown, b.shown) AS shown, {columns}
    FROM b FULL JOIN t ON t.key = b.key
),
figured AS (
    SELECT p.*, {_figures_sql("b")}, {_figures_sql("t")},
           CASE
               WHEN :minimum = 0 THEN 'counted'
               WHEN p.b_i >= :minimum OR p.t_i >= :minimum THEN 'counted'
               WHEN (p.b_n IS NULL OR p.b_im = p.b_n) AND (p.t_n IS NULL OR p.t_im = p.t_n) THEN 'small'
               ELSE 'unchecked'
           END AS size
    FROM pair p
)"""  # noqa: S608 - fixed names from the tables above; every value is bound


def _change_sql(metric: str) -> str:
    m = metric
    return f"""CASE
               WHEN f.size <> 'counted' THEN f.size
               WHEN f.b_n IS NULL THEN 'appeared'
               WHEN f.t_n IS NULL THEN 'disappeared'
               WHEN f.b_{m} IS NULL OR f.t_{m} IS NULL THEN 'not_comparable'
               WHEN f.t_{m} > f.b_{m} THEN 'increased'
               WHEN f.t_{m} < f.b_{m} THEN 'decreased'
               ELSE 'unchanged'
           END"""


def _summary_sql(plan: _Plan) -> str:
    both = "size = 'counted' AND b_n IS NOT NULL AND t_n IS NOT NULL"
    per_metric = ",\n       ".join(
        f"count(*) FILTER (WHERE {both} AND (b_{m} IS NULL OR t_{m} IS NULL)) AS {m}_not_comparable, "
        f"count(*) FILTER (WHERE {both} AND t_{m} > b_{m}) AS {m}_increased, "
        f"count(*) FILTER (WHERE {both} AND t_{m} < b_{m}) AS {m}_decreased, "
        f"count(*) FILTER (WHERE {both} AND t_{m} = b_{m}) AS {m}_unchanged"
        for m in METRICS
    )
    return f"""{_figured(plan)}
SELECT count(*) FILTER (WHERE size = 'small') AS small,
       count(*) FILTER (WHERE size = 'unchecked') AS unchecked,
       count(*) FILTER (WHERE size = 'counted' AND b_n IS NULL) AS appeared,
       count(*) FILTER (WHERE size = 'counted' AND t_n IS NULL) AS disappeared,
       count(*) FILTER (WHERE {both}) AS in_both,
       {per_metric}
FROM figured
"""  # noqa: S608 - fixed names from the tables above; every value is bound


_ORDERS = {
    # The largest difference in the chosen figure first; rows without one after them, largest first.
    "change": "abs(j.delta) DESC NULLS LAST, greatest(j.b_i, j.t_i) DESC NULLS LAST, j.key",
    "impressions": "greatest(j.b_i, j.t_i) DESC NULLS LAST, j.key",
    "key": "j.key",
}


def _judged(plan: _Plan, metric: str) -> str:
    """Each row's change in the chosen figure, and its differences."""
    # No difference for a row too small to compare, or not checked: it would read as a change.
    differences = ", ".join(
        f"CASE WHEN f.size = 'counted' THEN f.t_{m} - f.b_{m} END AS d_{m}" for m in METRICS
    )
    return f"""{_figured(plan)},
judged AS (
    SELECT f.*, {_change_sql(metric)} AS change,
           CASE WHEN f.size = 'counted' THEN f.t_{metric} - f.b_{metric} END AS delta, {differences}
    FROM figured f
)"""  # noqa: S608 - fixed names from the tables above; every value is bound


def _rows_sql(plan: _Plan, metric: str, sort: str) -> str:
    match = "LIKE" if plan.request.grouping == "query" else "ILIKE"
    return f"""{_judged(plan, metric)}
SELECT j.* FROM judged j
WHERE (CAST(:change AS text) IS NULL OR j.change = :change)
  AND (CAST(:q AS text) IS NULL OR j.key {match} :q ESCAPE '\\')
ORDER BY {_ORDERS[sort]}
LIMIT :limit OFFSET :offset
"""  # noqa: S608 - fixed names from the tables above; every value is bound


def _highlights_sql(plan: _Plan, metric: str) -> str:
    """How many rows changed each way, with the largest rows and the largest gains and losses, in one
    pass over the rows."""

    def listed(name: str, where: str, order: str) -> str:
        return f"""(SELECT '{name}' AS list, row_number() OVER (ORDER BY {order}) AS place, j.*
     FROM judged j WHERE {where} ORDER BY place LIMIT :limit)"""  # noqa: S608 - fixed text, bound limit

    largest = f"j.t_{metric} DESC NULLS LAST, j.key"
    return f"""{_judged(plan, metric)},
counted AS (
    SELECT count(*) FILTER (WHERE change = 'increased') AS improving,
           count(*) FILTER (WHERE change = 'decreased') AS declining,
           count(*) FILTER (WHERE change = 'appeared') AS appeared,
           count(*) FILTER (WHERE change = 'disappeared') AS disappeared,
           count(*) FILTER (WHERE change = 'small') AS small,
           count(*) FILTER (WHERE change = 'unchecked') AS unchecked
    FROM judged
),
listed AS (
    {listed("top", f"j.t_{metric} > 0", largest)}
    UNION ALL {listed("improving", "j.change = 'increased'", _ORDERS["change"])}
    UNION ALL {listed("declining", "j.change = 'decreased'", _ORDERS["change"])}
)
SELECT c.*, l.* FROM counted c LEFT JOIN listed l ON true ORDER BY l.list, l.place
"""  # noqa: S608 - fixed names from the tables above; every value is bound


# Words --------------------------------------------------------------------------------------------


def _threshold(minimum: int) -> str:
    if minimum == 0:
        return (
            "No minimum: every row is compared, however few impressions it had, so a click or two can make "
            "a row look like a large change."
        )
    return (
        f"Minimum {minimum:,} impressions: a row counts as appeared, disappeared or changed only when it had "
        f"at least {minimum:,} impressions in one of the two periods. Rows below that are too small to "
        "compare, because with so few impressions a click or two makes a large difference. Rows whose "
        "impressions are not stated cannot be checked against the minimum; set it to 0 to compare them. "
        "This is a fixed rule, not a test of statistical significance."
    )


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def _amounts(figures: dict) -> str:
    clicks = figures["clicks"]
    impressions = figures["impressions"]
    return (
        (_plural(clicks, "click") if clicks is not None else "clicks not stated on every row")
        + " and "
        + (
            _plural(impressions, "impression")
            if impressions is not None
            else "impressions not stated on every row"
        )
    )


def _silent(plan: _Plan) -> list[_Side]:
    """The sides whose rows state no impressions, when a minimum of impressions is asked for."""
    if plan.request.min_impressions == 0:
        return []
    return [s for s in (plan.base, plan.target) if s.totals["rows"] and not s.totals["stated"]["impressions"]]


def _no_impressions_note(plan: _Plan, silent: list[_Side]) -> str:
    minimum = f"{plan.request.min_impressions:,}"
    after = "set the minimum to 0, knowing that with no minimum a click or two can look like a large change."
    if len(silent) == 2:
        names = _names(plan.base.file, plan.target.file)
        return (
            f"The rows of {names} state no impressions, so no row can be checked against the minimum of "
            f"{minimum} impressions, and every row is shown as not checked rather than compared. To compare "
            f"them, {after}"
        )
    side = silent[0]
    other = plan.target if side is plan.base else plan.base
    return (
        f"The rows of {side.file.file_name} in the {LABEL[side.name]} period state no impressions, so a "
        f"row is checked against the minimum of {minimum} impressions by its impressions in the "
        f"{LABEL[other.name]} period only, and the others are shown as not checked. To compare every row, "
        f"{after}"
    )


def _file_notes(plan: _Plan) -> list[str]:
    """What an imported file's rows leave out of the comparison, and how they add up."""
    notes = []
    for side in (plan.base, plan.target):
        name, label = side.file.file_name, LABEL[side.name]
        left = side.left_out
        if left:
            one = left["rows"] == 1
            notes.append(
                f"{_plural(left['rows'], 'row')} of {name} {'covers' if one else 'cover'} days on both sides "
                f"of the {label} period's edge ({left['start']} to {left['end']}). A row cannot be split "
                f"between periods, so {'it is' if one else 'they are'} left out of the {label} period, with "
                f"{_amounts(left)}."
            )
        days, covered = _days(side.start, side.end), side.totals["covered"]
        if covered < days:
            notes.append(
                f"The rows of {name} within the {label} period cover {covered:,} of its "
                f"{_plural(days, 'day')}; there are no rows for the other {_plural(days - covered, 'day')}, "
                f"so its sums are for {'that day' if covered == 1 else f'those {covered:,} days'} only. "
                "Days without rows are not read as days without clicks or impressions."
            )
    if plan.request.grouping == "query" and plan.base.shape == "query_page":
        notes.append(
            f"The rows of {_names(plan.base.file, plan.target.file)} each name a query and a page, so by "
            "query a query's pages are added together: a search that showed two of the site's pages "
            "counts twice in its impressions, and its average position is weighted across those pages. "
            "Compare by page for a row per page."
        )
    return notes


def _cautions(plan: _Plan, silent: list[_Side]) -> list[str]:
    notes = [_no_impressions_note(plan, silent)] if silent else []
    base, target = plan.base, plan.target
    lengths = [_side_days(s) for s in (base, target)]
    if lengths[0] != lengths[1]:
        notes.append(
            f"The periods differ in length ({_plural(lengths[0], 'day')} and {_plural(lengths[1], 'day')}), "
            "so their clicks and impressions are totals over different numbers of days. CTR and average "
            "position are ratios rather than totals. For like-for-like counts, compare periods of equal "
            "length."
        )
    if base.start > target.end:
        notes.append(
            "The base period is later than the compared period, so the differences run from the later "
            "period back to the earlier one."
        )
    if plan.request.source == "gsc":
        for side in (base, target):
            totals = side.totals
            if totals["recent"]:
                notes.append(
                    f"{_plural(totals['recent'], 'day')} of the {LABEL[side.name]} period "
                    f"{'is' if totals['recent'] == 1 else 'are'} recent, and Google may still revise "
                    f"{'its' if totals['recent'] == 1 else 'their'} figures."
                )
            missing = _days(side.start, side.end) - totals["days"]
            if missing > 0:
                notes.append(
                    f"Search Console has no data for {_plural(missing, 'day')} of the {LABEL[side.name]} "
                    f"period ({_days(side.start, side.end):,} days): no impressions were reported on "
                    f"{'it' if missing == 1 else 'them'}."
                )
            if side.totals.get("full_days"):
                limit = get_search_settings().gsc_rows_per_day
                notes.append(
                    f"On {_plural(side.totals['full_days'], 'day')} of the {LABEL[side.name]} period "
                    f"Search Console returned as many {plan.request.grouping} rows as a sync reads a day "
                    f"({limit:,}), so rarer {plan.request.grouping} rows are missing from those days and "
                    "their sums are lower than Search Console's own."
                )
    else:
        if not base.file.declared_source or not target.file.declared_source:
            notes.append(
                "At least one file does not say where its figures come from, so a change may come from a "
                "different tool or method rather than from searchers."
            )
        notes += _file_notes(plan)
        unweighted = base.totals["unweighted"] + target.totals["unweighted"]
        if unweighted:
            notes.append(
                f"{_plural(unweighted, 'row')} state a position without impressions. An average position is "
                "weighted by impressions, so those positions are not used."
            )
    return notes


def _limitations(plan: _Plan) -> list[str]:
    notes = [
        "Differences are subtractions between the two periods. They are not a statistical test: ZoiQuest "
        "does not claim that a change is significant, or say what caused it.",
        "CTR is clicks divided by impressions and average position is weighted by impressions; both are "
        "calculated by ZoiQuest from the summed rows. A figure is compared only when every row of both "
        "periods states it.",
    ]
    if plan.request.source == "gsc":
        if plan.request.grouping in ("query", "page"):
            notes.append(
                "Search Console leaves rare queries out of query and page rows to protect searchers' "
                "privacy, so these rows add up to less than the totals, and a row can appear or disappear "
                "because it crossed that line rather than because its performance changed."
            )
        notes.append(
            "A row not in a period's data had no row there: Search Console reported no impressions for it, "
            "or left it out. It is shown as not in that period's data, never as 0."
        )
        notes.append(
            "Search Console counts days in Pacific Time (America/Los_Angeles), as Google reports them, so a "
            "day here may start and end at different hours than in your own time zone. A sync reads a day "
            "only once it is over in Pacific Time."
        )
    else:
        notes.append(
            "Figures are as each file states them; ZoiQuest has not verified them. A row missing from a "
            "file's period may simply not be included in that file, so it is shown as not in that period's "
            "data, never as 0."
        )
    return notes


# Results ------------------------------------------------------------------------------------------


def _side_days(side: _Side) -> int:
    """The period's length: as chosen, or for a whole file, from its first day to its last."""
    return _days(side.start, side.end)


def _file(row: SearchImport) -> dict:
    return {
        "id": str(row.id),
        "fileName": row.file_name,
        "declaredSource": row.declared_source,
        "committedAt": iso(row.committed_at),
    }


def _side_out(side: _Side) -> dict:
    totals = side.totals
    figures = {k: totals[k] for k in ("rows", "clicks", "impressions", "ctr", "position", "stated")}
    return {
        "start": iso(side.start),
        "end": iso(side.end),
        "days": _side_days(side),
        # The first and last day of the rows read, when there are any.
        "covered": {"start": iso(totals["first"]), "end": iso(totals["last"])} if totals["rows"] else None,
        # The days of the period the rows read cover: for Search Console, the days with data.
        "daysWithData": totals["covered"],
        "recentDays": totals["recent"] if side.file is None else None,
        "file": _file(side.file) if side.file else None,
        "fileRange": {"start": iso(side.file_range[0]), "end": iso(side.file_range[1])}
        if side.file_range
        else None,
        "rowShape": side.shape,
        # A file's rows crossing the period's edge, left out of its sums; None when there are none.
        "leftOut": side.left_out,
        "totals": figures,
    }


def _round(metric: str, value):
    if value is None:
        return None
    if metric in ("clicks", "impressions"):
        return int(value)
    return round(float(value), 5 if metric == "ctr" else 2)


def _differences(base: dict | None, target: dict | None) -> tuple[dict, dict]:
    difference, percent = {}, {}
    for m in METRICS:
        b, t = (base or {}).get(m), (target or {}).get(m)
        difference[m] = _round(m, t - b) if b is not None and t is not None else None
    for m in ("clicks", "impressions"):
        b, t = (base or {}).get(m), (target or {}).get(m)
        percent[m] = round((t - b) / b * 100, 2) if b and t is not None else None
    return difference, percent


def _context(plan: _Plan) -> dict:
    request = plan.request
    return {
        "source": request.source,
        "grouping": request.grouping,
        "available": True,
        "property": {"id": str(plan.prop.id), "siteUrl": plan.prop.site_url} if plan.prop else None,
        "dataRange": _data_range(plan.prop),
        "base": _side_out(plan.base),
        "target": _side_out(plan.target),
        "minImpressions": request.min_impressions,
        "segment": segments.out_segment(plan.segment) if plan.segment else None,
    }


def _totals_basis(plan: _Plan) -> str:
    gsc = plan.request.source == "gsc"
    if plan.segment is None:
        return "Search Console's totals for the property" if gsc else "the sum of the file's rows"
    return f"the sum of the {plan.segment.name} segment's query rows" + (
        ", which leave out the queries Search Console does not list" if gsc else ""
    )


def _segment_notes(plan: _Plan) -> list[str]:
    segment = plan.segment
    notes = [segments.TODAY]
    for side in (plan.base, plan.target):
        if not side.totals["rows"]:
            notes.append(
                f"No query of the {segment.name} segment is in the {LABEL[side.name]} period's data, so its "
                "figures there are not available rather than 0."
            )
    if plan.request.source == "gsc":
        notes.append(
            "Search Console leaves rare queries out of its query rows, and those cannot be put in a "
            f"segment, so the {segment.name} segment's totals are the sums of its listed queries only."
        )
    return notes


def _words(session: Session, plan: _Plan) -> dict:
    """What goes with a result and its export: the minimum, cautions, limitations and method."""
    source, grouping = plan.request.source, plan.request.grouping
    if source == "gsc":
        params = _params(plan, _ROWS[(source, grouping)]) | {
            "row_limit": get_search_settings().gsc_rows_per_day
        }
        for side in (plan.base, plan.target):
            side.totals["full_days"] = _run(
                session, _FULL_DAYS.format(where=_where(source, side.name)), params
            ).scalar_one()
    silent = _silent(plan)
    return {
        # The rows of a period state no impressions, so the minimum cannot be checked (said first).
        "noImpressions": bool(silent),
        "totalsBasis": _totals_basis(plan),
        "threshold": _threshold(plan.request.min_impressions),
        "cautions": _cautions(plan, silent) + (_segment_notes(plan) if plan.segment else []),
        "limitations": _limitations(plan),
        "method": f"Per {grouping}, the rows of each period are summed; a difference is the compared "
        "period's figure minus the base period's.",
        "calculated": ["ctr", "position", "difference", "percentChange"],
    }


def summary(session: Session, project: SearchProject, request: Request) -> dict:
    plan = _plan(session, project, request)
    if isinstance(plan, dict):
        return plan
    params = _params(plan, _ROWS[(request.source, request.grouping)])
    counts = _run(session, _summary_sql(plan), params).one()._mapping
    difference, percent = _differences(plan.base.totals, plan.target.totals)
    return (
        _context(plan)
        | {
            "difference": difference,
            "percentChange": percent,
            "counts": {
                "appeared": counts["appeared"],
                "disappeared": counts["disappeared"],
                "inBoth": counts["in_both"],
                "small": counts["small"],
                "unchecked": counts["unchecked"],
                "byMetric": {
                    m: {
                        c: counts[f"{m}_{c}"]
                        for c in ("increased", "decreased", "unchanged", "not_comparable")
                    }
                    for m in METRICS
                },
            },
        }
        | _words(session, plan)
    )


def _row_side(r, s: str) -> dict | None:
    n = getattr(r, f"{s}_n")
    if n is None:
        return None
    ctr, position = getattr(r, f"{s}_ctr"), getattr(r, f"{s}_position")
    clicks, impressions = getattr(r, f"{s}_clicks"), getattr(r, f"{s}_impressions")
    return {
        "rows": n,
        "clicks": int(clicks) if clicks is not None else None,
        "impressions": int(impressions) if impressions is not None else None,
        "ctr": float(ctr) if ctr is not None else None,
        "position": float(position) if position is not None else None,
        "stated": {
            "clicks": getattr(r, f"{s}_cn"),
            "impressions": getattr(r, f"{s}_im"),
            "position": getattr(r, f"{s}_pn"),
        },
    }


_NEEDS = {
    "clicks": ("clicks",),
    "impressions": ("impressions",),
    "ctr": ("clicks", "impressions"),
    "position": ("position", "impressions"),
}


def _why(side: dict | None, metric: str) -> str | None:
    """Why a period's figure is missing, for a row in both periods."""
    if side is None or side[metric] is not None:
        return None
    for figure in _NEEDS[metric]:
        if side["stated"][figure] == 0:
            return "not_stated"
        if side["stated"][figure] < side["rows"]:
            return "partly_stated"
    return "no_impressions"


def _row_out(r, metric: str) -> dict:
    base, target = _row_side(r, "b"), _row_side(r, "t")
    out = {
        "key": r.key,
        "label": r.shown,
        "change": r.change,
        "base": base,
        "target": target,
        # Calculated by ZoiQuest from two figures that both exist; None otherwise.
        "difference": {m: _round(m, getattr(r, f"d_{m}")) for m in METRICS},
        "percentChange": _differences(base, target)[1]
        if r.size == "counted"
        else {"clicks": None, "impressions": None},
        "notComparable": None,
    }
    if r.change == "not_comparable":
        out["notComparable"] = {"base": _why(base, metric), "target": _why(target, metric)}
    return out


def _row_params(plan: _Plan, metric: str, change: str | None, q: str | None) -> dict:
    if metric not in METRICS:
        raise _invalid(f"The figure is one of: {', '.join(METRICS)}.")
    if change is not None and change not in CHANGES:
        raise _invalid(f"The change is one of: {', '.join(CHANGES)}.")
    pattern = None
    if q and q.strip():
        needle = normalize(q) if plan.request.grouping == "query" else q.strip()
        pattern = f"%{escape_like(needle)}%" if needle else None
    return _params(plan, _ROWS[(plan.request.source, plan.request.grouping)]) | {
        "change": change,
        "q": pattern,
    }


def rows(
    session: Session,
    project: SearchProject,
    request: Request,
    *,
    metric: str = "clicks",
    change: str | None = None,
    q: str | None = None,
    sort: str = "change",
    cursor: str | None = None,
    limit: int = 50,
) -> dict:
    """A page of the compared rows. The cursor is a position in the ordered list: an imported file
    never changes; a Search Console sync that runs meanwhile may move rows between pages."""
    if sort not in SORTS:
        raise _invalid(f"Sort by one of: {', '.join(SORTS)}.")
    plan = _plan(session, project, request)
    if isinstance(plan, dict):
        return plan | {"items": [], "nextCursor": None}
    raw = decode_cursor(cursor, 1)
    offset = raw[0] if raw is not None else 0
    if not isinstance(offset, int) or offset < 0:
        raise ApiError(
            422, "invalid_cursor", "The cursor is not valid. Use nextCursor from the previous page."
        )
    params = _row_params(plan, metric, change, q) | {"limit": limit + 1, "offset": offset}
    found = _run(session, _rows_sql(plan, metric, sort), params).all()
    more = len(found) > limit
    # The project's own keyword for each row's query, when it is one of its keywords.
    own = keyword_ids(session, project, [r.key for r in found]) if request.grouping == "query" else {}
    return {
        "available": True,
        "metric": metric,
        "items": [_row_out(r, metric) | {"keywordId": own.get(r.key)} for r in found[:limit]],
        "nextCursor": encode_cursor([offset + limit]) if more else None,
    }


def _judging(plan: _Plan) -> str | None:
    """The figure gains and losses are judged by: clicks, or impressions when a period states no clicks.
    None when that is missing too."""
    sides = (plan.base, plan.target)
    return next((m for m in ("clicks", "impressions") if all(s.totals["stated"][m] for s in sides)), None)


def one(session: Session, project: SearchProject, request: Request, query: str) -> dict:
    """How one query (normalized) moved between the two periods, by the same rules as the highlights
    below. change is None when neither period's data has it, or when there is nothing to judge by. The
    request must be one that can be compared."""
    plan = _plan(session, project, request)
    metric = _judging(plan)
    plan.only = query
    params = _row_params(plan, metric or "clicks", None, None) | {"limit": 1, "offset": 0}
    found = _run(session, _rows_sql(plan, metric or "clicks", "key"), params).first()
    row = _row_out(found, metric or "clicks") if found else {}
    return {
        "metric": metric,
        "change": row.get("change") if metric else None,
        "current": row.get("target"),
        "previous": row.get("base"),
        "difference": row.get("difference"),
        "percentChange": row.get("percentChange"),
    }


def highlights(session: Session, project: SearchProject, request: Request, *, limit: int) -> dict:
    """The short form of a comparison by query, for the overview: both periods' totals with their
    difference, how many queries changed each way, and the largest queries, gains and losses. They are
    judged by clicks, or by impressions when one of the periods states no clicks; metric is None, and
    nothing is judged, when that is missing too. A query with none of it is not among the largest. The
    request must be one that can be compared."""
    plan = _plan(session, project, request)
    sides = (plan.base, plan.target)
    metric = _judging(plan)
    difference, percent = _differences(plan.base.totals, plan.target.totals)
    out = {
        "metric": metric,
        "totals": [_side_out(s)["totals"] for s in sides],
        "difference": difference,
        "percentChange": percent,
        "counts": None,
        "top": [],
        "improving": [],
        "declining": [],
    }
    if metric is None:
        return out
    params = _row_params(plan, metric, None, None) | {"limit": limit}
    found = _run(session, _highlights_sql(plan, metric), params).all()
    out["counts"] = {
        name: getattr(found[0], name)
        for name in ("improving", "declining", "appeared", "disappeared", "small", "unchecked")
    }
    own = keyword_ids(session, project, [r.key for r in found if r.list])
    for r in found:
        if r.list:
            row = _row_out(r, metric)
            out[r.list].append(
                {
                    "label": row["label"],
                    "keywordId": own.get(r.key),
                    "current": row["target"],
                    "previous": row["base"],
                    "difference": row["difference"],
                    "percentChange": row["percentChange"],
                }
            )
    return out


def all_rows(
    session: Session,
    project: SearchProject,
    request: Request,
    *,
    metric: str,
    change: str | None,
    q: str | None,
    sort: str,
    limit: int,
) -> tuple[dict, list[dict]]:
    """The context, with its cautions and limitations, and the rows the table shows: those its search
    and change select, in its order (up to limit + 1, so a caller can tell when there are more)."""
    if sort not in SORTS:
        raise _invalid(f"Sort by one of: {', '.join(SORTS)}.")
    plan = _plan(session, project, request)
    if isinstance(plan, dict):
        raise ApiError(409, "not_available", f"There is nothing to export: {plan['message']}")
    params = _row_params(plan, metric, change, q) | {"limit": limit + 1, "offset": 0}
    found = _run(session, _rows_sql(plan, metric, sort), params).all()
    return _context(plan) | _words(session, plan), [_row_out(r, metric) for r in found]
