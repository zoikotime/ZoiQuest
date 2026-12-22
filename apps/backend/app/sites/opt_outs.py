"""Opting out of Public Website Analysis.

A site owner who asks not to be analysed is put on the opt-out list, for the host and every
subdomain. Adding a host revokes it for every organization at once:
- no public site of it can be added, and no public crawl of it can start;
- each public site of it is revoked with its source grant; its crawls stop before their next page;
- the public data stored for those sites is deleted: crawls, their address lists, sitemaps, pages,
  links, images, checks and findings, the site's address list, and the content only they used.
  Each organization gets a receipt in the audit log with what was deleted, under one receipt id.
Each site keeps its own record (address, purpose, revoked), so its organization can see why the
analysis ended; reading its crawls is refused with 410 until they are gone.

A crawl that a worker is running is deleted when it stops, before its next page; the storage
clean-up deletes anything left over. Stored files go to the content store's trash at the next
clean-up and are deleted after its grace period, like any released content.

Owned sites are never affected: an owner analysing a site they proved is not public analysis.
Removing a host from the list lets it be analysed again; a revoked site stays revoked until an admin
adds it again with a confirmed purpose.
"""

import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.fetching.url_policy import UrlRefused, parse_url
from app.models import Crawl, CrawlOptOut, PageSnapshot, Site, SiteUrl, SourceGrant
from app.models.crawl import ACTIVE_STATUSES
from app.storage import accounting, retention

# How the request reached the operator, recorded with it.
SOURCES = ("email", "form", "letter", "phone", "other")
MESSAGE = "The owner of this site asked not to be analysed by ZoiQuest."
END_REASON = "opted_out"


def now() -> datetime:
    return datetime.now(UTC)


def normalize(host: str) -> str:
    """The host as the list keeps it: lower case, without a final dot, non-ASCII names in their
    ASCII form. Raises ValueError when it is not a host name."""
    raw = (host or "").strip()
    if not raw or any(c in raw for c in "/:@?#"):
        raise ValueError("Give a host name such as example.com, without a scheme, port or path.")
    try:
        target = parse_url(f"https://{raw}/")
    except UrlRefused as exc:
        raise ValueError(exc.message) from None
    if target.is_ip_literal:
        raise ValueError("Give a host name, not an IP address.")
    return target.host


def candidates(host: str) -> list[str]:
    """The host and the domains it belongs to, without the top-level domain alone."""
    labels = host.lower().rstrip(".").split(".")
    return [".".join(labels[i:]) for i in range(len(labels) - 1)] or [host.lower()]


def opted_out(session: Session, host: str) -> bool:
    """The host, or a domain it belongs to, is on the opt-out list."""
    return (
        session.scalar(select(CrawlOptOut.id).where(CrawlOptOut.host.in_(candidates(host))).limit(1))
        is not None
    )


def _of_host(host: str):
    """Sites of the host or of any of its subdomains."""
    return or_(Site.host == host, Site.host.endswith("." + host, autoescape=True))


def public_sites(session: Session, host: str) -> list[Site]:
    return list(
        session.scalars(
            select(Site)
            .where(Site.mode == "public", _of_host(host))
            .order_by(Site.organization_id, Site.created_at)
        )
    )


@dataclass
class Counts:
    """What one organization lost for one opt-out."""

    sites: int = 0
    crawls_deleted: int = 0
    crawls_stopping: int = 0  # held by a worker; deleted when it stops
    pages: int = 0
    links: int = 0
    images: int = 0
    addresses: int = 0
    content_released: int = 0
    bytes_released: int = 0


@dataclass
class Receipt:
    receipt_id: str
    host: str
    organizations: dict[str, Counts]
    complete: bool  # no public crawl, page or address of the host is left

    def as_dict(self) -> dict:
        return {
            "receipt": self.receipt_id,
            "host": self.host,
            "complete": self.complete,
            "organizations": {org: asdict(c) for org, c in self.organizations.items()},
        }


