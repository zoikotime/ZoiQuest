"""Reports, exports and research history.

Exports are CSV or XLSX files built from stored results only. Each column says what kind of value
it holds: typed by a user, generated, imported from a customer's file (never verified), measured by
Search Console, calculated by ZoiQuest (CTR, average position over a period, similarity) or
classified by rules. A missing value is an empty cell, never 0. Text a spreadsheet could take for a
formula is written as text (files.py). Every export is recorded in the audit log.

The history is the project's audit timeline, with its processing runs and imports.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import (
    AuditEvent,
    SearchCluster,
    SearchClusterMember,
    SearchImport,
    SearchKeyword,
    SearchKeywordListMember,
    SearchMetricObservation,
    SearchOpportunity,
    SearchPageMapping,
    SearchProject,
    SearchRun,
    SearchTopic,
    User,
)
from app.models.search import IMPORT_HELPERS
from app.search import comparison, gsc, performance, period_comparison, segments, topics
from app.search.common import audit, decode_cursor, encode_cursor, iso, latest_run, now, number
from app.search.files import write_csv, write_xlsx
from app.search.imports import list_imports
from app.search.keywords import filter_conditions
from app.search.schemas import KeywordFilter
from app.search.settings import get_search_settings
from app.search.text import normalize

EXPORTS = (
    "keywords",
    "intent",
    "clusters",
    "topics",
    "mappings",
    "opportunities",
    "performance",
    "comparison",
    "performance_comparison",
    "report",
)
FORMATS = ("csv", "xlsx")
IMPORTED_METRICS = (
    ("search_volume", "Search volume"),
    ("keyword_difficulty", "Keyword difficulty"),
    ("cpc", "CPC"),
    ("competition", "Competition"),
)
MEDIA = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

Sheet = tuple[str, list[str], list[list]]


def _limit() -> int:
    return get_search_settings().export_max_rows


def _too_many(count: int) -> None:
    if count > _limit():
        raise ApiError(
            422,
            "export_too_large",
            f"An export holds at most {_limit():,} rows; this one would have {count:,}. Narrow it with "
            "filters.",
        )


def _metric_value(low, high, text):
    """An imported value as its file stated it: a number, a range, or text such as "10K+"."""
    low, high = number(low), number(high)
    if low is not None and (high is None or low == high):
        return low
    if low is not None:
        return f"{low}\u2013{high}"
    return text


def _metric_source(label: str | None, file_name: str | None, row: int | None, unit: str | None, others: int):
    parts = [f"file {file_name}, row {row}"]
    if label:
        parts.insert(0, label)
    if unit:
        parts.append(f"unit {unit}")
    if others:
        parts.append(f"{others} other value(s) on record")
    return "; ".join(parts)


# Keywords ----------------------------------------------------------------------------------------
# An export reads its keywords and their details in a few queries over the whole selection: page by
# page through ORM objects, 50,000 keywords took 105 s (measured).


def _scope(session: Session, project: SearchProject, filters: KeywordFilter | None) -> list:
    """The conditions that select the exported keywords, once their number is within the limit."""
    conditions = [SearchKeyword.project_id == project.id, *filter_conditions(session, project, filters)]
    _too_many(session.scalar(select(func.count()).select_from(SearchKeyword).where(*conditions)) or 0)
    return conditions


def _counts(session: Session, column, *where) -> dict:
    return dict(session.execute(select(column, func.count()).where(*where).group_by(column)).all())


def _latest_metrics(session: Session, project: SearchProject, ids) -> dict[uuid.UUID, dict[str, tuple]]:
    """Each keyword's latest imported value of each metric, as the keyword pages show it, with its
    source and the number of other values on record."""
    o = SearchMetricObservation
    found: dict[uuid.UUID, dict[str, tuple]] = {}
    for keyword_id, metric, low, high, text, unit, label, row, file_name, others in session.execute(
        select(
            o.keyword_id,
            o.metric,
            o.value_low,
            o.value_high,
            o.value_text,
            o.unit,
            o.source_label,
            o.source_row,
            SearchImport.file_name,
            func.count().over(partition_by=(o.keyword_id, o.metric)) - 1,
        )
        .join(SearchImport, SearchImport.id == o.import_id)
        .where(o.project_id == project.id, o.keyword_id.in_(ids))
        .ext(distinct_on(o.keyword_id, o.metric))
        .order_by(o.keyword_id, o.metric, o.collected_at.desc(), o.id.desc())
    ):
        found.setdefault(keyword_id, {})[metric] = (
            _metric_value(low, high, text),
            _metric_source(label, file_name, row, unit, others),
        )
    return found


def keywords_sheet(session: Session, project: SearchProject, filters: KeywordFilter | None) -> Sheet:
    prop = performance.linked_property(session, project)
    header = [
        "Keyword",
        "Normalized",
        "Country",
        "Language",
        "Words",
        "Characters",
        "Origin",
        "Intent (classified or corrected)",
        "Intent method",
        "Keyword group (calculated)",
        "Mapped pages",
        "Lists",
        "Segments",
    ]
    for _, label in IMPORTED_METRICS:
        header += [f"{label} (imported, not verified)", f"{label} source"]
    header += [
        "Search Console status",
        "Clicks (measured)",
        "Impressions (measured)",
        "CTR (calculated)",
        "Average position (calculated over the period)",
        "Search Console period",
        "Recent days Google may still revise",
        "Added",
    ]
    conditions = _scope(session, project, filters)
    ids = select(SearchKeyword.id).where(*conditions)
    metrics = _latest_metrics(session, project, ids)
    pages = _counts(
        session,
        SearchPageMapping.keyword_id,
        SearchPageMapping.project_id == project.id,
        SearchPageMapping.removed_at.is_(None),
        SearchPageMapping.keyword_id.in_(ids),
    )
    lists = _counts(
        session,
        SearchKeywordListMember.keyword_id,
        SearchKeywordListMember.project_id == project.id,
        SearchKeywordListMember.keyword_id.in_(ids),
    )
    clusters: dict = {}
    run = latest_run(session, project.id, "clustering")
    if run is not None:
        clusters = dict(
            session.execute(
                select(SearchClusterMember.keyword_id, SearchCluster.name)
                .join(SearchCluster, SearchCluster.id == SearchClusterMember.cluster_id)
                .where(SearchClusterMember.run_id == run.id, SearchClusterMember.keyword_id.in_(ids))
            ).all()
        )
    matcher = segments.Matcher(segments.project_segments(project))
    texts = select(SearchKeyword.normalized).where(*conditions)
    synced = performance.keyword_gsc_totals(session, project, texts)
    period = f"{iso(synced.start)} to {iso(synced.end)}" if synced is not None else None
    recent = gsc.recent_label(synced.recent) if synced is not None else None
    missing = (None, None)
    k = SearchKeyword
    selected = (
        select(
            k.id,
            k.text,
            k.normalized,
            k.country,
            k.language,
            k.word_count,
            k.char_count,
            k.origin,
            k.intent,
            k.intent_method,
            k.created_at,
        )
        .where(*conditions)
        .order_by(k.normalized, k.id)
    )
    rows: list[list] = []
    for (
        kid,
        text,
        normalized,
        country,
        language,
        words,
        chars,
        origin,
        intent,
        method,
        added,
    ) in session.execute(selected):
        row = [
            text,
            normalized,
            country or None,
            language,
            words,
            chars,
            origin,
            intent,
            method,
            clusters.get(kid),
            pages.get(kid, 0),
            lists.get(kid, 0),
            _segment_names(matcher, normalized),
        ]
        stated = metrics.get(kid, {})
        for metric, _ in IMPORTED_METRICS:
            row += stated.get(metric, missing)
        if prop is None:
            row += ["no property linked", None, None, None, None, None, None]
        elif synced is None:
            row += ["no synced data", None, None, None, None, None, None]
        elif (measured := synced.values.get(normalized)) is None:
            row += ["not in query rows", None, None, None, None, period, recent]
        else:
            row += [
                "found",
                measured["clicks"],
                measured["impressions"],
                measured["ctr"],
                measured["position"],
                period,
                recent,
            ]
        row.append(iso(added))
        rows.append(row)
    return "Keywords", header, rows


def intent_sheet(session: Session, project: SearchProject, filters: KeywordFilter | None) -> Sheet:
    header = [
        "Keyword",
        "Language",
        "Intent",
        "Method",
        "Ruleset",
        "Margin (calculated)",
        "Matched rules",
        "Scores",
        "Why unknown or ambiguous",
        "Note",
        "Corrected by",
        "Set at",
    ]
    k = SearchKeyword
    found = session.execute(
        select(
            k.text,
            k.language,
            k.intent,
            k.intent_method,
            k.intent_ruleset,
            k.intent_margin,
            k.intent_detail,
            k.intent_note,
            k.intent_set_by,
            k.intent_set_at,
        )
        .where(*_scope(session, project, filters))
        .order_by(k.normalized, k.id)
    ).all()
    setters = {r.intent_set_by for r in found if r.intent_set_by and r.intent_method == "manual"}
    names = (
        dict(session.execute(select(User.id, User.display_name).where(User.id.in_(setters))).all())
        if setters
        else {}
    )
    rows: list[list] = []
    for text, language, intent, method, ruleset, margin, detail, note, set_by, set_at in found:
        detail = detail or {}
        matched = "; ".join(
            f"{m['words']} \u2192 {m['intent']} ({m['weight']})" for m in detail.get("matched", [])
        )
        scores = ", ".join(f"{name} {score}" for name, score in sorted(detail.get("scores", {}).items()))
        rows.append(
            [
                text,
                language,
                intent or "not classified",
                method,
                ruleset,
                margin,
                matched or None,
                scores or None,
                detail.get("reason"),
                note,
                names.get(set_by) if method == "manual" else None,
                iso(set_at),
            ]
        )
    return "Intent", header, rows


# Clusters, topics, mappings, opportunities -------------------------------------------------------


def clusters_sheet(session: Session, project: SearchProject, cluster_id: uuid.UUID | None = None) -> Sheet:
    header = [
        "Group ID",
        "Keyword group",
        "Locked by an edit",
        "Keywords in the group",
        "Main keyword",
        "Topic",
        "Keyword",
        "Similarity to the main keyword (calculated)",
        "Assigned by",
        "Run",
        "Threshold",
    ]
    run = latest_run(session, project.id, "clustering")
    if run is None:
        return "Keyword groups", header, []
    lead = select(SearchKeyword.id, SearchKeyword.text).subquery()
    query = (
        select(
            SearchCluster.id,
            SearchCluster.name,
            SearchCluster.name_origin,
            SearchCluster.locked,
            SearchCluster.size,
            lead.c.text,
            SearchTopic.name,
            SearchKeyword.text,
            SearchClusterMember.similarity,
            SearchClusterMember.assigned,
        )
        .join(SearchClusterMember, SearchClusterMember.cluster_id == SearchCluster.id)
        .join(SearchKeyword, SearchKeyword.id == SearchClusterMember.keyword_id)
        .outerjoin(lead, lead.c.id == SearchCluster.lead_keyword_id)
        .outerjoin(SearchTopic, SearchTopic.id == SearchCluster.topic_id)
        .where(SearchCluster.run_id == run.id)
    )
    if cluster_id is not None:
        query = query.where(SearchCluster.id == cluster_id)
    count = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    _too_many(count)
    rows = [
        [
            str(cid),
            f"{name} ({'named by a person' if origin == 'manual' else 'generated'})",
            locked,
            size,
            lead_text,
            topic,
            text,
            round(similarity, 4) if similarity is not None else None,
            "a person" if assigned == "manual" else "the algorithm",
            str(run.id),
            run.params.get("threshold"),
        ]
        for cid, name, origin, locked, size, lead_text, topic, text, similarity, assigned in session.execute(
            query.order_by(
                SearchCluster.size.desc(),
                SearchCluster.name,
                SearchClusterMember.similarity.desc().nulls_last(),
            )
        )
    ]
    return "Keyword groups", header, rows


def topics_sheet(session: Session, project: SearchProject) -> Sheet:
    header = [
        "Topic",
        "Main topic",
        "Origin",
        "Locked by an edit",
        "Keyword groups",
        "Keywords",
        "Mapped keywords",
        "Keywords with Search Console impressions",
        "Search Console period",
        "Recent days Google may still revise",
        "Note",
    ]
    tree = topics.tree(session, project, include_archived=False)
    measured = tree["measuredPeriod"]
    period = f"{measured['start']} to {measured['end']}" if measured else None
    recent = gsc.recent_label(measured["recentDays"]) if measured else None
    rows: list[list] = []
    for main in tree["items"]:
        for topic, parent in [(main, None), *[(sub, main["name"]) for sub in main.get("subtopics", [])]]:
            rows.append(
                [
                    topic["name"],
                    parent,
                    topic["origin"],
                    topic["locked"],
                    topic["clusters"],
                    topic["keywords"],
                    topic["mappedKeywords"],
                    topic["measuredKeywords"],
                    period,
                    recent,
                    "A grouping of keywords, not a measure of demand or of content coverage."
                    if topic["origin"] == "generated"
                    else "Created by a person.",
                ]
            )
    return "Topics", header, rows


def mappings_sheet(session: Session, project: SearchProject) -> Sheet:
    header = ["Page address (typed, not checked)", "Keyword", "Role", "Note", "Mapped at", "Mapped by"]
    query = (
        select(SearchPageMapping, SearchKeyword.text, User.display_name)
        .join(SearchKeyword, SearchKeyword.id == SearchPageMapping.keyword_id)
        .outerjoin(User, User.id == SearchPageMapping.created_by)
        .where(SearchPageMapping.project_id == project.id, SearchPageMapping.removed_at.is_(None))
    )
    _too_many(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = [
        [m.url, text, m.role, m.note, iso(m.created_at), by]
        for m, text, by in session.execute(
            query.order_by(SearchPageMapping.url, SearchPageMapping.role, SearchKeyword.text)
        )
    ]
    return "Page mapping", header, rows


def opportunities_sheet(
    session: Session,
    project: SearchProject,
    status: str | None = None,
    kind: str | None = None,
    evidence_class: str | None = None,
) -> Sheet:
    header = [
        "Kind",
        "Finding",
        "Status",
        "Evidence",
        "Why",
        "Supporting figures",
        "Sources",
        "Period start",
        "Period end",
        "Calculation and thresholds",
        "Limitations",
        "Suggested action",
        "First found",
        "Last found",
        "Status note",
    ]
    query = select(SearchOpportunity).where(SearchOpportunity.project_id == project.id)
    if status:
        query = query.where(SearchOpportunity.status == status)
    if kind:
        query = query.where(SearchOpportunity.kind == kind)
    if evidence_class:
        query = query.where(SearchOpportunity.evidence_class == evidence_class)
    rows = [
        [
            o.kind,
            o.title,
            o.status,
            o.evidence_class,
            o.reason,
            _flat(o.evidence),
            ", ".join(o.sources),
            iso(o.period_start),
            iso(o.period_end),
            _flat(o.calculation),
            o.limitations,
            o.suggested_action,
            iso(o.first_seen_at),
            iso(o.last_seen_at),
            o.status_reason,
        ]
        for o in session.scalars(query.order_by(SearchOpportunity.kind, SearchOpportunity.title))
    ]
    return "Opportunities", header, rows


def _flat(value) -> str:
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_flat(v)}" for k, v in value.items())
    if isinstance(value, list):
        return ", ".join(_flat(v) for v in value[:50])
    return "" if value is None else str(value)


_ORDER_WORDS = {
    # The order of a performance table: (descending, ascending).
    "impressions": ("most impressions first", "fewest impressions first"),
    "clicks": ("most clicks first", "fewest clicks first"),
    "ctr": ("highest CTR first", "lowest CTR first"),
    "position": ("furthest from the top first", "nearest the top first"),
    "key": ("Z to A", "A to Z"),
}
_DAYS = {
    "gsc": "Pacific Time (America/Los_Angeles) days, as Search Console reports them. A sync reads a day only "
    "once it is over in Pacific Time.",
    "import": "As each file states them: a row's date, or the period given when the file was imported. "
    "ZoiQuest does not know a file's time zone; a file exported from Search Console counts days in Pacific "
    "Time.",
}


def _searched(what: str, q: str | None) -> str | None:
    q = " ".join((q or "").split())
    return f'{what} contains "{q}"' if q else None


def _included(*parts: str | None) -> str:
    """Which rows of the table an export holds, and in what order."""
    return "; ".join(p for p in parts if p) or "every row"


def _segment_names(matcher: segments.Matcher, normalized: str) -> str | None:
    """The segments a query is in; "none" when it is in none of them; empty when there are none."""
    if not matcher.segments:
        return None
    return matcher.names(normalized) or "none"


def _segment_about(project: SearchProject, chosen: dict | None) -> list[list]:
    """An About sheet's rows for segments: the one the rows were limited to, and every definition."""
    rows = [["Segment", f"only the queries of the {chosen['name']} segment"]] if chosen else []
    return rows + segments.about_rows(project)


