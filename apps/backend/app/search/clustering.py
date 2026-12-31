"""Keyword clustering: TF-IDF vectors and cosine similarity, grouped around lead keywords.

1. Vectors: each keyword's words and word pairs (singular forms, stopwords left out) and the
   character 3- to 5-grams inside its topic words, weighted by TF-IDF over the project's keywords of
   the same language (app.search.text). Modifier words such as "best", "cheap" or "how" weigh less,
   because they change how a search is framed, not its topic; character n-grams make up a quarter of
   each similarity. Keywords of different languages are never clustered together.
2. Neighbours: every pair of keywords is compared exactly (cosine similarity, in blocks of rows to
   keep memory bounded). Pairs at or above the threshold are kept, at most 50 per keyword.
3. Grouping: keywords are taken in a fixed order (most neighbours first, then measured Search Console
   impressions, then fewer words and characters, then text), so the most connected and most general
   keyword leads, and names, its cluster. A keyword not yet in a cluster leads a new cluster with its
   neighbours that are not yet in one. A keyword left over joins the most similar lead among its
   neighbours; a keyword with no neighbour at all stays unclustered.

Every member keeps its similarity to the lead keyword, which explains why it is in the cluster. The
same keywords and threshold always give the same clusters. Clusters a person edited are locked: the
next run carries them over unchanged and does not cluster their keywords again. In an edited cluster,
similarities are worked out again for each pair of keywords, without the project's term weights.
"""

import logging
import time
import uuid
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.bell import ring
from app.core.errors import ApiError
from app.models import (
    AuditEvent,
    SearchCluster,
    SearchClusterMember,
    SearchKeyword,
    SearchPageMapping,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    SearchTopic,
    User,
)
from app.search import text as kt
from app.search.common import audit, escape_like, iso, latest_run, not_found, now, waits
from app.search.lease import Hold, RunLost
from app.search.performance import linked_property, window
from app.search.settings import get_search_settings

log = logging.getLogger("zoiquest.search.clustering")

# v2: smoothed idf, lighter modifier words, a fixed share for character n-grams.
ALGORITHM = "tfidf-cosine-lead-v2"
NEIGHBOUR_LIMIT = 50
# Runs with at most this many keywords are done during the request; larger ones by the worker.
INLINE_MAX = 2_000


def active_run(session: Session, project_id: uuid.UUID) -> SearchRun | None:
    return session.scalar(
        select(SearchRun).where(
            SearchRun.project_id == project_id,
            SearchRun.kind == "clustering",
            SearchRun.status.in_(("queued", "running")),
        )
    )


def request(session: Session, access: OrgAccess, project: SearchProject, threshold: float | None) -> dict:
    settings = get_search_settings()
    threshold = round(threshold if threshold is not None else settings.cluster_default_threshold, 3)
    count = session.scalar(select(func.count()).where(SearchKeyword.project_id == project.id)) or 0
    if count < 2:
        raise ApiError(422, "too_few_keywords", "Add at least two keywords before grouping them.")
    if count > settings.cluster_max_keywords:
        raise ApiError(
            422,
            "too_many_keywords",
            f"Grouping takes at most {settings.cluster_max_keywords:,} keywords at a time; this project "
            "has "
            f"{count:,}. Remove keywords or split the project.",
        )
    if active_run(session, project.id) is not None:
        raise ApiError(
            409, "already_running", "This project's keywords are already being grouped, or waiting to be."
        )
    run = SearchRun(
        organization_id=project.organization_id,
        project_id=project.id,
        kind="clustering",
        status="queued",
        algorithm=ALGORITHM,
        params={"threshold": threshold, "keywords": count, "neighbourLimit": NEIGHBOUR_LIMIT},
        requested_by=access.principal.user.id,
    )
    session.add(run)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise ApiError(
            409, "already_running", "This project's keywords are already being grouped, or waiting to be."
        ) from None
    audit(
        session,
        access,
        "clustering.requested",
        project_id=project.id,
        target_type="search_run",
        target_id=run.id,
        detail={"threshold": threshold, "keywords": count},
    )
    if count > INLINE_MAX:
        ring(session, "search")
    session.commit()
    if count <= INLINE_MAX:
        run.status = "running"
        run.lease_owner = "request"
        run.lease_expires_at = now() + timedelta(seconds=settings.run_lease_seconds)
        run.started_at = now()
        run.attempts = 1
        session.commit()
        try:
            execute(session, run, Hold(None, run))
        except RunLost:
            session.rollback()  # stopped meanwhile
        except Exception:
            log.exception("Clustering run %s failed", run.id)
            session.rollback()
            fail(
                session,
                run,
                "Grouping the keywords failed. Try again; if it fails again, the server log has details.",
            )
    return out_run(session.get(SearchRun, run.id))


