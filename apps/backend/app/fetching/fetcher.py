"""Safe page fetching with HTTPX.

Each step of a redirect chain is parsed, checked against the caller's scope (for a site: its
exact origin and paths), resolved, and checked for public addresses before any connection is
made. The connection goes to the checked IP; for https the certificate is still verified
against the real host name. No cookies, proxies or credentials are ever sent. Time, size and
redirect limits come from settings and cannot be raised by a caller.

A caller may pass conditional headers (If-None-Match, If-Modified-Since) for the address it asks
for. They are sent to that address only, never to a redirect target, because validators belong
to one resource. A 304 answer to them is the outcome "not_modified"; a 304 to any request
without them is "unexpected_not_modified".
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx

from app.core.config import Settings
from app.fetching.url_policy import Target, UrlPolicy, UrlRefused, parse_url

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
KEPT_HEADERS = (
    "content-type",
    "content-length",
    "content-language",
    "last-modified",
    "etag",
    "cache-control",
    "x-robots-tag",
    "location",
    "link",
    "tdm-reservation",  # TDMRep: whether text and data mining rights are reserved (app.crawling.tdm)
    "tdm-policy",
    "retry-after",  # with a 429 or 503: how long to wait before the next request (app.crawling.politeness)
)
SIGN_IN_STATUSES = {401, 407}
HTML_TYPES = ("text/html", "application/xhtml+xml")
CONDITIONAL_HEADERS = ("If-None-Match", "If-Modified-Since")

# Returns a reason to refuse the address, or None when it is in scope.
ScopeCheck = Callable[[Target], str | None]


@dataclass
class Hop:
    url: str
    status: int | None
    ip: str | None = None
    location: str | None = None


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    # ok, not_modified, http_error, refused, out_of_scope, redirect_limit, redirect_loop, timeout,
    # too_large, wrong_content_type, unexpected_not_modified or network_error
    outcome: str
    message: str
    status_code: int | None = None
    hops: list[Hop] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    content_type: str | None = None
    charset: str | None = None
    body: bytes | None = None
    body_bytes: int = 0
    elapsed_ms: int = 0
    # Set by a caller that answered a 304 with its stored copy: body is that copy, not a download.
    from_stored_copy: bool = False
    # The stored page's own status when from_stored_copy (status_code is then the 304).
    stored_status: int | None = None
    # False when a 304 left out the Link header and the stored copy did not record it either, so
    # the page's Link header is unknown (not absent).
    link_header_known: bool = True

    @property
    def ok(self) -> bool:
        return self.outcome == "ok"

    def text(self) -> str:
        """Plain-text bodies such as robots.txt. HTML pages are decoded by processing.encoding."""
        if self.body is None:
            return ""
        if self.body.startswith(b"\xef\xbb\xbf"):
            return self.body[3:].decode("utf-8", errors="replace")
        try:
            return self.body.decode(self.charset or "utf-8", errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class SafeFetcher:
    def __init__(self, settings: Settings, policy: UrlPolicy | None = None) -> None:
        self._settings = settings
        self._policy = policy or UrlPolicy(settings)

    def fetch(
        self,
        url: str,
        scope: ScopeCheck,
        *,
        accept: tuple[str, ...] | None = HTML_TYPES,
        max_redirects: int | None = None,
        max_bytes: int | None = None,
        timeout_seconds: float | None = None,
        client: httpx.Client | None = None,
        conditional: dict[str, str] | None = None,
        read_body: bool = True,
        keep_headers: tuple[str, ...] = (),
    ) -> FetchResult:
        """Fetches one address. Pass a client from open_client() to reuse connections in a crawl.
        `conditional` holds If-None-Match and If-Modified-Since for `url` itself.

        accept: the media types taken; None takes any (a browser's scripts and data). read_body:
        False stops after the status and headers, for checking that a link or image works.
        keep_headers: response headers to keep besides the usual ones (CORS headers for a browser)."""
        if client is None:
            with self.open_client() as own:
                return self.fetch(
                    url,
                    scope,
                    accept=accept,
                    max_redirects=max_redirects,
                    max_bytes=max_bytes,
                    timeout_seconds=timeout_seconds,
                    client=own,
                    conditional=conditional,
                    read_body=read_body,
                    keep_headers=keep_headers,
                )
        conditional = {k: v for k, v in (conditional or {}).items() if k in CONDITIONAL_HEADERS}
        s = self._settings
        redirects_allowed = min(
            max_redirects if max_redirects is not None else s.max_redirects, s.max_redirects
        )
        byte_limit = min(max_bytes or s.max_response_bytes, s.max_response_bytes)
        started = time.monotonic()
        total = min(timeout_seconds or s.total_timeout_seconds, s.total_timeout_seconds)
        deadline = started + total
        result = FetchResult(requested_url=url, final_url=url, outcome="refused", message="")

        current = url
        seen: set[str] = set()
        while True:
            try:
                target = parse_url(current)
            except UrlRefused as exc:
                return self._finish(result, started, "refused", exc.message)
            result.final_url = target.url
            if target.url in seen:
                return self._finish(result, started, "redirect_loop", "The redirects go round in a loop.")
            seen.add(target.url)
            reason = scope(target)
            if reason is not None:
                return self._finish(result, started, "out_of_scope", reason)
            try:
                ip = self._policy.resolve(target)
            except UrlRefused as exc:
                return self._finish(result, started, "refused", exc.message)

            hop = Hop(url=target.url, status=None, ip=ip)
            result.hops.append(hop)
            if time.monotonic() >= deadline:
                return self._finish(result, started, "timeout", "The fetch took too long.")
            first_hop = len(result.hops) == 1
            try:
                outcome = self._send(
                    client,
                    target,
                    ip,
                    accept,
                    byte_limit,
                    deadline,
                    result,
                    hop,
                    conditional if first_hop else {},
                    read_body,
                    keep_headers,
                )
            except httpx.TimeoutException:
                return self._finish(result, started, "timeout", "The site took too long to respond.")
            except httpx.HTTPError as exc:
                return self._finish(result, started, "network_error", _network_message(exc))

            if outcome != "redirect":
                return self._finish(result, started, *outcome)
            if len(result.hops) > redirects_allowed:
                return self._finish(result, started, "redirect_limit", "There were too many redirects.")
            current = urljoin(target.url, hop.location or "")

    def open_client(self) -> httpx.Client:
        """A client that never follows redirects itself, never uses proxies and verifies certificates."""
        s = self._settings
        timeout = httpx.Timeout(s.read_timeout_seconds, connect=s.connect_timeout_seconds)
        return httpx.Client(
            timeout=timeout, follow_redirects=False, trust_env=False, verify=True, http2=False
        )

    def _send(
        self,
        client: httpx.Client,
        target: Target,
        ip: str,
        accept: tuple[str, ...] | None,
        byte_limit: int,
        deadline: float,
        result: FetchResult,
        hop: Hop,
        conditional: dict[str, str],
        read_body: bool = True,
        keep_headers: tuple[str, ...] = (),
    ) -> str | tuple[str, str]:
        headers = {
            "Host": target.netloc,
            "User-Agent": self._settings.user_agent,
            "Accept": (
                "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.5,*/*;q=0.1"
                if accept is not None
                else "*/*"
            ),
            "Accept-Encoding": "gzip, deflate, br",
            **conditional,
        }
        extensions = {}
        if target.scheme == "https" and not target.is_ip_literal:
            extensions["sni_hostname"] = target.host
        client.cookies.clear()
        remaining = max(deadline - time.monotonic(), 0.1)
        timeout = httpx.Timeout(
            min(self._settings.read_timeout_seconds, remaining),
            connect=min(self._settings.connect_timeout_seconds, remaining),
        )
        request = client.build_request(
            "GET", target.url_for_ip(ip), headers=headers, extensions=extensions, timeout=timeout
        )
        response = client.send(request, stream=True)
        try:
            hop.status = response.status_code
            result.status_code = response.status_code
            result.headers = {
                k: response.headers[k] for k in (*KEPT_HEADERS, *keep_headers) if k in response.headers
            }
            if "x-robots-tag" in response.headers:
                # One line per header: a crawler name at the start of a line applies to that line only.
                result.headers["x-robots-tag"] = "\n".join(response.headers.get_list("x-robots-tag"))
            if "link" in response.headers:
                # Several Link headers are one list, as if joined by commas (RFC 8288).
                result.headers["link"] = ", ".join(response.headers.get_list("link"))
            if response.status_code == 304:
                if conditional:
                    return ("not_modified", "The page has not changed since it was last fetched.")
                return (
                    "unexpected_not_modified",
                    "The site answered 304 (not modified) to a request that did not ask for it.",
                )
            if response.status_code in REDIRECT_STATUSES and "location" in response.headers:
                hop.location = response.headers["location"]
                return "redirect"

            content_type = response.headers.get("content-type", "")
            media_type = content_type.split(";")[0].strip().lower()
            result.content_type = media_type or None
            result.charset = response.charset_encoding
            if response.status_code in SIGN_IN_STATUSES:
                # Never answered: the crawler does not sign in, and the page's body is not read.
                return (
                    "http_error",
                    f"The site answered with status {response.status_code}: the page needs signing in, "
                    "which the crawler never does.",
                )
            if response.status_code >= 400:
                return ("http_error", f"The site answered with status {response.status_code}.")
            if accept is not None and media_type not in accept:
                return (
                    "wrong_content_type",
                    f"The response is {media_type or 'of no stated type'}, not a page.",
                )
            if not read_body:
                return ("ok", "Answered; the body was not read.")
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > byte_limit:
                return ("too_large", "The response is larger than the size limit.")

            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes():  # already decompressed, so the limit covers expanded size
                size += len(chunk)
                if size > byte_limit:
                    result.body_bytes = size
                    return ("too_large", "The response is larger than the size limit.")
                if time.monotonic() > deadline:
                    return ("timeout", "The fetch took too long.")
                chunks.append(chunk)
            result.body = b"".join(chunks)
            result.body_bytes = size
            return ("ok", "Fetched.")
        finally:
            response.close()

    @staticmethod
    def _finish(result: FetchResult, started: float, outcome: str, message: str) -> FetchResult:
        result.outcome = outcome
        result.message = message
        result.elapsed_ms = int((time.monotonic() - started) * 1000)
        if outcome != "ok":
            result.body = None
        return result


def _network_message(exc: httpx.HTTPError) -> str:
    if isinstance(exc, httpx.ConnectError):
        text = str(exc).lower()
        if "certificate" in text or "ssl" in text:
            return "The site's security certificate could not be verified."
        return "The site could not be reached."
    return "The connection failed."
