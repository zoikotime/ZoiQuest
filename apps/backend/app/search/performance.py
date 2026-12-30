"""Search performance: clicks, impressions, CTR and average position, from Search Console or from a
customer's file. The two sources are never added together.

Measured: clicks, impressions and each day's average position, as Search Console reports them or as
a file states them. Calculated here, and labelled so: CTR (clicks divided by impressions over the
rows read) and the average position over several days (each day's position weighted by its
impressions). Search Console leaves rare queries out of its query and page rows, so those rows add up
to less than the property's totals; totals therefore come from the total rows only. No impressions
means CTR and position are not available, never zero.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import Select, Subquery, and_, case, func, select
from sqlalchemy import column as sa_column
from sqlalchemy import table as sa_table
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models import SearchGscProperty, SearchImport, SearchKeyword, SearchPerformanceRow, SearchProject
from app.search import gsc, segments
from app.search.common import escape_like, iso
from app.search.settings import get_search_settings
from app.search.text import normalize

P = SearchPerformanceRow
DEFAULT_DAYS = 28
GROUPINGS = {"query": P.query, "page": P.page, "country": P.country, "device": P.device}
SORTS = ("impressions", "clicks", "ctr", "position", "key")
FILE_GROUPINGS = ("query", "query_page")  # an imported file's rows: a query, with or without its page
# How a file's performance rows are cut: a query each, a query and one of its pages each, or a page on
# some rows only. A search that showed two of a site's pages is one row of a query file and two rows of
# a query-and-page file, so the two kinds count impressions in different units.
ROW_SHAPES = ("query", "query_page", "mixed")


def linked_property(session: Session, project: SearchProject) -> SearchGscProperty | None:
    if project.gsc_property_id is None:
        return None
    return session.scalar(
        select(SearchGscProperty).where(
            SearchGscProperty.id == project.gsc_property_id,
            SearchGscProperty.organization_id == project.organization_id,
        )
    )


def window(prop: SearchGscProperty | None, days: int = DEFAULT_DAYS) -> tuple[date, date] | None:
    """The last `days` days of a property's synced data, or None when nothing is synced."""
    if prop is None or prop.synced_through is None or prop.synced_from is None:
        return None
    end = prop.synced_through
    return max(end - timedelta(days=days - 1), prop.synced_from), end


def sums():
    return (
        func.sum(P.clicks),
        func.sum(P.impressions),
        func.sum(case((P.position.is_not(None), P.position * P.impressions))),
        func.sum(case((P.position.is_not(None), P.impressions))),
    )


def stated_figures(n, c, cn, i, im, w, pn) -> dict:
    """Figures summed over n rows. A figure not stated on every row is None, rather than a sum of the
    rows that state it: c, i and w are the sums of clicks, impressions and position x impressions, and
    cn, im and pn how many rows state clicks, impressions and a position."""
    whole = bool(n)
    clicks = int(c) if whole and cn == n else None
    impressions = int(i) if whole and im == n else None
    ctr = round(float(c) / float(i), 5) if clicks is not None and impressions else None
    position = round(float(w) / float(i), 2) if whole and pn == n and impressions else None
    return {
        "rows": n,
        "clicks": clicks,
        "impressions": impressions,
        "ctr": ctr,
        "position": position,
        "stated": {"clicks": cn, "impressions": im, "position": pn},
    }


def stated_sums():
    """The sums and counts stated_figures needs, in its order after n."""
    return (
        func.count(),
        func.sum(P.clicks),
        func.count(P.clicks),
        func.sum(P.impressions),
        func.count(P.impressions),
        func.sum(P.position * P.impressions),
        func.count(P.position),
    )


def figures(clicks, impressions, weighted, positioned) -> dict:
    """Summed clicks and impressions, with CTR and the weighted average position calculated."""
    clicks = int(clicks) if clicks is not None else None
    impressions = int(impressions) if impressions is not None else None
    ctr = round(clicks / impressions, 5) if clicks is not None and impressions else None
    position = round(float(weighted) / float(positioned), 2) if weighted is not None and positioned else None
    return {"clicks": clicks, "impressions": impressions, "ctr": ctr, "position": position}


@dataclass
class GscTotals:
    site_url: str
    start: date
    end: date
    recent: dict | None  # the days of the period Google may still revise
    values: dict[str, dict]