def _about_sheet(project: SearchProject, items: list[list]) -> Sheet:
    """What an exported table is: its source, period, the rows chosen, cautions and limitations."""
    return "About", ["Item", "Value"], [["Project", project.name], ["Generated", iso(now())], *items]


def _amounts(figures: dict | None) -> str:
    figures = figures or {}
    clicks, impressions = figures.get("clicks"), figures.get("impressions")
    return (
        (f"{clicks:,} clicks" if clicks is not None else "clicks not stated on every row")
        + ", "
        + (
            f"{impressions:,} impressions"
            if impressions is not None
            else "impressions not stated on every row"
        )
    )


def _stated_source(declared: str | None) -> str:
    return f'stated source: "{declared}"' if declared else "no source stated"


def performance_sheets(
    session: Session,
    project: SearchProject,
    *,
    source: str,
    import_id: uuid.UUID | None,
    grouping: str,
    start: date | None,
    end: date | None,
    q: str | None = None,
    sort: str | None = None,
    descending: bool | None = None,
    segment: str | None = None,
) -> tuple[Sheet, Sheet]:
    """The performance table as the page shows it (its search, segment, order and direction), and its
    About."""
    sort = sort or "impressions"
    descending = True if descending is None else descending
    result = performance.report(
        session,
        project,
        source=source,
        import_id=import_id,
        grouping=grouping,
        start=start,
        end=end,
        q=q,
        sort=sort,
        descending=descending,
        limit=_limit(),
        offset=0,
        segment=segment,
    )
    by_query = grouping == "query"
    matcher = segments.Matcher(segments.project_segments(project) if by_query else [])
    label = {"query": "Query", "page": "Page", "country": "Country", "device": "Device"}[grouping]
    measured = "measured" if source == "gsc" else "imported, not verified"
    # Search Console only: the days of the period Google may still revise, on every row, so a CSV
    # (which has no About sheet) carries it too.
    recent = [gsc.recent_label(result.get("recentDays"))] if source == "gsc" else []
    header = (
        [
            label,
            f"Clicks ({measured})",
            f"Impressions ({measured})",
            "CTR (calculated)",
            "Average position (calculated over the period)",
            "Period start",
            "Period end",
            "Source",
        ]
        + (["Recent days Google may still revise"] if source == "gsc" else [])
        + (["Segments"] if by_query else [])
    )
    if source == "gsc":
        where = (
            f"Search Console {result['property']['siteUrl']}" if result.get("property") else "Search Console"
        )
    else:
        imported = result.get("import")
        where = (
            f"file {imported['fileName']} ({_stated_source(imported['declaredSource'])})"
            if imported
            else "imported file"
        )
    rows = []
    if result.get("available") and result.get("rowsAvailable"):
        _too_many(result["totalRows"])
        rows = [
            [
                r["key"],
                r["clicks"],
                r["impressions"],
                r["ctr"],
                r["position"],
                result["period"]["start"],
                result["period"]["end"],
                where,
            ]
            + recent
            + ([_segment_names(matcher, normalize(r["key"]))] if by_query else [])
            for r in result["rows"]
        ]
    period = result.get("period")
    about = _about_sheet(
        project,
        [
            ["Source", where],
            ["Period", f"{period['start']} to {period['end']}" if period else "no data"],
            ["Days", _DAYS[source]],
            *([["Recent days Google may still revise", recent[0]]] if recent and period else []),
            ["Grouping", f"by {grouping}"],
            ["Rows included", _included(_searched(grouping, q), _ORDER_WORDS[sort][0 if descending else 1])],
            ["Rows exported", len(rows)],
            ["Totals", f"{result['totalsBasis']}: {_amounts(result.get('totals'))}"]
            if result.get("available")
            else ["Totals", "not available"],
            *[["Note", note] for note in result.get("notes", [])],
            *(_segment_about(project, result.get("segment")) if by_query else []),
        ],
    )
    return ("Performance", header, rows), about


