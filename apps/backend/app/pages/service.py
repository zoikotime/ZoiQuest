"""Reading stored crawl results: pages, their links, images and content, crawl results, comparisons
between two crawls of a site, and storage status.

Every query is limited to the caller's organization and to the crawl's mode, and a page is only
found through its crawl, which get_crawl() has already checked. Organization members can read;
content downloads are audited.

What a response says about content is one of:
  stored         the content is kept and can be read
  unavailable    it should be stored, but the file cannot be read now (missing, or the folder is
                 not usable)
  not_generated  it was never made: Markdown skipped for a large page, or not attempted
  failed         making it failed (Markdown generation, or reading the page's HTML)
  removed        retention removed the crawl's stored pages; only its summary remains
A page whose HTML could not be read has no facts (null, not zero).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

from sqlalchemy import Integer, and_, case, exists, func, literal, or_, select, true
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app import audit
from app.auth.identity import OrgAccess
from app.core.errors import ApiError
from app.crawling.schemas import coverage_json
from app.models import ContentBlob, Crawl, PageImage, PageLink, PageSnapshot, Site, SiteUrl, StorageCleanupRun
from app.processing.html import robots_directives
from app.sites.public import availability as public_availability
from app.storage import accounting
from app.storage.content_store import BlobCorrupt, BlobMissing, ContentStore, StorageError

log = logging.getLogger("zoiquest.pages")

FINISHED = ("completed", "failed", "cancelled")
ISSUES = (
    "missing_title",
    "missing_description",
    "multiple_titles",
    "multiple_descriptions",
    "missing_canonical",
    "javascript_likely",
)
MAX_LIMIT = 200


def removed_error(crawl: Crawl) -> ApiError:
    return ApiError(
        410,
        "content_removed",
        "This crawl's stored pages were removed by retention; only its summary remains.",
    )


def pages_state(crawl: Crawl) -> str:
    if crawl.pages_removed_at is not None:
        return "removed"
    return "stored" if crawl.status in FINISHED else "in_progress"


# Facts


def javascript_dependence(signals: dict) -> str | None:
    return ((signals or {}).get("javascript") or {}).get("dependence")


def directives(signals: dict) -> set[str]:
    signals = signals or {}
    page = SimpleNamespace(robots_meta=signals.get("robots_meta") or {})
    return robots_directives(page, signals.get("x_robots_tag"))


def has_facts(snapshot: PageSnapshot) -> bool:
    return snapshot.extraction != "failed"


def markdown_state(snapshot: PageSnapshot) -> tuple[str, str | None]:
    return {
        "generated": ("stored", None),
        "skipped_large": ("not_generated", "too_large"),
        "not_attempted": ("not_generated", "not_attempted"),
        "failed": ("failed", None),
    }[snapshot.markdown_status]


# Pages


@dataclass
class PageFilters:
    extraction: str | None = None
    markdown: str | None = None
    not_modified: bool | None = None
    http_status: int | None = None
    url_contains: str | None = None
    issue: str | None = None


def _issue_condition(issue: str):
    analysed = PageSnapshot.extraction != "failed"
    return (
        analysed
        & {
            "missing_title": PageSnapshot.title.is_(None),
            "missing_description": PageSnapshot.description.is_(None),
            "multiple_titles": PageSnapshot.title_count > 1,
            "multiple_descriptions": PageSnapshot.description_count > 1,
            "missing_canonical": PageSnapshot.canonical.is_(None),
            "javascript_likely": PageSnapshot.signals["javascript"]["dependence"].astext == "likely",
        }[issue]
    )


def _scoped(access: OrgAccess, crawl: Crawl):
    return and_(
        PageSnapshot.crawl_id == crawl.id,
        PageSnapshot.organization_id == access.organization.id,
        PageSnapshot.mode == crawl.mode,
    )


def list_pages(
    session: Session, access: OrgAccess, crawl: Crawl, filters: PageFilters, after: int | None, limit: int
) -> tuple[list[tuple[PageSnapshot, str]], int, int | None]:
    """(snapshot, address) pairs in crawl order after the cursor, the filtered total and the next
    cursor (None at the end)."""
    conditions = [_scoped(access, crawl)]
    if filters.extraction:
        conditions.append(PageSnapshot.extraction == filters.extraction)
    if filters.markdown:
        conditions.append(PageSnapshot.markdown_status == filters.markdown)
    if filters.not_modified is not None:
        conditions.append(PageSnapshot.not_modified.is_(filters.not_modified))
    if filters.http_status is not None:
        conditions.append(PageSnapshot.http_status == filters.http_status)
    if filters.issue:
        conditions.append(_issue_condition(filters.issue))
    query = select(PageSnapshot, SiteUrl.url).join(
        SiteUrl,
        and_(SiteUrl.id == PageSnapshot.site_url_id, SiteUrl.organization_id == PageSnapshot.organization_id),
    )
    if filters.url_contains:
        escaped = filters.url_contains.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(SiteUrl.url.ilike(f"%{escaped}%", escape="\\"))
    total = session.scalar(select(func.count()).select_from(query.where(*conditions).subquery()))
    if after is not None:
        conditions.append(PageSnapshot.id > after)
    rows = session.execute(query.where(*conditions).order_by(PageSnapshot.id).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return [(snapshot, url) for snapshot, url in rows], total, rows[-1][0].id if more else None


def get_page(session: Session, access: OrgAccess, crawl: Crawl, page_id: int) -> tuple[PageSnapshot, str]:
    if crawl.pages_removed_at is not None:
        raise removed_error(crawl)
    row = session.execute(
        select(PageSnapshot, SiteUrl.url)
        .join(
            SiteUrl,
            and_(
                SiteUrl.id == PageSnapshot.site_url_id,
                SiteUrl.organization_id == PageSnapshot.organization_id,
            ),
        )
        .where(_scoped(access, crawl), PageSnapshot.id == page_id)
    ).first()
    if row is None:
        raise ApiError(404, "not_found", "Not found.")
    return row[0], row[1]


def _blob(session: Session, snapshot: PageSnapshot, blob_id: int | None) -> ContentBlob | None:
    if blob_id is None:
        return None
    return session.scalar(
        select(ContentBlob).where(
            ContentBlob.id == blob_id,
            ContentBlob.organization_id == snapshot.organization_id,
            ContentBlob.mode == snapshot.mode,
        )
    )


def content_states(session: Session, store: ContentStore | None, snapshot: PageSnapshot) -> dict[str, dict]:
    """Whether each stored file is present (without reading it)."""

    def present(blob: ContentBlob | None) -> str:
        if blob is None:
            return "unavailable"
        try:
            return (
                "stored"
                if store and store.exists(snapshot.mode, snapshot.organization_id, blob.sha256)
                else ("unavailable")
            )
        except (OSError, StorageError):
            return "unavailable"

    html_blob = _blob(session, snapshot, snapshot.html_blob_id)
    html = {"state": present(html_blob), "reason": None, "bytes": snapshot.raw_bytes}
    state, reason = markdown_state(snapshot)
    markdown_blob = _blob(session, snapshot, snapshot.markdown_blob_id)
    markdown = {
        "state": present(markdown_blob) if state == "stored" else state,
        "reason": reason,
        "bytes": markdown_blob.raw_bytes if markdown_blob else None,
    }
    return {"html": html, "markdown": markdown}


def read_content(
    session: Session, access: OrgAccess, store: ContentStore, crawl: Crawl, page_id: int, kind: str
) -> tuple[bytes, PageSnapshot, str]:
    """The stored bytes, checked against their hash, with the snapshot and the hash. Audited."""
    snapshot, _url = get_page(session, access, crawl, page_id)
    if kind == "markdown":
        state, reason = markdown_state(snapshot)
        if state == "not_generated":
            message = (
                "No Markdown was made for this page: it is larger than the Markdown limit."
                if reason == "too_large"
                else "No Markdown was made for this page."
            )
            raise ApiError(404, "content_not_generated", message)
        if state == "failed":
            raise ApiError(404, "content_failed", "Markdown could not be made for this page.")
    blob = _blob(session, snapshot, snapshot.html_blob_id if kind == "html" else snapshot.markdown_blob_id)

    def record(outcome: str, **detail) -> None:
        audit.record(
            session,
            action="page_content.read",
            outcome=outcome,
            organization_id=access.organization.id,
            actor_user_id=access.principal.user.id,
            target_type="page_snapshot",
            target_id=str(snapshot.id),
            detail={"crawl_id": str(crawl.id), "format": kind, **detail},
        )
        session.commit()

    if blob is None:
        record("failed", code="content_unavailable")
        raise ApiError(503, "content_unavailable", "The stored content cannot be read now.")
    try:
        data = store.get(snapshot.mode, snapshot.organization_id, blob.sha256)
    except BlobCorrupt:
        log.error("Stored content %s of page %s failed its integrity check", blob.sha256, snapshot.id)
        record("failed", code="content_integrity_failed")
        raise ApiError(
            500,
            "content_integrity_failed",
            "The stored content failed its integrity check and was not returned.",
        ) from None
    except (BlobMissing, OSError, StorageError):
        record("failed", code="content_unavailable")
        raise ApiError(503, "content_unavailable", "The stored content cannot be read now.") from None
    record("succeeded", bytes=len(data))
    return data, snapshot, blob.sha256


def list_links(
    session: Session,
    snapshot: PageSnapshot,
    kind: str | None,
    nofollow: bool | None,
    after: int | None,
    limit: int,
) -> tuple[list[tuple[PageLink, str]], int, int | None]:
    conditions = [PageLink.snapshot_id == snapshot.id, PageLink.organization_id == snapshot.organization_id]
    if kind:
        conditions.append(PageLink.kind == kind)
    if nofollow is not None:
        conditions.append(PageLink.nofollow.is_(nofollow))
    total = session.scalar(select(func.count(PageLink.id)).where(*conditions))
    if after is not None:
        conditions.append(PageLink.position > after)
    rows = session.execute(
        select(PageLink, SiteUrl.url)
        .join(
            SiteUrl,
            and_(SiteUrl.id == PageLink.target_url_id, SiteUrl.organization_id == PageLink.organization_id),
        )
        .where(*conditions)
        .order_by(PageLink.position)
        .limit(limit + 1)
    ).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return [(link, url) for link, url in rows], total, rows[-1][0].position if more else None


def list_images(
    session: Session, snapshot: PageSnapshot, missing_alt: bool | None, after: int | None, limit: int
) -> tuple[list[tuple[PageImage, str | None]], int, int | None]:
    conditions = [PageImage.snapshot_id == snapshot.id, PageImage.organization_id == snapshot.organization_id]
    if missing_alt is not None:
        conditions.append(PageImage.alt.is_(None) if missing_alt else PageImage.alt.is_not(None))
    total = session.scalar(select(func.count(PageImage.id)).where(*conditions))
    if after is not None:
        conditions.append(PageImage.position > after)
    rows = session.execute(
        select(PageImage, SiteUrl.url)
        .outerjoin(
            SiteUrl,
            and_(SiteUrl.id == PageImage.src_url_id, SiteUrl.organization_id == PageImage.organization_id),
        )
        .where(*conditions)
        .order_by(PageImage.position)
        .limit(limit + 1)
    ).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return [(image, url) for image, url in rows], total, rows[-1][0].position if more else None


# Crawl results


def results(session: Session, access: OrgAccess, crawl: Crawl) -> dict:
    """Totals over the crawl's stored pages. None (not zero) for everything when the pages were
    removed. Issues count pages whose HTML was read; pagesAnalysed says how many that is."""
    state = pages_state(crawl)
    if state == "removed":
        return {"state": state, "pages": None, "issues": None, "links": None, "images": None}
    scope = _scoped(access, crawl)
    p = PageSnapshot
    analysed = p.extraction != "failed"

    def count(condition=None):
        return func.count().filter(condition) if condition is not None else func.count()

    row = session.execute(
        select(
            count(),
            count(analysed),
            count(p.not_modified),
            count(p.extraction == "ok"),
            count(p.extraction == "partial"),
            count(p.extraction == "failed"),
            count(p.markdown_status == "generated"),
            count(p.markdown_status == "skipped_large"),
            count(p.markdown_status == "failed"),
            count(p.markdown_status == "not_attempted"),
            *(count(_issue_condition(issue)) for issue in ISSUES),
            count(analysed & (p.links_total > p.links_stored)),
            count(analysed & (p.images_total > p.images_stored)),
            func.coalesce(func.sum(p.links_total), 0),
            func.coalesce(func.sum(p.images_total), 0),
        ).where(scope)
    ).one()
    stored, analysed_pages, not_modified, ok, partial, failed, md_gen, md_large, md_failed, md_none = row[:10]
    issue_counts = dict(zip(ISSUES, row[10 : 10 + len(ISSUES)], strict=True))
    truncated_links, truncated_images, links_total, images_total = row[10 + len(ISSUES) :]
    statuses = session.execute(
        select(p.http_status, func.count()).where(scope).group_by(p.http_status).order_by(p.http_status)
    ).all()
    versions = session.execute(
        select(p.extractor_version, func.count()).where(scope).group_by(p.extractor_version)
    ).all()
    snapshots = select(p.id).where(scope)
    kinds = dict(
        session.execute(
            select(PageLink.kind, func.count())
            .where(PageLink.snapshot_id.in_(snapshots), PageLink.organization_id == access.organization.id)
            .group_by(PageLink.kind)
        ).all()
    )
    images_missing_alt = session.scalar(
        select(func.count(PageImage.id)).where(
            PageImage.snapshot_id.in_(snapshots),
            PageImage.organization_id == access.organization.id,
            PageImage.alt.is_(None),
        )
    )
    noindex = sum(
        1
        for (signals,) in session.execute(select(p.signals).where(scope, analysed))
        if "noindex" in directives(signals)
    )
    return {
        "state": state,
        "pages": {
            "stored": stored,
            "analysed": analysed_pages,
            "notModified": not_modified,
            "extraction": {"ok": ok, "partial": partial, "failed": failed},
            "markdown": {
                "generated": md_gen,
                "skippedLarge": md_large,
                "failed": md_failed,
                "notAttempted": md_none,
            },
            # Keyed by status; "none" for pages stored without one.
            "httpStatus": {str(code) if code is not None else "none": n for code, n in statuses},
            "extractorVersions": dict(versions),
        },
        "issues": {
            "missingTitle": issue_counts["missing_title"],
            "missingDescription": issue_counts["missing_description"],
            "multipleTitles": issue_counts["multiple_titles"],
            "multipleDescriptions": issue_counts["multiple_descriptions"],
            "missingCanonical": issue_counts["missing_canonical"],
            "javascriptLikely": issue_counts["javascript_likely"],
            "noindex": noindex,
        },
        "links": {
            "total": links_total,
            "stored": {
                "internal": kinds.get("internal", 0),
                "external": kinds.get("external", 0),
                "siteVariant": kinds.get("site_variant", 0),
            },
            "pagesWithMoreThanStored": truncated_links,
        },
        "images": {
            "total": images_total,
            "storedWithoutAlt": images_missing_alt,
            "pagesWithMoreThanStored": truncated_images,
        },
    }


# Comparisons

COMPARED_FIELDS = (
    "httpStatus",
    "content",
    "title",
    "description",
    "canonical",
    "language",
    "wordCount",
    "h1",
    "robots",
    "javascript",
    "links",
    "images",
    "extraction",
)
CHANGES = ("added", "dropped", "changed", "unchanged")


def _has_pages():
    return exists().where(PageSnapshot.crawl_id == Crawl.id)


def _usable(access: OrgAccess, site: Site):
    return and_(
        Crawl.site_id == site.id,
        Crawl.organization_id == access.organization.id,
        Crawl.status.in_(FINISHED),
        Crawl.pages_removed_at.is_(None),
        _has_pages(),
    )


def comparison_crawls(
    session: Session, access: OrgAccess, site: Site, base_id: uuid.UUID | None, target_id: uuid.UUID | None
) -> tuple[Crawl, Crawl, str]:
    """The two crawls to compare and how the base was chosen: requested, pinned or previous.
    By default the target is the latest completed crawl with stored pages, and the base is the
    site's pinned baseline, or else the completed crawl before the target."""

    def explicit(crawl_id: uuid.UUID, role: str) -> Crawl:
        crawl = session.scalar(
            select(Crawl).where(Crawl.id == crawl_id, Crawl.organization_id == access.organization.id)
        )
        if crawl is None:
            raise ApiError(404, "not_found", "Not found.")
        if crawl.site_id != site.id:
            raise ApiError(422, "crawls_not_comparable", f"The {role} crawl is of another site.")
        if crawl.pages_removed_at is not None:
            raise ApiError(
                410,
                "content_removed",
                f"The {role} crawl's stored pages were removed by retention; only its summary remains.",
            )
        if crawl.status not in FINISHED:
            raise ApiError(409, "crawl_not_finished", f"The {role} crawl has not finished.")
        return crawl

    latest_first = (func.coalesce(Crawl.finished_at, Crawl.created_at).desc(), Crawl.id.desc())
    # Requested crawls are checked first, so another organization's crawl is always "not found".
    requested_base = explicit(base_id, "base") if base_id is not None else None
    if target_id is not None:
        target = explicit(target_id, "target")
    else:
        target = session.scalar(
            select(Crawl)
            .where(_usable(access, site), Crawl.status == "completed")
            .order_by(*latest_first)
            .limit(1)
        )
        if target is None:
            raise ApiError(
                409, "no_comparison_available", "This site has no completed crawl with stored pages."
            )
    if requested_base is not None:
        base, chosen = requested_base, "requested"
    else:
        base = session.scalar(
            select(Crawl).where(_usable(access, site), Crawl.pinned_at.is_not(None), Crawl.id != target.id)
        )
        chosen = "pinned"
        if base is None:
            ended = func.coalesce(target.finished_at, target.created_at)
            base = session.scalar(
                select(Crawl)
                .where(
                    _usable(access, site),
                    Crawl.status == "completed",
                    Crawl.id != target.id,
                    func.coalesce(Crawl.finished_at, Crawl.created_at) <= ended,
                )
                .order_by(*latest_first)
                .limit(1)
            )
            chosen = "previous"
        if base is None:
            raise ApiError(
                409,
                "no_comparison_available",
                "There is no earlier completed crawl with stored pages to compare with.",
            )
    if base.id == target.id:
        raise ApiError(422, "crawls_not_comparable", "Choose two different crawls.")
    if base.mode != target.mode:
        raise ApiError(422, "crawls_not_comparable", "The two crawls are of different kinds.")
    return base, target, chosen


