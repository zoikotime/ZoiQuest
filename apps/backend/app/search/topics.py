"""Topic intelligence: main topics and subtopics over the project's clusters.

Generated topics group clusters whose centroids (the average of their keywords' vectors) are at
least TOPIC_THRESHOLD similar, with the same lead method as clustering, and are named after the word
or pair of words found in the most of their keywords. A generated topic describes how the project's
keywords group together. It says nothing about how often people search, nor about what a website
covers.

People can add topics and subtopics (two levels), rename, lock and archive them, and move clusters
between them. Each clustering run archives the generated topics nobody locked (they stay as history)
and generates new ones; manual and locked topics are kept.

Coverage of a topic: its keywords, those mapped to a page by a user, and those with Search Console
impressions in the last 28 synced days. Overlap of two topics: the weighted Jaccard similarity of the
words in their keywords.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from typing import TYPE_CHECKING

from sqlalchemy import distinct, func, select, update
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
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
from app.search import gsc
from app.search import text as kt
from app.search.common import audit, iso, latest_run, not_found, now
from app.search.performance import linked_property, window

if TYPE_CHECKING:
    from scipy import sparse

TOPIC_THRESHOLD = 0.25


def topic_name(texts: list[str], language: str) -> str:
    """The pair of words in at least 60% of the keywords, else the word in the most of them, shown
    in its most common spelling."""
    singles: Counter = Counter()
    pairs: Counter = Counter()
    spelling: dict[str, Counter] = defaultdict(Counter)
    for text in texts:
        words = kt.content_tokens(text, language)
        base = [kt.singular(w, language) for w in words]
        for word, root in zip(words, base, strict=True):
            spelling[root][word] += 1
        singles.update(set(base))
        pairs.update({f"{a} {b}" for a, b in zip(base, base[1:], strict=False)})

    def shown(root_phrase: str) -> str:
        return " ".join(
            spelling[r].most_common(1)[0][0] if spelling[r] else r for r in root_phrase.split(" ")
        )

    if pairs:
        pair, count = sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        if count >= 0.6 * len(texts):
            return shown(pair)
    if singles:
        return shown(sorted(singles.items(), key=lambda kv: (-kv[1], kv[0]))[0][0])
    return texts[0] if texts else "topic"


def _unique_name(taken: set[str], name: str) -> str:
    name = name[:110]
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate, n = f"{name} {n}", n + 1
    taken.add(candidate.lower())
    return candidate


def centroids(vectors: kt.Vectors, clusters: list[list[int]]) -> sparse.csr_matrix:
    """The average direction of each cluster's keywords, a row of length 1 for each. Only one row at a
    time is written out in full: a table of all of them takes 1.3 GB for 10,000 varied keywords (2,500
    clusters by 67,000 word features, measured)."""
    import numpy as np
    from scipy import sparse

    rows = []
    for members in clusters:
        row = np.asarray(vectors.matrix[members].sum(axis=0))
        norm = np.linalg.norm(row, axis=1)[0]
        rows.append(sparse.csr_matrix(row / (norm if norm != 0 else 1.0)))
    return sparse.vstack(rows, format="csr")


def generate(
    session: Session,
    project: SearchProject,
    run: SearchRun,
    cluster_rows: list[dict],
    vectors_by_cluster: dict[uuid.UUID, tuple[str, list[int], kt.Vectors, list[str]]],
) -> dict:
    """Archives the unlocked generated topics and groups the run's new clusters into new ones."""
    import numpy as np

    at = now()
    stale = list(
        session.scalars(
            select(SearchTopic.id).where(
                SearchTopic.project_id == project.id,
                SearchTopic.origin == "generated",
                SearchTopic.locked.is_(False),
                SearchTopic.archived_at.is_(None),
            )
        )
    )
    if stale:
        session.execute(update(SearchTopic).where(SearchTopic.parent_id.in_(stale)).values(parent_id=None))
        session.execute(update(SearchTopic).where(SearchTopic.id.in_(stale)).values(archived_at=at))
    taken = {
        n.lower()
        for n in session.scalars(
            select(SearchTopic.name).where(
                SearchTopic.project_id == project.id, SearchTopic.archived_at.is_(None)
            )
        )
    }
    by_language: dict[str, list[uuid.UUID]] = defaultdict(list)
    for cluster_id, (language, _, _, _) in vectors_by_cluster.items():
        by_language[language].append(cluster_id)
    sizes = {c["id"]: c["size"] for c in cluster_rows}
    created = 0
    grouped = 0
    for language, cluster_ids in sorted(by_language.items()):
        if len(cluster_ids) < 2:
            continue
        cluster_ids.sort(key=lambda c: (-sizes[c], str(c)))
        vectors = vectors_by_cluster[cluster_ids[0]][2]
        rows = centroids(vectors, [vectors_by_cluster[c][1] for c in cluster_ids])
        found = kt.matrix_neighbours(rows, TOPIC_THRESHOLD, limit=200)
        order = sorted(range(len(cluster_ids)), key=lambda i: (-len(found[i]), -sizes[cluster_ids[i]], i))
        assigned = np.zeros(len(cluster_ids), dtype=bool)
        for i in order:
            if assigned[i]:
                continue
            members = [j for j, _ in found[i] if not assigned[j]]
            if not members:
                continue
            group = [i, *members]
            for j in group:
                assigned[j] = True
            texts = []
            for j in group:
                _, member_rows, _, all_texts = vectors_by_cluster[cluster_ids[j]]
                texts.extend(all_texts[m] for m in member_rows)
            topic = SearchTopic(
                organization_id=project.organization_id,
                project_id=project.id,
                name=_unique_name(taken, topic_name(texts, language)),
                origin="generated",
            )
            session.add(topic)
            session.flush()
            session.execute(
                update(SearchCluster)
                .where(SearchCluster.id.in_([cluster_ids[j] for j in group]))
                .values(topic_id=topic.id)
            )
            created += 1
            grouped += len(group)
    return {
        "generated": created,
        "clustersInTopics": grouped,
        "archivedGenerated": len(stale),
        "threshold": TOPIC_THRESHOLD,
    }