def keyword_gsc_totals(
    session: Session, project: SearchProject, normalized: list[str] | Select
) -> GscTotals | None:
    """Search Console figures of the last 28 synced days for keywords, by exact query match. The
    keywords are their normalized texts, or a query that selects them (for an export)."""
    prop = linked_property(session, project)
    span = window(prop)
    if prop is None or span is None:
        return None
    recent = gsc.recent_days(session, prop.id, *span)
    values: dict[str, dict] = {}
    if isinstance(normalized, Select) or normalized:
        rows = session.execute(
            select(P.query_normalized, *sums())
            .where(
                P.property_id == prop.id,
                P.grouping == "query",
                P.period_start.between(*span),
                P.query_normalized.in_(normalized),
            )
            .group_by(P.query_normalized)
        ).all()
        for query, *summed in rows:
            values[query] = figures(*summed) | {
                "found": True,
                "periodStart": iso(span[0]),
                "periodEnd": iso(span[1]),
                "recentDays": recent,
                "source": "gsc",
            }
    return GscTotals(prop.site_url, span[0], span[1], recent, values)


def query_sums(session: Session, project: SearchProject, normalized: Select) -> Subquery | None:
    """Clicks, impressions and average position of each query (normalized) over the last 28 synced days
    of the linked property, for ordering keywords by them; None when nothing is synced."""
    prop = linked_property(session, project)
    span = window(prop)
    if prop is None or span is None:
        return None
    clicks, impressions, weighted, positioned = sums()
    return (
        select(
            P.query_normalized.label("query"),
            clicks.label("clicks"),
            impressions.label("impressions"),
            (weighted / func.nullif(positioned, 0)).label("position"),
        )
        .where(
            P.property_id == prop.id,
            P.grouping == "query",
            P.period_start.between(*span),
            P.query_normalized.in_(normalized),
        )
        .group_by(P.query_normalized)
        .subquery("measured")
    )


def keyword_ids(session: Session, project: SearchProject, queries: list[str]) -> dict[str, str]:
    """The project's own keyword for each query (normalized) that is one of its keywords. A query kept
    for several markets gives the project's own market first, then the oldest."""
    if not queries:
        return {}
    k = SearchKeyword
    own = case((and_(k.country == (project.country or ""), k.language == project.language), 0), else_=1)
    rows = session.execute(
        select(k.normalized, k.id)
        .where(k.project_id == project.id, k.normalized.in_(queries))
        .order_by(k.normalized, own, k.created_at, k.id)
        .ext(distinct_on(k.normalized))
    )
    return {normalized: str(keyword_id) for normalized, keyword_id in rows}


def gsc_entry(totals: GscTotals | None, normalized: str) -> dict | None:
    if totals is None:
        return None
    return totals.values.get(normalized) or {
        "found": False,
        "periodStart": iso(totals.start),
        "periodEnd": iso(totals.end),
        "recentDays": totals.recent,
        "source": "gsc",
    }


