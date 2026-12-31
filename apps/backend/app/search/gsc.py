"""Google Search Console: read-only OAuth connection, properties and performance sync.

Connection
- An admin starts the connection. ZoiQuest asks Google for the read-only Search Console scope only,
  with a random state (kept as a hash) and a PKCE verifier (kept encrypted), valid for 10 minutes.
- Google sends the user back to the console's callback route, which hands the code and state to the
  API. The API checks the state and that the caller is an admin of the organization that started it,
  then exchanges the code. Only the refresh token is kept, encrypted with ZQ_SEARCH_TOKEN_KEYS;
  access tokens are held in memory for one sync only. Nothing here logs a token.
- The connection is recorded as a source grant of kind search_console (data class C2).
- Disconnecting revokes the token at Google and deletes it. Synced data stays until an admin deletes it.

Sync
- The worker reads one day at a time for each grouping (totals, queries, pages, countries, devices,
  and query with page), up to gsc_rows_per_day rows each, a few days per slice so other jobs keep their
  turn. The most recent days are read again on every sync, because Google keeps adding late data.
  A sync also reads the days missed since the last one, so the synced days have no gap.
- Every selected property is synced automatically once a day (schedule_daily), once the day is over
  in California, unless an admin turned that off for it. One sync of a property waits or runs at a
  time (a unique index), and each Search Console day is queued at most once (auto_sync_day, checked
  and set while the property's row is locked).
- The Search worker does the job that has waited longest, and a sync waits again after each slice. One
  that has waited gsc_max_wait_minutes gets its slice before the others (app.search.jobs).
- A day is replaced in one transaction, after checking that the worker still holds the run: a retry
  or a second worker never stores a day twice.
- Usage limits and server errors postpone the slice, and an access token that ran out is renewed; a
  revoked authorization or an expired source grant stops syncing until an admin reconnects. Synced
  data is kept either way.

Without a client ID, secret, return address and token key in .env the integration reports "not
configured" and makes no call. In tests, the addresses point at a local fake Google service.
"""

import base64
import hashlib
import logging
import secrets
import ssl
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from functools import cache
from urllib.parse import SplitResult, quote, urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess, Principal, org_access, require_admin
from app.core.bell import ring
from app.core.errors import ApiError
from app.core.turns import waits_for
from app.models import (
    SearchGscConnection,
    SearchGscProperty,
    SearchOpportunity,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    SourceGrant,
)
from app.search.common import audit, iso, now, waits
from app.search.settings import GSC_SCOPE, SearchSettings, get_search_settings
from app.search.text import normalize, url_hash

log = logging.getLogger("zoiquest.search.gsc")

GROUPINGS = {
    "total": ["date"],
    "query": ["query"],
    "page": ["page"],
    "country": ["country"],
    "device": ["device"],
    "query_page": ["query", "page"],
}
DAYS_PER_SLICE = 3
GRANT_DAYS = 365
TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class GoogleError(Exception):
    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message


# Tokens ------------------------------------------------------------------------------------------


def _keys(settings: SearchSettings) -> list[str]:
    return [k.strip() for k in (settings.token_keys or "").split(",") if k.strip()]


def _cipher(settings: SearchSettings) -> MultiFernet:
    keys = _keys(settings)
    if not keys:
        raise ApiError(503, "not_configured", "Search Console is not configured on this server.")
    return MultiFernet([Fernet(k.encode()) for k in keys])


def key_id(settings: SearchSettings) -> str:
    return hashlib.sha256(_keys(settings)[0].encode()).hexdigest()[:16]


def encrypt(settings: SearchSettings, value: str) -> bytes:
    return _cipher(settings).encrypt(value.encode())


def decrypt(settings: SearchSettings, value: bytes) -> str:
    try:
        return _cipher(settings).decrypt(value).decode()
    except InvalidToken:
        raise GoogleError(
            401, "token_unreadable", "The stored authorization cannot be read with the current keys."
        ) from None


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# Google calls ------------------------------------------------------------------------------------


@cache
def _trusted_certificates() -> ssl.SSLContext:
    """The certificates that Google's servers are checked against, read once for the process. httpx
    otherwise reads them for every client, which takes hundreds of times longer than a request."""
    return httpx.create_ssl_context()


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, verify=_trusted_certificates())


def _error(response: httpx.Response) -> GoogleError:
    reason = "error"
    message = f"Google answered {response.status_code}."
    try:
        body = response.json()
        if isinstance(body.get("error"), dict):
            details = body["error"]
            errors = details.get("errors") or []
            reason = (errors[0].get("reason") if errors else None) or details.get("status") or reason
            message = details.get("message") or message
        elif isinstance(body.get("error"), str):
            reason = body["error"]
            message = body.get("error_description") or message
    except ValueError:
        pass
    return GoogleError(response.status_code, str(reason)[:40], str(message)[:300])


def _limit_reached(problem: GoogleError) -> bool:
    """Google answers a usage limit with 429, or with 403 and a reason such as quotaExceeded or
    dailyLimitExceeded (developers.google.com/webmaster-tools/v1/errors)."""
    return problem.status == 429 or "exceeded" in problem.reason.lower()


def _token_request(settings: SearchSettings, data: dict) -> dict:
    with _client() as client:
        response = client.post(
            settings.gsc_token_url,
            data=data | {"client_id": settings.gsc_client_id, "client_secret": settings.gsc_client_secret},
        )
    if response.status_code != 200:
        raise _error(response)
    return response.json()


def access_token(settings: SearchSettings, connection: SearchGscConnection) -> str:
    if connection.refresh_token_enc is None:
        raise GoogleError(401, "not_connected", "Search Console is not connected.")
    refresh = decrypt(settings, connection.refresh_token_enc)
    token = _token_request(settings, {"grant_type": "refresh_token", "refresh_token": refresh})
    value = token.get("access_token")
    if not value:
        raise GoogleError(401, "no_access_token", "Google did not return an access token.")
    return value


def _api(settings: SearchSettings, token: str, method: str, path: str, body: dict | None = None) -> dict:
    with _client() as client:
        response = client.request(
            method, f"{settings.gsc_api_base}{path}", json=body, headers={"Authorization": f"Bearer {token}"}
        )
    if response.status_code != 200:
        raise _error(response)
    return response.json()


def list_sites(settings: SearchSettings, token: str) -> list[dict]:
    return _api(settings, token, "GET", "/webmasters/v3/sites").get("siteEntry", []) or []


def query(settings: SearchSettings, token: str, site_url: str, body: dict) -> list[dict]:
    path = f"/webmasters/v3/sites/{quote(site_url, safe='')}/searchAnalytics/query"
    rows = _api(settings, token, "POST", path, body).get("rows", []) or []
    if settings.gsc_request_pause_ms:
        time.sleep(settings.gsc_request_pause_ms / 1000)
    return rows


# Connection ------------------------------------------------------------------------------------