# Reading ---------------------------------------------------------------------------------------


def _active_topics(session: Session, project: SearchProject) -> list[SearchTopic]:
    return list(
        session.scalars(
            select(SearchTopic)
            .where(SearchTopic.project_id == project.id, SearchTopic.archived_at.is_(None))
            .order_by(SearchTopic.name)
        )
    )


def _counts(session: Session, project: SearchProject, run: SearchRun | None) -> dict[uuid.UUID, dict]:
    """Per topic, directly: clusters, keywords, mapped keywords and measured keywords."""
    counts: dict[uuid.UUID, dict] = defaultdict(
        lambda: {"clusters": 0, "keywords": 0, "mapped": 0, "measured": None}
    )
    if run is None:
        return counts
    m, c = SearchClusterMember, SearchCluster
    for topic_id, clusters, keywords in session.execute(
        select(c.topic_id, func.count(distinct(c.id)), func.count(distinct(m.keyword_id)))
        .join(m, m.cluster_id == c.id)
        .where(c.run_id == run.id, c.topic_id.is_not(None))
        .group_by(c.topic_id)
    ):
        counts[topic_id].update(clusters=clusters, keywords=keywords)
    for topic_id, mapped in session.execute(
        select(c.topic_id, func.count(distinct(m.keyword_id)))
        .join(m, m.cluster_id == c.id)
        .join(
            SearchPageMapping,
            (SearchPageMapping.keyword_id == m.keyword_id) & SearchPageMapping.removed_at.is_(None),
        )
        .where(c.run_id == run.id, c.topic_id.is_not(None))
        .group_by(c.topic_id)
    ):
        counts[topic_id]["mapped"] = mapped
    prop = linked_property(session, project)
    span = window(prop)
    if prop is not None and span is not None:
        p = SearchPerformanceRow
        measured = dict(
            session.execute(
                select(c.topic_id, func.count(distinct(m.keyword_id)))
                .join(m, m.cluster_id == c.id)
                .join(SearchKeyword, SearchKeyword.id == m.keyword_id)
                .join(p, p.query_normalized == SearchKeyword.normalized)
                .where(
                    c.run_id == run.id,
                    c.topic_id.is_not(None),
                    p.property_id == prop.id,
                    p.grouping == "query",
                    p.period_start.between(*span),
                )
                .group_by(c.topic_id)
            ).all()
        )
        for topic_id in list(counts):
            counts[topic_id]["measured"] = measured.get(topic_id, 0)
    return counts