def keyword_performance(session: Session, project: SearchProject, keyword: SearchKeyword) -> dict:
    """Everything measured or stated about one keyword's performance, source by source, and how it
    moved between the overview's two periods."""
    from app.search.performance_summary import keyword_change  # it reads this module

    prop = linked_property(session, project)
    measured = None
    span = window(prop)
    if prop is not None and span is not None:
        totals = session.execute(
            select(*sums()).where(
                P.property_id == prop.id,
                P.grouping == "query",
                P.period_start.between(*span),
                P.query_normalized == keyword.normalized,
            )
        ).one()
        long_span = window(prop, 90)
        daily = session.execute(
            select(P.period_start, func.bool_or(P.data_state == "all"), *sums())
            .where(
                P.property_id == prop.id,
                P.grouping == "query",
                P.period_start.between(*long_span),
                P.query_normalized == keyword.normalized,
            )
            .group_by(P.period_start)
            .order_by(P.period_start)
        ).all()
        pages = session.execute(
            select(P.page, *sums())
            .where(
                P.property_id == prop.id,
                P.grouping == "query_page",
                P.period_start.between(*span),
                P.query_normalized == keyword.normalized,
            )
            .group_by(P.page)
            .order_by(func.sum(P.impressions).desc())
            .limit(10)
        ).all()
        measured = {
            "siteUrl": prop.site_url,
            "periodStart": iso(span[0]),
            "periodEnd": iso(span[1]),
            "recentDays": gsc.recent_days(session, prop.id, *span),
            "found": totals[1] is not None,
            "totals": figures(*totals),
            "daily": [{"date": iso(d)} | figures(*s) | {"recent": bool(r)} for d, r, *s in daily],
            "pages": [{"page": page} | figures(*s) for page, *s in pages],
        }
    imported = session.execute(
        select(
            SearchImport.id,
            SearchImport.file_name,
            SearchImport.declared_source,
            func.min(P.period_start),
            func.max(P.period_end),
            *stated_sums(),
        )
        .join(SearchImport, SearchImport.id == P.import_id)
        .where(
            P.source_kind == "import",
            P.project_id == project.id,
            P.grouping.in_(("query", "query_page")),
            P.query_normalized == keyword.normalized,
        )
        .group_by(SearchImport.id, SearchImport.file_name, SearchImport.declared_source)
        .order_by(func.max(P.period_end).desc())
    ).all()
    return {
        "change": keyword_change(session, project, keyword.normalized),
        "searchConsole": measured,
        "searchConsoleLinked": prop is not None,
        "imported": [
            {
                "importId": str(import_id),
                "fileName": file_name,
                "declaredSource": declared,
                "periodStart": iso(first),
                "periodEnd": iso(last),
            }
            # A figure is given only when every row of the file states it, never summed as if a
            # missing value were 0.
            | stated_figures(*stated)
            for import_id, file_name, declared, first, last, *stated in imported
        ],
    }


def _source_filter(session: Session, project: SearchProject, source: str, import_id: uuid.UUID | None):
    """The rows of one source: the project's linked property, or one import of the project."""
    if source == "gsc":
        prop = linked_property(session, project)
        if prop is None:
            return None, None, None
        return [P.property_id == prop.id], prop, None
    query = select(SearchImport).where(
        SearchImport.project_id == project.id,
        SearchImport.status == "committed",
        SearchImport.result["performanceRows"].as_integer() > 0,
    )
    query = (
        query.where(SearchImport.id == import_id)
        if import_id
        else query.order_by(SearchImport.committed_at.desc())
    )
    found = session.scalar(query.limit(1))
    if found is None:
        return None, None, None
    return [P.import_id == found.id, P.project_id == project.id], None, found


def _range(session: Session, conditions: list) -> tuple[date | None, date | None]:
    return session.execute(select(func.min(P.period_start), func.max(P.period_end)).where(*conditions)).one()


@dataclass
class _Read:
    """One source's rows and the period read from them."""

    base: dict  # what the answer says about the source
    conditions: list | None = None  # None: nothing to read (base says why)
    prop: SearchGscProperty | None = None
    imported: SearchImport | None = None
    first: date | None = None  # the source's data range
    last: date | None = None
    start: date | None = None  # the period read
    end: date | None = None


def _read(
    session: Session,
    project: SearchProject,
    source: str,
    import_id: uuid.UUID | None,
    start: date | None,
    end: date | None,
) -> _Read:
    if source not in ("gsc", "import"):
        raise ApiError(422, "invalid_request", "The source is gsc or import.")
    conditions, prop, imported = _source_filter(session, project, source, import_id)
    base = {
        "source": source,
        "property": {"id": str(prop.id), "siteUrl": prop.site_url} if prop else None,
        "import": {
            "id": str(imported.id),
            "fileName": imported.file_name,
            "declaredSource": imported.declared_source,
        }
        if imported
        else None,
    }
    if conditions is None:
        return _Read(base | {"available": False, "reason": "not_linked" if source == "gsc" else "no_import"})
    first, last = (prop.synced_from, prop.synced_through) if prop else _range(session, conditions)
    if first is None or last is None:
        return _Read(base | {"available": False, "reason": "no_data"})
    end = min(end or last, last)
    # Search Console: the last 28 synced days. A file: the whole period it states, since its rows may
    # each cover a month or more and cannot be split.
    default_start = end - timedelta(days=DEFAULT_DAYS - 1) if source == "gsc" else first
    start = max(start or default_start, first)
    if start > end:
        raise ApiError(
            422, "invalid_request", "The period has no synced data. Choose days within the data range."
        )
    return _Read(base, conditions, prop, imported, first, last, start, end)