def _connection(session: Session, organization_id: uuid.UUID) -> SearchGscConnection | None:
    return session.scalar(
        select(SearchGscConnection)
        .where(SearchGscConnection.organization_id == organization_id)
        .order_by(SearchGscConnection.created_at.desc())
        .limit(1)
    )


def _require_configured(settings: SearchSettings) -> None:
    if not settings.gsc_configured:
        raise ApiError(
            409,
            "not_configured",
            "Search Console is not configured: add the Google OAuth client ID, secret, return address and "
            "a token "
            "key to the server's .env.",
        )


def _grant(session: Session, connection: SearchGscConnection | None) -> SourceGrant | None:
    if connection is None or connection.source_grant_id is None:
        return None
    return session.get(SourceGrant, connection.source_grant_id)


def grant_valid(grant: SourceGrant | None, moment: datetime) -> bool:
    """Search Console data is read only under an active, unexpired source grant (data class C2)."""
    return grant is not None and grant.status == "active" and grant.expires_at > moment


GRANT_EXPIRED = (
    "The source grant for Search Console has expired or was revoked. Reconnect Search Console in Settings "
    "to renew it; synced data is kept."
)


# Properties and websites -----------------------------------------------------------------------


def property_kind(site_url: str) -> str:
    """A Domain property ("sc-domain:example.com") or a URL-prefix property ("https://example.com/")."""
    return "domain" if site_url.startswith("sc-domain:") else "url_prefix"


def property_rule(site_url: str) -> str:
    if property_kind(site_url) == "domain":
        return "A Domain property covers its domain and all of its subdomains, over http and https."
    return (
        "A URL-prefix property covers only addresses that start with its prefix, with the same protocol "
        "and host."
    )


def _ascii_host(host: str) -> str:
    host = host.strip().lower().rstrip(".")
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def _comparable(parts: SplitResult) -> str | None:
    """An address as Google compares it with a URL prefix: protocol and host in lower case (the host
    in its ASCII form), no default port, and the path as it is."""
    host = _ascii_host(parts.hostname or "")
    if not host:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    default = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    if ":" in host:
        host = f"[{host}]"
    netloc = host if port is None or default else f"{host}:{port}"
    query = f"?{parts.query}" if parts.query else ""
    return f"{scheme}://{netloc}{parts.path or '/'}{query}"


def site_in_property(site_url: str, property_url: str) -> bool:
    """Whether a website address belongs to a Search Console property, as Google counts it: a Domain
    property holds its domain and every subdomain, over http and https; a URL-prefix property holds the
    addresses that start with its prefix, with the same protocol, host and port. Nothing is fetched."""
    site = urlsplit(site_url.strip())
    if property_kind(property_url) == "domain":
        host = _ascii_host(site.hostname or "")
        domain = _ascii_host(property_url[len("sc-domain:") :])
        return bool(host and domain) and (host == domain or host.endswith("." + domain))
    address, prefix = _comparable(site), _comparable(urlsplit(property_url.strip()))
    return address is not None and prefix is not None and address.startswith(prefix)


def site_check(project: SearchProject, prop: SearchGscProperty | None) -> dict:
    if prop is None:
        state = "not_linked"
    elif not project.site_url:
        state = "not_set"
    else:
        state = "inside" if site_in_property(project.site_url, prop.site_url) else "outside"
    return {
        "state": state,
        "siteUrl": project.site_url,
        "propertyUrl": prop.site_url if prop else None,
        "propertyKind": property_kind(prop.site_url) if prop else None,
    }


def connect(session: Session, access: OrgAccess, return_to: str) -> dict:
    require_admin(access)
    settings = get_search_settings()
    _require_configured(settings)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    connection = _connection(session, access.organization.id)
    if connection is None:
        connection = SearchGscConnection(
            organization_id=access.organization.id, status="pending", created_by=access.principal.user.id
        )
        session.add(connection)
    elif connection.status in ("disconnected", "failed"):
        connection.status = "pending"
    connection.state_hash = _sha(state)
    connection.verifier_enc = encrypt(settings, verifier)
    connection.pending_expires_at = now() + timedelta(minutes=settings.gsc_pending_minutes)
    connection.return_to = return_to
    session.flush()
    audit(
        session, access, "gsc.connect_started", target_type="search_gsc_connection", target_id=connection.id
    )
    session.commit()
    params = {
        "client_id": settings.gsc_client_id,
        "redirect_uri": settings.gsc_redirect_uri,
        "response_type": "code",
        "scope": GSC_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return {
        "authorizationUrl": f"{settings.gsc_auth_url}?{urlencode(params)}",
        "expiresAt": iso(connection.pending_expires_at),
    }


def callback(session: Session, principal: Principal, state: str, code: str | None, error: str | None) -> dict:
    settings = get_search_settings()
    connection = session.scalar(
        select(SearchGscConnection).where(SearchGscConnection.state_hash == _sha(state))
    )
    if connection is None:
        raise ApiError(
            404, "unknown_state", "This sign-in is not valid or was already used. Start again from Settings."
        )
    access = org_access(session, principal, connection.organization_id)
    require_admin(access)
    return_to = connection.return_to or "/search/settings"
    expired = connection.pending_expires_at is None or connection.pending_expires_at < now()
    verifier_enc = connection.verifier_enc
    connection.state_hash = None
    connection.verifier_enc = None
    connection.pending_expires_at = None
    if connection.status == "pending":
        connection.status = "disconnected"
    if expired or error or not code:
        reason = "expired" if expired else (error or "no_code")
        connection.last_error_code = reason[:40]
        connection.last_error_at = now()
        audit(
            session,
            access,
            "gsc.connect_failed",
            target_type="search_gsc_connection",
            target_id=connection.id,
            detail={"reason": reason[:40]},
            outcome="refused",
        )
        session.commit()
        return {"outcome": "denied" if error == "access_denied" else reason, "returnTo": return_to}
    try:
        verifier = decrypt(settings, verifier_enc)
        token = _token_request(
            settings,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.gsc_redirect_uri,
                "code_verifier": verifier,
            },
        )
        scopes = set((token.get("scope") or "").split())
        if GSC_SCOPE not in scopes:
            raise GoogleError(400, "scope_missing", "Google did not grant read access to Search Console.")
        refresh = token.get("refresh_token")
        if not refresh:
            raise GoogleError(
                400,
                "no_refresh_token",
                "Google did not return a lasting authorization. Remove ZoiQuest's access in your Google "
                "account and "
                "connect again.",
            )
        connection.refresh_token_enc = encrypt(settings, refresh)
        connection.token_key_id = key_id(settings)
        connection.scope = " ".join(sorted(scopes))[:300]
        connection.status = "active"
        connection.connected_at = now()
        connection.disconnected_at = None
        connection.last_error_code = None
        connection.last_error_at = None
        if connection.source_grant_id is not None:
            session.execute(
                update(SourceGrant)
                .where(SourceGrant.id == connection.source_grant_id, SourceGrant.status == "active")
                .values(status="revoked", revoked_at=now())
            )
        grant = SourceGrant(
            organization_id=connection.organization_id,
            source_kind="search_console",
            site_id=None,
            purpose="search_performance",
            data_class="C2",
            status="active",
            granted_by=access.principal.user.id,
            expires_at=now() + timedelta(days=GRANT_DAYS),
        )
        session.add(grant)
        session.flush()
        connection.source_grant_id = grant.id
        _store_sites(session, connection, list_sites(settings, token["access_token"]))
    except (GoogleError, httpx.HTTPError) as problem:
        session.rollback()
        connection = session.get(SearchGscConnection, connection.id)
        connection.state_hash = None
        connection.verifier_enc = None
        connection.pending_expires_at = None
        if connection.status == "pending":
            connection.status = "failed"
        code_name = problem.reason if isinstance(problem, GoogleError) else "network"
        connection.last_error_code = code_name[:40]
        connection.last_error_at = now()
        audit(
            session,
            access,
            "gsc.connect_failed",
            target_type="search_gsc_connection",
            target_id=connection.id,
            detail={"reason": code_name[:40]},
            outcome="failed",
        )
        session.commit()
        message = problem.message if isinstance(problem, GoogleError) else "Google could not be reached."
        return {"outcome": "failed", "message": message, "returnTo": return_to}
    audit(
        session,
        access,
        "gsc.connected",
        target_type="search_gsc_connection",
        target_id=connection.id,
        detail={"grantId": str(connection.source_grant_id), "scope": connection.scope},
    )
    session.commit()
    return {"outcome": "connected", "returnTo": return_to}


