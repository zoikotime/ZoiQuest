"""Keywords and keyword lists of a research project: adding, finding, explaining and removing them.

A keyword is unique in its project by its normalized text and market (country and language). Values
attached to it keep their origin: imported metric values stay one row per file and row, Search
Console figures stay in their own table, and nothing missing is shown as zero.
"""

import unicodedata
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from psycopg.types.json import Jsonb
from sqlalchemy import exists, func, select, true, tuple_, update
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import (
    AuditEvent,
    SearchCluster,
    SearchClusterMember,
    SearchImport,
    SearchKeyword,
    SearchKeywordList,
    SearchKeywordListMember,
    SearchMetricObservation,
    SearchPageMapping,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    SearchTopic,
    User,
)
from app.models.search import METRICS
from app.search import segments
from app.search import text as kt
from app.search.common import (
    audit,
    copy_insert,
    decode_cursor,
    encode_cursor,
    escape_like,
    iso,
    latest_run,
    not_found,
    now,
    number,
)
from app.search.performance import linked_property, query_sums
from app.search.schemas import BulkIn, KeywordFilter, KeywordsIn, ListIn, ListUpdate
from app.search.settings import get_search_settings

MAX_WORDS = 32
CHUNK = 1_000
# The columns a new keyword is written with (insert_keywords).
KEYWORD_COLUMNS = (
    "id",
    "organization_id",
    "project_id",
    "text",
    "normalized",
    "variant_key",
    "country",
    "language",
    "word_count",
    "char_count",
    "origin",
    "origin_detail",
    "created_by",
    "created_at",
)
_INVISIBLE = str.maketrans("", "", "\u200b\ufeff")


@dataclass(frozen=True)
class Prepared:
    text: str
    normalized: str
    variant_key: str
    word_count: int
    char_count: int


def prepare(raw: str, language: str) -> Prepared | str:
    """The stored form of a typed or imported keyword, or the reason it cannot be a keyword."""
    text = " ".join(raw.translate(_INVISIBLE).split())
    if not text:
        return "The keyword is empty."
    # Printable ASCII has no control or unassigned characters: most keywords skip the slow check.
    if not (text.isascii() and text.isprintable()) and any(
        unicodedata.category(ch) in ("Cc", "Cs", "Co", "Cn") for ch in text
    ):
        return "The keyword contains control or unassigned characters."
    if len(text) > kt.MAX_KEYWORD_CHARS:
        return f"The keyword is longer than {kt.MAX_KEYWORD_CHARS} characters."
    normalized = kt.normalize(text)
    if not normalized:
        return "The keyword has no letters or digits."
    words = kt.tokens(normalized)
    if not words:
        return "The keyword has no letters or digits."
    if len(words) > MAX_WORDS:
        return f"The keyword has more than {MAX_WORDS} words."
    return Prepared(
        text=text,
        normalized=normalized[: kt.MAX_KEYWORD_CHARS],
        variant_key=kt.variant_key(normalized, language),
        word_count=len(words),
        char_count=len(normalized),
    )


def get_keyword(session: Session, project: SearchProject, keyword_id: uuid.UUID) -> SearchKeyword:
    keyword = session.scalar(
        select(SearchKeyword).where(SearchKeyword.id == keyword_id, SearchKeyword.project_id == project.id)
    )
    if keyword is None:
        raise not_found()
    return keyword


def get_list(session: Session, project: SearchProject, list_id: uuid.UUID) -> SearchKeywordList:
    found = session.scalar(
        select(SearchKeywordList).where(
            SearchKeywordList.id == list_id, SearchKeywordList.project_id == project.id
        )
    )
    if found is None:
        raise not_found()
    return found


def keyword_count(session: Session, project_id: uuid.UUID) -> int:
    return session.scalar(select(func.count()).where(SearchKeyword.project_id == project_id)) or 0


@dataclass
class NewKeyword:
    """A keyword to insert: its prepared text, market, origin and the source of the row."""

    prepared: Prepared
    country: str
    language: str
    origin: str
    detail: dict


@dataclass
class Inserted:
    ids: dict[tuple[str, str, str], uuid.UUID]  # (normalized, country, language) -> id, new and existing
    added: int
    existing: int


def insert_keywords(
    session: Session, project: SearchProject, items: list[NewKeyword], user_id: uuid.UUID | None
) -> Inserted:
    """Inserts keywords not yet in the project and returns the ids of all of them. The project's
    keyword limit is checked first; nothing is inserted when it would be passed."""
    unique: dict[tuple[str, str, str], NewKeyword] = {}
    for item in items:
        unique.setdefault((item.prepared.normalized, item.country, item.language), item)
    keys = list(unique)
    ids = find_keys(session, project.id, keys)
    existing = len(ids)
    missing = [key for key in keys if key not in ids]
    limit = get_search_settings().project_max_keywords
    if missing and keyword_count(session, project.id) + len(missing) > limit:
        raise ApiError(
            409,
            "keyword_limit",
            f"A project can hold {limit:,} keywords. Remove keywords or start another project first.",
        )
    added = 0
    if missing:
        created = now()
        returned = copy_insert(
            session,
            SearchKeyword.__tablename__,
            KEYWORD_COLUMNS,
            (
                (
                    uuid.uuid4(),
                    project.organization_id,
                    project.id,
                    item.prepared.text,
                    item.prepared.normalized,
                    item.prepared.variant_key,
                    item.country,
                    item.language,
                    item.prepared.word_count,
                    item.prepared.char_count,
                    item.origin,
                    Jsonb(item.detail),
                    user_id,
                    created,
                )
                for item in (unique[key] for key in missing)
            ),
            conflict=("project_id", "normalized", "country", "language"),
            returning=("normalized", "country", "language", "id"),
        )
        for normalized, country, language, keyword_id in returned:
            ids[(normalized, country, language)] = keyword_id
        added = len(returned)
        if added > CHUNK:
            _count_again(session, added)
    # A keyword added by someone else at the same moment is found again rather than reported missing.
    late = [key for key in missing if key not in ids]
    if late:
        ids.update(find_keys(session, project.id, late))
    return Inserted(ids=ids, added=added, existing=existing + len(late))


