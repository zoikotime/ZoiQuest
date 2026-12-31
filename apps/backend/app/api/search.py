"""Search Intelligence routes, under /v1/orgs/{org_id}/search.

Every route checks membership of the organization in the address; another organization's records
answer "not found". Members do research work; admins also delete projects and manage Search Console.
The console's proxy forwards GET, POST (JSON, at most 64 KB) and DELETE without a body, so updates
are POSTs and deletions that ask for a typed confirmation are POSTs to .../delete. Files are uploaded
through the console's own upload route, which streams them to the upload route here.
"""

import uuid
from datetime import date
from typing import Literal
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess, Principal, get_principal, org_access
from app.core.errors import ApiError
from app.db.session import get_session
from app.search import (
    clustering,
    comparison,
    discovery,
    gsc,
    imports,
    intent,
    jobs,
    keywords,
    mapping,
    opportunities,
    performance,
    performance_summary,
    period_comparison,
    projects,
    reports,
    segments,
    topics,
)
from app.search.common import get_project
from app.search.schemas import (
    BulkIn,
    ClassifyIn,
    ClusterCreate,
    ClusterMembersIn,
    ClusterMerge,
    ClusterRunIn,
    ClusterUpdate,
    ConfirmName,
    DiscoverIn,
    GscAutoSyncIn,
    GscCallbackIn,
    GscConnectIn,
    GscDeleteIn,
    GscSelectIn,
    GscSyncIn,
    ImportCommit,
    IntentIn,
    KeywordFilter,
    KeywordsIn,
    ListIn,
    ListUpdate,
    MappingIn,
    MappingUpdate,
    OpportunityStatusIn,
    ProjectIn,
    ProjectUpdate,
    SegmentIn,
    SegmentUpdate,
    TopicClustersIn,
    TopicIn,
    TopicUpdate,
)
from app.search.settings import get_search_settings

router = APIRouter(prefix="/v1/orgs/{org_id}/search", tags=["search"])
callback_router = APIRouter(prefix="/v1/search", tags=["search"])

FILE_NAME_HEADER = "X-ZoiQuest-File-Name"


def _access(
    org_id: uuid.UUID, principal: Principal = Depends(get_principal), session: Session = Depends(get_session)
) -> OrgAccess:
    return org_access(session, principal, org_id)


def keyword_filter(
    q: str | None = Query(default=None, max_length=300),
    intent_: str | None = Query(default=None, alias="intent"),
    intent_method: str | None = Query(default=None, alias="intentMethod"),
    origin: str | None = None,
    list_id: uuid.UUID | None = Query(default=None, alias="listId"),
    cluster_id: uuid.UUID | None = Query(default=None, alias="clusterId"),
    topic_id: uuid.UUID | None = Query(default=None, alias="topicId"),
    mapped: bool | None = None,
    clustered: bool | None = None,
    has_metrics: bool | None = Query(default=None, alias="hasMetrics"),
    country: str | None = None,
    min_words: int | None = Query(default=None, alias="minWords"),
    max_words: int | None = Query(default=None, alias="maxWords"),
    segment: str | None = Query(default=None, max_length=20),
) -> KeywordFilter:
    try:
        return KeywordFilter(
            q=q,
            intent=intent_,
            intent_method=intent_method,
            origin=origin,
            list_id=list_id,
            cluster_id=cluster_id,
            topic_id=topic_id,
            mapped=mapped,
            clustered=clustered,
            has_metrics=has_metrics,
            country=country,
            min_words=min_words,
            max_words=max_words,
            segment=segment,
        )
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors())
        raise ApiError(422, "invalid_request", f"The filter is not valid. {problems}") from None


# Settings and projects ---------------------------------------------------------------------------