def _store_sites(session: Session, connection: SearchGscConnection, sites: list[dict]) -> None:
    existing = {
        p.site_url: p
        for p in session.scalars(
            select(SearchGscProperty).where(SearchGscProperty.connection_id == connection.id)
        )
    }
    listed = set()
    for site in sites:
        site_url = str(site.get("siteUrl", ""))[:2048]
        level = str(site.get("permissionLevel", "unknown"))[:30]
        if not site_url or level == "siteUnverifiedUser":
            continue
        listed.add(site_url)
        prop = existing.get(site_url)
        if prop is None:
            session.add(
                SearchGscProperty(
                    organization_id=connection.organization_id,
                    connection_id=connection.id,
                    site_url=site_url,
                    permission_level=level,
                )
            )
        else:
            prop.permission_level = level
            prop.available = True
            prop.updated_at = now()
    for site_url, prop in existing.items():
        if site_url not in listed and prop.available:
            prop.available = False
            prop.updated_at = now()
    session.flush()


def refresh_properties(session: Session, access: OrgAccess) -> dict:
    require_admin(access)
    settings = get_search_settings()
    _require_configured(settings)
    connection = _connection(session, access.organization.id)
    if connection is None or connection.status != "active":
        raise ApiError(409, "not_connected", "Connect Search Console first.")
    try:
        _store_sites(session, connection, list_sites(settings, access_token(settings, connection)))
    except GoogleError as problem:
        _record_google_error(session, connection, problem)
        session.commit()
        raise ApiError(502, "google_error", problem.message) from None
    except httpx.HTTPError:
        raise ApiError(502, "google_unreachable", "Google could not be reached. Try again later.") from None
    audit(
        session,
        access,
        "gsc.properties_refreshed",
        target_type="search_gsc_connection",
        target_id=connection.id,
    )
    session.commit()
    return overview(session, access)


def _record_google_error(session: Session, connection: SearchGscConnection, problem: GoogleError) -> None:
    connection.last_error_code = problem.reason[:40]
    connection.last_error_at = now()
    if problem.reason in ("invalid_grant", "token_unreadable", "not_connected") or problem.status == 401:
        connection.status = "needs_reconnect"


def select_property(session: Session, access: OrgAccess, property_id: uuid.UUID, selected: bool) -> dict:
    require_admin(access)
    prop = _property(session, access, property_id)
    prop.selected = selected
    prop.updated_at = now()
    if not selected:
        session.execute(
            update(SearchProject)
            .where(
                SearchProject.organization_id == access.organization.id,
                SearchProject.gsc_property_id == prop.id,
            )
            .values(gsc_property_id=None)
        )
    audit(
        session,
        access,
        "gsc.property_selected" if selected else "gsc.property_unselected",
        target_type="search_gsc_property",
        target_id=prop.id,
        detail={"siteUrl": prop.site_url},
    )
    session.commit()
    return overview(session, access)


def _property(session: Session, access: OrgAccess, property_id: uuid.UUID) -> SearchGscProperty:
    prop = session.scalar(
        select(SearchGscProperty).where(
            SearchGscProperty.id == property_id, SearchGscProperty.organization_id == access.organization.id
        )
    )
    if prop is None:
        raise ApiError(404, "not_found", "Not found.")
    return prop


def disconnect(session: Session, access: OrgAccess) -> dict:
    require_admin(access)
    settings = get_search_settings()
    connection = _connection(session, access.organization.id)
    if connection is None or connection.status == "disconnected":
        raise ApiError(409, "not_connected", "Search Console is not connected.")
    revoked_at_google = False
    if connection.refresh_token_enc is not None and settings.gsc_configured:
        try:
            refresh = decrypt(settings, connection.refresh_token_enc)
            with _client() as client:
                response = client.post(settings.gsc_revoke_url, data={"token": refresh})
            revoked_at_google = response.status_code == 200
        except (GoogleError, httpx.HTTPError):
            revoked_at_google = False
    connection.refresh_token_enc = None
    connection.token_key_id = None
    connection.state_hash = None
    connection.verifier_enc = None
    connection.status = "disconnected"
    connection.disconnected_at = now()
    connection.disconnected_by = access.principal.user.id
    if connection.source_grant_id is not None:
        session.execute(
            update(SourceGrant)
            .where(SourceGrant.id == connection.source_grant_id, SourceGrant.status == "active")
            .values(status="revoked", revoked_at=now())
        )
    session.execute(
        update(SearchRun)
        .where(
            SearchRun.organization_id == access.organization.id,
            SearchRun.kind == "gsc_sync",
            SearchRun.status.in_(("queued", "running")),
        )
        .values(
            status="cancelled", finished_at=now(), error="Search Console was disconnected.", lease_owner=None
        )
    )
    audit(
        session,
        access,
        "gsc.disconnected",
        target_type="search_gsc_connection",
        target_id=connection.id,
        detail={"revokedAtGoogle": revoked_at_google},
    )
    session.commit()
    return overview(session, access) | {"revokedAtGoogle": revoked_at_google}