def _query_segment(project: SearchProject, grouping: str, segment: str | None) -> segments.Segment | None:
    if segment is None:
        return None
    if grouping != "query":
        raise ApiError(
            422,
            "invalid_request",
            "Segments are groups of queries, so only the table by query can be shown for one segment.",
        )
    return segments.find(project, segment)


def _totals_from(source: str):
    """The rows a source's totals come from. Search Console: its own total rows. A file: all its rows,
    which are a query each, with or without its page (a file names pages on all its rows, some or none)."""
    return P.grouping == "total" if source == "gsc" else P.grouping.in_(FILE_GROUPINGS)


def _period_figures(session: Session, read: _Read, source: str) -> tuple[dict, list[dict], dict | None]:
    """A period's totals, its figures day by day, and its days Google may still revise. A figure is
    summed only when every row states it: a file may leave a cell empty, and an empty cell is not 0."""
    in_period = [
        *read.conditions,
        P.period_start >= read.start,
        P.period_end <= read.end,
        _totals_from(source),
    ]
    totals = stated_figures(*session.execute(select(*stated_sums()).where(*in_period)).one())
    # Each Search Console day says whether it was read before Google called its figures final; a file's
    # days cannot say.
    trend = [
        {"date": iso(d)} | stated_figures(*s) | {"recent": bool(r) if source == "gsc" else None}
        for d, r, *s in session.execute(
            select(P.period_start, func.bool_or(P.data_state == "all"), *stated_sums())
            .where(*in_period)
            .group_by(P.period_start)
            .order_by(P.period_start)
        )
    ]
    recent = gsc.recent_days(session, read.prop.id, read.start, read.end) if source == "gsc" else None
    return totals, trend, recent


def period_figures(
    session: Session, project: SearchProject, source: str, import_id: uuid.UUID | None, start: date, end: date
) -> dict:
    """One period of one source: its totals, its figures day by day and the days still being revised."""
    totals, trend, recent = _period_figures(
        session, _read(session, project, source, import_id, start, end), source
    )
    return {"totals": totals, "trend": trend, "recentDays": recent}


def query_figures(
    session: Session,
    project: SearchProject,
    source: str,
    import_id: uuid.UUID | None,
    start: date,
    end: date,
    query: str,
) -> dict | None:
    """One query's (normalized) figures over a period of one source; None when its data has no row for it."""
    read = _read(session, project, source, import_id, start, end)
    rows = P.grouping == "query" if source == "gsc" else P.grouping.in_(FILE_GROUPINGS)
    found = session.execute(
        select(*stated_sums()).where(
            *read.conditions,
            rows,
            P.period_start >= read.start,
            P.period_end <= read.end,
            P.query_normalized == query,
        )
    ).one()
    return stated_figures(*found) if found[0] else None


