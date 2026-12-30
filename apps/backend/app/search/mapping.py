"""Keyword-to-page mapping: keywords a user assigns to page addresses they type.

An address is kept as typed, with the scheme and host in lower case and without a fragment. Search never
fetches it, so nothing here says the page exists, can be indexed or is canonical: the console shows
every address as "not checked". Website Intelligence can check addresses once the two are linked
(not built yet).

A page has at most one primary keyword and any number of secondary ones. A row is never changed: a
change closes the old row and adds a new one, so every page's and keyword's history stays complete.
"""

import uuid
from collections import defaultdict
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.models import SearchKeyword, SearchPageMapping, SearchProject, User
from app.search.common import audit, escape_like, iso, not_found, now
from app.search.schemas import MappingIn, MappingUpdate
from app.search.text import url_hash

M = SearchPageMapping


def page_address(url: str) -> str:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    default = (parts.scheme == "http" and parts.port == 80) or (parts.scheme == "https" and parts.port == 443)
    netloc = host if parts.port is None or default else f"{host}:{parts.port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", parts.query, ""))


def _keywords(
    session: Session, project: SearchProject, ids: list[uuid.UUID]
) -> dict[uuid.UUID, SearchKeyword]:
    found = {
        k.id: k
        for k in session.scalars(
            select(SearchKeyword).where(SearchKeyword.project_id == project.id, SearchKeyword.id.in_(ids))
        )
    }
    if len(found) != len(set(ids)):
        raise ApiError(422, "unknown_keywords", "Some keywords are not in this project.")
    return found


def _close(row: SearchPageMapping, reason: str, user_id: uuid.UUID) -> None:
    row.removed_at = now()
    row.removed_by = user_id
    row.removal_reason = reason


def _new(
    project: SearchProject, keyword_id: uuid.UUID, address: str, role: str, note: str | None, user_id
) -> SearchPageMapping:
    return SearchPageMapping(
        organization_id=project.organization_id,
        project_id=project.id,
        keyword_id=keyword_id,
        url=address,
        url_hash=url_hash(address),
        role=role,
        note=note,
        created_by=user_id,
    )


def other_pages(
    session: Session, project: SearchProject, keyword_ids: list[uuid.UUID], except_hash: str
) -> dict:
    """Per keyword, the other pages it is mapped to: duplicate targeting."""
    found: dict[uuid.UUID, list] = defaultdict(list)
    for keyword_id, url, role in session.execute(
        select(M.keyword_id, M.url, M.role).where(
            M.project_id == project.id,
            M.removed_at.is_(None),
            M.keyword_id.in_(keyword_ids),
            M.url_hash != except_hash,
        )
    ):
        found[keyword_id].append({"url": url, "role": role})
    return found


def map_keywords(session: Session, access: OrgAccess, project: SearchProject, body: MappingIn) -> dict:
    user_id = access.principal.user.id
    keywords = _keywords(session, project, body.keyword_ids)
    address = page_address(body.url)
    digest = url_hash(address)
    active = {
        row.keyword_id: row
        for row in session.scalars(
            select(M).where(M.project_id == project.id, M.url_hash == digest, M.removed_at.is_(None))
        )
    }
    demoted = None
    if body.role == "primary":
        current = next((r for r in active.values() if r.role == "primary"), None)
        if current is not None and current.keyword_id not in keywords:
            _close(current, "changed", user_id)
            session.flush()
            session.add(_new(project, current.keyword_id, address, "secondary", current.note, user_id))
            demoted = str(current.keyword_id)
            active.pop(current.keyword_id)
            session.flush()
    added = unchanged = changed = 0
    for keyword_id in keywords:
        row = active.get(keyword_id)
        if row is not None and row.role == body.role and (body.note is None or body.note == row.note):
            unchanged += 1
            continue
        if row is not None:
            _close(row, "changed", user_id)
            session.flush()
            changed += 1
        else:
            added += 1
        session.add(
            _new(
                project,
                keyword_id,
                address,
                body.role,
                body.note if body.note is not None else (row.note if row else None),
                user_id,
            )
        )
        session.flush()
    conflicts = other_pages(session, project, list(keywords), digest)
    audit(
        session,
        access,
        "mapping.added",
        project_id=project.id,
        target_type="search_page",
        target_id=digest,
        detail={"url": address, "role": body.role, "added": added, "changed": changed, "demoted": demoted},
    )
    session.commit()
    return {
        "url": address,
        "urlHash": digest,
        "added": added,
        "changed": changed,
        "unchanged": unchanged,
        "demotedKeywordId": demoted,
        "duplicateTargeting": [
            {"keywordId": str(k), "text": keywords[k].text, "otherPages": pages}
            for k, pages in conflicts.items()
        ],
    }