def delete_synced_data(session: Session, access: OrgAccess) -> dict:
    """Deletes every property and its performance rows and sync runs. Admins only, after disconnecting."""
    require_admin(access)
    connection = _connection(session, access.organization.id)
    if connection is not None and connection.status == "active":
        raise ApiError(409, "still_connected", "Disconnect Search Console before deleting its data.")
    rows = (
        session.scalar(
            select(func.count()).where(
                SearchPerformanceRow.organization_id == access.organization.id,
                SearchPerformanceRow.source_kind == "gsc",
            )
        )
        or 0
    )
    session.execute(
        update(SearchProject)
        .where(
            SearchProject.organization_id == access.organization.id,
            SearchProject.gsc_property_id.is_not(None),
        )
        .values(gsc_property_id=None)
    )
    session.execute(
        delete(SearchPerformanceRow).where(
            SearchPerformanceRow.organization_id == access.organization.id,
            SearchPerformanceRow.source_kind == "gsc",
        )
    )
    session.execute(
        delete(SearchRun).where(
            SearchRun.organization_id == access.organization.id, SearchRun.kind == "gsc_sync"
        )
    )
    session.execute(
        delete(SearchGscProperty).where(SearchGscProperty.organization_id == access.organization.id)
    )
    # Copies of measured figures go too: findings built on them, and Search Console candidates kept
    # with discovery runs. Saved keywords keep only where they came from, never the figures.
    opportunities = session.execute(
        delete(SearchOpportunity).where(
            SearchOpportunity.organization_id == access.organization.id,
            SearchOpportunity.evidence_class == "measured",
        )
    ).rowcount
    for run in session.scalars(
        select(SearchRun).where(
            SearchRun.organization_id == access.organization.id, SearchRun.kind == "discovery"
        )
    ):
        candidates = run.summary.get("candidates", [])
        kept = [c for c in candidates if c.get("origin") != "gsc"]
        if len(kept) != len(candidates):
            run.summary = run.summary | {
                "candidates": kept,
                "searchConsoleRemoved": len(candidates) - len(kept),
            }
    audit(session, access, "gsc.data_deleted", detail={"rows": rows, "opportunities": opportunities})
    session.commit()
    return overview(session, access) | {"deletedRows": rows}


# Sync ------------------------------------------------------------------------------------------


def last_complete_day(moment: datetime) -> date:
    """The last day a sync reads: the last day already over in Pacific Time, where Search Console's
    days are counted (America/Los_Angeles: UTC-8, or UTC-7 in summer). Taking UTC-8 all year never
    runs ahead of California; in summer it waits one hour longer than it must."""
    return (moment.astimezone(UTC) - timedelta(hours=8)).date() - timedelta(days=1)


def _sync_range(
    session: Session, settings: SearchSettings, prop: SearchGscProperty, end: date, days: int | None
) -> tuple[date, date]:
    if days is not None:
        start = end - timedelta(days=days - 1)
        if prop.synced_through is not None:
            # The days missed since the last sync are read as well. A gap between synced days would
            # read as days without impressions in a period that spans it.
            start = min(start, prop.synced_through + timedelta(days=1))
    elif prop.synced_through is None:
        start = end - timedelta(days=settings.gsc_initial_days - 1)
    else:
        start = min(prop.synced_through - timedelta(days=settings.gsc_resync_days - 1), end)
    # A day Google had not called final when it was read is read again until Google does.
    revisable = session.scalar(
        select(func.min(SearchPerformanceRow.period_start)).where(
            SearchPerformanceRow.property_id == prop.id,
            SearchPerformanceRow.source_kind == "gsc",
            SearchPerformanceRow.grouping == "total",
            SearchPerformanceRow.data_state == "all",
        )
    )
    if revisable is not None:
        start = min(start, revisable)
    return max(start, end - timedelta(days=settings.gsc_retention_days - 1)), end


def _new_sync(
    prop: SearchGscProperty,
    start: date,
    end: date,
    trigger: str,
    requested_by: uuid.UUID | None,
    moment: datetime,
) -> SearchRun:
    return SearchRun(
        organization_id=prop.organization_id,
        property_id=prop.id,
        kind="gsc_sync",
        status="queued",
        algorithm="searchanalytics-daily-v1",
        params={
            "start": start.isoformat(),
            "end": end.isoformat(),
            "groupings": list(GROUPINGS),
            "siteUrl": prop.site_url,
            "trigger": trigger,  # "admin" or "schedule"
        },
        progress={"next": start.isoformat(), "daysDone": 0, "daysTotal": (end - start).days + 1, "rows": 0},
        requested_by=requested_by,
        # Waiting from now: the worker's longest wait for a sync (app.search.jobs) counts from here.
        lease_expires_at=moment,
    )


def request_sync(session: Session, access: OrgAccess, property_id: uuid.UUID, days: int | None) -> dict:
    require_admin(access)
    settings = get_search_settings()
    _require_configured(settings)
    connection = _connection(session, access.organization.id)
    if connection is None or connection.status != "active":
        raise ApiError(409, "not_connected", "Connect Search Console first.")
    moment = now()
    if not grant_valid(_grant(session, connection), moment):
        raise ApiError(409, "grant_expired", GRANT_EXPIRED)
    prop = _property(session, access, property_id)
    if not prop.selected or not prop.available:
        raise ApiError(409, "not_selected", "Select an available property before syncing it.")
    start, end = _sync_range(session, settings, prop, last_complete_day(moment), days)
    run = _new_sync(prop, start, end, "admin", access.principal.user.id, moment)
    session.add(run)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise ApiError(
            409, "already_running", "A sync of this property is already waiting or running."
        ) from None
    audit(
        session,
        access,
        "gsc.sync_requested",
        target_type="search_run",
        target_id=run.id,
        detail={"propertyId": str(prop.id), "start": start.isoformat(), "end": end.isoformat()},
    )
    ring(session, "search")
    session.commit()
    return out_sync(run)


# The automatic daily sync ------------------------------------------------------------------------


def next_day_closes(day: date) -> datetime:
    """When the Search Console day after `day` is over by last_complete_day's clock: 08:00 UTC two
    days after it (midnight in California in winter, 01:00 in summer)."""
    following = day + timedelta(days=2)
    return datetime(following.year, following.month, following.day, 8, tzinfo=UTC)


def schedule_daily(session: Session, moment: datetime | None = None) -> list[uuid.UUID]:
    """Queues the day's automatic syncs, and returns them. A property is synced once a Search Console
    day when it is selected, still listed by Google, has automatic sync on, and its connection is active
    under a valid source grant. A property with a sync waiting or running is left until it ends; a day
    an admin's sync has already read counts as done. Commits."""
    moment = moment or now()
    settings = get_search_settings()
    if not settings.gsc_configured:
        return []
    target = last_complete_day(moment)
    candidates = session.scalars(
        select(SearchGscProperty.id)
        .join(SearchGscConnection, SearchGscConnection.id == SearchGscProperty.connection_id)
        .join(SourceGrant, SourceGrant.id == SearchGscConnection.source_grant_id)
        .where(
            SearchGscProperty.selected.is_(True),
            SearchGscProperty.available.is_(True),
            SearchGscProperty.auto_sync.is_(True),
            or_(SearchGscProperty.auto_sync_day.is_(None), SearchGscProperty.auto_sync_day < target),
            SearchGscConnection.status == "active",
            SourceGrant.status == "active",
            SourceGrant.expires_at > moment,
        )
        .order_by(SearchGscProperty.id)
    ).all()
    session.rollback()
    created = []
    for property_id in candidates:
        run_id = _schedule_one(session, settings, property_id, target, moment)
        if run_id is not None:
            created.append(run_id)
    return created


