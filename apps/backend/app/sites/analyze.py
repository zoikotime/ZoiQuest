"""One-step public analysis: an address in, a running crawl out.

The address is resolved first, politely: the entered site's robots.txt is read, and only if it
lets ZoiQuestBot request the home page is the home page requested (status and headers only) to
see where it leads. A home page that redirects to another form of the site (google.com to
www.google.com, http to https) or to another site is followed, and the site it ends on is the
one analysed; the answer says so. Then the public site is added, or the existing one reused, and
a crawl is started, or the one already running for it is returned.

Every request goes through the safe fetcher. Nothing about the site is stored until a crawl runs.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.identity import OrgAccess
from app.core.config import Settings
from app.core.errors import ApiError
from app.crawling import robots
from app.crawling import service as crawls
from app.fetching.fetcher import SafeFetcher
from app.fetching.url_policy import Target, UrlPolicy, UrlRefused, parse_url
from app.models import Crawl, Site
from app.models.crawl import ACTIVE_STATUSES
from app.sites import public

ROBOTS_TYPES = ("text/plain", "text/html", "application/octet-stream", "")
TIMEOUT_SECONDS = 10.0


@dataclass
class Analysis:
    site: Site
    crawl: Crawl
    entered: str
    analysed: str
    redirected_from: str | None
    already_running: bool


def _anywhere(target: Target) -> str | None:
    return None


def normalize(address: str) -> Target:
    """A host name or address as typed: https is assumed when no scheme is given."""
    text = address.strip()
    if "://" not in text:
        text = "https://" + text
    try:
        target = parse_url(text)
    except UrlRefused as exc:
        raise ApiError(422, exc.code, exc.message) from None
    if target.is_ip_literal:
        raise ApiError(422, "invalid_host", "Enter the site by its host name, not an IP address.")
    return target


def _robots_allows_home(fetcher: SafeFetcher, origin: str) -> None:
    result = fetcher.fetch(
        origin + "/robots.txt",
        _anywhere,
        accept=ROBOTS_TYPES,
        max_bytes=robots.MAX_BYTES,
        timeout_seconds=TIMEOUT_SECONDS,
    )
    status = result.status_code or 0
    if result.ok:
        if not robots.parse(result.text()).allows("/"):
            raise ApiError(
                409,
                "robots_disallowed",
                f"{origin}/robots.txt asks ZoiQuestBot not to crawl this site, so it is not analysed.",
            )
        return
    if result.outcome == "http_error" and 400 <= status < 500 and status != 429:
        return  # no robots.txt: everything is allowed
    if result.outcome == "refused":
        raise ApiError(422, "refused_by_policy", result.message)
    raise ApiError(
        409,
        "robots_unreachable",
        f"The site's robots.txt could not be read ({result.message}) Nothing was crawled, as robots rules "
        "require.",
    )


def resolve(fetcher: SafeFetcher, target: Target) -> tuple[Target, str | None]:
    """(the site to analyse, the address it was reached from when the home page redirected)."""
    _robots_allows_home(fetcher, target.origin)
    home = fetcher.fetch(
        target.origin + "/", _anywhere, accept=None, read_body=False, timeout_seconds=TIMEOUT_SECONDS
    )
    if home.outcome == "refused":
        raise ApiError(422, "refused_by_policy", home.message)
    if home.outcome in ("timeout", "network_error"):
        raise ApiError(409, "site_unreachable", f"The site could not be analysed: {home.message}")
    if home.outcome == "http_error" and home.status_code in (401, 403, 407, 429, 451, 503):
        raise ApiError(
            409,
            "site_refuses_crawlers",
            f"The site answered {home.status_code} to ZoiQuestBot's request for its home page: it turns away "
            "automated visitors or asks them to wait, so it cannot be analysed now.",
        )
    try:
        final = parse_url(home.final_url)
    except UrlRefused:
        final = target
    if final.origin == target.origin:
        return target, None
    if final.is_ip_literal:
        raise ApiError(409, "redirects_to_address", "The home page redirects to a bare IP address.")
    _robots_allows_home(fetcher, final.origin)
    return parse_url(final.origin + "/"), target.origin


def analyze(
    session: Session,
    access: OrgAccess,
    address: str,
    purpose: str,
    confirmed: bool,
    max_pages: int | None,
    settings: Settings,
    fetcher: SafeFetcher,
) -> Analysis:
    if not access.is_admin:
        raise ApiError(403, "forbidden", "Only an admin can start an analysis.")
    if not confirmed:
        raise ApiError(
            422,
            "purpose_not_confirmed",
            "Confirm that the analysis is for the stated lawful purpose and uses public pages only.",
        )
    entered = normalize(address)
    try:
        UrlPolicy(settings).check_port(entered)
    except UrlRefused as exc:
        raise ApiError(422, exc.code, exc.message) from None
    gate = public.gate_problem(settings, entered.host)
    if gate is not None:
        raise gate
    if public.opted_out(session, entered.host):
        raise public.opted_out_error()
    target, redirected_from = resolve(fetcher, entered)
    if target.host != entered.host:
        gate = public.gate_problem(settings, target.host)
        if gate is not None:
            raise gate
    site = session.scalar(
        select(Site).where(
            Site.organization_id == access.organization.id,
            Site.mode == public.PUBLIC,
            Site.origin == target.origin,
        )
    )
    if site is None or site.status == "revoked":
        site = public.register_public_site(session, access, target.origin, purpose, True, settings)
    running = session.scalar(
        select(Crawl)
        .where(Crawl.site_id == site.id, Crawl.status.in_(ACTIVE_STATUSES))
        .order_by(Crawl.created_at.desc())
        .limit(1)
    )
    if running is not None:
        return Analysis(site, running, entered.origin, target.origin, redirected_from, True)
    crawl = crawls.start_crawl(session, access, site, crawls.CrawlLimits(max_pages=max_pages), settings)
    return Analysis(site, crawl, entered.origin, target.origin, redirected_from, False)