def _count_again(session: Session, added: int) -> None:
    """Has the database count its keywords when it knows of fewer than were just added. By itself, it does
    so only now and then, and not before this transaction ends. It checks that the keyword of each figure
    exists, and thinking that there were none, it read all of a project's 50,000 keywords for each of
    20,000 figures: 30 s instead of 0.7 (measured)."""
    known = session.scalar(
        sql_text("SELECT reltuples FROM pg_class WHERE oid = CAST('search_keywords' AS regclass)")
    )
    if known < added:
        session.execute(sql_text("ANALYZE search_keywords (id, organization_id, project_id)"))


def find_keys(
    session: Session, project_id: uuid.UUID, keys: list[tuple[str, str, str]]
) -> dict[tuple[str, str, str], uuid.UUID]:
    """The ids of the keys (normalized, country, language) that the project holds. Up to a thousand
    keys are looked up by value; for more, the project's keys are read in one query (at most
    project_max_keywords rows): 50 lookups of 1,000 keys took 9 s, reading 11,000 keys 0.05 s."""
    if not keys:
        return {}
    query = select(
        SearchKeyword.normalized, SearchKeyword.country, SearchKeyword.language, SearchKeyword.id
    ).where(SearchKeyword.project_id == project_id)
    if len(keys) <= CHUNK:
        query = query.where(
            tuple_(SearchKeyword.normalized, SearchKeyword.country, SearchKeyword.language).in_(keys)
        )
        return {(n, c, lang): keyword_id for n, c, lang, keyword_id in session.execute(query)}
    wanted = set(keys)
    return {
        (n, c, lang): keyword_id
        for n, c, lang, keyword_id in session.execute(query)
        if (n, c, lang) in wanted
    }


def add_to_list(
    session: Session, keyword_list: SearchKeywordList, keyword_ids: list[uuid.UUID], user_id
) -> int:
    if not keyword_ids:
        return 0
    # One statement with the ids as one array, whatever their number.
    added = len(
        session.execute(
            sql_text(
                "INSERT INTO search_keyword_list_members"
                " (list_id, keyword_id, organization_id, project_id, added_by)"
                " SELECT CAST(:list_id AS uuid), k, CAST(:organization_id AS uuid),"
                " CAST(:project_id AS uuid), CAST(:added_by AS uuid)"
                " FROM unnest(CAST(:ids AS uuid[])) AS k"
                " ON CONFLICT DO NOTHING RETURNING keyword_id"
            ),
            {
                "list_id": keyword_list.id,
                "organization_id": keyword_list.organization_id,
                "project_id": keyword_list.project_id,
                "added_by": user_id,
                "ids": list(keyword_ids),
            },
        ).all()
    )
    if added:
        keyword_list.updated_at = now()
    return added