def _schedule_one(
    session: Session, settings: SearchSettings, property_id: uuid.UUID, target: date, moment: datetime
) -> uuid.UUID | None:
    # The property's row is locked while its day is checked and marked; another worker skips it.
    prop = session.scalar(
        select(SearchGscProperty)
        .where(
            SearchGscProperty.id == property_id,
            SearchGscProperty.selected.is_(True),
            SearchGscProperty.available.is_(True),
            SearchGscProperty.auto_sync.is_(True),
            or_(SearchGscProperty.auto_sync_day.is_(None), SearchGscProperty.auto_sync_day < target),
        )
        .with_for_update(skip_locked=True)
    )
    if prop is None:
        session.rollback()
        return None
    active = session.scalar(
        select(
            exists().where(
                SearchRun.property_id == prop.id,
                SearchRun.kind == "gsc_sync",
                SearchRun.status.in_(("queued", "running")),
            )
        )
    )
    if active:
        session.rollback()  # tried again once that sync has ended
        return None
    prop.auto_sync_day = target
    if prop.synced_through is not None and prop.synced_through >= target:
        session.commit()  # an admin's sync has read the day already
        return None
    start, end = _sync_range(session, settings, prop, target, None)
    run = _new_sync(prop, start, end, "schedule", None, moment)
    session.add(run)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()  # a sync was requested meanwhile; this day is tried again after it
        return None
    audit(
        session,
        None,
        "gsc.sync_scheduled",
        organization_id=prop.organization_id,
        target_type="search_run",
        target_id=run.id,
        detail={"propertyId": str(prop.id), "start": start.isoformat(), "end": end.isoformat()},
    )
    session.commit()
    return run.id


def set_auto_sync(session: Session, access: OrgAccess, property_id: uuid.UUID, enabled: bool) -> dict:
    require_admin(access)
    prop = _property(session, access, property_id)
    if prop.auto_sync != enabled:
        prop.auto_sync = enabled
        prop.updated_at = now()
        audit(
            session,
            access,
            "gsc.auto_sync_on" if enabled else "gsc.auto_sync_off",
            target_type="search_gsc_property",
            target_id=prop.id,
            detail={"siteUrl": prop.site_url},
        )
    session.commit()
    return overview(session, access)


def _day_rows(settings: SearchSettings, token: str, site_url: str, day: date, grouping: str) -> list[dict]:
    rows: list[dict] = []
    limit = min(25_000, settings.gsc_rows_per_day)
    start_row = 0
    while len(rows) < settings.gsc_rows_per_day:
        body = {
            "startDate": day.isoformat(),
            "endDate": day.isoformat(),
            "dimensions": GROUPINGS[grouping],
            "type": "web",
            "dataState": "all",
            "rowLimit": min(limit, settings.gsc_rows_per_day - len(rows)),
            "startRow": start_row,
        }
        page = query(settings, token, site_url, body)
        rows.extend(page)
        if len(page) < body["rowLimit"]:
            break
        start_row += len(page)
    return rows


def _final_days(settings: SearchSettings, token: str, site_url: str, start: date, end: date) -> set[date]:
    """The days from start to end whose figures Google calls final: an answer asked to hold final data
    only leaves the others out. Google may still revise the figures of a day that is not among them."""
    body = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "dimensions": ["date"],
        "type": "web",
        "dataState": "final",
    }
    rows = query(settings, token, site_url, body)
    return {date.fromisoformat(key) for row in rows for key in (row.get("keys") or [])[:1]}


def _row(
    run: SearchRun, prop: SearchGscProperty, grouping: str, day: date, state: str, item: dict
) -> dict | None:
    keys = item.get("keys") or []
    measured = (item.get("clicks"), item.get("impressions"))
    # Google states both for every row. A row without them is not stored with a 0 in their place: the
    # sync stops, and that day keeps what it had.
    if any(isinstance(v, bool) or not isinstance(v, int | float) or v < 0 for v in measured):
        raise GoogleError(
            422,
            "unexpected_answer",
            "Google's answer had a row without its clicks or impressions, so the sync stopped. Nothing was "
            "filled in for the missing figures; try the sync again later.",
        )
    row = {
        "organization_id": prop.organization_id,
        "source_kind": "gsc",
        "property_id": prop.id,
        "sync_run_id": run.id,
        "grouping": grouping,
        "period_start": day,
        "period_end": day,
        "clicks": int(measured[0]),
        "impressions": int(measured[1]),
        "position": float(item["position"]) if item.get("position") is not None else None,
        "data_state": state,
        # Every row has every key, so the rows of a day are inserted in one batch.
        "query": None,
        "query_normalized": None,
        "page": None,
        "page_hash": None,
        "country": None,
        "device": None,
    }
    dims = dict(zip(GROUPINGS[grouping], keys, strict=False))
    if "query" in dims:
        q = str(dims["query"])[:500]
        row["query"] = q
        row["query_normalized"] = normalize(q)[:500] or q.lower()
    if "page" in dims:
        page = str(dims["page"])[:2048]
        row["page"] = page
        row["page_hash"] = url_hash(page)
    if "country" in dims:
        row["country"] = str(dims["country"]).upper()[:3]
    if "device" in dims:
        row["device"] = str(dims["device"]).lower()[:10]
    if grouping in ("query", "query_page") and not row.get("query"):
        return None
    if grouping in ("page", "query_page") and not row.get("page"):
        return None
    return row


def _synced_range(prop: SearchGscProperty, run_start: date, day: date) -> tuple[date, date]:
    """The synced range once `day` is read. A run reads its days oldest first, so every day from its
    start to `day` has been read. The range takes those days in only once they join it: it never
    holds a day not yet read, which a period over it would take for a day without impressions. A recent
    day Google had no figures for is not in it until a later day has some (sync_slice)."""
    first, last = prop.synced_from, prop.synced_through
    one = timedelta(days=1)
    if first is None or last is None or run_start > last + one:
        # Nothing synced yet; or every synced day is older than the retention period (request_sync
        # starts a run no later than the day after them otherwise), and the end of the run deletes them.
        return run_start, day
    if day < first - one:
        return first, last  # the days read so far do not join the synced days yet
    return min(first, run_start), max(last, day)