def report(
    session: Session,
    project: SearchProject,
    *,
    source: str,
    import_id: uuid.UUID | None,
    grouping: str,
    start: date | None,
    end: date | None,
    q: str | None,
    sort: str,
    descending: bool,
    limit: int,
    offset: int,
    segment: str | None = None,
) -> dict:
    if grouping not in GROUPINGS:
        raise ApiError(422, "invalid_request", f"Group by one of: {', '.join(GROUPINGS)}.")
    if sort not in SORTS:
        raise ApiError(422, "invalid_request", f"Sort by one of: {', '.join(SORTS)}.")
    chosen = _query_segment(project, grouping, segment)
    read = _read(session, project, source, import_id, start, end)
    base = read.base | {"grouping": grouping, "segment": segments.out_segment(chosen) if chosen else None}
    if read.conditions is None:
        return base
    conditions, imported = read.conditions, read.imported
    first, last, start, end = read.first, read.last, read.start, read.end
    length = (end - start).days + 1
    previous = (start - timedelta(days=length), start - timedelta(days=1))
    has_previous = previous[0] >= first
    in_period = [*conditions, P.period_start >= start, P.period_end <= end]

    # A file's totals and queries are the sum of all its rows; its pages come from the rows that name
    # one (said so).
    totals, trend, recent = _period_figures(session, read, source)
    previous_totals = None
    if has_previous:
        previous_totals = stated_figures(
            *session.execute(
                select(*stated_sums()).where(
                    *conditions,
                    _totals_from(source),
                    P.period_start >= previous[0],
                    P.period_end <= previous[1],
                )
            ).one()
        )
    # Rows: the chosen grouping, aggregated over the period.
    if source == "gsc":
        grouped_rows = P.grouping == grouping
    else:
        grouped_rows = P.grouping.in_(FILE_GROUPINGS) if grouping == "query" else P.grouping == "query_page"
    key = GROUPINGS[grouping]
    filters = [*in_period, grouped_rows]
    if source == "import" and grouping in ("country", "device"):
        rows_available = False
        rows, total_rows = [], 0
    else:
        rows_available = True
        if q:
            needle = normalize(q) if grouping == "query" else q.strip()
            column = P.query_normalized if grouping == "query" else key
            filters.append(column.ilike(f"%{escape_like(needle)}%", escape="\\"))
        if chosen is not None:
            texts = select(P.query_normalized).where(*filters).distinct()
            filters.append(segments.kept(P.query_normalized, segments.kept_table(session, texts, chosen)))
        names = ("n", "c", "cn", "i", "im", "w", "pn")
        grouped = select(
            key.label("key"),
            func.max(P.query_normalized).label("normalized"),
            *[s.label(n) for s, n in zip(stated_sums(), names, strict=True)],
        )
        grouped = grouped.where(*filters).group_by(key).subquery()
        g = grouped.c
        # Sorted by the figures shown: one not stated on every row is not available and goes last.
        clicks = case((g.cn == g.n, g.c))
        impressions = case((g.im == g.n, g.i))
        ctr = case((and_(g.cn == g.n, g.im == g.n), g.c / func.nullif(g.i, 0)))
        position = case((and_(g.pn == g.n, g.im == g.n), g.w / func.nullif(g.i, 0)))
        order = {
            "impressions": impressions,
            "clicks": clicks,
            "ctr": ctr,
            "position": position,
            "key": g.key,
        }[sort]
        total_rows = session.scalar(select(func.count()).select_from(grouped)) or 0
        ordered: Select = select(grouped).order_by(
            order.desc().nulls_last() if descending else order.asc().nulls_last(), grouped.c.key
        )
        rows = session.execute(ordered.limit(limit).offset(offset)).all()
    keys = [r.key for r in rows]
    earlier: dict = {}
    if has_previous and keys:
        for k, *s in session.execute(
            select(key, *stated_sums())
            .where(
                *conditions,
                grouped_rows,
                P.period_start >= previous[0],
                P.period_end <= previous[1],
                key.in_(keys),
            )
            .group_by(key)
        ):
            earlier[k] = stated_figures(*s)
    own = keyword_ids(session, project, [r.normalized for r in rows]) if grouping == "query" else {}
    notes = []
    if chosen is not None:
        notes.append(
            f"The table holds the queries of the {chosen.name} segment only; the totals and the trend are "
            f"for every query. {segments.TODAY}"
        )
    if source == "gsc":
        notes.append(
            "Search Console leaves rare queries out of query and page rows, so rows add up to less than "
            "the totals."
        )
        if recent:
            notes.append(gsc.recent_note(recent))
    else:
        notes.append("Figures are as the file states them; ZoiQuest has not verified them.")
        shape = row_shapes(session, [(imported.id, imported.result)])[imported.id]
        if shape == "query_page" and grouping == "query":
            notes.append(
                "Each row of this file names a query and a page, so a query's pages are added together here "
                "and in the totals: a search that showed two of the site's pages counts twice in its "
                "impressions, and its average position is weighted across those pages."
            )
        elif shape == "mixed" and grouping == "query":
            notes.append(
                "Some rows of this file name a page and some do not. They are added together here, although "
                "a row with a page counts a search once for each page it showed and a row without one counts "
                "it once."
            )
        elif shape == "mixed" and grouping == "page":
            notes.append(
                "Only the rows of this file that name a page are counted by page; its rows without a page "
                "are not, although the totals include them."
            )
    return base | {
        "available": True,
        "dataRange": {"start": iso(first), "end": iso(last)},
        "period": {"start": iso(start), "end": iso(end)},
        "previousPeriod": {"start": iso(previous[0]), "end": iso(previous[1])} if has_previous else None,
        "totals": totals,
        "previousTotals": previous_totals,
        "totalsBasis": "property totals" if source == "gsc" else "sum of the file's rows",
        "trend": trend,
        "recentDays": recent,
        "rowsAvailable": rows_available,
        "rows": [
            {"key": r.key}
            | stated_figures(r.n, r.c, r.cn, r.i, r.im, r.w, r.pn)
            # The project's own keyword for the row's query, when it is one of its keywords.
            | {"previous": earlier.get(r.key), "keywordId": own.get(r.normalized)}
            for r in rows
        ],
        "totalRows": total_rows,
        "calculated": ["ctr", "position"],
        "notes": notes,
    }