def add_keywords(session: Session, access: OrgAccess, project: SearchProject, body: KeywordsIn) -> dict:
    """Adds typed keywords, saves candidates of a discovery run with the run's own record of where each
    came from (a candidate the run did not produce is refused), or adds queries Search Console measured
    for the project's linked property (a query it has no row for is refused)."""
    keyword_list = get_list(session, project, body.list_id) if body.list_id else None
    invalid: list[dict] = []
    items: list[NewKeyword] = []
    if body.origin == "discovery":
        run = session.scalar(
            select(SearchRun).where(
                SearchRun.id == body.run_id,
                SearchRun.project_id == project.id,
                SearchRun.kind == "discovery",
                SearchRun.status == "completed",
            )
        )
        if run is None:
            raise not_found()
        language = run.params.get("language", project.language)
        country = run.params.get("country") or ""
        candidates = {c["normalized"]: c for c in run.summary.get("candidates", [])}
        for item in body.keywords:
            prepared = prepare(item.text, language)
            if isinstance(prepared, str):
                invalid.append({"text": item.text[:300], "reason": prepared})
                continue
            candidate = candidates.get(prepared.normalized)
            if candidate is None:
                invalid.append(
                    {"text": item.text[:300], "reason": "This is not a candidate of the discovery run."}
                )
                continue
            items.append(
                NewKeyword(
                    prepared,
                    country,
                    language,
                    candidate["origin"],
                    {
                        "via": "discovery",
                        "runId": str(run.id),
                        "method": candidate["method"],
                        "seed": candidate.get("seed"),
                        # Where it came from, not the figures seen then: those are read from the source.
                        **{
                            n: v
                            for n, v in candidate.get("provenance", {}).items()
                            if n not in ("impressions", "clicks")
                        },
                    },
                )
            )
    elif body.origin == "gsc":
        prop = linked_property(session, project)
        if prop is None:
            raise ApiError(409, "not_linked", "Link a Search Console property to the project first.")
        language = project.language
        country = project.country or ""
        for item in body.keywords:
            prepared = prepare(item.text, language)
            if isinstance(prepared, str):
                invalid.append({"text": item.text[:300], "reason": prepared})
                continue
            measured = session.scalar(
                select(SearchPerformanceRow.id)
                .where(
                    SearchPerformanceRow.property_id == prop.id,
                    SearchPerformanceRow.grouping == "query",
                    SearchPerformanceRow.query_normalized == prepared.normalized,
                )
                .limit(1)
            )
            if measured is None:
                invalid.append(
                    {
                        "text": item.text[:300],
                        "reason": "Search Console has not measured this query for the linked property.",
                    }
                )
                continue
            detail = {"via": "search_console", "propertyId": str(prop.id), "siteUrl": prop.site_url}
            items.append(NewKeyword(prepared, country, language, "gsc", detail))
    else:
        language = body.language or project.language
        country = body.country if body.country is not None else (project.country or "")
        for item in body.keywords:
            prepared = prepare(item.text, language)
            if isinstance(prepared, str):
                invalid.append({"text": item.text[:300], "reason": prepared})
                continue
            items.append(NewKeyword(prepared, country, language, "user", {"via": "typed"}))
    result = insert_keywords(session, project, items, access.principal.user.id)
    listed = 0
    if keyword_list is not None and result.ids:
        listed = add_to_list(session, keyword_list, list(result.ids.values()), access.principal.user.id)
    audit(
        session,
        access,
        "keywords.added",
        project_id=project.id,
        detail={
            "origin": body.origin,
            "runId": str(body.run_id) if body.run_id else None,
            "added": result.added,
            "existing": result.existing,
            "invalid": len(invalid),
            "listId": str(keyword_list.id) if keyword_list else None,
        },
    )
    session.commit()
    return {
        "added": result.added,
        "existing": result.existing,
        "invalid": invalid,
        "addedToList": listed,
        "keywordIds": [str(v) for v in result.ids.values()],
    }


def filter_conditions(session: Session, project: SearchProject, filters: KeywordFilter | None) -> list:
    if filters is None:
        return []
    k = SearchKeyword
    conditions = []
    if filters.q:
        needle = kt.normalize(filters.q)
        if needle:
            conditions.append(k.normalized.ilike(f"%{escape_like(needle)}%", escape="\\"))
    if filters.intent == "unclassified":
        conditions.append(k.intent.is_(None))
    elif filters.intent:
        conditions.append(k.intent == filters.intent)
    if filters.intent_method:
        conditions.append(k.intent_method == filters.intent_method)
    if filters.origin:
        conditions.append(k.origin == filters.origin)
    if filters.country == "none":
        conditions.append(k.country == "")
    elif filters.country:
        conditions.append(k.country == filters.country)
    if filters.min_words:
        conditions.append(k.word_count >= filters.min_words)
    if filters.max_words:
        conditions.append(k.word_count <= filters.max_words)
    if filters.segment:
        segment = segments.find(project, filters.segment)
        texts = select(k.normalized).where(k.project_id == project.id)
        conditions.append(segments.kept(k.normalized, segments.kept_table(session, texts, segment)))
    if filters.list_id:
        conditions.append(
            exists().where(
                SearchKeywordListMember.list_id == filters.list_id,
                SearchKeywordListMember.keyword_id == k.id,
                SearchKeywordListMember.project_id == project.id,
            )
        )
    if filters.cluster_id:
        conditions.append(
            exists().where(
                SearchClusterMember.cluster_id == filters.cluster_id,
                SearchClusterMember.keyword_id == k.id,
                SearchClusterMember.project_id == project.id,
            )
        )
    if filters.mapped is not None:
        mapped = exists().where(
            SearchPageMapping.keyword_id == k.id,
            SearchPageMapping.project_id == project.id,
            SearchPageMapping.removed_at.is_(None),
        )
        conditions.append(mapped if filters.mapped else ~mapped)
    if filters.has_metrics is not None:
        measured = exists().where(SearchMetricObservation.keyword_id == k.id)
        conditions.append(measured if filters.has_metrics else ~measured)
    if filters.clustered is not None or filters.topic_id:
        run = latest_run(session, project.id, "clustering")
        run_id = run.id if run else None
        if filters.clustered is not None:
            clustered = exists().where(
                SearchClusterMember.keyword_id == k.id, SearchClusterMember.run_id == run_id
            )
            conditions.append(clustered if filters.clustered else ~clustered)
        if filters.topic_id:
            topics = select(SearchTopic.id).where(
                SearchTopic.project_id == project.id,
                (SearchTopic.id == filters.topic_id) | (SearchTopic.parent_id == filters.topic_id),
            )
            conditions.append(
                exists().where(
                    SearchClusterMember.keyword_id == k.id,
                    SearchClusterMember.run_id == run_id,
                    SearchCluster.id == SearchClusterMember.cluster_id,
                    SearchCluster.topic_id.in_(topics),
                )
            )
    return conditions