def _side(access: OrgAccess, crawl: Crawl, name: str):
    p = PageSnapshot
    return (
        select(
            p.site_url_id,
            p.id,
            p.http_status,
            p.html_blob_id,
            p.title,
            p.description,
            p.canonical,
            p.language,
            p.word_count,
            p.links_total,
            p.images_total,
            p.extraction,
            p.extractor_version,
            p.signals["headings"]["h1"].label("h1"),
            func.jsonb_build_array(p.signals["robots_meta"], p.signals["x_robots_tag"]).label("robots"),
            p.signals["javascript"]["dependence"].astext.label("javascript"),
        )
        .where(p.crawl_id == crawl.id, p.organization_id == access.organization.id, p.mode == crawl.mode)
        .ext(distinct_on(p.site_url_id))
        .order_by(p.site_url_id, p.id.desc())
        .subquery(name)
    )


def _diff(access: OrgAccess, base: Crawl, target: Crawl):
    b, t = _side(access, base, "b"), _side(access, target, "t")
    both = (b.c.extraction != "failed") & (t.c.extraction != "failed")
    differs = {
        "httpStatus": b.c.http_status.is_distinct_from(t.c.http_status),
        "content": b.c.html_blob_id != t.c.html_blob_id,
        "title": both & b.c.title.is_distinct_from(t.c.title),
        "description": both & b.c.description.is_distinct_from(t.c.description),
        "canonical": both & b.c.canonical.is_distinct_from(t.c.canonical),
        "language": both & b.c.language.is_distinct_from(t.c.language),
        "wordCount": both & b.c.word_count.is_distinct_from(t.c.word_count),
        "h1": both & b.c.h1.is_distinct_from(t.c.h1),
        "robots": both & b.c.robots.is_distinct_from(t.c.robots),
        "javascript": both & b.c.javascript.is_distinct_from(t.c.javascript),
        "links": both & (b.c.links_total != t.c.links_total),
        "images": both & (b.c.images_total != t.c.images_total),
        "extraction": b.c.extraction != t.c.extraction,
    }
    paired = b.c.id.is_not(None) & t.c.id.is_not(None)
    flags = {name: case((paired & condition, 1), else_=0).label(name) for name, condition in differs.items()}
    any_change = or_(*(paired & condition for condition in differs.values()))
    change = case(
        (b.c.id.is_(None), literal("added")),
        (t.c.id.is_(None), literal("dropped")),
        (any_change, literal("changed")),
        else_=literal("unchanged"),
    ).label("change")
    site_url = func.coalesce(b.c.site_url_id, t.c.site_url_id).label("site_url_id")
    return (
        select(
            site_url,
            change,
            b.c.id.label("base_page"),
            t.c.id.label("target_page"),
            b.c.http_status.label("base_status"),
            t.c.http_status.label("target_status"),
            b.c.title.label("base_title"),
            t.c.title.label("target_title"),
            *flags.values(),
        )
        .select_from(b.join(t, b.c.site_url_id == t.c.site_url_id, full=True))
        .subquery("diff")
    )