# By segment ----------------------------------------------------------------------------------------


def _added(total: list, values) -> None:
    """Adds a group's stated sums to a running total: a sum no row states is None and adds nothing,
    and its count of rows that state it, 0, keeps the figure from being given (stated_figures)."""
    for i, v in enumerate(values):
        total[i] += v or 0


def _unlisted(totals: dict, listed: dict) -> dict:
    """Search Console's queries not listed one by one: its totals less its listed query rows. Clicks
    and impressions are subtractions of measured figures; a CTR is calculated from them; a position
    cannot be worked out from two averages."""
    out: dict = {"clicks": None, "impressions": None, "ctr": None, "position": None}
    for figure in ("clicks", "impressions"):
        whole, part = totals.get(figure), listed.get(figure)
        if whole is not None and part is not None and whole >= part:
            out[figure] = whole - part
    if out["clicks"] is not None and out["impressions"]:
        out["ctr"] = round(out["clicks"] / out["impressions"], 5)
    return out


def by_segment(
    session: Session,
    project: SearchProject,
    *,
    source: str,
    import_id: uuid.UUID | None,
    start: date | None,
    end: date | None,
) -> dict:
    """Each segment's figures over one source's query rows in a period. Each query that could be in a
    segment is matched once (segments-v1); the database adds up the rows by the segments their query
    is in, and those sums are added up here. A figure is given only when every row states it."""
    every = segments.project_segments(project)
    read = _read(session, project, source, import_id, start, end)
    base = read.base | {
        "matching": segments.MATCHING,
        "rules": segments.RULES,
        "brandTermsSet": segments.has_brand(every),
    }
    if read.conditions is None:
        return base | {"segments": [], "notes": []}
    in_period = [*read.conditions, P.period_start >= read.start, P.period_end <= read.end]
    listed_rows = P.grouping == "query" if source == "gsc" else P.grouping.in_(FILE_GROUPINGS)
    texts = select(P.query_normalized).where(*in_period, listed_rows).distinct()
    members = segments.members_table(session, texts, every)
    listed_queries = members.read
    if listed_queries is None:
        listed_queries = session.scalar(select(func.count()).select_from(texts.subquery())) or 0
    # One pass: the rows' sums by the set of segments their query is in (few sets), then each
    # segment's sums are those of the sets that hold it; non-brand's, those without brand.
    m = sa_table(members.table, sa_column("t"), sa_column("mask"))
    mask = func.coalesce(m.c.mask, 0)
    brand_at = next((i for i, s in enumerate(every) if s.kind == segments.BRAND), None)
    brand_bit = 0 if brand_at is None else 1 << brand_at
    sums_of = [[0] * 7 for _ in every]
    listed = [0] * 7
    for bits, *values in session.execute(
        select(mask, *stated_sums())
        .select_from(P)
        .outerjoin(m, m.c.t == P.query_normalized)
        .where(*in_period, listed_rows)
        .group_by(mask)
    ):
        _added(listed, values)
        for i, segment in enumerate(every):
            if bits & (1 << i) or (segment.kind == segments.NON_BRAND and not bits & brand_bit):
                _added(sums_of[i], values)
    shown = []
    for i, segment in enumerate(every):
        # Non-brand comes with brand (brand_segments), so brand_at is set.
        count = (
            listed_queries - members.queries[brand_at]
            if segment.kind == segments.NON_BRAND
            else members.queries[i]
        )
        figures_of = stated_figures(*sums_of[i]) if count else None
        shown.append(segments.out_segment(segment) | {"queries": count, "figures": figures_of})
    listed_figures = stated_figures(*listed)
    notes = [segments.TODAY]
    if not segments.has_brand(every):
        notes.append(segments.NO_BRAND_TERMS)
    if sum(1 for s in every if s.kind == segments.CUSTOM):
        notes.append(segments.OVERLAP)
    totals = unlisted = recent = None
    if source == "gsc":
        totals = stated_figures(
            *session.execute(select(*stated_sums()).where(*in_period, P.grouping == "total")).one()
        )
        unlisted = {"figures": _unlisted(totals, listed_figures)}
        notes.append(
            "Search Console leaves rare queries out of its query rows to protect searchers' privacy. "
            "Those queries cannot be put in a segment, so they are shown as their own line: the "
            "property's totals less its listed queries. Their average position cannot be worked out."
        )
        recent = gsc.recent_days(session, read.prop.id, read.start, read.end)
        if recent:
            notes.append(gsc.recent_note(recent))
        limit = get_search_settings().gsc_rows_per_day
        full = session.scalar(
            select(func.count()).select_from(
                select(P.period_start)
                .where(*in_period, listed_rows)
                .group_by(P.period_start)
                .having(func.count() >= limit)
                .subquery()
            )
        )
        if full:
            notes.append(
                f"On {full:,} day{'' if full == 1 else 's'} of the period the sync read as many query rows "
                f"as it reads a day ({limit:,}), so rarer queries of those days are not in any segment and "
                "are counted in the line for queries not listed."
            )
    else:
        notes.append("Figures are as the file states them; ZoiQuest has not verified them.")
        shape = row_shapes(session, [(read.imported.id, read.imported.result)])[read.imported.id]
        if shape in ("query_page", "mixed"):
            notes.append(
                "Rows of this file name a page as well as a query, so a query's pages are added together: "
                "a search that showed two of the site's pages counts twice in its impressions."
            )
    return base | {
        "available": True,
        "dataRange": {"start": iso(read.first), "end": iso(read.last)},
        "period": {"start": iso(read.start), "end": iso(read.end)},
        "segments": shown,
        "listed": {"queries": listed_queries, "figures": listed_figures},
        "totals": totals,
        "unlisted": unlisted,
        "recentDays": recent,
        "measured": ["clicks", "impressions"],
        "calculated": ["ctr", "position"],
        "notes": notes,
    }


