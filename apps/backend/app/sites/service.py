"""Owned sites: registration, ownership proof, authorization and single-page fetching.

Flow: register (pending) -> place the token on the site -> verify (verified) -> an admin
authorizes, which records a source grant (authorized) -> pages may be fetched while the proof
and the grant are current. Proof is checked on the exact origin with no redirects allowed.
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import lxml.html
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.auth.identity import OrgAccess, require_admin
from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.fetching.fetcher import FetchResult, SafeFetcher, ScopeCheck
from app.fetching.url_policy import Target, UrlPolicy, UrlRefused, parse_url
from app.models import OwnershipChallenge, Site, SourceGrant
from app.processing.html import ProcessedPage, process_page
from app.sites import opt_outs

WELL_KNOWN_PATH = "/.well-known/zoiquest-site-verification.txt"
META_NAME = "zoiquest-site-verification"
TOKEN_PREFIX = "zq-site-"  # noqa: S105 - a prefix, not a secret
MAX_ATTEMPTS = 20


def now() -> datetime:
    return datetime.now(UTC)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def effective_status(site: Site, at: datetime | None = None) -> str:
    """The stored status, except that a lapsed proof shows as proof_expired. A public site has no
    proof; its permission is its source grant, checked before every fetch."""
    if site.mode == "public":
        return site.status
    at = at or now()
    if site.status in ("verified", "authorized") and (
        site.proof_expires_at is None or site.proof_expires_at <= at
    ):
        return "proof_expired"
    return site.status


OUTSIDE_SITE = "The address is outside the verified site."
EXCLUDED_PATH = "The address is in an excluded part of the site."
NOT_ALLOWED_PATH = "The address is outside the allowed parts of the site."


def site_scope(site: Site) -> ScopeCheck:
    """Addresses inside the verified origin and its allowed paths, and nothing else."""

    def check(target: Target) -> str | None:
        if target.origin != site.origin or target.host not in site.host_allowlist:
            return OUTSIDE_SITE
        path = target.path.split("?")[0]
        if any(path.startswith(p) for p in site.path_denylist):
            return EXCLUDED_PATH
        if not any(path.startswith(p) for p in site.path_allowlist):
            return NOT_ALLOWED_PATH
        return None

    return check


def _exact_origin(site: Site) -> ScopeCheck:
    return lambda target: (
        None if target.origin == site.origin else "Ownership is checked on the exact site address."
    )


def get_site(session: Session, access: OrgAccess, site_id: uuid.UUID) -> Site:
    site = session.scalar(
        select(Site).where(Site.id == site_id, Site.organization_id == access.organization.id)
    )
    if site is None:
        raise ApiError(404, "not_found", "Not found.")
    return site


def list_sites(session: Session, access: OrgAccess) -> list[Site]:
    """The organization's owned sites. Public sites are listed apart (app.sites.public)."""
    return list(
        session.scalars(
            select(Site)
            .where(Site.organization_id == access.organization.id, Site.mode == "owned")
            .order_by(Site.created_at)
        )
    )


def _owned_only(session: Session, access: OrgAccess, action: str, site: Site) -> None:
    """Ownership steps never apply to a public site: it is analysed without any claim to own it."""
    if site.mode != "owned":
        raise _refuse(
            session,
            access,
            action,
            site,
            ApiError(409, "public_site", "This is a public site: ownership is not claimed or proven for it."),
        )


@dataclass
class IssuedChallenge:
    token: str
    expires_at: datetime


def _refuse(
    session: Session,
    access: OrgAccess,
    action: str,
    site: Site | None,
    error: ApiError,
    detail: dict | None = None,
) -> ApiError:
    audit.record(
        session,
        action=action,
        outcome="refused",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id if site else None,
        detail={"code": error.code, **(detail or {})},
    )
    session.commit()
    return error


def _admin_only(session: Session, access: OrgAccess, action: str, site: Site | None) -> None:
    try:
        require_admin(access)
    except ApiError as error:
        raise _refuse(session, access, action, site, error) from None


