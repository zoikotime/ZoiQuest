"""Research projects and the Search Intelligence overview.

A project is one market (a language and, optionally, a country) with its context: a category, the
brand terms people search for, and a website the user names. The website is context typed by the
user; Search Intelligence never fetches it.
"""

import uuid
from datetime import timedelta

from sqlalchemy import distinct, func, select, update
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import (
    AuditEvent,
    SearchCluster,
    SearchClusterMember,
    SearchGscProperty,
    SearchImport,
    SearchKeyword,
    SearchKeywordList,
    SearchMetricObservation,
    SearchOpportunity,
    SearchPageMapping,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    SearchTopic,
    User,
)
from app.search import clustering
from app.search.common import admin_only, audit, get_project, iso, latest_run, now
from app.search.schemas import ProjectIn, ProjectUpdate

MAX_PROJECTS = 200

# In a project's history, but not changes to it: downloads, files that were not imported, ideas that were
# not saved, and tasks only asked for (their end has an entry of its own).
NOT_CHANGES = (
    "search.export.created",
    "search.import.staged",
    "search.import.cancelled",
    "search.import.queued",
    "search.discovery.run",
    "search.clustering.requested",
)


def out_project(project: SearchProject, keywords: int | None = None) -> dict:
    out = {
        "id": str(project.id),
        "name": project.name,
        "language": project.language,
        "country": project.country,
        "category": project.category,
        "brandTerms": list(project.brand_terms or []),
        "siteUrl": project.site_url,
        "siteUrlChecked": False,  # Search never fetches the address; Website Intelligence may later
        "gscPropertyId": str(project.gsc_property_id) if project.gsc_property_id else None,
        "createdAt": iso(project.created_at),
        "updatedAt": iso(project.updated_at),
    }
    if keywords is not None:
        out["keywordCount"] = keywords
    return out


def list_projects(session: Session, access: OrgAccess) -> list[dict]:
    projects = session.scalars(
        select(SearchProject)
        .where(SearchProject.organization_id == access.organization.id)
        .order_by(func.lower(SearchProject.name))
    ).all()
    counts = dict(
        session.execute(
            select(SearchKeyword.project_id, func.count())
            .where(SearchKeyword.organization_id == access.organization.id)
            .group_by(SearchKeyword.project_id)
        ).all()
    )
    return [out_project(p, counts.get(p.id, 0)) for p in projects]


def _name_taken(session: Session, access: OrgAccess, name: str, other_than: uuid.UUID | None = None) -> bool:
    query = select(SearchProject.id).where(
        SearchProject.organization_id == access.organization.id,
        func.lower(SearchProject.name) == name.lower(),
    )
    if other_than is not None:
        query = query.where(SearchProject.id != other_than)
    return session.scalar(query) is not None


def create_project(session: Session, access: OrgAccess, body: ProjectIn) -> dict:
    count = session.scalar(
        select(func.count()).where(SearchProject.organization_id == access.organization.id)
    )
    if (count or 0) >= MAX_PROJECTS:
        raise ApiError(409, "project_limit", f"An organization can have {MAX_PROJECTS} research projects.")
    if _name_taken(session, access, body.name):
        raise ApiError(409, "name_taken", "A research project with that name already exists.")
    project = SearchProject(
        organization_id=access.organization.id,
        name=body.name,
        language=body.language,
        country=body.country,
        category=body.category,
        brand_terms=body.brand_terms,
        site_url=body.site_url,
        created_by=access.principal.user.id,
    )
    session.add(project)
    session.flush()
    audit(
        session,
        access,
        "project.created",
        project_id=project.id,
        target_type="search_project",
        target_id=project.id,
        detail={"name": project.name, "language": project.language, "country": project.country},
    )
    session.commit()
    return out_project(project, 0)