def _rolled(topics: list[SearchTopic], counts: dict) -> dict[uuid.UUID, dict]:
    """Main topics include their subtopics' figures."""
    rolled = {
        t.id: dict(counts.get(t.id, {"clusters": 0, "keywords": 0, "mapped": 0, "measured": None}))
        for t in topics
    }
    for t in topics:
        if t.parent_id is not None and t.parent_id in rolled:
            parent = rolled[t.parent_id]
            child = counts.get(t.id)
            if child:
                for key in ("clusters", "keywords", "mapped"):
                    parent[key] += child[key]
                if child["measured"] is not None:
                    parent["measured"] = (parent["measured"] or 0) + child["measured"]
    return rolled


def out_topic(t: SearchTopic, figures: dict) -> dict:
    return {
        "id": str(t.id),
        "name": t.name,
        "origin": t.origin,
        "locked": t.locked,
        "parentId": str(t.parent_id) if t.parent_id else None,
        "archivedAt": iso(t.archived_at),
        "createdAt": iso(t.created_at),
        "clusters": figures.get("clusters", 0),
        "keywords": figures.get("keywords", 0),
        "mappedKeywords": figures.get("mapped", 0),
        "measuredKeywords": figures.get("measured"),
    }


def coverage(session: Session, project: SearchProject, limit: int | None = None) -> list[dict]:
    topics = _active_topics(session, project)
    run = latest_run(session, project.id, "clustering")
    rolled = _rolled(topics, _counts(session, project, run))
    mains = [t for t in topics if t.parent_id is None]
    mains.sort(key=lambda t: (-rolled[t.id]["keywords"], t.name))
    if limit is not None:
        mains = mains[:limit]
    return [out_topic(t, rolled[t.id]) for t in mains]


def tree(session: Session, project: SearchProject, include_archived: bool) -> dict:
    topics = _active_topics(session, project)
    run = latest_run(session, project.id, "clustering")
    counts = _counts(session, project, run)
    rolled = _rolled(topics, counts)
    children: dict[uuid.UUID, list] = defaultdict(list)
    for t in topics:
        if t.parent_id is not None:
            children[t.parent_id].append(out_topic(t, counts.get(t.id, {})))
    mains = [t for t in topics if t.parent_id is None]
    mains.sort(key=lambda t: (-rolled[t.id]["keywords"], t.name))
    unassigned = None
    if run is not None:
        unassigned = session.scalar(
            select(func.count()).where(SearchCluster.run_id == run.id, SearchCluster.topic_id.is_(None))
        )
    archived = []
    if include_archived:
        archived = [
            out_topic(t, {})
            for t in session.scalars(
                select(SearchTopic)
                .where(SearchTopic.project_id == project.id, SearchTopic.archived_at.is_not(None))
                .order_by(SearchTopic.archived_at.desc())
                .limit(200)
            )
        ]
    prop = linked_property(session, project)
    span = window(prop)
    return {
        "runId": str(run.id) if run else None,
        "threshold": TOPIC_THRESHOLD,
        "items": [out_topic(t, rolled[t.id]) | {"subtopics": children.get(t.id, [])} for t in mains],
        "clustersWithoutTopic": unassigned,
        "archived": archived,
        "measuredAvailable": prop is not None,
        # The days the measured counts cover; None when nothing was counted.
        "measuredPeriod": None
        if run is None or prop is None or span is None
        else {
            "start": iso(span[0]),
            "end": iso(span[1]),
            "recentDays": gsc.recent_days(session, prop.id, *span),
        },
    }


def get_topic(session: Session, project: SearchProject, topic_id: uuid.UUID) -> SearchTopic:
    topic = session.scalar(
        select(SearchTopic).where(SearchTopic.id == topic_id, SearchTopic.project_id == project.id)
    )
    if topic is None:
        raise not_found()
    return topic