# Building the file -------------------------------------------------------------------------------


_CHANGE_LABELS = {
    "added": "Only in the compared file",
    "removed": "Only in the base file",
    "increased": "Increased",
    "decreased": "Decreased",
    "unchanged": "Unchanged",
    "changed": "Changed (no direction)",
    "not_comparable": "Not comparable",
}


def _stated(side: dict | None):
    if side is None:
        return None
    if side["values"] > 1:
        return f"{side['values']} values"
    return _metric_value(side["valueLow"], side["valueHigh"], side["valueText"])


def _file_words(row: SearchImport, source: str | None) -> str:
    words = f"{row.file_name}, imported {iso(row.committed_at)}, {_stated_source(source)}"
    if row.period_start and row.period_end:
        words += f", period {iso(row.period_start)} to {iso(row.period_end)}"
    return words


_COMPARISON_ORDER = {
    "keyword": "ordered by keyword",
    "change": "ordered with the largest relative change first",
}


def comparison_sheets(
    session: Session,
    project: SearchProject,
    base_id: uuid.UUID | None,
    target_id: uuid.UUID | None,
    metric: str | None,
    change: str | None,
    q: str | None = None,
    sort: str | None = None,
) -> tuple[Sheet, Sheet]:
    """The comparison of two files as the table shows it (its search, metric, change and order), and
    its About."""
    if base_id is None or target_id is None:
        raise ApiError(422, "invalid_request", "Choose the base file and the compared file.")
    sort = sort or "keyword"
    base, target, found, limitations, sources = comparison.all_rows(
        session, project, base_id, target_id, metric=metric, change=change, q=q, sort=sort, limit=_limit()
    )
    _too_many(len(found))
    header = [
        "Keyword",
        "Country",
        "Language",
        "Metric",
        f"Base value (imported: {base.file_name})",
        "Base source",
        "Base unit",
        f"Compared value (imported: {target.file_name})",
        "Compared source",
        "Compared unit",
        "Change",
        "Why not comparable",
        "Difference (calculated)",
        "Change % (calculated)",
    ]
    rows = [
        [
            r["keyword"],
            r["country"],
            r["language"],
            r["metric"],
            _stated(r["base"]),
            (r["base"] or {}).get("sourceLabel"),
            (r["base"] or {}).get("unit"),
            _stated(r["target"]),
            (r["target"] or {}).get("sourceLabel"),
            (r["target"] or {}).get("unit"),
            _CHANGE_LABELS[r["change"]],
            comparison.REASONS.get(r["reason"] or ""),
            r["difference"],
            r["percentChange"],
        ]
        for r in found
    ]
    about = _about_sheet(
        project,
        [
            ["Base file", _file_words(base, sources[0])],
            ["Compared file", _file_words(target, sources[1])],
            [
                "Rows included",
                _included(
                    _searched("keyword", q),
                    f"metric {metric}" if metric else "every metric",
                    _CHANGE_LABELS[change] if change else None,
                    _COMPARISON_ORDER[sort],
                ),
            ],
            ["Rows exported", len(rows)],
            [
                "Method",
                "Per keyword and metric, the value each file states; ranges are compared by their ends. "
                "A difference is calculated only between two single numbers, and a percentage only when the "
                "base value is not 0.",
            ],
            *[["Not comparable", words] for words in comparison.REASONS.values()],
            *[["Limitation", note] for note in limitations],
        ],
    )
    return ("Import comparison", header, rows), about