def fail(session: Session, run: SearchRun, message: str) -> None:
    session.execute(
        update(SearchRun)
        .where(SearchRun.id == run.id)
        .values(
            status="failed", error=message[:500], finished_at=now(), lease_owner=None, lease_expires_at=None
        )
    )
    session.commit()


def _impressions(session: Session, project: SearchProject) -> dict[str, int]:
    prop = linked_property(session, project)
    span = window(prop)
    if prop is None or span is None:
        return {}
    p = SearchPerformanceRow
    return {
        q: int(i or 0)
        for q, i in session.execute(
            select(p.query_normalized, func.sum(p.impressions))
            .join(SearchKeyword, SearchKeyword.normalized == p.query_normalized)
            .where(
                SearchKeyword.project_id == project.id,
                p.property_id == prop.id,
                p.grouping == "query",
                p.period_start.between(*span),
            )
            .group_by(p.query_normalized)
        )
    }


def group(
    texts: list[str], language: str, threshold: float, impressions: list[int]
) -> tuple[list[tuple[int, list[tuple[int, float]]]], kt.Vectors]:
    """Lead-keyword grouping. Returns (lead, [(member, similarity to lead), ...]) per cluster, the
    lead included with similarity 1."""
    import numpy as np

    vectors = kt.Vectors(texts, language)
    found = kt.neighbours(vectors, threshold, NEIGHBOUR_LIMIT)
    order = sorted(
        range(len(texts)),
        key=lambda i: (-len(found[i]), -impressions[i], texts[i].count(" "), len(texts[i]), texts[i]),
    )
    assigned = np.zeros(len(texts), dtype=bool)
    leads: dict[int, list[tuple[int, float]]] = {}
    lead_of: dict[int, int] = {}
    for i in order:
        if assigned[i]:
            continue
        members = [(j, s) for j, s in found[i] if not assigned[j]]
        if not members:
            continue
        leads[i] = [(i, 1.0), *members]
        assigned[i] = True
        lead_of[i] = i
        for j, _ in members:
            assigned[j] = True
            lead_of[j] = i
    # Left-over keywords join the most similar lead among their neighbours.
    for i in order:
        if assigned[i]:
            continue
        for j, s in found[i]:
            if j in leads:
                leads[j].append((i, s))
                assigned[i] = True
                break
    return [(lead, members) for lead, members in leads.items()], vectors