@router.get("/settings")
def settings_overview(access: OrgAccess = Depends(_access)) -> dict:
    s = get_search_settings()
    return {
        "isAdmin": access.is_admin,
        "imports": {
            "maxBytes": s.upload_max_bytes,
            "maxRows": s.import_max_rows,
            "maxColumns": s.import_max_columns,
            "stagedHours": s.import_staged_hours,
            "inlineMaxRows": s.import_inline_max_rows,
            "xlsxMaxCells": s.xlsx_max_cells,
            "formats": ["csv", "xlsx"],
            "fields": imports.field_guide(),
        },
        "keywords": {"perProject": s.project_max_keywords, "perRequest": 1000},
        "discovery": {"maxCandidates": s.discovery_max_candidates, "methods": list(discovery.METHOD_ORDER)},
        "intent": {
            "ruleset": intent.RULESET,
            "algorithm": intent.ALGORITHM,
            "languages": list(intent.SUPPORTED_LANGUAGES),
            "ambiguousBelow": intent.AMBIGUOUS_BELOW,
        },
        "clustering": {
            "algorithm": clustering.ALGORITHM,
            "maxKeywords": s.cluster_max_keywords,
            "inlineMax": clustering.INLINE_MAX,
            "defaultThreshold": s.cluster_default_threshold,
            "thresholdRange": [0.2, 0.9],
            "runsKept": s.cluster_runs_kept,
        },
        "exports": {"maxRows": s.export_max_rows, "kinds": list(reports.EXPORTS)},
        "searchConsole": {"configured": s.gsc_configured, "scope": gsc.GSC_SCOPE},
    }


@router.get("/projects")
def list_projects(access: OrgAccess = Depends(_access), session: Session = Depends(get_session)) -> dict:
    return {"items": projects.list_projects(session, access)}


