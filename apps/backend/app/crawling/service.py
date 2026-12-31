"""Starting, cancelling and reading crawls. Crawls themselves run in the worker (app.worker).

Only an organization admin can start, resume, cancel, pin or unpin a crawl; members can read
crawls and their results. A pinned crawl is the site's baseline, kept by retention whatever its
age. A crawl starts, or resumes after a pause, only when the content drive has enough free space
and the organization's storage budget is not used up.
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app import audit
from app.auth.identity import OrgAccess
from app.core.bell import ring
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.turns import waits, waits_for
from app.crawling import definitions
from app.models import Crawl, CrawlSitemap, CrawlUrl, PageSnapshot, Site
from app.models.crawl import ACTIVE_STATUSES
from app.sites import opt_outs, public
from app.sites.service import fetch_problem
from app.storage import accounting
from app.storage.content_store import GB, StorageError, content_store

ADMIN_ONLY = "Only an organization admin can start, resume, cancel, pin or unpin a crawl."
OWNED = "owned"
PUBLIC = "public"


def storage_problem(
    session: Session, organization_id: uuid.UUID, mode: str, settings: Settings
) -> ApiError | None:
    """Why a crawl cannot start or resume now for lack of storage, or None."""
    try:
        store = content_store(settings)
        admission = store.admission(
            mode, organization_id, used=accounting.usage(session, organization_id, mode)
        )
    except (StorageError, OSError):
        return ApiError(503, "storage_unavailable", "The content folder cannot be used. Check its setting.")
    if admission.allowed:
        return None
    if admission.reason == "disk_low":
        message = (
            f"Only {admission.disk.free_bytes / GB:.1f} GB is free on the content drive; crawls start "
            f"when more than {store.thresholds.refuse / GB:.0f} GB is free."
        )
    elif admission.reason == "budget_organization":
        message = f"The organization's {mode}-site storage budget is used up."
    else:
        message = f"The {mode}-site storage budget for all organizations is used up."
    return ApiError(409, f"storage_{admission.reason}", message)


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class CrawlLimits:
    max_pages: int | None = None
    max_depth: int | None = None
    delay_ms: int | None = None
    page_timeout_seconds: float | None = None
    max_page_bytes: int | None = None
    expand: bool = False


def _bounded(name: str, value, default, low, high):
    if value is None:
        return default
    if not low <= value <= high:
        raise ApiError(422, "invalid_limit", f"{name} must be between {low} and {high}.")
    return value


def start_crawl(
    session: Session, access: OrgAccess, site: Site, limits: CrawlLimits, settings: Settings
) -> Crawl:
    def refuse(error: ApiError) -> ApiError:
        audit.record(
            session,
            action="crawl.start",
            outcome="refused",
            organization_id=access.organization.id,
            actor_user_id=access.principal.user.id,
            target_type="site",
            target_id=site.id,
            detail={"code": error.code},
        )
        session.commit()
        return error

    if not access.is_admin:
        raise refuse(ApiError(403, "forbidden", ADMIN_ONLY))
    problem = fetch_problem(session, site)
    if problem is not None:
        raise refuse(ApiError(409, *problem))
    s = settings
    max_pages_limit, min_delay = s.crawl_max_pages_limit, s.crawl_min_delay_ms
    if site.mode == PUBLIC:
        public_error, max_pages = public.crawl_problem(session, site, limits.max_pages, limits.expand, s)
        if public_error is not None:
            raise refuse(public_error)
        limits = dataclasses.replace(limits, max_pages=max_pages)
        max_pages_limit, min_delay = s.public_max_pages, max(min_delay, s.public_min_delay_ms)
    elif limits.expand:
        raise refuse(ApiError(422, "invalid_limit", "expand applies to public sites only."))
    storage = storage_problem(session, site.organization_id, site.mode, settings)
    if storage is not None:
        raise refuse(storage)
    try:
        crawl = Crawl(
            organization_id=site.organization_id,
            site_id=site.id,
            requested_by=access.principal.user.id,
            status="queued",
            mode=site.mode,
            host=site.host,
            max_pages=_bounded("maxPages", limits.max_pages, s.crawl_default_max_pages, 1, max_pages_limit),
            max_depth=_bounded(
                "maxDepth", limits.max_depth, s.crawl_default_max_depth, 0, s.crawl_max_depth_limit
            ),
            delay_ms=_bounded(
                "delayMs",
                limits.delay_ms,
                max(s.crawl_default_delay_ms, min_delay),
                min_delay,
                s.crawl_max_delay_ms,
            ),
            page_timeout_seconds=_bounded(
                "pageTimeoutSeconds",
                limits.page_timeout_seconds,
                s.total_timeout_seconds,
                1,
                s.total_timeout_seconds,
            ),
            max_page_bytes=_bounded(
                "maxPageBytes", limits.max_page_bytes, s.max_response_bytes, 10_000, s.max_response_bytes
            ),
        )
    except ApiError as error:
        raise refuse(error) from None
    session.add(crawl)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise refuse(
            ApiError(409, "crawl_active", "This site already has a crawl queued or running.")
        ) from None
    audit.record(
        session,
        action="crawl.start",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="crawl",
        target_id=crawl.id,
        detail={
            "site_id": str(site.id),
            "mode": crawl.mode,
            "max_pages": crawl.max_pages,
            "max_depth": crawl.max_depth,
            "delay_ms": crawl.delay_ms,
        },
    )
    ring(session, "website")
    session.commit()
    return crawl


def get_crawl(session: Session, access: OrgAccess, crawl_id: uuid.UUID) -> Crawl:
    """Every crawl result is read through here. A public crawl of a site whose owner opted out is
    gone (410): its data is being deleted."""
    crawl = session.scalar(
        select(Crawl).where(Crawl.id == crawl_id, Crawl.organization_id == access.organization.id)
    )
    if crawl is None:
        raise ApiError(404, "not_found", "Not found.")
    if crawl.mode == PUBLIC and opt_outs.opted_out(session, crawl.host):
        raise opted_out_gone()
    return crawl


def opted_out_gone() -> ApiError:
    return ApiError(410, "opted_out", opt_outs.MESSAGE + " Its analyses are deleted.")


def list_crawls(session: Session, access: OrgAccess, site: Site) -> list[Crawl]:
    if site.mode == PUBLIC and opt_outs.opted_out(session, site.host):
        raise opted_out_gone()
    return list(
        session.scalars(
            select(Crawl)
            .where(Crawl.site_id == site.id, Crawl.organization_id == access.organization.id)
            .order_by(Crawl.created_at.desc())
            .limit(50)
        )
    )


def cancel_crawl(session: Session, access: OrgAccess, crawl: Crawl) -> Crawl:
    if not access.is_admin:
        audit.record(
            session,
            action="crawl.cancel",
            outcome="refused",
            organization_id=access.organization.id,
            actor_user_id=access.principal.user.id,
            target_type="crawl",
            target_id=crawl.id,
            detail={"code": "forbidden"},
        )
        session.commit()
        raise ApiError(403, "forbidden", ADMIN_ONLY)
    if crawl.status not in ACTIVE_STATUSES:
        raise ApiError(409, "crawl_finished", "This crawl has already ended.")
    if crawl.status == "queued" and crawl.started_at is None:
        crawl.status, crawl.end_reason, crawl.finished_at = "cancelled", "cancelled", now()
        crawl.message = "Cancelled before it started."
    else:
        # A worker ends it and records its coverage; a paused crawl is picked up for this at once.
        crawl.status, crawl.pause_reason, crawl.paused_at = "cancelling", None, None
    crawl.cancel_requested_at = now()
    audit.record(
        session,
        action="crawl.cancel",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="crawl",
        target_id=crawl.id,
    )
    session.commit()
    return crawl


def resume_crawl(session: Session, access: OrgAccess, crawl: Crawl, settings: Settings) -> Crawl:
    def refuse(error: ApiError) -> ApiError:
        audit.record(
            session,
            action="crawl.resume",
            outcome="refused",
            organization_id=access.organization.id,
            actor_user_id=access.principal.user.id,
            target_type="crawl",
            target_id=crawl.id,
            detail={"code": error.code},
        )
        session.commit()
        return error

    if not access.is_admin:
        raise refuse(ApiError(403, "forbidden", ADMIN_ONLY))
    if crawl.status != "paused":
        raise refuse(ApiError(409, "crawl_not_paused", "Only a paused crawl can be resumed."))
    storage = storage_problem(session, crawl.organization_id, crawl.mode, settings)
    if storage is not None:
        raise refuse(storage)
    paused_for = crawl.pause_reason
    crawl.status, crawl.pause_reason, crawl.paused_at = "queued", None, None
    crawl.message = None
    audit.record(
        session,
        action="crawl.resume",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="crawl",
        target_id=crawl.id,
        detail={"paused_for": paused_for},
    )
    ring(session, "website")
    session.commit()
    return crawl


def _audit(session: Session, access: OrgAccess, crawl: Crawl, action: str, outcome: str, **detail) -> None:
    audit.record(
        session,
        action=action,
        outcome=outcome,
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="crawl",
        target_id=crawl.id,
        detail=detail,
    )


def pin_crawl(session: Session, access: OrgAccess, crawl: Crawl) -> Crawl:
    """Makes a completed crawl, with its pages still stored, the site's baseline. A site has one
    baseline: pinning another crawl unpins the previous one, which retention then treats as usual."""

    def refuse(error: ApiError) -> ApiError:
        session.rollback()
        _audit(session, access, crawl, "crawl.pin", "refused", code=error.code)
        session.commit()
        return error

    if not access.is_admin:
        raise refuse(ApiError(403, "forbidden", ADMIN_ONLY))
    # Locked, so retention cannot remove its pages while it is being pinned (retention takes the
    # same lock and checks the pin).
    session.refresh(crawl, with_for_update=True)
    if crawl.mode != OWNED or crawl.status != "completed":
        raise refuse(ApiError(409, "crawl_not_pinnable", "Only a completed crawl can be pinned."))
    if crawl.pages_removed_at is not None:
        raise refuse(
            ApiError(
                409,
                "crawl_pages_removed",
                "This crawl's stored pages were removed by retention; only its summary remains.",
            )
        )
    if crawl.pinned_at is not None:
        session.commit()
        return crawl
    previous = session.scalar(
        select(Crawl)
        .where(Crawl.site_id == crawl.site_id, Crawl.pinned_at.is_not(None), Crawl.id != crawl.id)
        .with_for_update()
    )
    if previous is not None:
        previous.pinned_at = previous.pinned_by = None
        session.flush()
    crawl.pinned_at, crawl.pinned_by = now(), access.principal.user.id
    _audit(
        session,
        access,
        crawl,
        "crawl.pin",
        "succeeded",
        replaced=str(previous.id) if previous is not None else None,
    )
    try:
        session.commit()
    except IntegrityError:  # another crawl of the site was pinned at the same moment
        session.rollback()
        raise ApiError(
            409, "crawl_pin_conflict", "Another crawl of this site was pinned just now. Try again."
        ) from None
    return crawl


def unpin_crawl(session: Session, access: OrgAccess, crawl: Crawl) -> Crawl:
    if not access.is_admin:
        _audit(session, access, crawl, "crawl.unpin", "refused", code="forbidden")
        session.commit()
        raise ApiError(403, "forbidden", ADMIN_ONLY)
    session.refresh(crawl, with_for_update=True)
    if crawl.pinned_at is not None:
        crawl.pinned_at = crawl.pinned_by = None
        _audit(session, access, crawl, "crawl.unpin", "succeeded")
    session.commit()
    return crawl


def progress(session: Session, crawl: Crawl) -> dict:
    """Live counts from the queue, as defined in app.crawling.definitions."""
    rows = session.execute(
        select(CrawlUrl.status, CrawlUrl.reason, func.count())
        .where(CrawlUrl.crawl_id == crawl.id)
        .group_by(CrawlUrl.status, CrawlUrl.reason)
    ).all()
    sitemap_rows = session.execute(
        select(CrawlSitemap.status, func.count())
        .where(CrawlSitemap.crawl_id == crawl.id)
        .group_by(CrawlSitemap.status)
    ).all()
    stored, not_modified = session.execute(
        select(func.count(), func.count().filter(PageSnapshot.not_modified)).where(
            PageSnapshot.crawl_id == crawl.id
        )
    ).one()
    return {
        **definitions.summarize(rows),
        "pagesRequested": crawl.pages_requested,
        # Pages whose original content and extracted facts are stored (including pages whose
        # HTML could not be read, kept so they can be processed again).
        "pagesStored": stored,
        # Of those, pages the site reported unchanged (HTTP 304), processed from the stored copy.
        "pagesNotModified": not_modified,
        "sitemaps": dict(sitemap_rows),
    }


def list_urls(
    session: Session, crawl: Crawl, status: str | None, limit: int, offset: int
) -> tuple[list[CrawlUrl], int]:
    query = select(CrawlUrl).where(CrawlUrl.crawl_id == crawl.id)
    if status:
        query = query.where(CrawlUrl.status == status)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.scalars(query.order_by(CrawlUrl.depth, CrawlUrl.id).limit(limit).offset(offset))
    return list(rows), total


def list_sitemaps(session: Session, crawl: Crawl) -> list[CrawlSitemap]:
    return list(
        session.scalars(
            select(CrawlSitemap).where(CrawlSitemap.crawl_id == crawl.id).order_by(CrawlSitemap.id)
        )
    )


def _due(stamp: datetime) -> Select:
    """The oldest crawl that is queued, or whose worker stopped renewing its lease. Paused crawls wait
    for an admin. A crawl waits while another crawl of the same host is running."""
    other = aliased(Crawl)
    same_host_running = exists().where(
        other.host == Crawl.host, other.id != Crawl.id, other.status.in_(("running", "cancelling"))
    )
    return (
        select(Crawl)
        .where(
            or_(
                Crawl.status == "queued",
                (Crawl.status.in_(("running", "cancelling")))
                & (or_(Crawl.lease_expires_at.is_(None), Crawl.lease_expires_at < stamp)),
            ),
            ~same_host_running,
        )
        .order_by(Crawl.created_at)
        .limit(1)
    )


def next_due(session: Session) -> Crawl | None:
    """The crawl a worker would take now, without taking it."""
    return session.scalar(_due(now()))


def claim_next(session: Session, worker_id: str, settings: Settings) -> uuid.UUID | None:
    """Takes the crawl that is due next, if any."""
    stamp = now()
    crawl = session.scalar(_due(stamp).with_for_update(skip_locked=True))
    if crawl is None:
        session.rollback()
        return None
    crawl.lease_owner = worker_id
    crawl.lease_expires_at = stamp + timedelta(seconds=settings.crawl_lease_seconds)
    if crawl.status == "queued":
        crawl.status = "running"
    try:
        session.commit()
    except IntegrityError:  # another worker started a crawl of the same host at the same moment
        session.rollback()
        return None
    return crawl.id


def waiting(session: Session, crawl: Crawl, analysed: bool) -> dict | None:
    """Why a crawl does not go on at the moment (app.core.turns.waits_for), to show whoever waits for
    it. None while a worker runs it. analysed: whether its final results are there; they may have to
    wait as well after the crawl has ended."""
    if crawl.status == "queued":
        return waits_for(session, "website")
    if crawl.status in ("running", "cancelling"):
        if crawl.lease_expires_at is None or crawl.lease_expires_at < now():
            return waits_for(session, "website")  # its worker stopped; the next one goes on with it
        return waits(session, crawl.lease_owner)
    if crawl.finished_at is None or analysed or crawl.pages_removed_at is not None:
        return None
    wait = waits_for(session, "website")
    return None if wait["waitingFor"] == "queue" else wait  # a worker is at it
