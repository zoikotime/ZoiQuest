"""Public Website Analysis: analysing the public pages of a site the organization does not own.

A public site is registered with a confirmed lawful purpose, which records its own source grant
(public_site, data class C1: public web content). It never carries an ownership proof, and its data,
budgets and retention are kept apart from owned sites (the database ties each crawl to its site's
mode).

Crawling real third-party sites stays switched off (public_analysis_enabled) until the legal review,
the crawler information page and the opt-out process are approved. Switching it on also needs the
approved policy's version, the information page's address and a contact (readiness()); until all
are set, public crawls are refused as not ready. Configured local test sites can always be analysed,
outside production. Every public crawl also checks the opt-out list (app.sites.opt_outs) and the
quotas, starts with a small first crawl, and expands only when an admin asks for it after a first
crawl that the page limit cut short.

Quotas, over the last 24 hours (all configurable): public crawls running at once and public sites
added, per organization; pages requested, per organization, counting each running crawl at its page
limit; and public crawls of one host, across all organizations, so many customers cannot load one
site. A refusal says only that a limit was reached, never who else analysed the site.
"""

import math
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app import audit
from app.auth.identity import OrgAccess
from app.core.config import Settings
from app.core.errors import ApiError
from app.fetching.url_policy import UrlPolicy, UrlRefused, parse_url
from app.models import Crawl, Site, SourceGrant
from app.models.crawl import ACTIVE_STATUSES
from app.sites import opt_outs
from app.sites.service import _admin_only, _refuse, now

PUBLIC = "public"
PURPOSES = ("competitor_research", "client_or_prospect_audit", "market_research", "own_site_without_access")
GRANT_DAYS = 365
DAY = timedelta(days=1)
# What must be set before public analysis of real sites can be switched on.
PREREQUISITES = ("public_policy_version", "crawler_info_url", "crawler_contact")


def opted_out_error() -> ApiError:
    return ApiError(409, "opted_out", opt_outs.MESSAGE)


def readiness(settings: Settings) -> list[str]:
    """The prerequisites that are not set yet."""
    return [name for name in PREREQUISITES if not getattr(settings, name)]


def availability(settings: Settings) -> dict:
    """Whether public crawls can start, and of which sites, for the console. reason: why real
    third-party sites cannot be analysed (legal_review_pending while switched off, not_ready while
    switched on without its prerequisites, listed in missing), or None."""
    missing = readiness(settings)
    if settings.public_analysis_enabled and not missing:
        return {"enabled": True, "scope": "public_sites", "reason": None, "missing": []}
    reason = "not_ready" if settings.public_analysis_enabled else "legal_review_pending"
    if development_real_sites(settings):
        return {"enabled": True, "scope": "development_public_sites", "reason": reason, "missing": missing}
    if not settings.is_production and settings.local_test_sites:
        return {"enabled": True, "scope": "local_test_sites_only", "reason": reason, "missing": missing}
    return {"enabled": False, "scope": "none", "reason": reason, "missing": missing}


def is_test_site(settings: Settings, host: str) -> bool:
    """A configured local test site, which can be analysed outside production whatever the switch."""
    return not settings.is_production and host in settings.local_test_sites


def development_real_sites(settings: Settings) -> bool:
    """Outside production, real public websites may be analysed for local development."""
    return not settings.is_production and settings.public_analysis_development_real_sites


def gate_problem(settings: Settings, host: str) -> ApiError | None:
    """Why a public crawl of this host may not start or go on now: the switch, or its prerequisites,
    for a host that is not a local test site (or any host, in development with real sites allowed)."""
    if is_test_site(settings, host) or development_real_sites(settings):
        return None
    if not settings.public_analysis_enabled:
        return ApiError(
            409,
            "public_analysis_not_enabled",
            "Public website analysis is not enabled yet: the legal review, the crawler information page "
            "and the opt-out process must be approved first. Until then only local test sites can be "
            "analysed.",
        )
    missing = readiness(settings)
    if missing:
        return ApiError(
            409,
            "public_analysis_not_ready",
            "Public website analysis is switched on but not ready: set "
            + ", ".join(f"ZQ_{name.upper()}" for name in missing)
            + ".",
        )
    return None


def opted_out(session: Session, host: str) -> bool:
    """The host, or a domain it belongs to, is on the opt-out list."""
    return opt_outs.opted_out(session, host)


