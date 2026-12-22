"""The database side of content storage: content references and usage per organization and mode.

Order for each stored item:
1. lock_usage() takes the mode's lock and then the organization's usage row, so two workers
   cannot both pass a budget check and overshoot it: not the organization's budget, and not the
   budget of the whole mode when they work for different organizations.
2. ContentStore.put() writes the file (or finds identical content already stored).
3. record_blob() adds the reference row and, only when the row is new, adds its bytes to usage.
4. The caller commits. A crash before the commit leaves a file with no reference; the content
   store's sweep removes it after the grace period. A reference never exists without its file.

Removing references (release_blobs) happens under the same locks, so content that a crawl is
about to refer to is never released at the same moment. The database refuses to remove a
reference that a page snapshot, or a crawl's copy of robots.txt, still uses.
"""

import uuid
from datetime import datetime

from sqlalchemy import delete, exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import ContentBlob, Crawl, PageSnapshot, StorageUsage
from app.storage.content_store import BlobRef, Stored

# Transaction-level advisory locks: (namespace, key). One key per mode serializes every change to
# stored bytes within the mode; the clean-up holds its own key so only one runs at a time.
LOCK_NAMESPACE = 0x5A51
MODE_LOCKS = {"owned": 1, "public": 2}
CLEANUP_LOCK = 10


def lock_usage(session: Session, organization_id: uuid.UUID, mode: str) -> Stored:
    """Locks the mode and the organization's usage row for this transaction and returns the bytes
    stored by the organization and by the whole mode. Always in this order, to avoid deadlocks."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(CAST(:namespace AS integer), CAST(:key AS integer))"),
        {"namespace": LOCK_NAMESPACE, "key": MODE_LOCKS[mode]},
    )
    session.execute(
        insert(StorageUsage)
        .values(organization_id=organization_id, mode=mode)
        .on_conflict_do_nothing(index_elements=["organization_id", "mode"])
    )
    organization_bytes = session.scalar(
        select(StorageUsage.stored_bytes)
        .where(StorageUsage.organization_id == organization_id, StorageUsage.mode == mode)
        .with_for_update()
    )
    return Stored(organization_bytes=organization_bytes, mode_bytes=mode_bytes(session, mode))


def usage(session: Session, organization_id: uuid.UUID, mode: str) -> Stored:
    """Bytes stored, without locking (for checks before a crawl starts or between pages)."""
    organization_bytes = session.scalar(
        select(StorageUsage.stored_bytes).where(
            StorageUsage.organization_id == organization_id, StorageUsage.mode == mode
        )
    )
    return Stored(organization_bytes=organization_bytes or 0, mode_bytes=mode_bytes(session, mode))


def mode_bytes(session: Session, mode: str) -> int:
    return session.scalar(
        select(func.coalesce(func.sum(StorageUsage.stored_bytes), 0)).where(StorageUsage.mode == mode)
    )


def record_blob(session: Session, organization_id: uuid.UUID, mode: str, ref: BlobRef) -> int:
    """The reference row for stored content, created if new. New rows add to usage."""
    blob_id = session.scalar(
        insert(ContentBlob)
        .values(
            organization_id=organization_id,
            mode=mode,
            sha256=ref.sha256,
            raw_bytes=ref.raw_bytes,
            stored_bytes=ref.stored_bytes,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "mode", "sha256"])
        .returning(ContentBlob.id)
    )
    if blob_id is not None:
        session.execute(
            update(StorageUsage)
            .where(StorageUsage.organization_id == organization_id, StorageUsage.mode == mode)
            .values(
                stored_bytes=StorageUsage.stored_bytes + ref.stored_bytes,
                blobs=StorageUsage.blobs + 1,
                updated_at=func.now(),
            )
        )
        return blob_id
    return session.scalar(
        update(ContentBlob)
        .where(
            ContentBlob.organization_id == organization_id,
            ContentBlob.mode == mode,
            ContentBlob.sha256 == ref.sha256,
        )
        .values(last_used_at=func.now())
        .returning(ContentBlob.id)
    )


def referenced_hashes(session: Session, organization_id: uuid.UUID, mode: str, hashes: set[str]) -> set[str]:
    """The hashes that still have a reference row. Pass to ContentStore.sweep()."""
    if not hashes:
        return set()
    return set(
        session.scalars(
            select(ContentBlob.sha256).where(
                ContentBlob.organization_id == organization_id,
                ContentBlob.mode == mode,
                ContentBlob.sha256.in_(hashes),
            )
        )
    )


def unreferenced():
    """A condition on ContentBlob: no page snapshot refers to it, and no crawl keeps it as its copy
    of robots.txt."""
    return (
        ~exists().where(PageSnapshot.html_blob_id == ContentBlob.id)
        & ~exists().where(PageSnapshot.markdown_blob_id == ContentBlob.id)
        & ~exists().where(Crawl.robots_blob_id == ContentBlob.id)
    )


def release_blobs(
    session: Session,
    organization_id: uuid.UUID,
    mode: str,
    *,
    candidates: set[int] | None = None,
    unused_before: datetime | None = None,
) -> list[tuple[str, int]]:
    """Removes the organization's reference rows that no page snapshot uses (only `candidates`
    when given, only rows unused since `unused_before` when given) and subtracts them from usage.
    The caller holds lock_usage() for this organization and mode. Returns (hash, stored bytes) of
    each released row; its file is removed later by the content store's sweep."""
    if candidates is not None and not candidates:
        return []
    conditions = [ContentBlob.organization_id == organization_id, ContentBlob.mode == mode, unreferenced()]
    if candidates is not None:
        conditions.append(ContentBlob.id.in_(candidates))
    if unused_before is not None:
        conditions.append(ContentBlob.last_used_at < unused_before)
    released = [
        (sha, size)
        for sha, size in session.execute(
            delete(ContentBlob).where(*conditions).returning(ContentBlob.sha256, ContentBlob.stored_bytes)
        )
    ]
    if released:
        session.execute(
            update(StorageUsage)
            .where(StorageUsage.organization_id == organization_id, StorageUsage.mode == mode)
            .values(
                stored_bytes=StorageUsage.stored_bytes - sum(size for _sha, size in released),
                blobs=StorageUsage.blobs - len(released),
                updated_at=func.now(),
            )
        )
    return released


def counted(session: Session, organization_id: uuid.UUID, mode: str) -> tuple[int, int]:
    """(bytes, rows) of the organization's reference rows: what its usage row should say."""
    stored_bytes, rows = session.execute(
        select(func.coalesce(func.sum(ContentBlob.stored_bytes), 0), func.count(ContentBlob.id)).where(
            ContentBlob.organization_id == organization_id, ContentBlob.mode == mode
        )
    ).one()
    return int(stored_bytes), rows


def recount_usage(session: Session, organization_id: uuid.UUID, mode: str) -> tuple[int, int]:
    """Sets the usage row from the reference rows, under lock_usage(). Returns (bytes, rows)."""
    lock_usage(session, organization_id, mode)
    stored_bytes, blobs = counted(session, organization_id, mode)
    session.execute(
        update(StorageUsage)
        .where(StorageUsage.organization_id == organization_id, StorageUsage.mode == mode)
        .values(stored_bytes=stored_bytes, blobs=blobs, updated_at=func.now())
    )
    return stored_bytes, blobs