def sync_slice(session: Session, run: SearchRun) -> str:
    """Reads up to DAYS_PER_SLICE days. Returns the run's status afterwards. Commits.

    Google leaves a day without data out of its answers, also while the day's data is still on its way.
    So a day without a total, over for less than gsc_publish_days, is not known to be a day without
    impressions: it is not counted as synced, what is stored for it stays, and the next sync asks again."""
    settings = get_search_settings()
    prop = session.get(SearchGscProperty, run.property_id)
    connection = session.get(SearchGscConnection, prop.connection_id) if prop else None
    if prop is None or connection is None or connection.status != "active":
        _finish(session, run, "failed", "Search Console is not connected.")
        return "failed"
    if not grant_valid(_grant(session, connection), now()):
        _finish(session, run, "failed", GRANT_EXPIRED)
        return "failed"
    holder = run.lease_owner  # the worker that claimed the run; checked before each day is written
    run_id = run.id
    run_start = date.fromisoformat(run.params["start"])
    end = date.fromisoformat(run.params["end"])
    day = date.fromisoformat(run.progress.get("next", run.params["start"]))
    last = min(day + timedelta(days=DAYS_PER_SLICE - 1), end)
    published = last_complete_day(now()) - timedelta(days=settings.gsc_publish_days)

    def read(reader, *args):
        """Calls Google with the slice's access token. A token lasts about an hour, so it can run out in
        the middle of a slice, for example while the computer sleeps. Google then answers 401, and the
        call is repeated with a new token; if that one is refused too, the authorization has ended."""
        nonlocal token
        try:
            return reader(settings, token, *args)
        except GoogleError as problem:
            if problem.status != 401:
                raise
            token = access_token(settings, connection)
            return reader(settings, token, *args)

    try:
        token = access_token(settings, connection)
        final = read(_final_days, prop.site_url, day, last)
        while day <= last:
            state = "final" if day in final else "all"
            fresh = []
            for grouping in GROUPINGS:  # the day's total comes first
                for item in read(_day_rows, prop.site_url, day, grouping):
                    row = _row(run, prop, grouping, day, state, item)
                    if row is not None:
                        fresh.append(row)
                if not fresh and day > published:
                    break
            # The run's row stays locked until the day is committed: a worker that took the run over
            # meanwhile (this one's lease ran out) keeps it, and this one stops without writing.
            owner = session.scalar(
                select(SearchRun.lease_owner).where(SearchRun.id == run.id).with_for_update()
            )
            if owner != holder:
                session.rollback()
                log.warning("Search Console sync %s is held by another worker now; this one stopped", run.id)
                return "lost"
            has_figures = bool(fresh) or day <= published
            if has_figures:
                session.execute(
                    delete(SearchPerformanceRow).where(
                        SearchPerformanceRow.property_id == prop.id, SearchPerformanceRow.period_start == day
                    )
                )
                for start in range(0, len(fresh), 5000):
                    session.execute(insert(SearchPerformanceRow), fresh[start : start + 5000])
                prop.synced_from, prop.synced_through = _synced_range(prop, run_start, day)
                prop.updated_at = now()
            day += timedelta(days=1)
            run.progress = run.progress | {
                "next": day.isoformat(),
                "daysDone": run.progress.get("daysDone", 0) + 1,
                "rows": run.progress.get("rows", 0) + len(fresh),
                "daysWithoutFigures": run.progress.get("daysWithoutFigures", 0) + (not has_figures),
            }
            run.lease_expires_at = now() + timedelta(seconds=settings.run_lease_seconds)
            session.commit()
    except GoogleError as problem:
        session.rollback()
        run = _still_held(session, run_id, holder)
        if run is None:
            return "lost"
        connection = session.get(SearchGscConnection, connection.id, populate_existing=True)
        prop = session.get(SearchGscProperty, prop.id, populate_existing=True)
        if _limit_reached(problem):
            return _postpone(
                session, run, 15 * 60, "Search Console's request limit was reached; the sync continues later."
            )
        if problem.status >= 500:
            return _postpone(
                session, run, 120, f"Google had a server error ({problem.status}); the sync continues later."
            )
        # Only "forbidden" means that the account has no access to this property. The other 403 answers
        # are about the account or the Google Cloud project, such as an API that is off.
        if problem.status == 403 and problem.reason == "forbidden":
            prop.available = False
            _finish(session, run, "failed", "The Google account can no longer read this property.")
            return "failed"
        _record_google_error(session, connection, problem)
        _finish(session, run, "failed", problem.message)
        return "failed"
    except httpx.HTTPError:
        session.rollback()
        run = _still_held(session, run_id, holder)
        if run is None:
            return "lost"
        return _postpone(session, run, 120, "Google could not be reached; the sync continues later.")
    run = _still_held(session, run_id, holder)  # not when the sync was stopped after its last day
    if run is None:
        return "lost"
    if day > end:
        # The same clock as request_sync: the oldest day kept is the oldest a sync may read.
        cutoff = last_complete_day(now()) - timedelta(days=settings.gsc_retention_days - 1)
        session.execute(
            delete(SearchPerformanceRow).where(
                SearchPerformanceRow.property_id == prop.id, SearchPerformanceRow.period_start < cutoff
            )
        )
        if prop.synced_from is not None and prop.synced_from < cutoff:
            prop.synced_from = cutoff
        run.summary = {"rows": run.progress.get("rows", 0), "days": run.progress.get("daysDone", 0)}
        _finish(session, run, "completed", None)
        return "completed"
    # More days to read: hand the run back, so the worker can do other work first. It waits from now.
    run.status = "queued"
    run.lease_owner = None
    run.lease_expires_at = now()
    run.attempts = 0
    run.error = None
    session.commit()
    return "queued"


def _still_held(session: Session, run_id: uuid.UUID, holder: str | None) -> SearchRun | None:
    """The run read again from the database and locked, or None when another worker holds it now
    (this one's lease ran out while it waited for Google). Read with populate_existing: after a
    rollback with nothing to undo, the session still holds this worker's own copy of the run."""
    run = session.get(SearchRun, run_id, populate_existing=True, with_for_update=True)
    if run is None or run.lease_owner != holder:
        session.rollback()
        log.warning("Search Console sync %s is held by another worker now; this one stopped", run_id)
        return None
    return run


def _postpone(session: Session, run: SearchRun, seconds: int, message: str) -> str:
    settings = get_search_settings()
    if run.attempts >= settings.run_max_attempts:
        _finish(session, run, "failed", message + " It failed too many times in a row and was stopped.")
        return "failed"
    run.status = "queued"
    run.lease_owner = None
    run.lease_expires_at = now() + timedelta(seconds=seconds)  # not before this time
    run.error = message[:500]
    session.commit()
    return "queued"


def _finish(session: Session, run: SearchRun, status: str, error: str | None) -> None:
    run.status = status
    run.error = error[:500] if error else None
    run.finished_at = now()
    run.lease_owner = None
    run.lease_expires_at = None
    audit(
        session,
        None,
        f"gsc.sync_{status}",
        organization_id=run.organization_id,
        target_type="search_run",
        target_id=run.id,
        detail={"propertyId": str(run.property_id), "rows": run.progress.get("rows", 0), "error": run.error},
        outcome="succeeded" if status == "completed" else "failed",
    )
    session.commit()