def get_mapping(session: Session, project: SearchProject, mapping_id: uuid.UUID) -> SearchPageMapping:
    row = session.scalar(select(M).where(M.id == mapping_id, M.project_id == project.id))
    if row is None:
        raise not_found()
    return row


def update_mapping(
    session: Session, access: OrgAccess, project: SearchProject, row: SearchPageMapping, body: MappingUpdate
) -> dict:
    if row.removed_at is not None:
        raise ApiError(409, "closed", "This mapping was already changed or removed. Edit the current one.")
    role = body.role or row.role
    note = body.note if "note" in body.model_fields_set else row.note
    if role == row.role and note == row.note:
        return out_mapping(row)
    user_id = access.principal.user.id
    if role == "primary" and row.role != "primary":
        current = session.scalar(
            select(M).where(
                M.project_id == project.id,
                M.url_hash == row.url_hash,
                M.removed_at.is_(None),
                M.role == "primary",
            )
        )
        if current is not None:
            _close(current, "changed", user_id)
            session.flush()
            session.add(_new(project, current.keyword_id, current.url, "secondary", current.note, user_id))
            session.flush()
    _close(row, "changed", user_id)
    session.flush()
    new = _new(project, row.keyword_id, row.url, role, note, user_id)
    session.add(new)
    session.flush()
    audit(
        session,
        access,
        "mapping.changed",
        project_id=project.id,
        target_type="search_page",
        target_id=row.url_hash,
        detail={"url": row.url, "keywordId": str(row.keyword_id), "role": role},
    )
    session.commit()
    return out_mapping(new)


def remove_mapping(
    session: Session, access: OrgAccess, project: SearchProject, row: SearchPageMapping
) -> None:
    if row.removed_at is not None:
        return
    _close(row, "removed", access.principal.user.id)
    audit(
        session,
        access,
        "mapping.removed",
        project_id=project.id,
        target_type="search_page",
        target_id=row.url_hash,
        detail={"url": row.url, "keywordId": str(row.keyword_id)},
    )
    session.commit()


def out_mapping(row: SearchPageMapping, text: str | None = None) -> dict:
    return {
        "id": str(row.id),
        "keywordId": str(row.keyword_id),
        "keyword": text,
        "url": row.url,
        "urlHash": row.url_hash,
        "role": row.role,
        "note": row.note,
        "createdAt": iso(row.created_at),
        "removedAt": iso(row.removed_at),
        "removalReason": row.removal_reason,
        "checked": False,  # Search Intelligence never fetches the address
    }