def register_site(
    session: Session, access: OrgAccess, url: str, settings: Settings
) -> tuple[Site, IssuedChallenge]:
    _admin_only(session, access, "site.register", None)
    try:
        target = parse_url(url.strip())
        UrlPolicy(settings).check_port(target)
    except UrlRefused as exc:
        raise _refuse(session, access, "site.register", None, ApiError(422, exc.code, exc.message)) from None
    if target.is_ip_literal:
        raise _refuse(
            session,
            access,
            "site.register",
            None,
            ApiError(422, "invalid_host", "Register the site by its host name, not an IP address."),
        )
    exists = session.scalar(
        select(Site.id).where(Site.organization_id == access.organization.id, Site.origin == target.origin)
    )
    if exists:
        raise ApiError(409, "site_exists", "This site is already registered.")

    site = Site(
        organization_id=access.organization.id,
        origin=target.origin,
        scheme=target.scheme,
        host=target.host,
        port=target.port,
        host_allowlist=[target.host],
        path_allowlist=["/"],
        path_denylist=[],
        data_class="C2",
        status="pending",
        created_by=access.principal.user.id,
    )
    session.add(site)
    session.flush()
    issued = _issue(session, access, site, settings)
    audit.record(
        session,
        action="site.register",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id,
        detail={"origin": site.origin},
    )
    session.commit()
    return site, issued


def _issue(session: Session, access: OrgAccess, site: Site, settings: Settings) -> IssuedChallenge:
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    expires = now() + timedelta(hours=settings.challenge_valid_hours)
    session.add(
        OwnershipChallenge(
            site_id=site.id,
            organization_id=site.organization_id,
            token_digest=digest(token),
            created_by=access.principal.user.id,
            expires_at=expires,
        )
    )
    return IssuedChallenge(token=token, expires_at=expires)


def new_challenge(session: Session, access: OrgAccess, site: Site, settings: Settings) -> IssuedChallenge:
    _admin_only(session, access, "site.challenge", site)
    _owned_only(session, access, "site.challenge", site)
    if site.status in ("paused", "revoked"):
        raise ApiError(409, "site_inactive", "This site is paused or revoked.")
    issued = _issue(session, access, site, settings)
    audit.record(
        session,
        action="site.challenge",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id,
    )
    session.commit()
    return issued


def _candidates(method: str, fetched: FetchResult) -> list[str]:
    text = fetched.text()
    if method == "well_known_file":
        return [line.strip() for line in text.splitlines() if line.strip()][:5]
    try:
        doc = lxml.html.document_fromstring(text)
    except (lxml.etree.ParserError, ValueError):
        return []
    return [
        (m.get("content") or "").strip()
        for m in doc.iter("meta")
        if (m.get("name") or "").strip().lower() == META_NAME
    ][:5]


def verify(
    session: Session, access: OrgAccess, site: Site, method: str, fetcher: SafeFetcher, settings: Settings
) -> Site:
    _admin_only(session, access, "site.verify", site)
    _owned_only(session, access, "site.verify", site)
    if site.status in ("paused", "revoked"):
        raise ApiError(409, "site_inactive", "This site is paused or revoked.")
    challenges = list(
        session.scalars(
            select(OwnershipChallenge).where(
                OwnershipChallenge.site_id == site.id,
                OwnershipChallenge.used_at.is_(None),
                OwnershipChallenge.expires_at > now(),
            )
        )
    )
    if not challenges:
        raise _refuse(
            session,
            access,
            "site.verify",
            site,
            ApiError(409, "no_active_challenge", "There is no current token. Create a new one."),
        )
    if all(c.attempts >= MAX_ATTEMPTS for c in challenges):
        raise _refuse(
            session,
            access,
            "site.verify",
            site,
            ApiError(429, "too_many_attempts", "Too many attempts with this token. Create a new one."),
        )

    if method == "well_known_file":
        url = site.origin + WELL_KNOWN_PATH
        fetched = fetcher.fetch(
            url, _exact_origin(site), accept=("text/plain",), max_redirects=0, max_bytes=4096
        )
    else:
        url = site.origin + "/"
        fetched = fetcher.fetch(url, _exact_origin(site), max_redirects=0, max_bytes=1_000_000)

    matched = None
    if fetched.ok:
        for candidate in _candidates(method, fetched):
            if not candidate.startswith(TOKEN_PREFIX):
                continue
            found = digest(candidate)
            matched = next((c for c in challenges if hmac.compare_digest(c.token_digest, found)), None)
            if matched:
                break

    if matched is None:
        reason = fetched.message if not fetched.ok else "The token was not found where it should be."
        if not fetched.ok and fetched.outcome == "redirect_limit":
            reason = "The address redirects. Place the token at the exact address, without a redirect."
        for c in challenges:
            c.attempts += 1
            c.last_failure = reason[:300]
        raise _refuse(
            session,
            access,
            "site.verify",
            site,
            ApiError(422, "proof_not_found", reason),
            {"method": method, "fetch": fetched.outcome, "status": fetched.status_code},
        )

    stamp = now()
    matched.used_at = stamp
    matched.attempts += 1
    site.proof_method = method
    site.proof_digest = matched.token_digest
    site.verified_at = stamp
    site.proof_expires_at = stamp + timedelta(days=settings.proof_valid_days)
    if site.status == "pending":
        site.status = "verified"
    if site.source_grant_id:
        grant = session.get(SourceGrant, site.source_grant_id)
        if grant and grant.status == "active":
            grant.expires_at = site.proof_expires_at
    audit.record(
        session,
        action="site.verify",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id,
        detail={"method": method},
    )
    session.commit()
    return site