# Reading ---------------------------------------------------------------------------------------


def out_sync(run: SearchRun) -> dict:
    return {
        "id": str(run.id),
        "propertyId": str(run.property_id),
        "status": run.status,
        "params": run.params,
        "progress": run.progress,
        "summary": run.summary,
        "error": run.error,
        "createdAt": iso(run.created_at),
        "startedAt": iso(run.started_at),
        "finishedAt": iso(run.finished_at),
        # A waiting run's lease time is "not before": a time still to come means it was postponed.
        "notBefore": iso(run.lease_expires_at)
        if run.status == "queued" and run.lease_expires_at is not None and run.lease_expires_at > now()
        else None,
    }


def waiting_message(session: Session) -> str:
    """Why a sync that is due has not started."""
    wait = waits_for(session, "search")
    if wait["waitingFor"] == "worker":
        return "The Search worker is not running at the moment. The sync starts by itself once it is."
    if wait["waitingFor"] == "memory":
        if "website" in wait["busyModules"]:
            return "Waiting for memory: a website analysis is running. The sync starts by itself."
        return "Waiting for free memory. The sync starts by itself."
    return (
        "Waiting for its turn. Other Search jobs may go first, for at most "
        f"{get_search_settings().gsc_max_wait_minutes} minutes plus the job already running."
    )


def status_summary(session: Session, organization_id: uuid.UUID) -> dict:
    settings = get_search_settings()
    connection = _connection(session, organization_id)
    properties = session.execute(
        select(func.count(), func.count().filter(SearchGscProperty.selected.is_(True))).where(
            SearchGscProperty.organization_id == organization_id
        )
    ).one()
    return {
        "configured": settings.gsc_configured,
        "status": connection.status if connection else "not_connected",
        "connectedAt": iso(connection.connected_at) if connection else None,
        "lastErrorCode": connection.last_error_code if connection else None,
        "properties": properties[0] or 0,
        "selectedProperties": properties[1] or 0,
    }


def overview(session: Session, access: OrgAccess) -> dict:
    settings = get_search_settings()
    connection = _connection(session, access.organization.id)
    props = session.scalars(
        select(SearchGscProperty)
        .where(SearchGscProperty.organization_id == access.organization.id)
        .order_by(SearchGscProperty.site_url)
    ).all()
    counts = dict(
        session.execute(
            select(SearchPerformanceRow.property_id, func.count())
            .where(
                SearchPerformanceRow.organization_id == access.organization.id,
                SearchPerformanceRow.source_kind == "gsc",
            )
            .group_by(SearchPerformanceRow.property_id)
        ).all()
    )
    syncs = session.scalars(
        select(SearchRun)
        .where(SearchRun.organization_id == access.organization.id, SearchRun.kind == "gsc_sync")
        .order_by(SearchRun.created_at.desc())
        .limit(30)
    ).all()
    linked = dict(
        session.execute(
            select(SearchProject.gsc_property_id, func.count())
            .where(
                SearchProject.organization_id == access.organization.id,
                SearchProject.gsc_property_id.is_not(None),
            )
            .group_by(SearchProject.gsc_property_id)
        ).all()
    )
    return {
        "configured": settings.gsc_configured,
        "isAdmin": access.is_admin,
        "scope": GSC_SCOPE,
        "redirectUri": settings.gsc_redirect_uri if settings.gsc_configured else None,
        "connection": {
            "id": str(connection.id),
            "status": connection.status,
            "connectedAt": iso(connection.connected_at),
            "disconnectedAt": iso(connection.disconnected_at),
            "scope": connection.scope,
            "lastErrorCode": connection.last_error_code,
            "lastErrorAt": iso(connection.last_error_at),
            "pending": connection.state_hash is not None
            and connection.pending_expires_at is not None
            and connection.pending_expires_at > now(),
        }
        if connection
        else None,
        "properties": [
            {
                "id": str(p.id),
                "siteUrl": p.site_url,
                "permissionLevel": p.permission_level,
                "selected": p.selected,
                "available": p.available,
                "kind": property_kind(p.site_url),
                "autoSync": p.auto_sync,
                "autoSyncDay": iso(p.auto_sync_day),
                "syncedFrom": iso(p.synced_from),
                "syncedThrough": iso(p.synced_through),
                "rows": counts.get(p.id, 0),
                "linkedProjects": linked.get(p.id, 0),
            }
            for p in props
        ],
        "syncs": [out_sync(r) | waits(session, r) for r in syncs],
        "limits": {
            "initialDays": settings.gsc_initial_days,
            "resyncDays": settings.gsc_resync_days,
            "rowsPerDay": settings.gsc_rows_per_day,
            "retentionDays": settings.gsc_retention_days,
        },
        "schedule": {
            "expectedThrough": iso(last_complete_day(now())),
            "nextDayAt": iso(next_day_closes(last_complete_day(now()))),
            "maxWaitMinutes": settings.gsc_max_wait_minutes,
        },
    }


# Health and recent days --------------------------------------------------------------------------


def recent_days(session: Session, property_id: uuid.UUID, start: date, end: date) -> dict | None:
    """The days of a period that were read while Google could still revise them (data_state "all"):
    the newest days of a sync. Google's figures for them may still change; the next sync reads them
    again. None when every day of the period was read as final."""
    p = SearchPerformanceRow
    days, first, last = session.execute(
        select(
            func.count(p.period_start.distinct()), func.min(p.period_start), func.max(p.period_start)
        ).where(
            p.property_id == property_id,
            p.source_kind == "gsc",
            p.grouping == "total",
            p.data_state == "all",
            p.period_start >= start,
            p.period_end <= end,
        )
    ).one()
    return {"days": days, "first": iso(first), "last": iso(last)} if days else None


def _recent_span(recent: dict) -> str:
    if recent["days"] == 1:
        return recent["first"]
    span = (date.fromisoformat(recent["last"]) - date.fromisoformat(recent["first"])).days + 1
    # Normally the newest days of a sync, one after another; a sync stopped part-way can leave gaps.
    if span == recent["days"]:
        return f"{recent['first']} to {recent['last']}"
    return f"between {recent['first']} and {recent['last']}"


def _days(first: date, last: date) -> str:
    return iso(first) if first == last else f"{iso(first)} to {iso(last)}"


def recent_label(recent: dict | None) -> str:
    """For an export cell: "2 days: 2026-12-21 to 2026-12-22", or "None"."""
    if not recent:
        return "None"
    return f"{recent['days']} day{'' if recent['days'] == 1 else 's'}: {_recent_span(recent)}"


