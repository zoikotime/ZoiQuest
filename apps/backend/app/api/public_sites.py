"""Public Website Analysis: sites an organization analyses without owning them. Admins add them, with a
confirmed lawful purpose; members read them. Crawls, pages, checks and structure of a public site use
the same crawl endpoints as owned sites, and every response says the site's mode."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.orm import Session

from app.api.sites import _access
from app.auth.identity import OrgAccess
from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.sites import public
from app.sites.schemas import Schema, SiteOut

router = APIRouter(prefix="/v1/orgs/{org_id}", tags=["public analysis"])


class RegisterPublicSite(Schema):
    url: str = Field(min_length=1, max_length=2048, description="The public site's address")
    purpose: Literal[public.PURPOSES]  # type: ignore[valid-type]
    # The admin confirms that the analysis serves this lawful purpose and reads public pages only.
    confirm_lawful_purpose: bool = False


class QuotasOut(Schema):
    """Limits over the last 24 hours. Per organization: crawls at once, sites added, pages requested;
    per analysed site, across all organizations: crawls."""

    max_active_crawls: int
    max_new_sites_per_day: int
    max_pages_per_day: int
    max_crawls_per_site_per_day: int


class UsageOut(Schema):
    """The organization's own use over the last 24 hours; a running crawl counts at its page limit."""

    active_crawls: int
    sites_added: int
    pages_requested: int


class PublicAvailabilityOut(Schema):
    """enabled: whether public crawls can start; scope: public_sites, local_test_sites_only or none;
    reason: legal_review_pending while crawling real third-party sites is switched off, not_ready
    while it is switched on without its prerequisites (listed in missing: public_policy_version,
    crawler_info_url, crawler_contact)."""

    enabled: bool
    scope: str
    reason: str | None
    missing: list[str]
    first_crawl_max_pages: int
    max_pages: int
    min_delay_ms: int
    purposes: list[str]
    user_agent: str
    crawler_info_url: str | None
    crawler_contact: str | None
    policy_version: str | None
    content_downloads: bool
    quotas: QuotasOut
    usage: UsageOut


@router.get("/public-analysis", response_model=PublicAvailabilityOut)
def availability(
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PublicAvailabilityOut:
    used = public.usage(session, access.organization.id)
    return PublicAvailabilityOut(
        **public.availability(settings),
        first_crawl_max_pages=settings.public_first_max_pages,
        max_pages=settings.public_max_pages,
        min_delay_ms=max(settings.public_min_delay_ms, settings.crawl_min_delay_ms),
        purposes=list(public.PURPOSES),
        user_agent=settings.user_agent,
        crawler_info_url=settings.crawler_info_url,
        crawler_contact=settings.crawler_contact,
        policy_version=settings.public_policy_version,
        content_downloads=settings.public_content_downloads,
        quotas=QuotasOut(
            max_active_crawls=settings.public_max_active_crawls_per_organization,
            max_new_sites_per_day=settings.public_max_new_sites_per_day,
            max_pages_per_day=settings.public_max_pages_per_day,
            max_crawls_per_site_per_day=settings.public_max_crawls_per_host_per_day,
        ),
        usage=UsageOut(
            active_crawls=used["activeCrawls"],
            sites_added=used["sitesAdded"],
            pages_requested=used["pagesRequested"],
        ),
    )


@router.get("/public-sites", response_model=list[SiteOut])
def list_public_sites(
    access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> list[SiteOut]:
    return [SiteOut.of(s) for s in public.list_public_sites(session, access)]


@router.post("/public-sites", response_model=SiteOut, status_code=201)
def register_public_site(
    body: RegisterPublicSite,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SiteOut:
    site = public.register_public_site(
        session, access, body.url, body.purpose, body.confirm_lawful_purpose, settings
    )
    return SiteOut.of(site)