def authorize(session: Session, access: OrgAccess, site: Site) -> Site:
    _admin_only(session, access, "site.authorize", site)
    _owned_only(session, access, "site.authorize", site)
    status = effective_status(site)
    if status == "authorized":
        return site
    if status != "verified":
        raise _refuse(
            session,
            access,
            "site.authorize",
            site,
            ApiError(409, "not_verified", "Prove ownership of the site first."),
        )
    grant = SourceGrant(
        organization_id=site.organization_id,
        source_kind="owned_site",
        site_id=site.id,
        purpose="website_crawl",
        data_class="C2",
        status="active",
        granted_by=access.principal.user.id,
        expires_at=site.proof_expires_at,
    )
    session.add(grant)
    session.flush()
    site.source_grant_id = grant.id
    site.status = "authorized"
    audit.record(
        session,
        action="site.authorize",
        outcome="succeeded",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id,
        detail={"source_grant_id": str(grant.id), "purpose": "website_crawl", "data_class": "C2"},
    )
    session.commit()
    return site


def fetch_problem(session: Session, site: Site) -> tuple[str, str] | None:
    """Why this site may not be fetched now, as (code, message), or None when it may.

    Used before a page preview, when a crawl is requested, and by the crawler while it runs. A public
    site whose owner opted out is refused first, so a running crawl of it stops before its next page.
    """
    if site.mode == "public" and opt_outs.opted_out(session, site.host):
        return ("opted_out", opt_outs.MESSAGE)
    status = effective_status(site)
    if status == "proof_expired":
        return ("site_not_authorized", "The ownership proof has expired. Verify the site again.")
    if status != "authorized":
        return ("site_not_authorized", "Only authorized sites can be fetched.")
    grant = session.get(SourceGrant, site.source_grant_id) if site.source_grant_id else None
    if grant is None or grant.status != "active" or grant.expires_at <= now():
        return ("no_source_grant", "There is no current permission to fetch this site.")
    return None


@dataclass
class PagePreview:
    fetched: FetchResult
    page: ProcessedPage | None


def preview_page(
    session: Session, access: OrgAccess, site: Site, url: str | None, fetcher: SafeFetcher
) -> PagePreview:
    """Fetches and processes one page of an authorized site. Nothing is stored: that comes with crawls."""
    _owned_only(session, access, "site.page_preview", site)
    problem = fetch_problem(session, site)
    if problem is not None:
        raise _refuse(session, access, "site.page_preview", site, ApiError(409, *problem))

    target_url = site.origin + "/" if not url else (site.origin + url if url.startswith("/") else url)
    try:
        reason = site_scope(site)(parse_url(target_url))
    except UrlRefused as exc:
        raise _refuse(
            session, access, "site.page_preview", site, ApiError(422, exc.code, exc.message)
        ) from None
    if reason is not None:
        raise _refuse(session, access, "site.page_preview", site, ApiError(422, "out_of_scope", reason))
    fetched = fetcher.fetch(target_url, site_scope(site))
    page = (
        process_page(
            fetched.final_url,
            fetched.body or b"",
            fetched.charset,
            markdown_max_bytes=get_settings().markdown_max_html_bytes,
        )
        if fetched.ok
        else None
    )
    audit.record(
        session,
        action="site.page_preview",
        outcome="succeeded" if fetched.ok else "failed",
        organization_id=access.organization.id,
        actor_user_id=access.principal.user.id,
        target_type="site",
        target_id=site.id,
        detail={
            "path": target_url[len(site.origin) :][:500] if target_url.startswith(site.origin) else None,
            "fetch": fetched.outcome,
            "status": fetched.status_code,
            "bytes": fetched.body_bytes,
            "redirects": max(len(fetched.hops) - 1, 0),
        },
    )
    session.commit()
    return PagePreview(fetched=fetched, page=page)