def execute(session: Session, run: SearchRun, hold: Hold) -> None:
    """Does one clustering run to the end: carries locked clusters over, clusters the other keywords,
    generates topics and keeps the last runs. Commits, unless the run was stopped meanwhile."""
    import numpy as np

    from app.search import topics

    started = time.perf_counter()
    settings = get_search_settings()
    project = session.get(SearchProject, run.project_id)
    threshold = float(run.params.get("threshold", settings.cluster_default_threshold))
    keywords = session.execute(
        select(SearchKeyword.id, SearchKeyword.normalized, SearchKeyword.language).where(
            SearchKeyword.project_id == project.id
        )
    ).all()
    by_id = {k.id: k for k in keywords}
    previous = latest_run(session, project.id, "clustering")
    carried_clusters = 0
    taken: set[uuid.UUID] = set()
    cluster_rows: list[dict] = []
    member_rows: list[dict] = []
    created = now()
    if previous is not None:
        locked = session.scalars(
            select(SearchCluster).where(SearchCluster.run_id == previous.id, SearchCluster.locked.is_(True))
        ).all()
        for old in locked:
            members = (
                session.execute(select(SearchClusterMember).where(SearchClusterMember.cluster_id == old.id))
                .scalars()
                .all()
            )
            kept = [m for m in members if m.keyword_id in by_id and m.keyword_id not in taken]
            if not kept:
                continue
            lead = (
                old.lead_keyword_id
                if old.lead_keyword_id in {m.keyword_id for m in kept}
                else kept[0].keyword_id
            )
            topic_ok = old.topic_id is not None and session.scalar(
                select(SearchTopic.id).where(
                    SearchTopic.id == old.topic_id,
                    SearchTopic.archived_at.is_(None),
                    (SearchTopic.origin == "manual") | SearchTopic.locked.is_(True),
                )
            )
            cluster_id = uuid.uuid4()
            cluster_rows.append(
                {
                    "id": cluster_id,
                    "organization_id": project.organization_id,
                    "project_id": project.id,
                    "run_id": run.id,
                    "topic_id": old.topic_id if topic_ok else None,
                    "name": old.name,
                    "name_origin": old.name_origin,
                    "lead_keyword_id": lead,
                    "size": len(kept),
                    "locked": True,
                    "created_at": created,
                }
            )
            for m in kept:
                taken.add(m.keyword_id)
                member_rows.append(
                    {
                        "cluster_id": cluster_id,
                        "keyword_id": m.keyword_id,
                        "organization_id": project.organization_id,
                        "project_id": project.id,
                        "run_id": run.id,
                        "similarity": m.similarity,
                        "assigned": m.assigned,
                        "assigned_by": m.assigned_by,
                        "assigned_at": m.assigned_at,
                    }
                )
            carried_clusters += 1
    impressions = _impressions(session, project)
    languages: dict[str, list] = defaultdict(list)
    for k in keywords:
        if k.id not in taken:
            languages[k.language].append(k)
    vectors_by_cluster: dict[uuid.UUID, tuple[str, list[int], kt.Vectors, list[str]]] = {}
    for language, items in sorted(languages.items()):
        if len(items) < 2:
            continue
        hold.check()
        items.sort(key=lambda k: k.normalized)
        texts = [k.normalized for k in items]
        groups, vectors = group(texts, language, threshold, [impressions.get(t, 0) for t in texts])
        for lead, members in groups:
            cluster_id = uuid.uuid4()
            cluster_rows.append(
                {
                    "id": cluster_id,
                    "organization_id": project.organization_id,
                    "project_id": project.id,
                    "run_id": run.id,
                    "topic_id": None,
                    "name": items[lead].normalized,
                    "name_origin": "generated",
                    "lead_keyword_id": items[lead].id,
                    "size": len(members),
                    "locked": False,
                    "created_at": created,
                }
            )
            for index, similarity in members:
                member_rows.append(
                    {
                        "cluster_id": cluster_id,
                        "keyword_id": items[index].id,
                        "organization_id": project.organization_id,
                        "project_id": project.id,
                        "run_id": run.id,
                        "similarity": round(float(similarity), 4),
                        "assigned": "algorithm",
                        "assigned_by": None,
                        "assigned_at": created,
                    }
                )
            vectors_by_cluster[cluster_id] = (language, [m for m, _ in members], vectors, texts)
    hold.check()
    for start in range(0, len(cluster_rows), 2000):
        session.execute(insert(SearchCluster), cluster_rows[start : start + 2000])
    for start in range(0, len(member_rows), 5000):
        session.execute(insert(SearchClusterMember), member_rows[start : start + 5000])
    hold.check()
    topic_summary = topics.generate(session, project, run, cluster_rows, vectors_by_cluster)
    clustered = len({m["keyword_id"] for m in member_rows})
    stability = _stability(session, previous, member_rows) if previous is not None else None
    sizes = [c["size"] for c in cluster_rows]
    summary = {
        "keywords": len(keywords),
        "clusters": len(cluster_rows),
        "clustered": clustered,
        "unclustered": len(keywords) - clustered,
        "carriedLocked": carried_clusters,
        "largest": max(sizes) if sizes else 0,
        "median": int(np.median(sizes)) if sizes else 0,
        "languages": {lang: len(items) for lang, items in languages.items()},
        "topics": topic_summary,
        "stability": stability,
        "seconds": round(time.perf_counter() - started, 2),
    }
    hold.confirm(session)
    run.status = "completed"
    run.summary = summary
    run.progress = {}
    run.finished_at = now()
    run.lease_owner = None
    run.lease_expires_at = None
    run.error = None
    session.flush()
    prune(session, project.id)
    audit(
        session,
        None,
        "clustering.completed",
        organization_id=project.organization_id,
        project_id=project.id,
        target_type="search_run",
        target_id=run.id,
        detail={
            k: summary[k]
            for k in ("keywords", "clusters", "clustered", "unclustered", "carriedLocked", "seconds")
        },
    )
    session.commit()