def _shape(rows: int, with_page: int) -> str:
    if with_page == 0:
        return "query"
    return "query_page" if with_page == rows else "mixed"


def row_shapes(session: Session, files: list[tuple[uuid.UUID, dict | None]]) -> dict[uuid.UUID, str]:
    """Each file's performance rows (ROW_SHAPES), from the counts kept when it was imported; for a file
    imported before the rows naming a page were counted, from its rows."""
    counts: dict[uuid.UUID, tuple[int, int]] = {}
    for file_id, result in files:
        result = result or {}
        if result.get("performancePageRows") is not None:
            counts[file_id] = (result.get("performanceRows") or 0, result["performancePageRows"])
    uncounted = [file_id for file_id, _ in files if file_id not in counts]
    if uncounted:
        found = session.execute(
            select(P.import_id, func.count(), func.count(P.page))
            .where(P.import_id.in_(uncounted))
            .group_by(P.import_id)
        )
        counts |= {file_id: (n, with_page) for file_id, n, with_page in found}
    return {file_id: _shape(*counts.get(file_id, (0, 0))) for file_id, _ in files}


def imports_with_performance(session: Session, project: SearchProject) -> list[dict]:
    rows = session.execute(
        select(
            SearchImport.id,
            SearchImport.file_name,
            SearchImport.declared_source,
            SearchImport.committed_at,
            SearchImport.result,
        )
        .where(
            SearchImport.project_id == project.id,
            SearchImport.status == "committed",
            SearchImport.result["performanceRows"].as_integer() > 0,
        )
        .order_by(SearchImport.committed_at.desc())
    ).all()
    shapes = row_shapes(session, [(r.id, r.result) for r in rows])
    return [
        {
            "id": str(r.id),
            "fileName": r.file_name,
            "declaredSource": r.declared_source,
            "committedAt": iso(r.committed_at),
            "rowShape": shapes[r.id],
        }
        for r in rows
    ]


def period_query_totals(
    session: Session, conditions: list, start: date, end: date, grouping: str = "query"
) -> Select:
    """Per-query sums over a period, for the opportunity rules."""
    return (
        select(P.query_normalized, func.max(P.query), *sums())
        .where(*conditions, P.grouping == grouping, P.period_start >= start, P.period_end <= end)
        .group_by(P.query_normalized)
    )