SORTS = {
    "text": ((SearchKeyword.normalized, SearchKeyword.id), "asc"),
    "newest": ((SearchKeyword.created_at, SearchKeyword.id), "desc"),
    "oldest": ((SearchKeyword.created_at, SearchKeyword.id), "asc"),
    "words": ((SearchKeyword.word_count, SearchKeyword.normalized, SearchKeyword.id), "asc"),
}
# Orders by a figure: whether the largest comes first, unless the caller says otherwise. Imported values
# are the latest file's; Search Console's are those of the last 28 synced days.
FIGURE_SORTS = {
    "volume": True,
    "difficulty": False,  # the easiest first
    "cpc": True,
    "clicks": True,
    "impressions": True,
    "position": False,  # the highest in the results first
}
IMPORTED_SORTS = {"volume": "search_volume", "difficulty": "keyword_difficulty", "cpc": "cpc"}
# The order a list opens in when nobody chose one: the keywords something is known about come first.
AUTO_SORT = "auto"


def _cursor_values(columns, raw: list) -> list:
    values = []
    for column, value in zip(columns, raw, strict=True):
        if column is SearchKeyword.id:
            values.append(uuid.UUID(value))
        elif column is SearchKeyword.created_at:
            values.append(datetime.fromisoformat(value))
        else:
            values.append(value)
    return values


def _by_figure(
    session: Session,
    project: SearchProject,
    conditions: list,
    sort: str,
    descending: bool,
    cursor: str | None,
    limit: int,
) -> tuple[list[SearchKeyword], str | None]:
    """A page of keywords in the order of a figure. A range counts from its lower end, costs per click
    are ordered within their currency, and a keyword without the figure comes after those that have it:
    a missing value is never read as 0. The cursor is a position in one order, so it names that order."""
    offset = 0
    raw = decode_cursor(cursor, 3)
    if raw is not None:
        offset = raw[2]
        if raw[:2] != [sort, descending] or not isinstance(offset, int) or offset < 0:
            raise ApiError(422, "invalid_cursor", "The cursor belongs to a list in another order.")
    k = SearchKeyword
    query = select(k).where(*conditions)
    order = []
    if sort in IMPORTED_SORTS:
        o = SearchMetricObservation
        latest = (
            select(o.value_low, o.unit)
            .where(o.keyword_id == k.id, o.metric == IMPORTED_SORTS[sort])
            .order_by(o.collected_at.desc(), o.id.desc())
            .limit(1)
            .lateral("latest")
        )
        query = query.outerjoin(latest, true())
        figure = latest.c.value_low
        if sort == "cpc":
            order = [figure.is_(None), latest.c.unit.asc().nulls_last()]
    else:
        measured = query_sums(session, project, select(k.normalized).where(k.project_id == project.id))
        figure = None
        if measured is not None:
            query = query.outerjoin(measured, measured.c.query == k.normalized)
            figure = measured.c[sort]
    if figure is not None:
        order.append((figure.desc() if descending else figure.asc()).nulls_last())
    rows = session.scalars(query.order_by(*order, k.normalized, k.id).limit(limit + 1).offset(offset)).all()
    more = len(rows) > limit
    return list(rows[:limit]), encode_cursor([sort, descending, offset + limit]) if more else None


# The project's metrics with an imported value: looked up only in the files that stated the metric.
_METRICS_AVAILABLE = sql_text("""
SELECT m FROM unnest(CAST(:metrics AS text[])) m
WHERE EXISTS (
    SELECT 1 FROM search_imports i
    WHERE i.project_id = :project AND i.status = 'committed'
      AND jsonb_exists(i.result -> 'metricValues', m)
      AND EXISTS (SELECT 1 FROM search_metric_observations o WHERE o.import_id = i.id AND o.metric = m)
)
""")


def metrics_available(session: Session, project: SearchProject) -> list[str]:
    """The metrics at least one of the project's keywords has an imported value for."""
    found = set(session.scalars(_METRICS_AVAILABLE, {"metrics": list(METRICS), "project": project.id}))
    return [m for m in METRICS if m in found]


def _opening_sort(session: Session, project: SearchProject, available: list[str], cursor: str | None) -> str:
    """By clicks once Search Console has figures, else by the search volume the files state, else A to Z.
    Further pages go on in the order the first one began with: the cursor of an order by a figure names it."""
    if cursor is not None:
        try:
            named = decode_cursor(cursor, 3)[0]
        except ApiError:
            return "text"  # The cursor of a list from A to Z, or one that this order refuses.
        return named if isinstance(named, str) and named in FIGURE_SORTS else "text"
    if query_sums(session, project, select(SearchKeyword.normalized)) is not None:
        return "clicks"
    return "volume" if "search_volume" in available else "text"