_PERIOD_CHANGE_LABELS = {
    "appeared": "Appeared (not in the base period's data)",
    "disappeared": "Disappeared (not in the compared period's data)",
    "increased": "Increased",
    "decreased": "Decreased",
    "unchanged": "Unchanged",
    "not_comparable": "Not comparable",
    "small": "Too few impressions to compare",
    "unchecked": "Impressions not stated: minimum not checked",
}
_PERIOD_FIGURES = {
    "clicks": "clicks",
    "impressions": "impressions",
    "ctr": "CTR",
    "position": "average position",
}


def _period_words(side: dict) -> str:
    where = f" of {side['file']['fileName']}" if side["file"] else ""
    return f"{side['start']} to {side['end']}{where}"


def _ctr_percent(value: float | None) -> float | None:
    return round(value * 100, 3) if value is not None else None


def _period_source(context: dict) -> str:
    """Where a period comparison's figures come from, as its export states it."""
    if context["source"] == "gsc":
        return f"Search Console {context['property']['siteUrl']}"
    files = [context["base"]["file"]]
    if context["target"]["file"]["id"] != files[0]["id"]:
        files.append(context["target"]["file"])
    kind = "imported file" if len(files) == 1 else "imported files"
    stated = [f["declaredSource"] for f in files]
    if all(stated) and len({" ".join(s.split()).casefold() for s in stated}) == 1:
        return f"{kind} ({_stated_source(stated[0])})"
    if not any(stated):
        return f"{kind} (no source stated)"
    return (
        f"{kind} ("
        + "; ".join(f"{f['fileName']}: {_stated_source(f['declaredSource'])}" for f in files)
        + ")"
    )