@router.post("/projects", status_code=201)
def create_project(
    body: ProjectIn, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return projects.create_project(session, access, body)


@router.get("/projects/{project_id}")
def project_detail(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return projects.project_detail(session, access, project_id)


@router.post("/projects/{project_id}")
def update_project(
    project_id: uuid.UUID,
    body: ProjectUpdate,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return projects.update_project(session, access, get_project(session, access, project_id), body)


@router.post("/projects/{project_id}/delete", status_code=204)
def delete_project(
    project_id: uuid.UUID,
    body: ConfirmName,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    projects.delete_project(session, access, get_project(session, access, project_id), body.confirm_name)
    return Response(status_code=204)


@router.get("/projects/{project_id}/overview")
def project_overview(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return projects.overview(session, access, get_project(session, access, project_id))


@router.get("/projects/{project_id}/overview/performance")
def project_performance_summary(
    project_id: uuid.UUID,
    source: Literal["gsc", "import"] | None = None,
    import_id: uuid.UUID | None = Query(default=None, alias="importId"),
    days: int | None = Query(default=None, ge=1, le=1000, description="The source's last so many days."),
    start: date | None = None,
    end: date | None = None,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """The latest period with figures and the one before it: totals, the days' trend, the largest
    queries, and which gained and lost. A source, a file or a period can be chosen instead. The files
    with figures and the state of the Search Console connection come with it, also without figures.
    Read apart from the overview, which does not wait for it."""
    project = get_project(session, access, project_id)
    ask = performance_summary.Ask(source, import_id if source != "gsc" else None, days, start, end)
    return performance_summary.summary(session, project, ask) | {
        "imports": performance.imports_with_performance(session, project),
        "health": gsc.health(session, access.organization.id, project),
    }


# Segments --------------------------------------------------------------------------------------

SegmentPath = Path(pattern=r"^s[0-9a-f]{12}$", description="A named segment's id.")
SegmentQuery = Query(
    default=None,
    pattern=r"^(brand|non_brand|s[0-9a-f]{12})$",
    description="Only the queries of one segment: brand, non_brand or a named segment's id.",
)


@router.get("/projects/{project_id}/segments")
def list_segments(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    """Brand and non-brand (from the brand terms) and the named segments, with how many of the
    project's keywords each holds, the matching rules and the limits."""
    return segments.list_segments(session, get_project(session, access, project_id))


@router.post("/projects/{project_id}/segments", status_code=201)
def create_segment(
    project_id: uuid.UUID,
    body: SegmentIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return segments.create_segment(session, access, get_project(session, access, project_id), body)


@router.post("/projects/{project_id}/segments/{segment_id}")
def update_segment(
    project_id: uuid.UUID,
    body: SegmentUpdate,
    segment_id: str = SegmentPath,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return segments.update_segment(session, access, project, segment_id, body)


@router.delete("/projects/{project_id}/segments/{segment_id}", status_code=204)
def delete_segment(
    project_id: uuid.UUID,
    segment_id: str = SegmentPath,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    segments.delete_segment(session, access, get_project(session, access, project_id), segment_id)
    return Response(status_code=204)


# Keywords --------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/keywords")
def list_keywords(
    project_id: uuid.UUID,
    filters: KeywordFilter = Depends(keyword_filter),
    sort: str = Query(default="text", description="`auto` puts the keywords something is known about first."),
    desc: bool | None = Query(default=None, description="Largest or latest first; each order has its own."),
    cursor: str | None = Query(default=None, max_length=2000),
    limit: int = Query(default=50, ge=1, le=200),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return keywords.list_keywords(session, project, filters, sort, cursor, limit, desc)


@router.post("/projects/{project_id}/keywords", status_code=201)
def add_keywords(
    project_id: uuid.UUID,
    body: KeywordsIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return keywords.add_keywords(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/keywords/duplicates")
def duplicate_keywords(
    project_id: uuid.UUID,
    cursor: str | None = Query(default=None, max_length=2000),
    limit: int = Query(default=50, ge=1, le=200),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return keywords.duplicates(session, get_project(session, access, project_id), cursor, limit)


@router.post("/projects/{project_id}/keywords/bulk")
def bulk_keywords(
    project_id: uuid.UUID,
    body: BulkIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return keywords.bulk(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/keywords/{keyword_id}")
def keyword_detail(
    project_id: uuid.UUID,
    keyword_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return keywords.keyword_detail(session, project, keywords.get_keyword(session, project, keyword_id))


@router.delete("/projects/{project_id}/keywords/{keyword_id}", status_code=204)
def delete_keyword(
    project_id: uuid.UUID,
    keyword_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    project = get_project(session, access, project_id)
    keywords.delete_keyword(session, access, project, keywords.get_keyword(session, project, keyword_id))
    return Response(status_code=204)


@router.post("/projects/{project_id}/keywords/{keyword_id}/intent")
def correct_intent(
    project_id: uuid.UUID,
    keyword_id: uuid.UUID,
    body: IntentIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    keyword = keywords.get_keyword(session, project, keyword_id)
    intent.correct(session, access, project, keyword, body.intent, body.note)
    return keywords.keyword_detail(session, project, keyword)


@router.delete("/projects/{project_id}/keywords/{keyword_id}/intent")
def reset_intent(
    project_id: uuid.UUID,
    keyword_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    keyword = keywords.get_keyword(session, project, keyword_id)
    intent.reset(session, access, project, keyword)
    return keywords.keyword_detail(session, project, keyword)


# Lists -----------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/lists")
def list_lists(
    project_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=120),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return {"items": keywords.list_lists(session, get_project(session, access, project_id), q)}


@router.post("/projects/{project_id}/lists", status_code=201)
def create_list(
    project_id: uuid.UUID,
    body: ListIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return keywords.create_list(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/lists/{list_id}")
def list_detail(
    project_id: uuid.UUID,
    list_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return keywords.list_detail(session, project, keywords.get_list(session, project, list_id))


@router.post("/projects/{project_id}/lists/{list_id}")
def update_list(
    project_id: uuid.UUID,
    list_id: uuid.UUID,
    body: ListUpdate,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return keywords.update_list(session, access, project, keywords.get_list(session, project, list_id), body)


@router.post("/projects/{project_id}/lists/{list_id}/delete", status_code=204)
def delete_list(
    project_id: uuid.UUID,
    list_id: uuid.UUID,
    body: ConfirmName,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    project = get_project(session, access, project_id)
    keywords.delete_list(
        session, access, project, keywords.get_list(session, project, list_id), body.confirm_name
    )
    return Response(status_code=204)


# Discovery -------------------------------------------------------------------------------------


@router.post("/projects/{project_id}/discoveries", status_code=201)
def discover(
    project_id: uuid.UUID,
    body: DiscoverIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return discovery.discover(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/discoveries")
def list_discoveries(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return {"items": discovery.list_discoveries(session, get_project(session, access, project_id))}


@router.get("/projects/{project_id}/discoveries/{run_id}")
def get_discovery(
    project_id: uuid.UUID,
    run_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return discovery.get_discovery(session, get_project(session, access, project_id), run_id)


# Imports ---------------------------------------------------------------------------------------


@router.get("/import-template")
def import_template(
    format: Literal["csv", "xlsx"] = "csv",  # noqa: A002 - the query parameter's public name
    kind: Literal["keywords", "performance"] | None = None,
    access: OrgAccess = Depends(_access),
) -> Response:
    """An empty file with the column names ZoiQuest reads: for keywords and their figures, for search
    performance, or (without a kind) for both."""
    data, media = imports.template(format, kind)
    name = f"zoiquest-{kind or 'keyword-import'}-template.{format}"
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/projects/{project_id}/imports")
def list_imports(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return {"items": imports.list_imports(session, get_project(session, access, project_id))}


def _stage(session: Session, access: OrgAccess, project_id: uuid.UUID, file_name: str, data: bytes) -> dict:
    return imports.stage(session, access, get_project(session, access, project_id), file_name, data)


@router.post("/projects/{project_id}/imports", status_code=201)
async def upload_import(
    project_id: uuid.UUID,
    request: Request,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """The file's bytes as application/octet-stream, its name in X-ZoiQuest-File-Name (URL-encoded).
    The body is read in pieces and refused as soon as it passes the size limit. A large workbook is
    answered with the status "reading": the Search worker reads it."""
    limit = get_search_settings().upload_max_bytes
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/octet-stream":
        raise ApiError(415, "unsupported_media_type", "Send the file as application/octet-stream.")
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise ApiError(413, "file_too_large", f"The file is larger than {limit // (1024 * 1024)} MB.")
    name = unquote(request.headers.get(FILE_NAME_HEADER, ""))[:300]
    if not name.strip():
        raise ApiError(422, "file_name_required", f"Send the file's name in the {FILE_NAME_HEADER} header.")
    await run_in_threadpool(session.commit)  # no database connection is held while the file arrives
    data = bytearray()
    async for piece in request.stream():
        data.extend(piece)
        if len(data) > limit:
            raise ApiError(413, "file_too_large", f"The file is larger than {limit // (1024 * 1024)} MB.")
    if not data:
        raise ApiError(422, "empty_file", "The file is empty.")
    return await run_in_threadpool(_stage, session, access, project_id, name, bytes(data))


@router.get("/projects/{project_id}/imports/{import_id}")
def import_detail(
    project_id: uuid.UUID,
    import_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return imports.import_detail(session, imports.get_import(session, project, import_id))


@router.post("/projects/{project_id}/imports/{import_id}/validate")
def validate_import(
    project_id: uuid.UUID,
    import_id: uuid.UUID,
    body: ImportCommit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return imports.validate(session, access, project, imports.get_import(session, project, import_id), body)


@router.post("/projects/{project_id}/imports/{import_id}/commit")
def commit_import(
    project_id: uuid.UUID,
    import_id: uuid.UUID,
    body: ImportCommit,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return imports.commit(session, access, project, imports.get_import(session, project, import_id), body)


@router.post("/projects/{project_id}/imports/{import_id}/cancel")
def cancel_import(
    project_id: uuid.UUID,
    import_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return imports.cancel(session, access, project, imports.get_import(session, project, import_id))


# Comparing two imported files ------------------------------------------------------------------

Metric = Literal["search_volume", "keyword_difficulty", "cpc", "competition", "intent_label"]
Change = Literal["added", "removed", "increased", "decreased", "unchanged", "changed", "not_comparable"]


@router.get("/projects/{project_id}/comparisons")
def compare_imports(
    project_id: uuid.UUID,
    base: uuid.UUID,
    target: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """What changed between two committed imports: counts per metric, keywords in each file, and why
    some values cannot be compared."""
    return comparison.summary(session, get_project(session, access, project_id), base, target)


@router.get("/projects/{project_id}/comparisons/rows")
def compare_import_rows(
    project_id: uuid.UUID,
    base: uuid.UUID,
    target: uuid.UUID,
    metric: Metric | None = None,
    change: Change | None = None,
    q: str | None = Query(default=None, max_length=300),
    sort: Literal["keyword", "change"] = "keyword",
    cursor: str | None = Query(default=None, max_length=2000),
    limit: int = Query(default=50, ge=1, le=200),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return comparison.rows(
        session,
        get_project(session, access, project_id),
        base,
        target,
        metric=metric,
        change=change,
        q=q,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )


# Intent ----------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/intent")
def intent_overview(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return intent.overview(session, get_project(session, access, project_id))


@router.post("/projects/{project_id}/intent/classify")
def classify_intent(
    project_id: uuid.UUID,
    body: ClassifyIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return intent.run(session, access, get_project(session, access, project_id), body.scope)


# Clusters --------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/clustering/runs")
def clustering_runs(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    project = get_project(session, access, project_id)
    return {"items": clustering.runs(session, project), "active": clustering.out_active(session, project)}


@router.post("/projects/{project_id}/clustering/runs", status_code=201)
def run_clustering(
    project_id: uuid.UUID,
    body: ClusterRunIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return clustering.request(session, access, get_project(session, access, project_id), body.threshold)


@router.get("/projects/{project_id}/clusters")
def list_clusters(
    project_id: uuid.UUID,
    run_id: uuid.UUID | None = Query(default=None, alias="runId"),
    q: str | None = Query(default=None, max_length=300),
    topic_id: uuid.UUID | None = Query(default=None, alias="topicId"),
    unmapped_only: bool = Query(default=False, alias="unmappedOnly"),
    sort: Literal["size", "name", "unmapped"] = "size",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return clustering.list_clusters(
        session,
        get_project(session, access, project_id),
        run_id=run_id,
        q=q,
        topic_id=topic_id,
        unmapped_only=unmapped_only,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@router.post("/projects/{project_id}/clusters", status_code=201)
def create_cluster(
    project_id: uuid.UUID,
    body: ClusterCreate,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return clustering.create_cluster(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/clusters/{cluster_id}")
def cluster_detail(
    project_id: uuid.UUID,
    cluster_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return clustering.cluster_detail(session, project, clustering.get_cluster(session, project, cluster_id))


@router.post("/projects/{project_id}/clusters/{cluster_id}")
def update_cluster(
    project_id: uuid.UUID,
    cluster_id: uuid.UUID,
    body: ClusterUpdate,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    cluster = clustering.get_cluster(session, project, cluster_id)
    return clustering.update_cluster(session, access, project, cluster, body)


@router.post("/projects/{project_id}/clusters/{cluster_id}/members")
def change_cluster_members(
    project_id: uuid.UUID,
    cluster_id: uuid.UUID,
    body: ClusterMembersIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    cluster = clustering.get_cluster(session, project, cluster_id)
    return clustering.change_members(session, access, project, cluster, body)


@router.post("/projects/{project_id}/clusters/{cluster_id}/merge")
def merge_cluster(
    project_id: uuid.UUID,
    cluster_id: uuid.UUID,
    body: ClusterMerge,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    cluster = clustering.get_cluster(session, project, cluster_id)
    return clustering.merge(session, access, project, cluster, body.into_cluster_id)


@router.delete("/projects/{project_id}/clusters/{cluster_id}", status_code=204)
def delete_cluster(
    project_id: uuid.UUID,
    cluster_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    project = get_project(session, access, project_id)
    clustering.delete_cluster(session, access, project, clustering.get_cluster(session, project, cluster_id))
    return Response(status_code=204)


# Topics ----------------------------------------------------------------------------------------


@router.get("/projects/{project_id}/topics")
def topic_tree(
    project_id: uuid.UUID,
    include_archived: bool = Query(default=False, alias="includeArchived"),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return topics.tree(session, get_project(session, access, project_id), include_archived)


@router.post("/projects/{project_id}/topics", status_code=201)
def create_topic(
    project_id: uuid.UUID,
    body: TopicIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return topics.create_topic(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/topics/{topic_id}")
def topic_detail(
    project_id: uuid.UUID,
    topic_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return topics.topic_detail(session, project, topics.get_topic(session, project, topic_id))


@router.post("/projects/{project_id}/topics/{topic_id}")
def update_topic(
    project_id: uuid.UUID,
    topic_id: uuid.UUID,
    body: TopicUpdate,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return topics.update_topic(session, access, project, topics.get_topic(session, project, topic_id), body)


@router.post("/projects/{project_id}/topics/{topic_id}/clusters")
def assign_topic_clusters(
    project_id: uuid.UUID,
    topic_id: uuid.UUID,
    body: TopicClustersIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    topic = topics.get_topic(session, project, topic_id)
    return topics.assign_clusters(session, access, project, topic, body.cluster_ids)


# Page mapping ----------------------------------------------------------------------------------


@router.get("/projects/{project_id}/pages")
def mapped_pages(
    project_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=300),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return mapping.pages(session, get_project(session, access, project_id), q, limit, offset)


@router.get("/projects/{project_id}/pages/{url_hash}/history")
def page_history(
    project_id: uuid.UUID,
    url_hash: str = Path(pattern=r"^[0-9a-f]{64}$"),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return mapping.page_history(session, get_project(session, access, project_id), url_hash)


@router.post("/projects/{project_id}/mappings", status_code=201)
def map_keywords(
    project_id: uuid.UUID,
    body: MappingIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return mapping.map_keywords(session, access, get_project(session, access, project_id), body)


@router.get("/projects/{project_id}/mappings/conflicts")
def mapping_conflicts(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return {"items": mapping.conflicts(session, get_project(session, access, project_id))}


@router.get("/projects/{project_id}/mappings/history")
def mapping_history(
    project_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return mapping.history(session, get_project(session, access, project_id), limit, offset)


@router.post("/projects/{project_id}/mappings/{mapping_id}")
def update_mapping(
    project_id: uuid.UUID,
    mapping_id: uuid.UUID,
    body: MappingUpdate,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    return mapping.update_mapping(
        session, access, project, mapping.get_mapping(session, project, mapping_id), body
    )


@router.delete("/projects/{project_id}/mappings/{mapping_id}", status_code=204)
def remove_mapping(
    project_id: uuid.UUID,
    mapping_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    project = get_project(session, access, project_id)
    mapping.remove_mapping(session, access, project, mapping.get_mapping(session, project, mapping_id))
    return Response(status_code=204)


# Opportunities ---------------------------------------------------------------------------------


@router.get("/projects/{project_id}/opportunities")
def list_opportunities(
    project_id: uuid.UUID,
    status: Literal["open", "accepted", "dismissed", "resolved"] | None = None,
    kind: str | None = Query(default=None, max_length=30),
    evidence_class: Literal["measured", "imported", "mapping"] | None = Query(
        default=None, alias="evidenceClass"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return opportunities.list_opportunities(
        session,
        get_project(session, access, project_id),
        status=status,
        kind=kind,
        evidence_class=evidence_class,
        limit=limit,
        offset=offset,
    )


@router.post("/projects/{project_id}/opportunities/runs", status_code=201)
def find_opportunities(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return opportunities.run(session, access, get_project(session, access, project_id))


@router.get("/projects/{project_id}/opportunities/{opportunity_id}")
def opportunity_detail(
    project_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    row = opportunities.get_opportunity(session, project, opportunity_id)
    return opportunities.opportunity_detail(session, project, row)


@router.post("/projects/{project_id}/opportunities/{opportunity_id}/status")
def opportunity_status(
    project_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    body: OpportunityStatusIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
    row = opportunities.get_opportunity(session, project, opportunity_id)
    return opportunities.set_status(session, access, project, row, body.status, body.reason)


# Performance -----------------------------------------------------------------------------------


@router.get("/projects/{project_id}/performance")
def performance_report(
    project_id: uuid.UUID,
    source: Literal["gsc", "import"] = "gsc",
    import_id: uuid.UUID | None = Query(default=None, alias="importId"),
    grouping: Literal["query", "page", "country", "device"] = "query",
    start: date | None = None,
    end: date | None = None,
    q: str | None = Query(default=None, max_length=300),
    sort: Literal["impressions", "clicks", "ctr", "position", "key"] = "impressions",
    descending: bool = True,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    segment: str | None = SegmentQuery,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    project = get_project(session, access, project_id)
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
        limit=limit,
        offset=offset,
        segment=segment,
    )
    result |= {"imports": performance.imports_with_performance(session, project)}
    if source == "gsc":
        result["health"] = gsc.health(session, access.organization.id, project)
    return result


@router.get("/projects/{project_id}/performance/segments")
def performance_by_segment(
    project_id: uuid.UUID,
    source: Literal["gsc", "import"] = "gsc",
    import_id: uuid.UUID | None = Query(default=None, alias="importId"),
    start: date | None = None,
    end: date | None = None,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """Each segment's clicks and impressions (measured) with CTR and position (calculated), from one
    source's query rows; for Search Console also the property's totals and its queries Google does not
    list one by one."""
    project = get_project(session, access, project_id)
    result = performance.by_segment(
        session, project, source=source, import_id=import_id, start=start, end=end
    )
    return result | {"imports": performance.imports_with_performance(session, project)}


# Comparing two periods of performance ---------------------------------------------------------

PerformanceMetric = Literal["clicks", "impressions", "ctr", "position"]
PeriodChange = Literal[
    "appeared", "disappeared", "increased", "decreased", "unchanged", "not_comparable", "small", "unchecked"
]


def period_request(
    source: Literal["gsc", "import"] = "gsc",
    grouping: Literal["query", "page", "country", "device"] = "query",
    base: uuid.UUID | None = Query(default=None, description="The base file, when the source is import."),
    target: uuid.UUID | None = Query(
        default=None, description="The compared file, when the source is import."
    ),
    base_start: date | None = Query(default=None, alias="baseStart"),
    base_end: date | None = Query(default=None, alias="baseEnd"),
    target_start: date | None = Query(default=None, alias="targetStart"),
    target_end: date | None = Query(default=None, alias="targetEnd"),
    min_impressions: int = Query(
        default=period_comparison.DEFAULT_MIN_IMPRESSIONS,
        alias="minImpressions",
        ge=0,
        le=period_comparison.MAX_MIN_IMPRESSIONS,
    ),
    segment: str | None = SegmentQuery,
) -> period_comparison.Request:
    return period_comparison.Request(
        source=source,
        grouping=grouping,
        base_import=base if source == "import" else None,
        target_import=target if source == "import" else None,
        base_start=base_start,
        base_end=base_end,
        target_start=target_start,
        target_end=target_end,
        min_impressions=min_impressions,
        segment=segment,
    )


@router.get("/projects/{project_id}/performance/comparison")
def compare_periods(
    project_id: uuid.UUID,
    request: period_comparison.Request = Depends(period_request),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    """Two periods of one source side by side: their totals, how many rows appeared, disappeared or
    changed, the minimum of impressions used, and the limits of the comparison."""
    project = get_project(session, access, project_id)
    result = period_comparison.summary(session, project, request)
    return result | {"imports": performance.imports_with_performance(session, project)}


@router.get("/projects/{project_id}/performance/comparison/rows")
def compare_period_rows(
    project_id: uuid.UUID,
    request: period_comparison.Request = Depends(period_request),
    metric: PerformanceMetric = "clicks",
    change: PeriodChange | None = None,
    q: str | None = Query(default=None, max_length=300),
    sort: Literal["change", "impressions", "key"] = "change",
    cursor: str | None = Query(default=None, max_length=2000),
    limit: int = Query(default=50, ge=1, le=200),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return period_comparison.rows(
        session,
        get_project(session, access, project_id),
        request,
        metric=metric,
        change=change,
        q=q,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )


# History, runs and exports ---------------------------------------------------------------------


@router.get("/projects/{project_id}/history")
def project_history(
    project_id: uuid.UUID,
    area: str | None = Query(default=None, max_length=20),
    cursor: str | None = Query(default=None, max_length=2000),
    limit: int = Query(default=50, ge=1, le=200),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return reports.history(session, access, get_project(session, access, project_id), area, cursor, limit)


@router.get("/projects/{project_id}/history/overview")
def history_overview(
    project_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return reports.overview(session, access, get_project(session, access, project_id))


@router.post("/runs/{run_id}/cancel")
def stop_run(
    run_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    """Stops a grouping, a large import or a sync, waiting or running. Only an admin stops a sync."""
    return jobs.stop(session, access, run_id)


@router.get("/projects/{project_id}/runs")
def project_runs(
    project_id: uuid.UUID,
    kind: Literal["discovery", "intent", "clustering", "opportunities"] | None = None,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return {"items": reports.runs(session, get_project(session, access, project_id), kind)}


@router.get("/projects/{project_id}/exports/{kind}")
def export(
    project_id: uuid.UUID,
    kind: Literal[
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
    ],
    format: Literal["csv", "xlsx"] = "csv",  # noqa: A002 - the query parameter's public name
    filters: KeywordFilter = Depends(keyword_filter),
    cluster: uuid.UUID | None = None,
    status: Literal["open", "accepted", "dismissed", "resolved"] | None = None,
    opportunity_kind: str | None = Query(default=None, alias="opportunityKind", max_length=30),
    evidence_class: Literal["measured", "imported", "mapping"] | None = Query(
        default=None, alias="evidenceClass"
    ),
    source: Literal["gsc", "import"] = "gsc",
    import_id: uuid.UUID | None = Query(default=None, alias="importId"),
    grouping: Literal["query", "page", "country", "device"] = "query",
    start: date | None = None,
    end: date | None = None,
    base: uuid.UUID | None = None,
    target: uuid.UUID | None = None,
    metric: Metric | PerformanceMetric | None = None,
    change: Change | PeriodChange | None = None,
    base_start: date | None = Query(default=None, alias="baseStart"),
    base_end: date | None = Query(default=None, alias="baseEnd"),
    target_start: date | None = Query(default=None, alias="targetStart"),
    target_end: date | None = Query(default=None, alias="targetEnd"),
    min_impressions: int = Query(
        default=period_comparison.DEFAULT_MIN_IMPRESSIONS,
        alias="minImpressions",
        ge=0,
        le=period_comparison.MAX_MIN_IMPRESSIONS,
    ),
    sort: Literal["change", "impressions", "clicks", "ctr", "position", "key", "keyword"] | None = Query(
        default=None, description="The table's order: a comparison's or the performance table's."
    ),
    descending: bool | None = Query(default=None, description="The performance table's direction."),
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> Response:
    """A file of stored results. A table the page shows (a comparison, performance, opportunities) holds
    the rows its search (q), filters and order select."""
    project = get_project(session, access, project_id)
    periods = None
    if kind == "performance_comparison":
        periods = period_request(
            source,
            grouping,
            base,
            target,
            base_start,
            base_end,
            target_start,
            target_end,
            min_impressions,
            filters.segment,
        )
    data, name, media = reports.build(
        session,
        access,
        project,
        kind,
        format,
        filters=filters,
        cluster_id=cluster,
        status=status,
        opportunity_kind=opportunity_kind,
        evidence_class=evidence_class,
        source=source,
        import_id=import_id,
        grouping=grouping,
        start=start,
        end=end,
        base=base,
        target=target,
        metric=metric,
        change=change,
        periods=periods,
        sort=sort,
        descending=descending,
    )
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# Search Console --------------------------------------------------------------------------------


@router.get("/gsc")
def gsc_overview(access: OrgAccess = Depends(_access), session: Session = Depends(get_session)) -> dict:
    return gsc.overview(session, access)


@router.post("/gsc/connect")
def gsc_connect(
    body: GscConnectIn, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return gsc.connect(session, access, body.return_to)


@router.post("/gsc/properties/refresh")
def gsc_refresh(access: OrgAccess = Depends(_access), session: Session = Depends(get_session)) -> dict:
    return gsc.refresh_properties(session, access)


@router.post("/gsc/properties/{property_id}/select")
def gsc_select(
    property_id: uuid.UUID,
    body: GscSelectIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return gsc.select_property(session, access, property_id, body.selected)


@router.post("/gsc/properties/{property_id}/auto-sync")
def gsc_auto_sync(
    property_id: uuid.UUID,
    body: GscAutoSyncIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return gsc.set_auto_sync(session, access, property_id, body.enabled)


@router.post("/gsc/properties/{property_id}/sync", status_code=201)
def gsc_sync(
    property_id: uuid.UUID,
    body: GscSyncIn,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
) -> dict:
    return gsc.request_sync(session, access, property_id, body.days)


@router.post("/gsc/disconnect")
def gsc_disconnect(access: OrgAccess = Depends(_access), session: Session = Depends(get_session)) -> dict:
    return gsc.disconnect(session, access)


@router.post("/gsc/delete-data")
def gsc_delete_data(
    body: GscDeleteIn, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> dict:
    return gsc.delete_synced_data(session, access)


@callback_router.post("/gsc/callback")
def gsc_callback(
    body: GscCallbackIn,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict:
    """Google's answer, handed over by the console's callback route. The state names the connection;
    the caller must be an admin of its organization."""
    return gsc.callback(session, principal, body.state, body.code, body.error)