def list_keywords(
    session: Session,
    project: SearchProject,
    filters: KeywordFilter,
    sort: str,
    cursor: str | None,
    limit: int,
    descending: bool | None = None,
) -> dict:
    available = metrics_available(session, project)
    if sort == AUTO_SORT:
        sort = _opening_sort(session, project, available, cursor)
    if sort not in SORTS and sort not in FIGURE_SORTS:
        orders = ", ".join([AUTO_SORT, *SORTS, *FIGURE_SORTS])
        raise ApiError(422, "invalid_request", f"Sort by one of: {orders}.")
    if descending is None:
        descending = FIGURE_SORTS[sort] if sort in FIGURE_SORTS else SORTS[sort][1] == "desc"
    conditions = [SearchKeyword.project_id == project.id, *filter_conditions(session, project, filters)]
    total = session.scalar(select(func.count()).select_from(SearchKeyword).where(*conditions)) or 0
    if sort in FIGURE_SORTS:
        rows, next_cursor = _by_figure(session, project, conditions, sort, descending, cursor, limit)
    else:
        rows, next_cursor = _by_column(session, conditions, sort, descending, cursor, limit)
    extras = keyword_extras(session, project, [k.id for k in rows])
    return {
        "items": [out_keyword(k) | extras.get(k.id, {}) for k in rows],
        "nextCursor": next_cursor,
        "total": total,
        "order": {"sort": sort, "desc": descending},
        # For the whole project, so a page without a value still says which figures exist.
        "metricsAvailable": available,
    }