def _days_long(side: dict) -> str:
    return f"{_period_words(side)} ({side['days']:,} day{'' if side['days'] == 1 else 's'})"


def performance_comparison_sheets(
    session: Session,
    project: SearchProject,
    periods: period_comparison.Request | None,
    metric: str | None,
    change: str | None,
    q: str | None = None,
    sort: str | None = None,
) -> tuple[Sheet, Sheet]:
    """The comparison of two periods as the table shows it (its search, change and order), and its
    About: the periods, the minimum of impressions, the cautions and the limitations."""
    if periods is None:
        raise ApiError(422, "invalid_request", "Choose the two periods to compare.")
    metric = metric or "clicks"
    sort = sort or "change"
    context, found = period_comparison.all_rows(
        session, project, periods, metric=metric, change=change, q=q, sort=sort, limit=_limit()
    )
    _too_many(len(found))
    label = {"query": "Query", "page": "Page", "country": "Country", "device": "Device"}[periods.grouping]
    stated = "measured by Search Console" if periods.source == "gsc" else "imported, not verified"
    base, target = context["base"], context["target"]
    source = _period_source(context)
    header = [label, f"Change in {_PERIOD_FIGURES[metric]}"]
    for side, words in (("Base", _period_words(base)), ("Compared", _period_words(target))):
        header += [
            f"{side} clicks ({stated}; {words})",
            f"{side} impressions ({stated}; {words})",
            f"{side} CTR % (calculated)",
            f"{side} average position (calculated)",
        ]
    header += [
        "Clicks difference (calculated)",
        "Clicks change % (calculated)",
        "Impressions difference (calculated)",
        "Impressions change % (calculated)",
        "CTR difference, percentage points (calculated)",
        "Average position difference (calculated; below 0 is nearer the top)",
        "Why not comparable",
        "Minimum impressions",
        "Source",
        "Base period",
        "Compared period",
    ]
    # As in the performance table: on every row, so a CSV (which has no About sheet) carries it too.
    recent = []
    if periods.source == "gsc":
        header += [f"{side} period: recent days Google may still revise" for side in ("Base", "Compared")]
        property_id = uuid.UUID(context["property"]["id"])
        for side in (base, target):
            span = date.fromisoformat(side["start"]), date.fromisoformat(side["end"])
            recent.append(gsc.recent_label(gsc.recent_days(session, property_id, *span)))
    by_query = periods.grouping == "query"
    matcher = segments.Matcher(segments.project_segments(project) if by_query else [])
    if by_query:
        header.append("Segments")
    rows = []
    for r in found:
        line = [r["label"], _PERIOD_CHANGE_LABELS[r["change"]]]
        for side in (r["base"], r["target"]):
            side = side or {}
            line += [
                side.get("clicks"),
                side.get("impressions"),
                _ctr_percent(side.get("ctr")),
                side.get("position"),
            ]
        why = r["notComparable"] or {}
        reasons = "; ".join(
            f"{name} period: {_PERIOD_FIGURES[metric]} {period_comparison.NOT_COMPARABLE[code]}"
            for name, code in (("Base", why.get("base")), ("Compared", why.get("target")))
            if code
        )
        line += [
            r["difference"]["clicks"],
            r["percentChange"]["clicks"],
            r["difference"]["impressions"],
            r["percentChange"]["impressions"],
            _ctr_percent(r["difference"]["ctr"]),
            r["difference"]["position"],
            reasons or None,
            context["minImpressions"],
            source,
            _period_words(base),
            _period_words(target),
            *recent,
        ]
        if by_query:
            line.append(_segment_names(matcher, r["key"]))
        rows.append(line)
    order = {
        "change": f"ordered with the largest change in {_PERIOD_FIGURES[metric]} first",
        "impressions": "ordered with the most impressions first (in either period)",
        "key": f"ordered by {periods.grouping}",
    }[sort]
    about = _about_sheet(
        project,
        [
            ["Source", source],
            ["Base period", _days_long(base)],
            ["Compared period", _days_long(target)],
            ["Days", _DAYS[periods.source]],
            ["Grouping", f"by {periods.grouping}"],
            ["Change shown for", _PERIOD_FIGURES[metric]],
            [
                "Rows included",
                _included(
                    _searched(periods.grouping, q),
                    _PERIOD_CHANGE_LABELS[change] if change else None,
                    order,
                ),
            ],
            ["Rows exported", len(rows)],
            ["Minimum impressions", context["minImpressions"]],
            ["Minimum impressions, meaning", context["threshold"]],
            [
                "Totals",
                f"{context['totalsBasis']}. Base period: {_amounts(base['totals'])}. Compared period: "
                f"{_amounts(target['totals'])}.",
            ],
            ["Method", context["method"]],
            *[["Caution", note] for note in context["cautions"]],
            *[["Limitation", note] for note in context["limitations"]],
            *(_segment_about(project, context.get("segment")) if by_query else []),
        ],
    )
    return ("Period comparison", header, rows), about