def compare(
    session: Session,
    access: OrgAccess,
    base: Crawl,
    target: Crawl,
    change: str | None,
    after: int | None,
    limit: int,
) -> dict:
    diff = _diff(access, base, target)
    totals = dict(session.execute(select(diff.c.change, func.count()).group_by(diff.c.change)).all())
    field_counts = session.execute(
        select(*(func.coalesce(func.sum(diff.c[name]), 0).cast(Integer) for name in COMPARED_FIELDS))
    ).one()
    conditions = [diff.c.change == change] if change else [true()]
    total = sum(totals.get(c, 0) for c in ([change] if change else CHANGES))
    if after is not None:
        conditions.append(diff.c.site_url_id > after)
    rows = session.execute(
        select(diff, SiteUrl.url)
        .join(
            SiteUrl,
            and_(SiteUrl.id == diff.c.site_url_id, SiteUrl.organization_id == access.organization.id),
        )
        .where(*conditions)
        .order_by(diff.c.site_url_id)
        .limit(limit + 1)
    ).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = []
    for row in rows:
        m = row._mapping
        items.append(
            {
                "url": m["url"],
                "change": m["change"],
                "fields": [name for name in COMPARED_FIELDS if m[name]],
                "base": None
                if m["base_page"] is None
                else {"pageId": m["base_page"], "httpStatus": m["base_status"], "title": m["base_title"]},
                "target": None
                if m["target_page"] is None
                else {
                    "pageId": m["target_page"],
                    "httpStatus": m["target_status"],
                    "title": m["target_title"],
                },
            }
        )
    return {
        "summary": {c: totals.get(c, 0) for c in CHANGES},
        "fields": dict(zip(COMPARED_FIELDS, field_counts, strict=True)),
        "total": total,
        "items": items,
        "nextCursor": str(rows[-1].site_url_id) if more else None,
    }