def _terms(session: Session, run: SearchRun) -> dict[uuid.UUID, Counter]:
    terms: dict[uuid.UUID, Counter] = defaultdict(Counter)
    for topic_id, normalized, language in session.execute(
        select(SearchCluster.topic_id, SearchKeyword.normalized, SearchKeyword.language)
        .join(SearchClusterMember, SearchClusterMember.cluster_id == SearchCluster.id)
        .join(SearchKeyword, SearchKeyword.id == SearchClusterMember.keyword_id)
        .where(SearchCluster.run_id == run.id, SearchCluster.topic_id.is_not(None))
    ):
        terms[topic_id].update(kt.singular(w, language) for w in kt.content_tokens(normalized, language))
    return terms


def overlap(a: Counter, b: Counter) -> float:
    keys = a.keys() | b.keys()
    top = sum(min(a[k], b[k]) for k in keys)
    bottom = sum(max(a[k], b[k]) for k in keys)
    return round(top / bottom, 3) if bottom else 0.0


def topic_detail(session: Session, project: SearchProject, topic: SearchTopic) -> dict:
    run = latest_run(session, project.id, "clustering")
    topics = _active_topics(session, project)
    counts = _counts(session, project, run)
    rolled = _rolled(topics, counts)
    family = [topic.id] + [t.id for t in topics if t.parent_id == topic.id]
    clusters = []
    related = []
    if run is not None:
        clusters = [
            {"id": str(c.id), "name": c.name, "size": c.size, "topicId": str(c.topic_id), "locked": c.locked}
            for c in session.scalars(
                select(SearchCluster)
                .where(SearchCluster.run_id == run.id, SearchCluster.topic_id.in_(family))
                .order_by(SearchCluster.size.desc(), SearchCluster.name)
            )
        ]
        terms = _terms(session, run)
        mine = Counter()
        for topic_id in family:
            mine.update(terms.get(topic_id, Counter()))
        names = {t.id: t for t in topics}
        for other_id, other_terms in terms.items():
            if other_id in family or other_id not in names:
                continue
            value = overlap(mine, other_terms)
            if value >= 0.1:
                related.append({"id": str(other_id), "name": names[other_id].name, "overlap": value})
        related.sort(key=lambda r: (-r["overlap"], r["name"]))
        top_terms = [{"term": w, "keywords": n} for w, n in mine.most_common(12)]
    else:
        top_terms = []
    parent = session.get(SearchTopic, topic.parent_id) if topic.parent_id else None
    history = session.execute(
        select(AuditEvent, User.display_name)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(
            AuditEvent.organization_id == project.organization_id,
            AuditEvent.target_type == "search_topic",
            AuditEvent.target_id == str(topic.id),
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(30)
    ).all()
    figures = rolled.get(topic.id) or counts.get(topic.id, {})
    return out_topic(topic, figures) | {
        "parent": {"id": str(parent.id), "name": parent.name} if parent else None,
        "subtopics": [out_topic(t, counts.get(t.id, {})) for t in topics if t.parent_id == topic.id],
        "clusterList": clusters,
        "related": related[:8],
        "topTerms": top_terms,
        "history": [
            {"action": e.action, "at": iso(e.created_at), "by": n, "detail": e.detail} for e, n in history
        ],
    }


# Editing ---------------------------------------------------------------------------------------


def _name_free(
    session: Session, project: SearchProject, name: str, other_than: uuid.UUID | None = None
) -> bool:
    query = select(SearchTopic.id).where(
        SearchTopic.project_id == project.id,
        SearchTopic.archived_at.is_(None),
        func.lower(SearchTopic.name) == name.lower(),
    )
    if other_than is not None:
        query = query.where(SearchTopic.id != other_than)
    return session.scalar(query) is None


def _valid_parent(
    session: Session, project: SearchProject, parent_id: uuid.UUID, topic: SearchTopic | None
) -> SearchTopic:
    parent = session.scalar(
        select(SearchTopic).where(
            SearchTopic.id == parent_id,
            SearchTopic.project_id == project.id,
            SearchTopic.archived_at.is_(None),
        )
    )
    if parent is None or parent.parent_id is not None:
        raise ApiError(422, "invalid_parent", "A subtopic's parent must be an active main topic.")
    if topic is not None:
        if parent.id == topic.id:
            raise ApiError(422, "invalid_parent", "A topic cannot be its own parent.")
        has_children = session.scalar(
            select(SearchTopic.id).where(SearchTopic.parent_id == topic.id, SearchTopic.archived_at.is_(None))
        )
        if has_children:
            raise ApiError(
                422, "invalid_parent", "A topic with subtopics cannot become a subtopic (two levels only)."
            )
    return parent


def create_topic(session: Session, access: OrgAccess, project: SearchProject, body) -> dict:
    name = " ".join(body.name.split())
    if not _name_free(session, project, name):
        raise ApiError(409, "name_taken", "An active topic with that name already exists.")
    parent = _valid_parent(session, project, body.parent_id, None) if body.parent_id else None
    topic = SearchTopic(
        organization_id=project.organization_id,
        project_id=project.id,
        parent_id=parent.id if parent else None,
        name=name,
        origin="manual",
        locked=True,
        created_by=access.principal.user.id,
    )
    session.add(topic)
    session.flush()
    audit(
        session,
        access,
        "topic.created",
        project_id=project.id,
        target_type="search_topic",
        target_id=topic.id,
        detail={"name": name, "parentId": str(parent.id) if parent else None},
    )
    session.commit()
    return topic_detail(session, project, topic)


def update_topic(
    session: Session, access: OrgAccess, project: SearchProject, topic: SearchTopic, body
) -> dict:
    changed: dict = {}
    if body.archived is False and topic.archived_at is not None:
        if not _name_free(session, project, topic.name, topic.id):
            raise ApiError(
                409, "name_taken", "An active topic with that name exists; rename one of them first."
            )
        topic.archived_at = None
        changed["archived"] = False
    if body.name is not None:
        name = " ".join(body.name.split())
        if name != topic.name:
            if not _name_free(session, project, name, topic.id):
                raise ApiError(409, "name_taken", "An active topic with that name already exists.")
            changed["name"] = {"from": topic.name, "to": name}
            topic.name = name
            topic.locked = True
    if body.clear_parent and topic.parent_id is not None:
        changed["parent"] = None
        topic.parent_id = None
    elif body.parent_id is not None and body.parent_id != topic.parent_id:
        parent = _valid_parent(session, project, body.parent_id, topic)
        changed["parent"] = str(parent.id)
        topic.parent_id = parent.id
        topic.locked = True
    if body.locked is not None and body.locked != topic.locked:
        changed["locked"] = body.locked
        topic.locked = body.locked
    if body.archived is True and topic.archived_at is None:
        topic.archived_at = now()
        changed["archived"] = True
        session.execute(update(SearchTopic).where(SearchTopic.parent_id == topic.id).values(parent_id=None))
        run = latest_run(session, project.id, "clustering")
        if run is not None:
            session.execute(
                update(SearchCluster)
                .where(SearchCluster.run_id == run.id, SearchCluster.topic_id == topic.id)
                .values(topic_id=None)
            )
    topic.updated_at = now()
    audit(
        session,
        access,
        "topic.updated",
        project_id=project.id,
        target_type="search_topic",
        target_id=topic.id,
        detail=changed,
    )
    session.commit()
    return topic_detail(session, project, topic)


def assign_clusters(
    session: Session,
    access: OrgAccess,
    project: SearchProject,
    topic: SearchTopic,
    cluster_ids: list[uuid.UUID],
) -> dict:
    from app.search.clustering import _editable

    if topic.archived_at is not None:
        raise ApiError(422, "archived", "Restore the topic before adding keyword groups to it.")
    run = _editable(session, project)
    result = session.execute(
        update(SearchCluster)
        .where(SearchCluster.run_id == run.id, SearchCluster.id.in_(cluster_ids))
        .values(topic_id=topic.id, locked=True, updated_at=now())
    )
    if (result.rowcount or 0) != len(set(cluster_ids)):
        session.rollback()
        raise ApiError(422, "unknown_clusters", "Choose from the latest keyword groups.")
    topic.locked = True
    audit(
        session,
        access,
        "topic.clusters_assigned",
        project_id=project.id,
        target_type="search_topic",
        target_id=topic.id,
        detail={"clusters": len(cluster_ids)},
    )
    session.commit()
    return topic_detail(session, project, topic)