def _about(session: Session, project: SearchProject, sheets: list[Sheet]) -> Sheet:
    prop = performance.linked_property(session, project)
    rows = [
        ["Project", project.name],
        ["Language", project.language],
        ["Country", project.country or "none"],
        ["Generated", iso(now())],
        ["Search Console property", prop.site_url if prop else "none linked"],
        ["Sheets", ", ".join(s[0] for s in sheets)],
        [
            "How to read it",
            "Imported values are as the customer's file states them and are not verified. Search Console "
            "values are measured by Google for the period shown; CTR and average position over a period are "
            "calculated by ZoiQuest. Intent is classified by published rules unless a person corrected it. "
            "Keyword groups and topics are calculated groupings of keywords, not measures of demand. Page "
            "addresses were typed by users and have not been checked. An empty cell means the value is not "
            "available.",
        ],
        *segments.about_rows(project),
    ]
    return "About", ["Item", "Value"], rows


def build(
    session: Session,
    access: OrgAccess,
    project: SearchProject,
    kind: str,
    file_format: str,
    *,
    filters: KeywordFilter | None = None,
    cluster_id: uuid.UUID | None = None,
    status: str | None = None,
    opportunity_kind: str | None = None,
    evidence_class: str | None = None,
    source: str = "gsc",
    import_id: uuid.UUID | None = None,
    grouping: str = "query",
    start: date | None = None,
    end: date | None = None,
    base: uuid.UUID | None = None,
    target: uuid.UUID | None = None,
    metric: str | None = None,
    change: str | None = None,
    periods: period_comparison.Request | None = None,
    sort: str | None = None,
    descending: bool | None = None,
) -> tuple[bytes, str, str]:
    """An export. A table the page shows (a comparison, performance) holds the rows the page's search
    and filters select, in the page's order; its XLSX file opens with an About sheet saying what the
    table is."""
    if kind not in EXPORTS:
        raise ApiError(422, "invalid_request", f"Export one of: {', '.join(EXPORTS)}.")
    if file_format not in FORMATS:
        raise ApiError(422, "invalid_request", "The format is csv or xlsx.")
    if kind == "report" and file_format != "xlsx":
        raise ApiError(422, "invalid_request", "The research report has several sheets, so it is XLSX only.")
    q = filters.q if filters else None
    about: Sheet | None = None
    after: Sheet | None = None  # an About sheet after the table, for the keywords file
    if kind == "keywords":
        sheets = [keywords_sheet(session, project, filters)]
        chosen = segments.find(project, filters.segment) if filters and filters.segment else None
        after = _about_sheet(
            project,
            [
                ["Keywords exported", len(sheets[0][2])],
                *_segment_about(project, segments.out_segment(chosen) if chosen else None),
            ],
        )
    elif kind == "intent":
        sheets = [intent_sheet(session, project, filters)]
    elif kind == "clusters":
        sheets = [clusters_sheet(session, project, cluster_id)]
    elif kind == "topics":
        sheets = [topics_sheet(session, project)]
    elif kind == "mappings":
        sheets = [mappings_sheet(session, project)]
    elif kind == "opportunities":
        sheets = [opportunities_sheet(session, project, status, opportunity_kind, evidence_class)]
    elif kind == "comparison":
        table, about = comparison_sheets(session, project, base, target, metric, change, q, sort)
        sheets = [table]
    elif kind == "performance_comparison":
        table, about = performance_comparison_sheets(session, project, periods, metric, change, q, sort)
        sheets = [table]
    elif kind == "performance":
        table, about = performance_sheets(
            session,
            project,
            source=source,
            import_id=import_id,
            grouping=grouping,
            start=start,
            end=end,
            q=q,
            sort=sort,
            descending=descending,
            segment=filters.segment if filters else None,
        )
        sheets = [table]
    else:
        sheets = [
            keywords_sheet(session, project, None),
            intent_sheet(session, project, None),
            clusters_sheet(session, project),
            topics_sheet(session, project),
            mappings_sheet(session, project),
            opportunities_sheet(session, project),
        ]
        # Search Console's figures when there are any, the latest imported file's otherwise, as the
        # overview shows them. Neither: no sheet, rather than an empty one.
        measured = performance.window(performance.linked_property(session, project)) is not None
        if measured or performance.imports_with_performance(session, project):
            sheets.append(
                performance_sheets(
                    session,
                    project,
                    source="gsc" if measured else "import",
                    import_id=None,
                    grouping="query",
                    start=None,
                    end=None,
                )[0]
            )
        sheets.insert(0, _about(session, project, sheets))
    if file_format == "csv":
        _, header, rows = sheets[0]
        data = write_csv(header, rows)
    else:
        data = write_xlsx(([about] if about else []) + sheets + ([after] if after else []))
    stamp = now().strftime("%Y%m%d-%H%M")
    safe = "".join(c if c.isalnum() else "-" for c in project.name.lower()).strip("-")[:40] or "project"
    name = f"zoiquest-{safe}-{kind}-{stamp}.{file_format}"
    audit(
        session,
        access,
        "export.created",
        project_id=project.id,
        target_type="search_project",
        target_id=project.id,
        detail={
            "kind": kind,
            "format": file_format,
            "rows": sum(len(s[2]) for s in sheets),
            "bytes": len(data),
        },
    )
    session.commit()
    return data, name, MEDIA[file_format]