def recent_note(recent: dict | None) -> str | None:
    if not recent:
        return None
    if recent["days"] == 1:
        return (
            f"1 day of this period ({_recent_span(recent)}) was read before Google called its figures final: "
            "Google may still revise them, and the next sync reads that day again."
        )
    return (
        f"{recent['days']} days of this period ({_recent_span(recent)}) were read before Google called their "
        "figures final: Google may still revise them, and the next sync reads those days again."
    )


def health(session: Session, organization_id: uuid.UUID, project: SearchProject) -> dict:
    """The state of a project's Search Console data, for its Overview and Performance pages: whether
    the integration is set up and connected, its source grant, the linked property, how far its synced
    days reach against the last day already over in California, the sync waiting or running, the last
    sync that completed or failed, the next automatic sync, and whether the project's website is inside
    the property. Nothing secret is in it."""
    settings = get_search_settings()
    moment = now()
    expected = last_complete_day(moment)
    connection = _connection(session, organization_id)
    grant = _grant(session, connection)
    prop = None
    if project.gsc_property_id is not None:
        prop = session.scalar(
            select(SearchGscProperty).where(
                SearchGscProperty.id == project.gsc_property_id,
                SearchGscProperty.organization_id == organization_id,
            )
        )
    active = last_completed = last_failed = None
    if prop is not None:
        runs = select(SearchRun).where(SearchRun.property_id == prop.id, SearchRun.kind == "gsc_sync")
        active = session.scalar(
            runs.where(SearchRun.status.in_(("queued", "running")))
            .order_by(SearchRun.created_at.desc())
            .limit(1)
        )
        last_completed = session.scalar(
            runs.where(SearchRun.status == "completed").order_by(SearchRun.finished_at.desc()).limit(1)
        )
        failed = runs.where(SearchRun.status == "failed")
        if last_completed is not None:
            failed = failed.where(SearchRun.finished_at > last_completed.finished_at)
        last_failed = session.scalar(failed.order_by(SearchRun.finished_at.desc()).limit(1))
    connected = connection is not None and connection.status == "active"
    valid_grant = grant_valid(grant, moment)
    synced = prop.synced_through if prop else None
    behind = max((expected - synced).days, 0) if synced else None
    asked = date.fromisoformat(last_completed.params["end"]) if last_completed is not None else None
    automatic = bool(
        settings.gsc_configured and connected and valid_grant and prop and prop.selected and prop.available
    ) and bool(prop.auto_sync)
    next_sync = None
    if automatic:
        # The day's sync was queued already, or an admin's sync has read the day (_schedule_one).
        handled = [d for d in (prop.auto_sync_day, synced) if d is not None and d >= expected]
        next_sync = next_day_closes(expected) if handled else moment
    through = f" Synced through {iso(synced)}." if synced else ""

    if not settings.gsc_configured:
        state, message = (
            "not_configured",
            (
                "Search Console is not set up on this server: no Google OAuth client is configured, so "
                "nothing is measured."
            ),
        )
    elif connection is None or connection.status in ("pending", "disconnected", "failed"):
        state, message = (
            "not_connected",
            "Search Console is not connected. An admin can connect it in Settings.",
        )
    elif connection.status == "needs_reconnect":
        state, message = (
            "needs_reconnect",
            (
                "Google no longer accepts ZoiQuest's authorization, so nothing new is synced. An admin must "
                f"reconnect Search Console in Settings; synced data is kept.{through}"
            ),
        )
    elif not valid_grant:
        state, message = "grant_expired", f"{GRANT_EXPIRED}{through}"
    elif prop is None:
        state, message = (
            "not_linked",
            "No Search Console property is linked to this project. Link one in Settings.",
        )
    elif not prop.available or not prop.selected:
        state, message = (
            "property_unavailable",
            (
                f"{prop.site_url} is no longer listed by Google for the connected account, or is not "
                f"selected for syncing, so nothing new is synced.{through}"
            ),
        )
    elif active is not None and active.status == "running":
        done, total = active.progress.get("daysDone", 0), active.progress.get("daysTotal", 0)
        state, message = "syncing", f"Syncing: {done} of {total} days read.{through}"
    elif active is not None:
        postponed = active.lease_expires_at is not None and active.lease_expires_at > moment
        if postponed:
            reason = active.error or "the sync was postponed."
            message = f"Waiting: {reason} Next attempt at {iso(active.lease_expires_at)}."
        else:
            message = waiting_message(session)
        state = "waiting"
    elif last_failed is not None:
        state, message = (
            "failed",
            f"The last sync failed: {last_failed.error or 'no reason was recorded.'}{through}",
        )
    elif asked is not None and asked >= expected and (synced is None or behind):
        # The last sync asked Google for every day that is over, and it had none for the newest.
        first = synced + timedelta(days=1) if synced else date.fromisoformat(last_completed.params["start"])
        state, message = (
            "no_newer_figures",
            (
                f"{through} When last asked, Google had no figures for {_days(first, expected)}: it may not "
                "have published them yet, or nothing was shown in search then. The next sync asks again."
            ).strip(),
        )
    elif synced is None:
        state, message = (
            "not_synced",
            "Not synced yet."
            + (
                " The first automatic sync is due now." if automatic else " An admin can sync it in Settings."
            ),
        )
    elif behind:
        missing = _days(synced + timedelta(days=1), expected)
        state, message = (
            "behind",
            (
                f"Synced through {iso(synced)}: {missing} {'is' if behind == 1 else 'are'} over in "
                "California but not synced yet."
            )
            + (
                ""
                if automatic
                else " Automatic sync is off for this property; an admin can sync it in Settings."
            ),
        )
    else:
        state, message = "current", f"Synced through {iso(synced)}, the last day already over in California."
    return {
        "state": state,
        "message": message,
        "configured": settings.gsc_configured,
        "connection": {
            "status": connection.status,
            "connectedAt": iso(connection.connected_at),
            "lastErrorCode": connection.last_error_code,
            "lastErrorAt": iso(connection.last_error_at),
            "grantExpiresAt": iso(grant.expires_at) if grant else None,
        }
        if connection
        else None,
        "property": {
            "id": str(prop.id),
            "siteUrl": prop.site_url,
            "kind": property_kind(prop.site_url),
            "permissionLevel": prop.permission_level,
            "available": prop.available,
            "selected": prop.selected,
            "autoSync": prop.auto_sync,
            "syncedFrom": iso(prop.synced_from),
            "syncedThrough": iso(prop.synced_through),
        }
        if prop
        else None,
        "expectedThrough": iso(expected),
        "daysBehind": behind,
        "recentDays": recent_days(session, prop.id, prop.synced_from, synced) if prop and synced else None,
        "activeSync": out_sync(active) if active else None,
        "lastCompletedAt": iso(last_completed.finished_at) if last_completed else None,
        "lastFailure": {"at": iso(last_failed.finished_at), "error": last_failed.error}
        if last_failed
        else None,
        "nextAutomaticSync": iso(next_sync),
        "maxWaitMinutes": settings.gsc_max_wait_minutes,
        "siteCheck": site_check(project, prop),
    }