def _retry_after(oldest: datetime | None, at: datetime) -> dict[str, str] | None:
    """Retry-After for a quota over the last 24 hours: when its oldest counted entry leaves it."""
    if oldest is None:
        return None
    return {"Retry-After": str(max(math.ceil((oldest + DAY - at).total_seconds()), 1))}


def _quota(message: str, headers: dict[str, str] | None = None) -> ApiError:
    return ApiError(429, "quota_exceeded", message, headers=headers)


def usage(session: Session, organization_id, at: datetime | None = None) -> dict:
    """The organization's public analysis use counted by the quotas, over the last 24 hours."""
    at = at or now()
    since = at - DAY
    active = session.scalar(
        select(func.count(Crawl.id)).where(
            Crawl.organization_id == organization_id,
            Crawl.mode == PUBLIC,
            Crawl.status.in_(ACTIVE_STATUSES),
        )
    )
    sites, oldest_site = session.execute(
        select(func.count(Site.id), func.min(Site.created_at)).where(
            Site.organization_id == organization_id, Site.mode == PUBLIC, Site.created_at > since
        )
    ).one()
    # A running crawl counts at its page limit; an ended one at the pages it requested.
    pages, oldest_crawl = session.execute(
        select(
            func.coalesce(
                func.sum(
                    case((Crawl.status.in_(ACTIVE_STATUSES), Crawl.max_pages), else_=Crawl.pages_requested)
                ),
                0,
            ),
            func.min(Crawl.created_at),
        ).where(Crawl.organization_id == organization_id, Crawl.mode == PUBLIC, Crawl.created_at > since)
    ).one()
    return {
        "activeCrawls": active,
        "sitesAdded": sites,
        "pagesRequested": int(pages),
        "oldestSite": oldest_site,
        "oldestCrawl": oldest_crawl,
    }


def _site_quota(session: Session, organization_id, settings: Settings) -> ApiError | None:
    at = now()
    used = usage(session, organization_id, at)
    limit = settings.public_max_new_sites_per_day
    if used["sitesAdded"] >= limit:
        return _quota(
            f"The organization added {limit} public sites in the last 24 hours, its limit.",
            _retry_after(used["oldestSite"], at),
        )
    return None


def _crawl_quota(session: Session, site: Site, max_pages: int, settings: Settings) -> ApiError | None:
    at = now()
    used = usage(session, site.organization_id, at)
    # The site's own running crawl is refused as crawl_active, which says more.
    others_active = session.scalar(
        select(func.count(Crawl.id)).where(
            Crawl.organization_id == site.organization_id,
            Crawl.mode == PUBLIC,
            Crawl.status.in_(ACTIVE_STATUSES),
            Crawl.site_id != site.id,
        )
    )
    limit = settings.public_max_active_crawls_per_organization
    if others_active >= limit:
        return _quota(
            f"The organization already has {limit} public "
            f"{'analysis' if limit == 1 else 'analyses'} running, its limit. Start this one when "
            f"{'it ends' if limit == 1 else 'one ends'}."
        )
    pages_left = settings.public_max_pages_per_day - used["pagesRequested"]
    if max_pages > pages_left:
        return _quota(
            f"The organization can request {max(pages_left, 0)} more public pages in the next 24 hours "
            f"(limit {settings.public_max_pages_per_day}); this crawl may request {max_pages}.",
            _retry_after(used["oldestCrawl"], at),
        )
    host_crawls, oldest = session.execute(
        select(func.count(Crawl.id), func.min(Crawl.created_at)).where(
            Crawl.mode == PUBLIC, Crawl.host == site.host, Crawl.created_at > at - DAY
        )
    ).one()
    if host_crawls >= settings.public_max_crawls_per_host_per_day:
        return _quota(
            "This site has reached its daily number of public analyses, a limit that protects the site. "
            "Try again later.",
            _retry_after(oldest, at),
        )
    return None