def _by_column(
    session: Session, conditions: list, sort: str, descending: bool, cursor: str | None, limit: int
) -> tuple[list[SearchKeyword], str | None]:
    columns = SORTS[sort][0]
    query = select(SearchKeyword).where(*conditions)
    raw = decode_cursor(cursor, len(columns))
    if raw is not None:
        try:
            after = _cursor_values(columns, raw)
        except (TypeError, ValueError):
            raise ApiError(422, "invalid_cursor", "The cursor is not valid.") from None
        key = tuple_(*columns)
        query = query.where(key < tuple_(*after) if descending else key > tuple_(*after))
    order = [c.desc() if descending else c.asc() for c in columns]
    rows = session.scalars(query.order_by(*order).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = None
    if more and rows:
        last = rows[-1]
        next_cursor = encode_cursor([getattr(last, c.key) for c in columns])
    return list(rows), next_cursor


def out_keyword(k: SearchKeyword) -> dict:
    return {
        "id": str(k.id),
        "text": k.text,
        "normalized": k.normalized,
        "variantKey": k.variant_key,
        "country": k.country or None,
        "language": k.language,
        "wordCount": k.word_count,
        "charCount": k.char_count,
        "origin": k.origin,
        "originDetail": k.origin_detail,
        "intent": k.intent,
        "intentMethod": k.intent_method,
        "intentMargin": k.intent_margin,
        "createdAt": iso(k.created_at),
    }


def out_observation(o: SearchMetricObservation, file_name: str | None = None) -> dict:
    return {
        "metric": o.metric,
        "valueLow": number(o.value_low),
        "valueHigh": number(o.value_high),
        "valueText": o.value_text,
        "unit": o.unit,
        "source": "import",
        "sourceLabel": o.source_label,
        "importId": str(o.import_id),
        "fileName": file_name,
        "sourceRow": o.source_row,
        "observedOn": iso(o.observed_on),
        "collectedAt": iso(o.collected_at),
    }


def keyword_extras(session: Session, project: SearchProject, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    """For a page of keywords: the latest imported value of each metric (and how many other values
    there are), active page mappings, lists, the current cluster, and Search Console figures."""
    if not ids:
        return {}
    from app.search.performance import gsc_entry, keyword_gsc_totals

    extras: dict[uuid.UUID, dict] = {i: {"metrics": {}, "pages": 0, "lists": 0, "cluster": None} for i in ids}
    observations = session.execute(
        select(SearchMetricObservation, SearchImport.file_name)
        .join(SearchImport, SearchImport.id == SearchMetricObservation.import_id)
        .where(SearchMetricObservation.keyword_id.in_(ids))
        .order_by(SearchMetricObservation.collected_at.desc(), SearchMetricObservation.id.desc())
    ).all()
    for observation, file_name in observations:
        metrics = extras[observation.keyword_id]["metrics"]
        if observation.metric in metrics:
            metrics[observation.metric]["otherValues"] += 1
        else:
            metrics[observation.metric] = out_observation(observation, file_name) | {"otherValues": 0}
    for keyword_id, pages in session.execute(
        select(SearchPageMapping.keyword_id, func.count())
        .where(SearchPageMapping.keyword_id.in_(ids), SearchPageMapping.removed_at.is_(None))
        .group_by(SearchPageMapping.keyword_id)
    ):
        extras[keyword_id]["pages"] = pages
    for keyword_id, lists in session.execute(
        select(SearchKeywordListMember.keyword_id, func.count())
        .where(SearchKeywordListMember.keyword_id.in_(ids))
        .group_by(SearchKeywordListMember.keyword_id)
    ):
        extras[keyword_id]["lists"] = lists
    run = latest_run(session, project.id, "clustering")
    if run is not None:
        for keyword_id, cluster_id, name in session.execute(
            select(SearchClusterMember.keyword_id, SearchCluster.id, SearchCluster.name)
            .join(SearchCluster, SearchCluster.id == SearchClusterMember.cluster_id)
            .where(SearchClusterMember.run_id == run.id, SearchClusterMember.keyword_id.in_(ids))
        ):
            extras[keyword_id]["cluster"] = {"id": str(cluster_id), "name": name}
    normalized = dict(
        session.execute(
            select(SearchKeyword.id, SearchKeyword.normalized).where(SearchKeyword.id.in_(ids))
        ).all()
    )
    gsc = keyword_gsc_totals(session, project, list(normalized.values()))
    for keyword_id, text in normalized.items():
        extras[keyword_id]["searchConsole"] = gsc_entry(gsc, text)
    return extras


def _user_names(session: Session, ids: set) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(session.execute(select(User.id, User.display_name).where(User.id.in_(ids))).all())


def keyword_detail(session: Session, project: SearchProject, keyword: SearchKeyword) -> dict:
    from app.search.intent import explain
    from app.search.performance import keyword_performance

    observations = session.execute(
        select(SearchMetricObservation, SearchImport.file_name)
        .join(SearchImport, SearchImport.id == SearchMetricObservation.import_id)
        .where(SearchMetricObservation.keyword_id == keyword.id)
        .order_by(SearchMetricObservation.metric, SearchMetricObservation.collected_at.desc())
    ).all()
    lists = session.execute(
        select(SearchKeywordList.id, SearchKeywordList.name)
        .join(SearchKeywordListMember, SearchKeywordListMember.list_id == SearchKeywordList.id)
        .where(SearchKeywordListMember.keyword_id == keyword.id)
        .order_by(SearchKeywordList.name)
    ).all()
    cluster = None
    run = latest_run(session, project.id, "clustering")
    if run is not None:
        found = session.execute(
            select(SearchCluster, SearchClusterMember)
            .join(SearchClusterMember, SearchClusterMember.cluster_id == SearchCluster.id)
            .where(SearchClusterMember.run_id == run.id, SearchClusterMember.keyword_id == keyword.id)
        ).first()
        if found is not None:
            c, member = found
            lead = session.get(SearchKeyword, c.lead_keyword_id) if c.lead_keyword_id else None
            topic = session.get(SearchTopic, c.topic_id) if c.topic_id else None
            cluster = {
                "id": str(c.id),
                "name": c.name,
                "runId": str(run.id),
                "size": c.size,
                "similarityToLead": member.similarity,
                "assigned": member.assigned,
                "lead": {"id": str(lead.id), "text": lead.text} if lead else None,
                "topic": {"id": str(topic.id), "name": topic.name} if topic else None,
            }
    mappings = session.scalars(
        select(SearchPageMapping)
        .where(SearchPageMapping.keyword_id == keyword.id)
        .order_by(SearchPageMapping.created_at.desc())
    ).all()
    variants = session.scalars(
        select(SearchKeyword)
        .where(
            SearchKeyword.project_id == project.id,
            SearchKeyword.variant_key == keyword.variant_key,
            SearchKeyword.id != keyword.id,
        )
        .order_by(SearchKeyword.normalized)
        .limit(50)
    ).all()
    history = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == project.organization_id,
            AuditEvent.target_type == "search_keyword",
            AuditEvent.target_id == str(keyword.id),
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(50)
    ).all()
    names = _user_names(
        session, {keyword.intent_set_by, keyword.created_by, *(e.actor_user_id for e in history)}
    )
    return {
        "keyword": out_keyword(keyword),
        "createdBy": names.get(keyword.created_by),
        "intent": explain(keyword, names.get(keyword.intent_set_by)),
        "metrics": [out_observation(o, f) for o, f in observations],
        "lists": [{"id": str(i), "name": n} for i, n in lists],
        "cluster": cluster,
        "mappings": [
            {
                "id": str(m.id),
                "url": m.url,
                "role": m.role,
                "note": m.note,
                "createdAt": iso(m.created_at),
                "removedAt": iso(m.removed_at),
                "removalReason": m.removal_reason,
                "active": m.removed_at is None,
            }
            for m in mappings
        ],
        "performance": keyword_performance(session, project, keyword),
        "segments": segments.keyword_segments(project, keyword.normalized),
        "variants": [{"id": str(v.id), "text": v.text, "country": v.country or None} for v in variants],
        "similar": similar_keywords(session, project, keyword),
        "history": [
            {
                "action": e.action,
                "at": iso(e.created_at),
                "by": names.get(e.actor_user_id),
                "detail": e.detail,
            }
            for e in history
        ],
    }


def similar_keywords(
    session: Session, project: SearchProject, keyword: SearchKeyword, limit: int = 10
) -> list:
    """Keywords of the project sharing a word with this one, ranked by cosine similarity of their word
    and character features. Explained by the similarity value; no keyword set weighting is used."""
    words = sorted(kt.content_tokens(keyword.normalized, keyword.language), key=len, reverse=True)[:3]
    if not words:
        return []
    candidates: dict[uuid.UUID, str] = {}
    for word in words:
        for keyword_id, text in session.execute(
            select(SearchKeyword.id, SearchKeyword.normalized)
            .where(
                SearchKeyword.project_id == project.id,
                SearchKeyword.id != keyword.id,
                SearchKeyword.normalized.ilike(f"%{escape_like(word)}%", escape="\\"),
            )
            .limit(400)
        ):
            candidates[keyword_id] = text
    scored = []
    for keyword_id, text in candidates.items():
        value = kt.pair_similarity(keyword.normalized, text, keyword.language)
        if value >= 0.3:
            scored.append((value, text, keyword_id))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [{"id": str(i), "text": t, "similarity": v} for v, t, i in scored[:limit]]


def duplicates(session: Session, project: SearchProject, cursor: str | None, limit: int) -> dict:
    """Groups of keywords that differ only in word order, simple plurals or stopwords."""
    query = (
        select(SearchKeyword.variant_key, func.count())
        .where(SearchKeyword.project_id == project.id)
        .group_by(SearchKeyword.variant_key)
        .having(func.count() > 1)
    )
    raw = decode_cursor(cursor, 1)
    if raw is not None:
        query = query.having(SearchKeyword.variant_key > str(raw[0]))
    groups = session.execute(query.order_by(SearchKeyword.variant_key).limit(limit + 1)).all()
    more = len(groups) > limit
    groups = groups[:limit]
    total = session.scalar(
        select(func.count()).select_from(
            select(SearchKeyword.variant_key)
            .where(SearchKeyword.project_id == project.id)
            .group_by(SearchKeyword.variant_key)
            .having(func.count() > 1)
            .subquery()
        )
    )
    members: dict[str, list] = defaultdict(list)
    if groups:
        for k in session.scalars(
            select(SearchKeyword)
            .where(
                SearchKeyword.project_id == project.id, SearchKeyword.variant_key.in_([g[0] for g in groups])
            )
            .order_by(SearchKeyword.normalized)
        ):
            members[k.variant_key].append(out_keyword(k))
    return {
        "items": [{"variantKey": key, "count": count, "keywords": members[key]} for key, count in groups],
        "nextCursor": encode_cursor([groups[-1][0]]) if more and groups else None,
        "total": total or 0,
    }


def selected_ids(session: Session, project: SearchProject, body: BulkIn) -> list[uuid.UUID]:
    conditions = [SearchKeyword.project_id == project.id]
    if body.keyword_ids is not None:
        conditions.append(SearchKeyword.id.in_(body.keyword_ids))
    else:
        conditions.extend(filter_conditions(session, project, body.filter))
    return list(session.scalars(select(SearchKeyword.id).where(*conditions)))


def delete_keywords(session: Session, project: SearchProject, ids: list[uuid.UUID]) -> int:
    """Deletes keywords with their imported values, list places, cluster places and page mappings.
    Clusters they led keep their members, without a lead, and their sizes are counted again."""
    deleted = 0
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start : start + CHUNK]
        affected = set(
            session.scalars(
                select(SearchClusterMember.cluster_id).where(SearchClusterMember.keyword_id.in_(chunk))
            )
        )
        session.execute(
            update(SearchCluster)
            .where(SearchCluster.project_id == project.id, SearchCluster.lead_keyword_id.in_(chunk))
            .values(lead_keyword_id=None)
        )
        result = session.execute(
            SearchKeyword.__table__.delete().where(
                SearchKeyword.project_id == project.id, SearchKeyword.id.in_(chunk)
            )
        )
        deleted += result.rowcount or 0
        if affected:
            recount_clusters(session, affected)
    return deleted