def _stability(session: Session, previous: SearchRun, member_rows: list[dict]) -> dict:
    """How many keywords kept the same cluster-mates: for each new cluster, the best overlap
    (Jaccard) with a cluster of the previous run."""
    old: dict[uuid.UUID, set] = defaultdict(set)
    for cluster_id, keyword_id in session.execute(
        select(SearchClusterMember.cluster_id, SearchClusterMember.keyword_id).where(
            SearchClusterMember.run_id == previous.id
        )
    ):
        old[cluster_id].add(keyword_id)
    cluster_of_old = {k: c for c, ks in old.items() for k in ks}
    new: dict[uuid.UUID, set] = defaultdict(set)
    for m in member_rows:
        new[m["cluster_id"]].add(m["keyword_id"])
    unchanged = 0
    for members in new.values():
        candidates = {cluster_of_old[k] for k in members if k in cluster_of_old}
        best = max((kt.jaccard(members, old[c]) for c in candidates), default=0.0)
        if best >= 0.8:
            unchanged += 1
    return {"previousRunId": str(previous.id), "clustersLargelyUnchanged": unchanged, "clusters": len(new)}


def prune(session: Session, project_id: uuid.UUID) -> None:
    keep = get_search_settings().cluster_runs_kept
    old = session.scalars(
        select(SearchRun.id)
        .where(
            SearchRun.project_id == project_id,
            SearchRun.kind == "clustering",
            SearchRun.status.in_(("completed", "failed", "cancelled")),
        )
        .order_by(SearchRun.created_at.desc())
        .offset(keep)
    ).all()
    if old:
        session.execute(delete(SearchRun).where(SearchRun.id.in_(old)))


# Reading ---------------------------------------------------------------------------------------


def out_run(run: SearchRun) -> dict:
    return {
        "id": str(run.id),
        "kind": run.kind,
        "status": run.status,
        "algorithm": run.algorithm,
        "params": run.params,
        "summary": run.summary,
        "progress": run.progress,
        "error": run.error,
        "createdAt": iso(run.created_at),
        "startedAt": iso(run.started_at),
        "finishedAt": iso(run.finished_at),
    }


def out_active(session: Session, project: SearchProject) -> dict | None:
    """The grouping that waits or runs, if any, and what a waiting one waits for."""
    run = active_run(session, project.id)
    return out_run(run) | waits(session, run) if run is not None else None


def runs(session: Session, project: SearchProject, limit: int = 30) -> list[dict]:
    return [
        out_run(r)
        for r in session.scalars(
            select(SearchRun)
            .where(SearchRun.project_id == project.id, SearchRun.kind == "clustering")
            .order_by(SearchRun.created_at.desc())
            .limit(limit)
        )
    ]