def update_project(session: Session, access: OrgAccess, project: SearchProject, body: ProjectUpdate) -> dict:
    changed = []
    if body.name is not None and body.name != project.name:
        name = " ".join(body.name.split())
        if _name_taken(session, access, name, project.id):
            raise ApiError(409, "name_taken", "A research project with that name already exists.")
        project.name = name
        changed.append("name")
    for field, attribute in (("language", "language"), ("country", "country"), ("site_url", "site_url")):
        value = getattr(body, field)
        if value is not None and value != getattr(project, attribute):
            setattr(project, attribute, value)
            changed.append(attribute)
    if body.category is not None:
        category = " ".join(body.category.split()) or None
        if category != project.category:
            project.category = category
            changed.append("category")
    if body.brand_terms is not None and body.brand_terms != list(project.brand_terms or []):
        project.brand_terms = body.brand_terms
        changed.append("brand_terms")
    if body.gsc_property_id is not None and body.gsc_property_id != project.gsc_property_id:
        prop = session.scalar(
            select(SearchGscProperty).where(
                SearchGscProperty.id == body.gsc_property_id,
                SearchGscProperty.organization_id == access.organization.id,
                SearchGscProperty.selected.is_(True),
            )
        )
        if prop is None:
            raise ApiError(
                422, "invalid_property", "Choose a Search Console property an admin has selected for syncing."
            )
        project.gsc_property_id = prop.id
        changed.append("gsc_property")
    clear = {
        "country": "country",
        "category": "category",
        "siteUrl": "site_url",
        "gscPropertyId": "gsc_property_id",
    }
    for name in body.clear:
        attribute = clear[name]
        if getattr(project, attribute) is not None:
            setattr(project, attribute, None)
            changed.append(attribute)
    if project.site_url and project.gsc_property_id and {"site_url", "gsc_property"} & set(changed):
        # The website and the linked property must agree, or the property's figures would be shown
        # for a website they do not measure. Checked on the addresses only; nothing is fetched.
        from app.search import gsc

        site = project.site_url
        prop = session.scalar(
            select(SearchGscProperty).where(
                SearchGscProperty.id == project.gsc_property_id,
                SearchGscProperty.organization_id == access.organization.id,
            )
        )
        if prop is not None and not gsc.site_in_property(site, prop.site_url):
            prop_url = prop.site_url
            session.rollback()
            raise ApiError(
                422,
                "site_outside_property",
                f"The website {site} is not inside the Search Console property {prop_url}. "
                f"{gsc.property_rule(prop_url)} Change the website or link another property.",
            )
    if changed:
        project.updated_at = now()
        audit(
            session,
            access,
            "project.updated",
            project_id=project.id,
            target_type="search_project",
            target_id=project.id,
            detail={"changed": changed},
        )
    session.commit()
    return out_project(project)


def delete_project(session: Session, access: OrgAccess, project: SearchProject, confirm_name: str) -> None:
    """Deletes a project and everything in it. Admins only, and only with the name typed again."""
    admin_only(access)
    if confirm_name.strip() != project.name:
        raise ApiError(422, "confirmation_mismatch", "Type the project's name exactly to delete it.")
    keywords = session.scalar(select(func.count()).where(SearchKeyword.project_id == project.id)) or 0
    # Links without delete actions are cleared first (see app.models.search).
    session.execute(
        update(SearchCluster)
        .where(SearchCluster.project_id == project.id)
        .values(topic_id=None, lead_keyword_id=None)
    )
    session.execute(update(SearchTopic).where(SearchTopic.project_id == project.id).values(parent_id=None))
    audit(
        session,
        access,
        "project.deleted",
        project_id=project.id,
        target_type="search_project",
        target_id=project.id,
        detail={"name": project.name, "keywords": keywords},
    )
    session.delete(project)
    session.commit()


def project_detail(session: Session, access: OrgAccess, project_id: uuid.UUID) -> dict:
    project = get_project(session, access, project_id)
    keywords = session.scalar(select(func.count()).where(SearchKeyword.project_id == project.id)) or 0
    return out_project(project, keywords)


def _next_steps(session: Session, project: SearchProject, facts: dict) -> list[dict]:
    """What would help the project next, the most useful first, as codes the console words. Each comes
    from the project's own state: what stopped working or waits for an answer, then what is missing."""
    steps: list[dict] = []
    total = facts["keywords"]
    linked = facts["linked"]
    if linked and facts["health"] in ("needs_reconnect", "grant_expired"):
        steps.append({"code": "reconnect_search_console"})
    waiting = session.scalar(
        select(SearchImport)
        .where(
            SearchImport.project_id == project.id,
            SearchImport.status == "staged",
            SearchImport.expires_at > now(),
        )
        .order_by(SearchImport.created_at.desc())
        .limit(1)
    )
    if waiting is not None:
        steps.append({"code": "finish_import", "importId": str(waiting.id), "fileName": waiting.file_name})
    if not total:
        return [*steps, {"code": "add_keywords"}]
    if not linked and not facts["imported_performance"]:
        steps.append({"code": "add_performance"})
    if facts["open_opportunities"]:
        steps.append({"code": "review_opportunities", "count": facts["open_opportunities"]})
    if facts["unclassified"]:
        steps.append({"code": "classify_intent", "count": facts["unclassified"]})
    grouped = facts["clustering"]
    if clustering.active_run(session, project.id) is None and total > 1:
        if grouped is None:
            steps.append({"code": "group_keywords"})
        else:
            since = grouped.started_at or grouped.created_at
            added = session.scalar(
                select(func.count()).where(
                    SearchKeyword.project_id == project.id, SearchKeyword.created_at > since
                )
            )
            if added:
                steps.append({"code": "regroup_keywords", "count": added})
    looked = latest_run(session, project.id, "opportunities")
    newest = max((at for at in (facts["last_import"], facts["last_sync"]) if at), default=None)
    if looked is None or (newest is not None and newest > looked.started_at):
        steps.append({"code": "find_opportunities"})
    if not facts["mapped"]:
        steps.append({"code": "map_pages"})
    return steps