def recount_clusters(session: Session, cluster_ids) -> None:
    counted = (
        select(func.count())
        .where(SearchClusterMember.cluster_id == SearchCluster.id)
        .correlate(SearchCluster)
        .scalar_subquery()
    )
    session.execute(update(SearchCluster).where(SearchCluster.id.in_(list(cluster_ids))).values(size=counted))


def bulk(session: Session, access: OrgAccess, project: SearchProject, body: BulkIn) -> dict:
    from app.search import intent as intents

    ids = selected_ids(session, project, body)
    limit = get_search_settings().project_max_keywords
    if len(ids) > limit:
        raise ApiError(422, "too_many", f"A bulk action can change at most {limit:,} keywords.")
    user_id = access.principal.user.id
    changed = 0
    if body.action == "delete":
        changed = delete_keywords(session, project, ids)
    elif body.action == "add_to_list":
        changed = add_to_list(session, get_list(session, project, body.list_id), ids, user_id)
    elif body.action == "remove_from_list":
        keyword_list = get_list(session, project, body.list_id)
        for start in range(0, len(ids), CHUNK):
            result = session.execute(
                SearchKeywordListMember.__table__.delete().where(
                    SearchKeywordListMember.list_id == keyword_list.id,
                    SearchKeywordListMember.keyword_id.in_(ids[start : start + CHUNK]),
                )
            )
            changed += result.rowcount or 0
        if changed:
            keyword_list.updated_at = now()
    elif body.action == "set_intent":
        changed = intents.set_manual(session, project, ids, body.intent, body.note, user_id)
    elif body.action == "clear_manual_intent":
        changed = intents.clear_manual(session, project, ids)
    elif body.action == "classify_intent":
        changed = intents.classify_ids(session, project, ids, include_manual=False)
    audit(
        session,
        access,
        f"keywords.bulk.{body.action}",
        project_id=project.id,
        detail={
            "selected": len(ids),
            "changed": changed,
            "by": "filter" if body.filter is not None else "ids",
            "listId": str(body.list_id) if body.list_id else None,
            "intent": body.intent,
        },
    )
    session.commit()
    return {"selected": len(ids), "changed": changed}