# History -----------------------------------------------------------------------------------------

AREAS = {
    "project": ("search.project.",),
    "keywords": ("search.keywords.", "search.keyword."),
    "lists": ("search.list.", "search.lists."),
    "imports": ("search.import.", "search.imports."),
    "discovery": ("search.discovery.",),
    "intent": ("search.intent.",),
    "clustering": ("search.clustering.", "search.cluster."),
    "topics": ("search.topic.", "search.topics."),
    "mapping": ("search.mapping.",),
    "opportunities": ("search.opportunities.", "search.opportunity."),
    "exports": ("search.export.",),
    "segments": ("search.segment.",),
}


def history(
    session: Session,
    access: OrgAccess,
    project: SearchProject,
    area: str | None,
    cursor: str | None,
    limit: int,
) -> dict:
    e = AuditEvent
    conditions = [
        e.organization_id == access.organization.id,
        e.action.like("search.%"),
        e.detail["projectId"].astext == str(project.id),
    ]
    if area:
        if area not in AREAS:
            raise ApiError(422, "invalid_request", f"The area is one of: {', '.join(AREAS)}.")
        conditions.append(or_(*[e.action.startswith(prefix, autoescape=True) for prefix in AREAS[area]]))
    raw = decode_cursor(cursor, 2)
    query = select(e, User.display_name).outerjoin(User, User.id == e.actor_user_id).where(*conditions)
    if raw is not None:
        try:
            query = query.where(
                tuple_(e.created_at, e.id) < tuple_(datetime.fromisoformat(raw[0]), int(raw[1]))
            )
        except (TypeError, ValueError):
            raise ApiError(422, "invalid_cursor", "The cursor is not valid.") from None
    rows = session.execute(query.order_by(e.created_at.desc(), e.id.desc()).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [
            {
                "id": event.id,
                "action": event.action.removeprefix("search."),
                "outcome": event.outcome,
                "at": iso(event.created_at),
                "by": name or ("ZoiQuest worker" if event.actor_user_id is None else None),
                "targetType": event.target_type,
                "targetId": event.target_id,
                "detail": event.detail,
            }
            for event, name in rows
        ],
        "nextCursor": encode_cursor([rows[-1][0].created_at, rows[-1][0].id]) if more and rows else None,
    }