def overview(session: Session, access: OrgAccess, project: SearchProject) -> dict:
    """The workspace overview. Every figure is counted from stored rows; a source that is not
    connected or has no data is reported as such, never as zero."""
    from app.search import gsc, intent, performance, segments

    pid = project.id
    total = session.scalar(select(func.count()).where(SearchKeyword.project_id == pid)) or 0
    by_origin = dict(
        session.execute(
            select(SearchKeyword.origin, func.count())
            .where(SearchKeyword.project_id == pid)
            .group_by(SearchKeyword.origin)
        ).all()
    )
    with_metrics = (
        session.scalar(
            select(func.count(distinct(SearchMetricObservation.keyword_id))).where(
                SearchMetricObservation.organization_id == project.organization_id,  # its index
                SearchMetricObservation.project_id == pid,
            )
        )
        or 0
    )
    mapped = (
        session.scalar(
            select(func.count(distinct(SearchPageMapping.keyword_id))).where(
                SearchPageMapping.project_id == pid, SearchPageMapping.removed_at.is_(None)
            )
        )
        or 0
    )
    pages = (
        session.scalar(
            select(func.count(distinct(SearchPageMapping.url_hash))).where(
                SearchPageMapping.project_id == pid, SearchPageMapping.removed_at.is_(None)
            )
        )
        or 0
    )
    run = latest_run(session, pid, "clustering")
    clusters = None
    top_clusters: list[dict] = []
    if run is not None:
        clustered = session.scalar(select(func.count()).where(SearchClusterMember.run_id == run.id)) or 0
        cluster_count = session.scalar(select(func.count()).where(SearchCluster.run_id == run.id)) or 0
        clusters = {
            "runId": str(run.id),
            "at": iso(run.finished_at),
            "threshold": run.params.get("threshold"),
            "clusters": cluster_count,
            "clustered": clustered,
            "unclustered": max(total - clustered, 0),
        }
        mapped_members = (
            select(
                SearchClusterMember.cluster_id,
                func.count(distinct(SearchClusterMember.keyword_id)).label("n"),
            )
            .join(
                SearchPageMapping,
                (SearchPageMapping.keyword_id == SearchClusterMember.keyword_id)
                & SearchPageMapping.removed_at.is_(None),
            )
            .where(SearchClusterMember.run_id == run.id)
            .group_by(SearchClusterMember.cluster_id)
            .subquery()
        )
        for c, n in session.execute(
            select(SearchCluster, mapped_members.c.n)
            .outerjoin(mapped_members, mapped_members.c.cluster_id == SearchCluster.id)
            .where(SearchCluster.run_id == run.id)
            .order_by(SearchCluster.size.desc(), SearchCluster.name)
            .limit(6)
        ):
            top_clusters.append({"id": str(c.id), "name": c.name, "size": c.size, "mappedKeywords": n or 0})
    topics = dict(
        session.execute(
            select(SearchTopic.origin, func.count())
            .where(SearchTopic.project_id == pid, SearchTopic.archived_at.is_(None))
            .group_by(SearchTopic.origin)
        ).all()
    )
    from app.search.topics import coverage as topic_coverage

    coverage_rows = topic_coverage(session, project, limit=8)
    lists = session.scalar(select(func.count()).where(SearchKeywordList.project_id == pid)) or 0
    imports = session.execute(
        select(func.count(), func.max(SearchImport.committed_at)).where(
            SearchImport.project_id == pid, SearchImport.status == "committed"
        )
    ).one()
    open_by_kind = dict(
        session.execute(
            select(SearchOpportunity.kind, func.count())
            .where(SearchOpportunity.project_id == pid, SearchOpportunity.status == "open")
            .group_by(SearchOpportunity.kind)
        ).all()
    )
    recent_opportunities = session.scalars(
        select(SearchOpportunity)
        .where(SearchOpportunity.project_id == pid, SearchOpportunity.status == "open")
        .order_by(SearchOpportunity.last_seen_at.desc(), SearchOpportunity.title)
        .limit(5)
    ).all()
    prop = performance.linked_property(session, project)
    span = performance.window(prop)
    measured = None
    totals = None
    if prop is not None and span is not None:
        p = SearchPerformanceRow
        measured = (
            session.scalar(
                select(func.count(distinct(SearchKeyword.id)))
                .join(p, p.query_normalized == SearchKeyword.normalized)
                .where(
                    SearchKeyword.project_id == pid,
                    p.property_id == prop.id,
                    p.grouping == "query",
                    p.period_start.between(*span),
                )
            )
            or 0
        )
        totals = performance.figures(
            *session.execute(
                select(*performance.sums()).where(
                    p.property_id == prop.id, p.grouping == "total", p.period_start.between(*span)
                )
            ).one()
        ) | {"periodStart": iso(span[0]), "periodEnd": iso(span[1])}
    brand_share = None
    brand = segments.brand_segments(list(project.brand_terms or []))
    if prop is not None and span is not None and brand:
        # Brand queries' share of the clicks of the queries Search Console lists one by one; its
        # unlisted queries cannot be matched, so they are in neither part.
        matcher = segments.Matcher(brand[:1])
        brand_clicks = listed_clicks = 0
        for normalized, clicks in session.execute(
            select(p.query_normalized, func.sum(p.clicks))
            .where(p.property_id == prop.id, p.grouping == "query", p.period_start.between(*span))
            .group_by(p.query_normalized)
        ):
            listed_clicks += clicks or 0
            if matcher.inside(normalized or ""):
                brand_clicks += clicks or 0
        brand_share = {
            "brandClicks": int(brand_clicks),
            "listedClicks": int(listed_clicks),
            "share": round(brand_clicks / listed_clicks, 4) if listed_clicks else None,
            "periodStart": iso(span[0]),
            "periodEnd": iso(span[1]),
            "matching": segments.MATCHING,
        }
    events = (
        select(AuditEvent, User.display_name)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(
            AuditEvent.organization_id == access.organization.id,
            AuditEvent.action.like("search.%"),
            AuditEvent.detail["projectId"].astext == str(pid),
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    )
    activity = session.execute(events.limit(10)).all()
    changes = session.execute(events.where(AuditEvent.action.not_in(NOT_CHANGES)).limit(5)).all()
    intents = intent.intent_counts(session, project)
    health = gsc.health(session, access.organization.id, project)
    last_sync = (
        session.scalar(
            select(func.max(SearchRun.finished_at)).where(
                SearchRun.property_id == prop.id,
                SearchRun.kind == "gsc_sync",
                SearchRun.status == "completed",
            )
        )
        if prop
        else None
    )
    next_steps = _next_steps(
        session,
        project,
        {
            "keywords": total,
            "linked": prop is not None,
            "health": health["state"],
            "imported_performance": bool(performance.imports_with_performance(session, project)),
            "open_opportunities": sum(open_by_kind.values()),
            "unclassified": intents["byIntent"].get("unclassified", 0),
            "clustering": run,
            "last_import": imports[1],
            "last_sync": last_sync,
            "mapped": mapped,
        },
    )
    return {
        "project": out_project(project, total),
        "nextSteps": next_steps,
        "keywords": {"total": total, "byOrigin": by_origin, "withImportedMetrics": with_metrics},
        "intent": intents,
        "clusters": clusters,
        "topClusters": top_clusters,
        "topics": {"generated": topics.get("generated", 0), "manual": topics.get("manual", 0)},
        "topicCoverage": coverage_rows,
        "mapping": {"mappedKeywords": mapped, "unmappedKeywords": max(total - mapped, 0), "pages": pages},
        "lists": lists,
        "imports": {"committed": imports[0] or 0, "lastAt": iso(imports[1])},
        "searchConsole": gsc.status_summary(session, access.organization.id)
        | {
            "linkedProperty": {
                "id": str(prop.id),
                "siteUrl": prop.site_url,
                "syncedThrough": iso(prop.synced_through),
            }
            if prop
            else None,
            "measuredKeywords": measured,
            "totals": totals,
            "brandShare": brand_share,
            "health": health,
        },
        "opportunities": {
            "open": sum(open_by_kind.values()),
            "byKind": open_by_kind,
            "recent": [
                {
                    "id": str(o.id),
                    "kind": o.kind,
                    "title": o.title,
                    "evidenceClass": o.evidence_class,
                    "lastSeenAt": iso(o.last_seen_at),
                }
                for o in recent_opportunities
            ],
        },
        "recentActivity": [
            {"action": e.action, "at": iso(e.created_at), "by": name, "detail": e.detail}
            for e, name in activity
        ],
        "recentChanges": [
            {"action": e.action, "at": iso(e.created_at), "by": name, "detail": e.detail}
            for e, name in changes
        ],
        "generatedAt": iso(now()),
        "freshnessDays": timedelta(days=performance.DEFAULT_DAYS).days,
    }