def delete_keyword(
    session: Session, access: OrgAccess, project: SearchProject, keyword: SearchKeyword
) -> None:
    text = keyword.text
    delete_keywords(session, project, [keyword.id])
    audit(
        session,
        access,
        "keyword.deleted",
        project_id=project.id,
        target_type="search_keyword",
        target_id=keyword.id,
        detail={"text": text},
    )
    session.commit()


# Keyword lists -----------------------------------------------------------------------------------


def out_list(keyword_list: SearchKeywordList, count: int) -> dict:
    return {
        "id": str(keyword_list.id),
        "name": keyword_list.name,
        "description": keyword_list.description,
        "keywordCount": count,
        "createdAt": iso(keyword_list.created_at),
        "updatedAt": iso(keyword_list.updated_at),
    }


def list_counts(session: Session, list_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not list_ids:
        return {}
    return dict(
        session.execute(
            select(SearchKeywordListMember.list_id, func.count())
            .where(SearchKeywordListMember.list_id.in_(list_ids))
            .group_by(SearchKeywordListMember.list_id)
        ).all()
    )


def list_lists(session: Session, project: SearchProject, q: str | None = None) -> list[dict]:
    query = select(SearchKeywordList).where(SearchKeywordList.project_id == project.id)
    if q:
        query = query.where(SearchKeywordList.name.ilike(f"%{escape_like(q.strip())}%", escape="\\"))
    lists = session.scalars(query.order_by(func.lower(SearchKeywordList.name))).all()
    counts = list_counts(session, [kl.id for kl in lists])
    return [out_list(kl, counts.get(kl.id, 0)) for kl in lists]


def _name_taken(
    session: Session, project: SearchProject, name: str, other_than: uuid.UUID | None = None
) -> bool:
    query = select(SearchKeywordList.id).where(
        SearchKeywordList.project_id == project.id, func.lower(SearchKeywordList.name) == name.lower()
    )
    if other_than is not None:
        query = query.where(SearchKeywordList.id != other_than)
    return session.scalar(query) is not None


def create_list(session: Session, access: OrgAccess, project: SearchProject, body: ListIn) -> dict:
    if _name_taken(session, project, body.name):
        raise ApiError(409, "name_taken", "This project already has a list with that name.")
    keyword_list = SearchKeywordList(
        organization_id=project.organization_id,
        project_id=project.id,
        name=body.name,
        description=body.description,
        created_by=access.principal.user.id,
    )
    session.add(keyword_list)
    session.flush()
    audit(
        session,
        access,
        "list.created",
        project_id=project.id,
        target_type="search_list",
        target_id=keyword_list.id,
        detail={"name": keyword_list.name},
    )
    session.commit()
    return out_list(keyword_list, 0)


def update_list(
    session: Session,
    access: OrgAccess,
    project: SearchProject,
    keyword_list: SearchKeywordList,
    body: ListUpdate,
) -> dict:
    before = keyword_list.name
    if body.name is not None and body.name != keyword_list.name:
        if _name_taken(session, project, body.name, keyword_list.id):
            raise ApiError(409, "name_taken", "This project already has a list with that name.")
        keyword_list.name = body.name
    if "description" in body.model_fields_set:
        keyword_list.description = body.description
    keyword_list.updated_at = now()
    audit(
        session,
        access,
        "list.updated",
        project_id=project.id,
        target_type="search_list",
        target_id=keyword_list.id,
        detail={"name": keyword_list.name, "previousName": before if before != keyword_list.name else None},
    )
    session.commit()
    return out_list(keyword_list, list_counts(session, [keyword_list.id]).get(keyword_list.id, 0))


def delete_list(
    session: Session, access: OrgAccess, project: SearchProject, keyword_list: SearchKeywordList, confirm: str
) -> None:
    """Deletes a list and its memberships. The keywords themselves stay in the project."""
    if confirm.strip() != keyword_list.name:
        raise ApiError(422, "confirmation_mismatch", "Type the list's name exactly to delete it.")
    count = list_counts(session, [keyword_list.id]).get(keyword_list.id, 0)
    audit(
        session,
        access,
        "list.deleted",
        project_id=project.id,
        target_type="search_list",
        target_id=keyword_list.id,
        detail={"name": keyword_list.name, "keywords": count},
    )
    session.delete(keyword_list)
    session.commit()


def list_detail(session: Session, project: SearchProject, keyword_list: SearchKeywordList) -> dict:
    count = list_counts(session, [keyword_list.id]).get(keyword_list.id, 0)
    intents = {
        (value or "unclassified"): n
        for value, n in session.execute(
            select(SearchKeyword.intent, func.count())
            .join(SearchKeywordListMember, SearchKeywordListMember.keyword_id == SearchKeyword.id)
            .where(SearchKeywordListMember.list_id == keyword_list.id)
            .group_by(SearchKeyword.intent)
        )
    }
    history = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.organization_id == project.organization_id,
            AuditEvent.target_type == "search_list",
            AuditEvent.target_id == str(keyword_list.id),
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(30)
    ).all()
    names = _user_names(session, {e.actor_user_id for e in history} | {keyword_list.created_by})
    return out_list(keyword_list, count) | {
        "createdBy": names.get(keyword_list.created_by),
        "intents": intents,
        "history": [
            {
                "action": e.action,
                "at": iso(e.created_at),
                "by": names.get(e.actor_user_id),
                "detail": e.detail,
            }
            for e in history
        ],
    }