def add(
    session: Session, host: str, *, source: str, reason: str | None, at: datetime | None = None
) -> Receipt:
    """Puts the host on the list, revokes its public sites everywhere and deletes their data."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of: {', '.join(SOURCES)}")
    at = at or now()
    host = normalize(host)
    receipt_id = str(uuid.uuid4())
    if session.scalar(select(CrawlOptOut.id).where(CrawlOptOut.host == host)) is None:
        session.add(CrawlOptOut(host=host, reason=(reason or "").strip()[:300] or None))
    audit.record(
        session,
        action="crawl_opt_out.add",
        outcome="succeeded",
        organization_id=None,
        actor_user_id=None,
        target_type="host",
        target_id=host,
        detail={"source": source, "receipt": receipt_id},
    )
    session.commit()
    revoke(session, host, at)
    return purge(session, host, at, receipt_id)


def remove(session: Session, host: str, *, source: str) -> bool:
    """Takes the host off the list. Returns False when it was not on it."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of: {', '.join(SOURCES)}")
    host = normalize(host)
    row = session.scalar(select(CrawlOptOut).where(CrawlOptOut.host == host))
    if row is not None:
        session.delete(row)
    audit.record(
        session,
        action="crawl_opt_out.remove",
        outcome="succeeded" if row is not None else "refused",
        organization_id=None,
        actor_user_id=None,
        target_type="host",
        target_id=host,
        detail={"source": source},
    )
    session.commit()
    return row is not None


def revoke(session: Session, host: str, at: datetime) -> None:
    """Revokes every public site of the host and its source grant, and cancels the crawls no worker
    holds. Crawls a worker is running stop before their next page (app.sites.service.fetch_problem)."""
    for site in session.scalars(select(Site).where(Site.mode == "public", _of_host(host)).with_for_update()):
        changed = site.status != "revoked"
        site.status = "revoked"
        grant = session.get(SourceGrant, site.source_grant_id) if site.source_grant_id else None
        if grant is not None and grant.status == "active":
            grant.status, grant.revoked_at = "revoked", at
        for crawl in session.scalars(
            select(Crawl).where(Crawl.site_id == site.id, Crawl.status.in_(ACTIVE_STATUSES)).with_for_update()
        ):
            if not _held(crawl, at):
                _cancel(crawl, at)
        if changed:
            audit.record(
                session,
                action="public_site.revoke",
                outcome="succeeded",
                organization_id=site.organization_id,
                actor_user_id=None,
                target_type="site",
                target_id=site.id,
                detail={"reason": END_REASON, "host": host},
            )
    session.commit()


def purge(session: Session, host: str, at: datetime, receipt_id: str) -> Receipt:
    """Deletes the stored data of the host's public sites, except crawls a worker still holds, and
    records a receipt for each organization."""
    counts: dict[uuid.UUID, Counts] = {}
    for site_id, org in session.execute(
        select(Site.id, Site.organization_id).where(Site.mode == "public", _of_host(host))
    ).all():
        c = counts.setdefault(org, Counts())
        c.sites += 1
        for crawl_id in session.scalars(select(Crawl.id).where(Crawl.site_id == site_id)).all():
            deleted = _delete_crawl(session, org, crawl_id, at, receipt_id)
            if deleted is None:
                c.crawls_stopping += 1
                continue
            c.crawls_deleted += 1
            c.pages += deleted.pages
            c.links += deleted.links
            c.images += deleted.images
            c.content_released += deleted.content
            c.bytes_released += deleted.bytes
        if not session.scalar(select(exists().where(Crawl.site_id == site_id))):
            # The site's address list goes once no crawl uses it; its own record stays.
            c.addresses += session.execute(
                delete(SiteUrl).where(SiteUrl.site_id == site_id, SiteUrl.organization_id == org)
            ).rowcount
        session.commit()
    for org, c in counts.items():
        audit.record(
            session,
            action="public_site.purge",
            outcome="succeeded",
            organization_id=org,
            actor_user_id=None,
            target_type="host",
            target_id=host,
            detail={"reason": END_REASON, "receipt": receipt_id, **asdict(c)},
        )
    session.commit()
    return Receipt(
        receipt_id,
        host,
        {str(org): c for org, c in counts.items()},
        complete=remaining(session, host) == {"crawls": 0, "pages": 0, "addresses": 0},
    )