def _run_for(session: Session, project: SearchProject, run_id: uuid.UUID | None) -> SearchRun | None:
    if run_id is None:
        return latest_run(session, project.id, "clustering")
    run = session.scalar(
        select(SearchRun).where(
            SearchRun.id == run_id, SearchRun.project_id == project.id, SearchRun.kind == "clustering"
        )
    )
    if run is None:
        raise not_found()
    return run


def list_clusters(
    session: Session,
    project: SearchProject,
    *,
    run_id: uuid.UUID | None,
    q: str | None,
    topic_id: uuid.UUID | None,
    unmapped_only: bool,
    sort: str,
    limit: int,
    offset: int,
) -> dict:
    run = _run_for(session, project, run_id)
    latest = latest_run(session, project.id, "clustering")
    active = out_active(session, project)
    base = {
        "run": out_run(run) if run else None,
        "latestRunId": str(latest.id) if latest else None,
        "activeRun": active,
        "editable": run is not None and latest is not None and run.id == latest.id and active is None,
    }
    if run is None:
        return base | {"items": [], "total": 0}
    mapped = (
        select(
            SearchClusterMember.cluster_id,
            func.count(func.distinct(SearchClusterMember.keyword_id)).label("n"),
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
    query = (
        select(SearchCluster, func.coalesce(mapped.c.n, 0).label("mapped"), SearchTopic.name)
        .outerjoin(mapped, mapped.c.cluster_id == SearchCluster.id)
        .outerjoin(SearchTopic, SearchTopic.id == SearchCluster.topic_id)
        .where(SearchCluster.run_id == run.id)
    )
    if q:
        query = query.where(SearchCluster.name.ilike(f"%{escape_like(kt.normalize(q))}%", escape="\\"))
    if topic_id:
        query = query.where(SearchCluster.topic_id == topic_id)
    if unmapped_only:
        query = query.where(func.coalesce(mapped.c.n, 0) == 0)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = {
        "size": (SearchCluster.size.desc(), SearchCluster.name),
        "name": (SearchCluster.name, SearchCluster.id),
        "unmapped": ((SearchCluster.size - func.coalesce(mapped.c.n, 0)).desc(), SearchCluster.name),
    }.get(sort)
    if order is None:
        raise ApiError(422, "invalid_request", "Sort by size, name or unmapped.")
    rows = session.execute(query.order_by(*order).limit(limit).offset(offset)).all()
    ids = [c.id for c, _, _ in rows]
    samples: dict[uuid.UUID, list] = defaultdict(list)
    if ids:
        ranked = (
            select(
                SearchClusterMember.cluster_id,
                SearchKeyword.id,
                SearchKeyword.text,
                SearchClusterMember.similarity,
                func.row_number()
                .over(
                    partition_by=SearchClusterMember.cluster_id,
                    order_by=(SearchClusterMember.similarity.desc().nulls_last(), SearchKeyword.normalized),
                )
                .label("n"),
            )
            .join(SearchKeyword, SearchKeyword.id == SearchClusterMember.keyword_id)
            .where(SearchClusterMember.cluster_id.in_(ids))
            .subquery()
        )
        for cluster_id, keyword_id, text, similarity, _ in session.execute(
            select(ranked).where(ranked.c.n <= 5).order_by(ranked.c.cluster_id, ranked.c.n)
        ):
            samples[cluster_id].append({"id": str(keyword_id), "text": text, "similarity": similarity})
    return base | {
        "items": [
            {
                "id": str(c.id),
                "name": c.name,
                "nameOrigin": c.name_origin,
                "size": c.size,
                "mappedKeywords": mapped_count,
                "locked": c.locked,
                "leadKeywordId": str(c.lead_keyword_id) if c.lead_keyword_id else None,
                "topic": {"id": str(c.topic_id), "name": topic_name} if c.topic_id else None,
                "sample": samples.get(c.id, []),
            }
            for c, mapped_count, topic_name in rows
        ],
        "total": total,
    }


def get_cluster(session: Session, project: SearchProject, cluster_id: uuid.UUID) -> SearchCluster:
    cluster = session.scalar(
        select(SearchCluster).where(SearchCluster.id == cluster_id, SearchCluster.project_id == project.id)
    )
    if cluster is None:
        raise not_found()
    return cluster


def cluster_detail(session: Session, project: SearchProject, cluster: SearchCluster) -> dict:
    run = session.get(SearchRun, cluster.run_id)
    members = session.execute(
        select(SearchClusterMember, SearchKeyword)
        .join(SearchKeyword, SearchKeyword.id == SearchClusterMember.keyword_id)
        .where(SearchClusterMember.cluster_id == cluster.id)
        .order_by(SearchClusterMember.similarity.desc().nulls_last(), SearchKeyword.normalized)
    ).all()
    mapped = set(
        session.scalars(
            select(SearchPageMapping.keyword_id).where(
                SearchPageMapping.keyword_id.in_([k.id for _, k in members]),
                SearchPageMapping.removed_at.is_(None),
            )
        )
    )
    topic = session.get(SearchTopic, cluster.topic_id) if cluster.topic_id else None
    history = session.execute(
        select(AuditEvent, User.display_name)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(
            AuditEvent.organization_id == project.organization_id,
            AuditEvent.target_type == "search_cluster",
            AuditEvent.target_id == str(cluster.id),
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(30)
    ).all()
    latest = latest_run(session, project.id, "clustering")
    return {
        "id": str(cluster.id),
        "name": cluster.name,
        "nameOrigin": cluster.name_origin,
        "size": cluster.size,
        "locked": cluster.locked,
        "runId": str(cluster.run_id),
        "threshold": run.params.get("threshold") if run else None,
        "algorithm": run.algorithm if run else None,
        "editable": latest is not None
        and latest.id == cluster.run_id
        and active_run(session, project.id) is None,
        "leadKeywordId": str(cluster.lead_keyword_id) if cluster.lead_keyword_id else None,
        "topic": {"id": str(topic.id), "name": topic.name} if topic else None,
        "members": [
            {
                "keywordId": str(k.id),
                "text": k.text,
                "similarity": m.similarity,
                "assigned": m.assigned,
                "isLead": k.id == cluster.lead_keyword_id,
                "intent": k.intent,
                "mapped": k.id in mapped,
            }
            for m, k in members
        ],
        "history": [
            {"action": e.action, "at": iso(e.created_at), "by": name, "detail": e.detail}
            for e, name in history
        ],
    }


# Editing ---------------------------------------------------------------------------------------


def _editable(session: Session, project: SearchProject, cluster: SearchCluster | None = None) -> SearchRun:
    if active_run(session, project.id) is not None:
        raise ApiError(
            409,
            "run_in_progress",
            "The keywords are being grouped right now. Wait until that is done before editing groups.",
        )
    latest = latest_run(session, project.id, "clustering")
    if latest is None:
        raise ApiError(409, "no_clusters", "Group the keywords first.")
    if cluster is not None and cluster.run_id != latest.id:
        raise ApiError(409, "old_run", "Only the latest groups can be edited; older ones are history.")
    return latest


def _resimilarity(session: Session, cluster: SearchCluster) -> None:
    """After a manual edit: the lead stays if it is still a member (otherwise the member most similar
    to the old lead takes its place), and every member's similarity to the lead is worked out again."""
    rows = session.execute(
        select(SearchClusterMember, SearchKeyword.normalized, SearchKeyword.language)
        .join(SearchKeyword, SearchKeyword.id == SearchClusterMember.keyword_id)
        .where(SearchClusterMember.cluster_id == cluster.id)
        .order_by(SearchClusterMember.similarity.desc().nulls_last(), SearchKeyword.normalized)
    ).all()
    if not rows:
        session.delete(cluster)
        return
    ids = [m.keyword_id for m, _, _ in rows]
    if cluster.lead_keyword_id not in ids:
        cluster.lead_keyword_id = ids[0]
        if cluster.name_origin == "generated":
            cluster.name = rows[0][1]
    lead_text, lead_language = next(
        (t, lang) for m, t, lang in rows if m.keyword_id == cluster.lead_keyword_id
    )
    for member, normalized, _language in rows:
        member.similarity = (
            1.0
            if member.keyword_id == cluster.lead_keyword_id
            else kt.pair_similarity(lead_text, normalized, lead_language)
        )
    cluster.size = len(rows)
    cluster.locked = True
    cluster.updated_at = now()


def _detach(session: Session, run: SearchRun, keyword_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Takes keywords out of their clusters in a run. Returns the clusters they left."""
    left = set(
        session.scalars(
            select(SearchClusterMember.cluster_id).where(
                SearchClusterMember.run_id == run.id, SearchClusterMember.keyword_id.in_(keyword_ids)
            )
        )
    )
    session.execute(
        delete(SearchClusterMember).where(
            SearchClusterMember.run_id == run.id, SearchClusterMember.keyword_id.in_(keyword_ids)
        )
    )
    return left


def _project_keywords(session: Session, project: SearchProject, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    found = list(
        session.scalars(
            select(SearchKeyword.id).where(SearchKeyword.project_id == project.id, SearchKeyword.id.in_(ids))
        )
    )
    if len(found) != len(set(ids)):
        raise ApiError(422, "unknown_keywords", "Some keywords are not in this project.")
    return found


def _attach(
    session: Session, access: OrgAccess, cluster: SearchCluster, keyword_ids: list[uuid.UUID]
) -> None:
    if not keyword_ids:
        return
    at = now()
    session.execute(
        insert(SearchClusterMember),
        [
            {
                "cluster_id": cluster.id,
                "keyword_id": keyword_id,
                "organization_id": cluster.organization_id,
                "project_id": cluster.project_id,
                "run_id": cluster.run_id,
                "similarity": None,
                "assigned": "manual",
                "assigned_by": access.principal.user.id,
                "assigned_at": at,
            }
            for keyword_id in keyword_ids
        ],
    )


def _refresh_left(session: Session, left: set[uuid.UUID], keep: uuid.UUID | None = None) -> None:
    for cluster_id in left:
        if cluster_id == keep:
            continue
        other = session.get(SearchCluster, cluster_id)
        if other is not None:
            _resimilarity(session, other)


def update_cluster(
    session: Session, access: OrgAccess, project: SearchProject, cluster: SearchCluster, body
) -> dict:
    _editable(session, project, cluster)
    changed = {}
    if body.name is not None:
        name = " ".join(body.name.split())
        if name and name != cluster.name:
            changed["name"] = {"from": cluster.name, "to": name}
            cluster.name = name
            cluster.name_origin = "manual"
    if body.clear_topic:
        if cluster.topic_id is not None:
            changed["topic"] = {"from": str(cluster.topic_id), "to": None}
            cluster.topic_id = None
    elif body.topic_id is not None and body.topic_id != cluster.topic_id:
        topic = session.scalar(
            select(SearchTopic).where(
                SearchTopic.id == body.topic_id,
                SearchTopic.project_id == project.id,
                SearchTopic.archived_at.is_(None),
            )
        )
        if topic is None:
            raise ApiError(422, "invalid_topic", "Choose an active topic of this project.")
        changed["topic"] = {"from": str(cluster.topic_id) if cluster.topic_id else None, "to": str(topic.id)}
        cluster.topic_id = topic.id
    if body.locked is not None and body.locked != cluster.locked:
        changed["locked"] = body.locked
    cluster.locked = body.locked if body.locked is not None else (cluster.locked or bool(changed))
    cluster.updated_at = now()
    audit(
        session,
        access,
        "cluster.updated",
        project_id=project.id,
        target_type="search_cluster",
        target_id=cluster.id,
        detail=changed,
    )
    session.commit()
    return cluster_detail(session, project, cluster)


def change_members(
    session: Session, access: OrgAccess, project: SearchProject, cluster: SearchCluster, body
) -> dict:
    run = _editable(session, project, cluster)
    add = _project_keywords(session, project, body.add) if body.add else []
    remove = _project_keywords(session, project, body.remove) if body.remove else []
    left = _detach(session, run, add) if add else set()
    if remove:
        session.execute(
            delete(SearchClusterMember).where(
                SearchClusterMember.cluster_id == cluster.id, SearchClusterMember.keyword_id.in_(remove)
            )
        )
    _attach(session, access, cluster, add)
    session.flush()
    _refresh_left(session, left, keep=cluster.id)
    _resimilarity(session, cluster)
    audit(
        session,
        access,
        "cluster.members_changed",
        project_id=project.id,
        target_type="search_cluster",
        target_id=cluster.id,
        detail={
            "added": len(add),
            "removed": len(remove),
            "from": [str(c) for c in left if c != cluster.id][:20],
        },
    )
    session.commit()
    if session.get(SearchCluster, cluster.id) is None:
        return {"deleted": True}
    return cluster_detail(session, project, cluster)


def create_cluster(session: Session, access: OrgAccess, project: SearchProject, body) -> dict:
    run = _editable(session, project)
    ids = _project_keywords(session, project, body.keyword_ids)
    topic_id = None
    if body.topic_id is not None:
        topic = session.scalar(
            select(SearchTopic).where(
                SearchTopic.id == body.topic_id,
                SearchTopic.project_id == project.id,
                SearchTopic.archived_at.is_(None),
            )
        )
        if topic is None:
            raise ApiError(422, "invalid_topic", "Choose an active topic of this project.")
        topic_id = topic.id
    left = _detach(session, run, ids)
    cluster = SearchCluster(
        organization_id=project.organization_id,
        project_id=project.id,
        run_id=run.id,
        topic_id=topic_id,
        name=" ".join(body.name.split()),
        name_origin="manual",
        lead_keyword_id=body.keyword_ids[0],
        size=0,
        locked=True,
    )
    session.add(cluster)
    session.flush()
    _attach(session, access, cluster, ids)
    session.flush()
    _refresh_left(session, left)
    _resimilarity(session, cluster)
    audit(
        session,
        access,
        "cluster.created",
        project_id=project.id,
        target_type="search_cluster",
        target_id=cluster.id,
        detail={"name": cluster.name, "keywords": len(ids)},
    )
    session.commit()
    return cluster_detail(session, project, cluster)


def merge(
    session: Session, access: OrgAccess, project: SearchProject, cluster: SearchCluster, into_id: uuid.UUID
) -> dict:
    _editable(session, project, cluster)
    target = get_cluster(session, project, into_id)
    if target.id == cluster.id or target.run_id != cluster.run_id:
        raise ApiError(422, "invalid_merge", "Choose another of the latest groups.")
    moved = list(
        session.scalars(
            select(SearchClusterMember.keyword_id).where(SearchClusterMember.cluster_id == cluster.id)
        )
    )
    session.execute(delete(SearchClusterMember).where(SearchClusterMember.cluster_id == cluster.id))
    _attach(session, access, target, moved)
    name = cluster.name
    session.delete(cluster)
    session.flush()
    _resimilarity(session, target)
    audit(
        session,
        access,
        "cluster.merged",
        project_id=project.id,
        target_type="search_cluster",
        target_id=target.id,
        detail={"merged": name, "keywords": len(moved)},
    )
    session.commit()
    return cluster_detail(session, project, target)


def delete_cluster(
    session: Session, access: OrgAccess, project: SearchProject, cluster: SearchCluster
) -> None:
    _editable(session, project, cluster)
    audit(
        session,
        access,
        "cluster.deleted",
        project_id=project.id,
        target_type="search_cluster",
        target_id=cluster.id,
        detail={"name": cluster.name, "keywords": cluster.size},
    )
    session.delete(cluster)
    session.commit()