def pages(session: Session, project: SearchProject, q: str | None, limit: int, offset: int) -> dict:
    conditions = [M.project_id == project.id, M.removed_at.is_(None)]
    if q:
        conditions.append(M.url.ilike(f"%{escape_like(q.strip())}%", escape="\\"))
    grouped = (
        select(
            M.url_hash,
            func.max(M.url).label("url"),
            func.count().label("keywords"),
            func.max(M.created_at).label("changed"),
        )
        .where(*conditions)
        .group_by(M.url_hash)
        .subquery()
    )
    total = session.scalar(select(func.count()).select_from(grouped)) or 0
    rows = session.execute(select(grouped).order_by(grouped.c.url).limit(limit).offset(offset)).all()
    hashes = [r.url_hash for r in rows]
    members: dict[str, list] = defaultdict(list)
    keyword_ids: set = set()
    if hashes:
        for row, text in session.execute(
            select(M, SearchKeyword.text)
            .join(SearchKeyword, SearchKeyword.id == M.keyword_id)
            .where(M.project_id == project.id, M.removed_at.is_(None), M.url_hash.in_(hashes))
            .order_by(M.role, SearchKeyword.normalized)
        ):
            members[row.url_hash].append(out_mapping(row, text))
            keyword_ids.add(row.keyword_id)
    duplicates = set()
    if keyword_ids:
        duplicates = set(
            session.scalars(
                select(M.keyword_id)
                .where(M.project_id == project.id, M.removed_at.is_(None), M.keyword_id.in_(keyword_ids))
                .group_by(M.keyword_id)
                .having(func.count(func.distinct(M.url_hash)) > 1)
            )
        )
    items = []
    for r in rows:
        mapped = members[r.url_hash]
        primary = next((m for m in mapped if m["role"] == "primary"), None)
        items.append(
            {
                "url": r.url,
                "urlHash": r.url_hash,
                "keywords": r.keywords,
                "primary": primary,
                "mappings": mapped,
                "duplicateTargeting": sum(1 for m in mapped if uuid.UUID(m["keywordId"]) in duplicates),
                "lastChangedAt": iso(r.changed),
                "checked": False,
            }
        )
    return {"items": items, "total": total}


def page_history(session: Session, project: SearchProject, digest: str) -> dict:
    rows = session.execute(
        select(M, SearchKeyword.text, User.display_name)
        .join(SearchKeyword, SearchKeyword.id == M.keyword_id)
        .outerjoin(User, User.id == M.created_by)
        .where(M.project_id == project.id, M.url_hash == digest)
        .order_by(M.created_at.desc(), M.id)
    ).all()
    if not rows:
        raise not_found()
    return {
        "url": rows[0][0].url,
        "urlHash": digest,
        "active": [out_mapping(m, t) for m, t, _ in rows if m.removed_at is None],
        "history": [out_mapping(m, t) | {"by": by} for m, t, by in rows],
        "checked": False,
    }


def conflicts(session: Session, project: SearchProject) -> list[dict]:
    """Keywords mapped to more than one page, and keywords that are primary on more than one."""
    counted = (
        select(M.keyword_id)
        .where(M.project_id == project.id, M.removed_at.is_(None))
        .group_by(M.keyword_id)
        .having(func.count(func.distinct(M.url_hash)) > 1)
        .subquery()
    )
    found: dict[uuid.UUID, dict] = {}
    for row, text in session.execute(
        select(M, SearchKeyword.text)
        .join(SearchKeyword, SearchKeyword.id == M.keyword_id)
        .where(
            M.project_id == project.id, M.removed_at.is_(None), M.keyword_id.in_(select(counted.c.keyword_id))
        )
        .order_by(SearchKeyword.normalized, M.url)
    ):
        entry = found.setdefault(
            row.keyword_id, {"keywordId": str(row.keyword_id), "text": text, "pages": []}
        )
        entry["pages"].append({"url": row.url, "role": row.role, "mappingId": str(row.id)})
    out = []
    for entry in found.values():
        primaries = sum(1 for p in entry["pages"] if p["role"] == "primary")
        out.append(entry | {"primaryOnSeveral": primaries > 1})
    return out


def history(session: Session, project: SearchProject, limit: int, offset: int) -> dict:
    total = session.scalar(select(func.count()).where(M.project_id == project.id)) or 0
    rows = session.execute(
        select(M, SearchKeyword.text, User.display_name)
        .join(SearchKeyword, SearchKeyword.id == M.keyword_id)
        .outerjoin(User, User.id == M.created_by)
        .where(M.project_id == project.id)
        .order_by(func.coalesce(M.removed_at, M.created_at).desc(), M.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {"items": [out_mapping(m, t) | {"by": by} for m, t, by in rows], "total": total}