def remaining(session: Session, host: str) -> dict[str, int]:
    """Public crawls, pages and addresses of the host that are still stored."""
    sites = select(Site.id).where(Site.mode == "public", _of_host(host))
    return {
        "crawls": session.scalar(select(func.count(Crawl.id)).where(Crawl.site_id.in_(sites))),
        "pages": session.scalar(select(func.count(PageSnapshot.id)).where(PageSnapshot.site_id.in_(sites))),
        "addresses": session.scalar(select(func.count(SiteUrl.id)).where(SiteUrl.site_id.in_(sites))),
    }


def purge_crawl_if_opted_out(session: Session, crawl_id: uuid.UUID) -> bool:
    """After a public crawl stops: when its host is on the list, deletes the host's public data and
    returns True."""
    row = session.execute(select(Crawl.mode, Crawl.host).where(Crawl.id == crawl_id)).first()
    if row is None or row.mode != "public" or not opted_out(session, row.host):
        return False
    host = next(h for h in candidates(row.host) if _listed(session, h))
    revoke(session, host, now())
    purge(session, host, now(), str(uuid.uuid4()))
    return True


def listed_hosts(session: Session) -> list[str]:
    return list(session.scalars(select(CrawlOptOut.host).order_by(CrawlOptOut.host)))


def purge_all(session: Session, at: datetime | None = None) -> int:
    """Deletes what is left of every listed host's public data (a safety net for the clean-up).
    Returns how many hosts still had data."""
    at = at or now()
    handled = 0
    for host in listed_hosts(session):
        left = remaining(session, host)
        revoked = session.scalar(
            select(exists().where(Site.mode == "public", _of_host(host), Site.status != "revoked"))
        )
        if not any(left.values()) and not revoked:
            continue
        handled += 1
        revoke(session, host, at)
        purge(session, host, at, str(uuid.uuid4()))
    return handled


def _listed(session: Session, host: str) -> bool:
    return session.scalar(select(CrawlOptOut.id).where(CrawlOptOut.host == host)) is not None


def _held(crawl: Crawl, at: datetime) -> bool:
    """A worker holds the crawl now: it stops by itself before its next page."""
    return (
        crawl.status in ("running", "cancelling")
        and crawl.lease_owner is not None
        and crawl.lease_expires_at is not None
        and crawl.lease_expires_at > at
    )


def _cancel(crawl: Crawl, at: datetime) -> None:
    crawl.status, crawl.end_reason, crawl.message = "cancelled", END_REASON, MESSAGE
    crawl.pause_reason = None
    crawl.finished_at = crawl.finished_at or at
    crawl.lease_owner, crawl.lease_expires_at = None, None


def _delete_crawl(
    session: Session, org: uuid.UUID, crawl_id: uuid.UUID, at: datetime, receipt_id: str
) -> retention.Released | None:
    """Deletes one public crawl with everything recorded under it, and commits. None, changing
    nothing, while a worker holds it."""
    crawl = session.scalar(
        select(Crawl)
        .where(Crawl.id == crawl_id, Crawl.organization_id == org, Crawl.mode == "public")
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if crawl is None:
        session.rollback()
        return retention.Released()
    if crawl.status in ACTIVE_STATUSES:
        if _held(crawl, at):
            session.rollback()
            return None
        _cancel(crawl, at)
    crawl.pinned_at = None
    session.commit()
    released = (
        retention.remove_pages(session, retention.PagesToRemove(crawl_id, org, "public", END_REASON), at)
        or retention.Released()
    )
    accounting.lock_usage(session, org, "public")
    crawl = session.scalar(
        select(Crawl).where(Crawl.id == crawl_id).with_for_update().execution_options(populate_existing=True)
    )
    if crawl is None:
        session.rollback()
        return released
    robots_copy = crawl.robots_blob_id
    # Addresses, sitemaps, checks, findings and resolutions go with the crawl (ON DELETE CASCADE).
    session.delete(crawl)
    session.flush()
    freed = accounting.release_blobs(session, org, "public", candidates={robots_copy}) if robots_copy else []
    released.content += len(freed)
    released.bytes += sum(size for _sha, size in freed)
    audit.record(
        session,
        action="crawl.purged",
        outcome="succeeded",
        organization_id=org,
        actor_user_id=None,
        target_type="crawl",
        target_id=crawl_id,
        detail={"reason": END_REASON, "receipt": receipt_id, "pages": released.pages},
    )
    session.commit()
    return released