def crawl_reference(session: Session, crawl: Crawl) -> dict:
    versions = sorted(
        session.scalars(
            select(PageSnapshot.extractor_version).where(PageSnapshot.crawl_id == crawl.id).distinct()
        )
    )
    pages = session.scalar(select(func.count(PageSnapshot.id)).where(PageSnapshot.crawl_id == crawl.id))
    return {
        "id": crawl.id,
        "status": crawl.status,
        "finishedAt": crawl.finished_at,
        "pinned": crawl.pinned_at is not None,
        "coverage": coverage_json(crawl),
        "pagesStored": pages,
        "extractorVersions": versions,
    }


def comparison_notes(base: dict, target: dict) -> list[str]:
    notes = []
    if base["coverage"]["state"] != "complete" or target["coverage"]["state"] != "complete":
        notes.append(
            "At least one crawl's coverage is not complete: a page missing from it may simply not have "
            "been reached, so added and dropped pages are not certain."
        )
    if base["extractorVersions"] != target["extractorVersions"]:
        notes.append(
            "The crawls were processed by different extractor versions; some differences may come from "
            "the extractor, not the site."
        )
    return notes


# Storage status


def storage_status(session: Session, access: OrgAccess, store: ContentStore | None, settings) -> dict:
    """The organization's own usage and budgets. Other organizations' usage and the drive's exact
    free space are never shown; the drive's level and whether a crawl may start are."""
    org = access.organization.id
    try:
        disk = store.disk_state().level if store else "unavailable"
    except (OSError, StorageError):
        disk, store = "unavailable", None
    modes = []
    for mode in ("owned", "public"):
        used = accounting.usage(session, org, mode)
        budget = store.budgets.organization_bytes[mode] if store else None
        rows = session.scalar(
            select(func.count(ContentBlob.id)).where(
                ContentBlob.organization_id == org, ContentBlob.mode == mode
            )
        )
        try:
            admission = store.admission(mode, org, used=used) if store else None
        except (OSError, StorageError):
            admission = None
        modes.append(
            {
                "mode": mode,
                "enabled": mode == "owned" or public_availability(settings)["enabled"],
                "storedBytes": used.organization_bytes,
                "items": rows,
                "budgetBytes": budget,
                "budgetUsedPercent": round(100 * used.organization_bytes / budget, 1) if budget else None,
                "canStartCrawl": (admission.allowed if admission else False)
                and (mode == "owned" or public_availability(settings)["enabled"]),
                # not_enabled: public-site analysis is not available yet.
                "refusedReason": "not_enabled"
                if mode != "owned" and not public_availability(settings)["enabled"]
                else ("storage_unavailable" if admission is None else admission.reason),
            }
        )
    c = Crawl
    with_pages, removed, pinned = session.execute(
        select(
            func.count().filter(_has_pages()),
            func.count().filter(c.pages_removed_at.is_not(None)),
            func.count().filter(c.pinned_at.is_not(None)),
        ).where(c.organization_id == org)
    ).one()
    last = session.scalar(
        select(func.max(StorageCleanupRun.finished_at)).where(
            StorageCleanupRun.status == "completed", StorageCleanupRun.dry_run.is_(False)
        )
    )
    return {
        "modes": modes,
        "disk": {"level": disk},
        "crawls": {"withStoredPages": with_pages, "pagesRemoved": removed, "pinned": pinned},
        "retention": {
            "owned": {
                "fullCrawlsPerSite": settings.retention_owned_full_crawls,
                "pinnedBaselinePerSite": 1,
                "unfinishedDays": settings.retention_owned_unfinished_days,
                "summaryDays": settings.retention_owned_summary_days,
            },
            "public": {
                "fullCrawlsPerSite": settings.retention_public_full_crawls,
                "fullDays": settings.retention_public_full_days,
                "unfinishedDays": settings.retention_public_unfinished_days,
                "summaryDays": settings.retention_public_summary_days,
            },
        },
        "lastCleanupAt": last,
    }