def register_public_site(
    session: Session, access: OrgAccess, url: str, purpose: str, confirmed: bool, settings: Settings
) -> Site:
    _admin_only(session, access, "public_site.register", None)

    def refuse(error: ApiError) -> ApiError:
        return _refuse(session, access, "public_site.register", None, error)

    if not confirmed:
        raise refuse(
            ApiError(
                422,
                "purpose_not_confirmed",
                "Confirm that the analysis is for the stated lawful purpose and uses public pages only.",
            )
        )
    if purpose not in PURPOSES:
        raise refuse(ApiError(422, "invalid_purpose", f"purpose must be one of: {', '.join(PURPOSES)}."))
    try:
        target = parse_url(url.strip())
        UrlPolicy(settings).check_port(target)
    except UrlRefused as exc:
        raise refuse(ApiError(422, exc.code, exc.message)) from None
    if target.is_ip_literal:
        raise refuse(ApiError(422, "invalid_host", "Enter the site by its host name, not an IP address."))
    if opted_out(session, target.host):
        raise refuse(opted_out_error())
    existing = session.scalar(
        select(Site).where(
            Site.organization_id == access.organization.id, Site.mode == PUBLIC, Site.origin == target.origin
        )
    )
    if existing is not None and existing.status != "revoked":
        raise ApiError(409, "site_exists", "This site is already in Public Website Analysis.")
    if existing is None:
        quota = _site_quota(session, access.organization.id, settings)
        if quota is not None:
            raise refuse(quota)
        site = _new_site(access, target, purpose)
        session.add(site)
        session.flush()
    else:
        # Revoked earlier (its owner opted out, since withdrawn): authorized again for the purpose
        # confirmed now, with a new source grant.
        site = existing
        site.public_purpose, site.status = purpose, "authorized"
    grant = SourceGrant(
        organization_id=site.organization_id,
        source_kind="public_site",
        site_id=site.id,
        purpose=purpose,
        data_class="C1",
        status="active",
        granted_by=access.principal.user.id,
        expires_at=now() + timedelta(days=GRANT_DAYS),
    )
    session.add(grant)
    session.flush()
    site.source_grant_id = grant.id
    audit.record(
        session,
        action="public_site.register",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id,
        detail={
            "origin": site.origin,
            "purpose": purpose,
            "lawful_purpose_confirmed": True,
            "source_grant_id": str(grant.id),
            "authorized_again": existing is not None,
        },
    )
    session.commit()
    return site


def _new_site(access: OrgAccess, target, purpose: str) -> Site:
    return Site(
        organization_id=access.organization.id,
        mode=PUBLIC,
        public_purpose=purpose,
        origin=target.origin,
        scheme=target.scheme,
        host=target.host,
        port=target.port,
        host_allowlist=[target.host],
        path_allowlist=["/"],
        path_denylist=[],
        data_class="C1",
        status="authorized",
        created_by=access.principal.user.id,
    )


def list_public_sites(session: Session, access: OrgAccess) -> list[Site]:
    return list(
        session.scalars(
            select(Site)
            .where(Site.organization_id == access.organization.id, Site.mode == PUBLIC)
            .order_by(Site.created_at)
        )
    )


def crawl_problem(
    session: Session, site: Site, max_pages: int | None, expand: bool, settings: Settings
) -> tuple[ApiError | None, int]:
    """Why this public crawl may not start (or None), and the page limit to use."""
    gate = gate_problem(settings, site.host)
    if gate is not None:
        return gate, 0
    if opted_out(session, site.host):
        return opted_out_error(), 0
    problem, limit = _page_limit(session, site, max_pages, expand, settings)
    if problem is None:
        problem = _crawl_quota(session, site, limit, settings)
    return problem, limit if problem is None else 0


def _page_limit(
    session: Session, site: Site, max_pages: int | None, expand: bool, settings: Settings
) -> tuple[ApiError | None, int]:
    first = settings.public_first_max_pages
    if not expand:
        if max_pages is not None and max_pages > first:
            return ApiError(
                409,
                "expansion_not_approved",
                f"A public analysis starts with at most {first} pages. Review the first crawl's counts, then "
                "ask for a larger crawl with expand set.",
            ), 0
        return None, max_pages or first
    last = session.scalar(
        select(Crawl)
        .where(
            Crawl.site_id == site.id,
            Crawl.organization_id == site.organization_id,
            Crawl.status == "completed",
        )
        .order_by(Crawl.created_at.desc())
        .limit(1)
    )
    if last is None or last.coverage_reason != "page_limit":
        return ApiError(
            409,
            "expansion_not_needed",
            "A larger public crawl is allowed only after a completed crawl that the page limit cut short.",
        ), 0
    ceiling = settings.public_max_pages
    if max_pages is None or not first < max_pages <= ceiling:
        return ApiError(422, "invalid_limit", f"maxPages must be between {first + 1} and {ceiling}."), 0
    return None, max_pages