def runs(session: Session, project: SearchProject, kind: str | None, limit: int = 50) -> list[dict]:
    query = (
        select(SearchRun, User.display_name)
        .outerjoin(User, User.id == SearchRun.requested_by)
        .where(SearchRun.project_id == project.id, SearchRun.kind.not_in(IMPORT_HELPERS))
    )
    if kind:
        query = query.where(SearchRun.kind == kind)
    out = []
    for run, name in session.execute(query.order_by(SearchRun.created_at.desc()).limit(limit)):
        summary = {k: v for k, v in run.summary.items() if k != "candidates"}
        if "candidates" in run.summary:
            summary["candidates"] = len(run.summary["candidates"])
        out.append(
            {
                "id": str(run.id),
                "kind": run.kind,
                "status": run.status,
                "algorithm": run.algorithm,
                "params": run.params,
                "summary": summary,
                "error": run.error,
                "requestedBy": name,
                "createdAt": iso(run.created_at),
                "finishedAt": iso(run.finished_at),
            }
        )
    return out


def overview(session: Session, access: OrgAccess, project: SearchProject) -> dict:
    """What the history page opens with: counts by area, the latest runs and the imports."""
    e = AuditEvent
    by_action = session.execute(
        select(e.action, func.count())
        .where(
            e.organization_id == access.organization.id,
            e.action.like("search.%"),
            e.detail["projectId"].astext == str(project.id),
        )
        .group_by(e.action)
    ).all()
    areas = dict.fromkeys(AREAS, 0)
    for action, count in by_action:
        for area, prefixes in AREAS.items():
            if action.startswith(prefixes):
                areas[area] += count
                break
    return {
        "areas": areas,
        "runs": runs(session, project, None, limit=20),
        "imports": list_imports(session, project),
        "keepsRuns": {"clustering": get_search_settings().cluster_runs_kept},
    }
