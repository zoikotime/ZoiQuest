"""Owned-site routes. Every route checks membership of the organization in the address."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_fetcher
from app.auth.identity import OrgAccess, Principal, get_principal, org_access
from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.fetching.fetcher import SafeFetcher
from app.sites import service
from app.sites.schemas import (
    ChallengeOut,
    FetchOut,
    PageOut,
    PreviewOut,
    PreviewRequest,
    RegisteredSite,
    RegisterSite,
    SiteOut,
    VerifySite,
)

router = APIRouter(prefix="/v1/orgs/{org_id}/sites", tags=["sites"])


def _access(
    org_id: uuid.UUID, principal: Principal = Depends(get_principal), session: Session = Depends(get_session)
) -> OrgAccess:
    return org_access(session, principal, org_id)


@router.get("", response_model=list[SiteOut])
def list_sites(
    access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> list[SiteOut]:
    return [SiteOut.of(s) for s in service.list_sites(session, access)]


@router.post("", response_model=RegisteredSite, status_code=201)
def register(
    body: RegisterSite,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> RegisteredSite:
    site, issued = service.register_site(session, access, body.url, settings)
    return RegisteredSite(site=SiteOut.of(site), challenge=ChallengeOut.of(site, issued))


@router.get("/{site_id}", response_model=SiteOut)
def get_site(
    site_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> SiteOut:
    return SiteOut.of(service.get_site(session, access, site_id))


@router.post("/{site_id}/challenges", response_model=ChallengeOut, status_code=201)
def new_challenge(
    site_id: uuid.UUID,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ChallengeOut:
    site = service.get_site(session, access, site_id)
    return ChallengeOut.of(site, service.new_challenge(session, access, site, settings))


@router.post("/{site_id}/verify", response_model=SiteOut)
def verify(
    site_id: uuid.UUID,
    body: VerifySite,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    fetcher: SafeFetcher = Depends(get_fetcher),
    settings: Settings = Depends(get_settings),
) -> SiteOut:
    site = service.get_site(session, access, site_id)
    return SiteOut.of(service.verify(session, access, site, body.method, fetcher, settings))


@router.post("/{site_id}/authorize", response_model=SiteOut)
def authorize(
    site_id: uuid.UUID, access: OrgAccess = Depends(_access), session: Session = Depends(get_session)
) -> SiteOut:
    site = service.get_site(session, access, site_id)
    return SiteOut.of(service.authorize(session, access, site))


@router.post("/{site_id}/page-preview", response_model=PreviewOut)
def page_preview(
    site_id: uuid.UUID,
    body: PreviewRequest,
    access: OrgAccess = Depends(_access),
    session: Session = Depends(get_session),
    fetcher: SafeFetcher = Depends(get_fetcher),
) -> PreviewOut:
    site = service.get_site(session, access, site_id)
    result = service.preview_page(session, access, site, body.url, fetcher)
    return PreviewOut(
        fetch=FetchOut.of(result.fetched), page=PageOut.of(result.page) if result.page else None
    )
