"""Retention: which crawls keep their stored pages, and for how long their summaries are kept.

For each site:
- Owned: the stored pages of the latest completed crawls (5 by default) are kept, plus the pinned
  baseline, whatever its age. Older completed crawls lose their pages.
- Public: the latest 3 completed crawls keep their pages, but for at most 90 days.
- Failed and cancelled crawls keep their pages for 30 days (owned) or 7 days (public).
- When a crawl loses its pages, its summary stays: status, counts, coverage, the address list and
  sitemaps. Summaries are removed after 24 months (owned) or 12 months (public). A pinned crawl,
  and a crawl that still has its pages, keeps its summary.
- Running, queued, paused and cancelling crawls are never touched.

Removing a crawl's pages deletes its page snapshots (with their links and images) and then the
content references that no other snapshot uses, under the same locks the crawl writer holds, so a
reference is never removed while a crawl is about to use it. The files go to the content store's
trash at the next sweep and are deleted after the grace period. Each crawl is handled in its own
transaction: an interrupted clean-up leaves every crawl either untouched or fully handled.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import and_, delete, exists, func, select, union_all
from sqlalchemy.orm import Session

from app import audit
from app.models import ContentBlob, Crawl, LinkCheck, PageImage, PageLink, PageRender, PageSnapshot
from app.storage import accounting

FINAL_STATUSES = ("completed", "failed", "cancelled")
UNFINISHED = ("failed", "cancelled")


@dataclass(frozen=True)
class Policy:
    full_crawls: int  # completed crawls per site whose pages are kept (the pinned one not counted)
    full_days: int | None  # pages of completed crawls older than this are removed (None: no limit)
    unfinished_days: int  # pages of failed or cancelled crawls
    summary_days: int  # summaries of crawls without pages


def policies(settings) -> dict[str, Policy]:
    return {
        "owned": Policy(
            settings.retention_owned_full_crawls,
            None,
            settings.retention_owned_unfinished_days,
            settings.retention_owned_summary_days,
        ),
        "public": Policy(
            settings.retention_public_full_crawls,
            settings.retention_public_full_days,
            settings.retention_public_unfinished_days,
            settings.retention_public_summary_days,
        ),
    }


@dataclass(frozen=True)
class PagesToRemove:
    crawl_id: uuid.UUID
    organization_id: uuid.UUID
    mode: str
    reason: str  # beyond_kept, expired or unfinished_expired


@dataclass
class Plan:
    pages: list[PagesToRemove] = field(default_factory=list)
    summaries: list[uuid.UUID] = field(default_factory=list)


def _ended():
    return func.coalesce(Crawl.finished_at, Crawl.created_at)


def _has_pages():
    return exists().where(PageSnapshot.crawl_id == Crawl.id)


def plan(session: Session, settings, now: datetime) -> Plan:
    """What the policy removes now. Changes nothing."""
    result = Plan()
    for mode, policy in policies(settings).items():
        rank = (
            func.row_number()
            .over(partition_by=Crawl.site_id, order_by=(_ended().desc(), Crawl.id.desc()))
            .label("rank")
        )
        completed = session.execute(
            select(Crawl.id, Crawl.organization_id, _ended(), rank).where(
                Crawl.mode == mode,
                Crawl.status == "completed",
                Crawl.pinned_at.is_(None),
                _has_pages(),
            )
        ).all()
        for crawl_id, org, ended, position in completed:
            if position > policy.full_crawls:
                result.pages.append(PagesToRemove(crawl_id, org, mode, "beyond_kept"))
            elif policy.full_days is not None and ended < now - timedelta(days=policy.full_days):
                result.pages.append(PagesToRemove(crawl_id, org, mode, "expired"))
        unfinished = session.execute(
            select(Crawl.id, Crawl.organization_id).where(
                Crawl.mode == mode,
                Crawl.status.in_(UNFINISHED),
                _ended() < now - timedelta(days=policy.unfinished_days),
                _has_pages(),
            )
        ).all()
        result.pages += [PagesToRemove(i, org, mode, "unfinished_expired") for i, org in unfinished]
        result.summaries += session.scalars(
            select(Crawl.id).where(
                Crawl.mode == mode,
                Crawl.status.in_(FINAL_STATUSES),
                Crawl.pinned_at.is_(None),
                _ended() < now - timedelta(days=policy.summary_days),
                ~_has_pages(),
            )
        ).all()
    result.pages.sort(key=lambda p: (str(p.organization_id), p.mode, str(p.crawl_id)))
    result.summaries.sort(key=str)
    return result


@dataclass
class Released:
    pages: int = 0
    links: int = 0
    images: int = 0
    content: int = 0
    bytes: int = 0


def preview(session: Session, plan_: Plan) -> Released:
    """What removing the planned pages would release, without changing anything."""
    ids = [p.crawl_id for p in plan_.pages]
    if not ids:
        return Released()
    snapshots = select(PageSnapshot.id).where(PageSnapshot.crawl_id.in_(ids))
    pages = session.scalar(select(func.count()).select_from(snapshots.subquery()))
    links = session.scalar(select(func.count(PageLink.id)).where(PageLink.snapshot_id.in_(snapshots)))
    images = session.scalar(select(func.count(PageImage.id)).where(PageImage.snapshot_id.in_(snapshots)))
    used = union_all(
        select(PageSnapshot.html_blob_id.label("blob_id")).where(PageSnapshot.crawl_id.in_(ids)),
        select(PageSnapshot.markdown_blob_id).where(
            PageSnapshot.crawl_id.in_(ids), PageSnapshot.markdown_blob_id.is_not(None)
        ),
    ).subquery()
    elsewhere = exists().where(
        PageSnapshot.crawl_id.not_in(ids),
        (PageSnapshot.html_blob_id == ContentBlob.id) | (PageSnapshot.markdown_blob_id == ContentBlob.id),
    ) | exists().where(Crawl.robots_blob_id == ContentBlob.id)  # a crawl's copy of robots.txt
    content, size = session.execute(
        select(func.count(ContentBlob.id), func.coalesce(func.sum(ContentBlob.stored_bytes), 0)).where(
            ContentBlob.id.in_(select(used.c.blob_id)), ~elsewhere
        )
    ).one()
    return Released(pages, links, images, content, int(size))


def remove_pages(session: Session, item: PagesToRemove, now: datetime) -> Released | None:
    """Removes one crawl's stored pages and the content only they used, and commits. Returns None,
    changing nothing, when the crawl no longer qualifies (it was pinned or removed meanwhile)."""
    accounting.lock_usage(session, item.organization_id, item.mode)
    crawl = session.scalar(
        select(Crawl)
        .where(
            Crawl.id == item.crawl_id,
            Crawl.organization_id == item.organization_id,
            Crawl.mode == item.mode,
        )
        .with_for_update()
        .execution_options(populate_existing=True)  # the locked row as it is now, not a loaded copy
    )
    if crawl is None or crawl.pinned_at is not None or crawl.status not in FINAL_STATUSES:
        session.rollback()
        return None
    snapshots = select(PageSnapshot.id).where(PageSnapshot.crawl_id == crawl.id)
    released = Released(
        links=session.scalar(select(func.count(PageLink.id)).where(PageLink.snapshot_id.in_(snapshots))),
        images=session.scalar(select(func.count(PageImage.id)).where(PageImage.snapshot_id.in_(snapshots))),
    )
    candidates: set[int] = set()
    for html_id, markdown_id in session.execute(
        select(PageSnapshot.html_blob_id, PageSnapshot.markdown_blob_id).where(
            PageSnapshot.crawl_id == crawl.id
        )
    ):
        candidates.add(html_id)
        if markdown_id is not None:
            candidates.add(markdown_id)
    # Links and images go with their snapshots (ON DELETE CASCADE).
    released.pages = session.execute(
        delete(PageSnapshot).where(
            PageSnapshot.crawl_id == crawl.id, PageSnapshot.organization_id == crawl.organization_id
        )
    ).rowcount
    # What rendering and the link and image checks recorded about those pages goes with them.
    for model in (PageRender, LinkCheck):
        session.execute(
            delete(model).where(model.crawl_id == crawl.id, model.organization_id == crawl.organization_id)
        )
    freed = accounting.release_blobs(session, crawl.organization_id, crawl.mode, candidates=candidates)
    released.content, released.bytes = len(freed), sum(size for _sha, size in freed)
    crawl.pages_removed_at = now
    audit.record(
        session,
        action="crawl.pages_removed",
        outcome="succeeded",
        organization_id=crawl.organization_id,
        actor_user_id=None,
        target_type="crawl",
        target_id=crawl.id,
        detail={
            "reason": item.reason,
            "pages": released.pages,
            "content_released": released.content,
            "bytes_released": released.bytes,
        },
    )
    session.commit()
    return released


def remove_summary(session: Session, crawl_id: uuid.UUID) -> bool:
    """Deletes an expired crawl summary (the crawl, its address list and sitemaps) and commits.
    False, changing nothing, when it no longer qualifies."""
    crawl = session.scalar(
        select(Crawl).where(Crawl.id == crawl_id).with_for_update().execution_options(populate_existing=True)
    )
    if (
        crawl is None
        or crawl.pinned_at is not None
        or crawl.status not in FINAL_STATUSES
        or session.scalar(select(exists().where(PageSnapshot.crawl_id == crawl_id)))
    ):
        session.rollback()
        return False
    audit.record(
        session,
        action="crawl.summary_removed",
        outcome="succeeded",
        organization_id=crawl.organization_id,
        actor_user_id=None,
        target_type="crawl",
        target_id=crawl.id,
        detail={"status": crawl.status, "ended": _ended_value(crawl)},
    )
    session.delete(crawl)
    session.commit()
    return True


def _ended_value(crawl: Crawl) -> str:
    return (crawl.finished_at or crawl.created_at).isoformat()


def orphaned(session: Session, unused_before: datetime) -> list[tuple[uuid.UUID, str, int, int]]:
    """(organization, mode, rows, bytes) of content references no snapshot uses, unused since
    `unused_before`: left by a deleted site or crawl."""
    return [
        (org, mode, rows, int(size))
        for org, mode, rows, size in session.execute(
            select(
                ContentBlob.organization_id,
                ContentBlob.mode,
                func.count(ContentBlob.id),
                func.sum(ContentBlob.stored_bytes),
            )
            .where(and_(accounting.unreferenced(), ContentBlob.last_used_at < unused_before))
            .group_by(ContentBlob.organization_id, ContentBlob.mode)
            .order_by(ContentBlob.organization_id, ContentBlob.mode)
        )
    ]


def release_orphaned(
    session: Session, organization_id: uuid.UUID, mode: str, unused_before: datetime
) -> list[tuple[str, int]]:
    accounting.lock_usage(session, organization_id, mode)
    freed = accounting.release_blobs(session, organization_id, mode, unused_before=unused_before)
    session.commit()
    return freed
