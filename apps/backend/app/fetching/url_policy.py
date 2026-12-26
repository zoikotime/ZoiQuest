"""Which addresses ZoiQuest may fetch. This is the server-side request forgery (SSRF) guard.

Every address is parsed strictly, then its host is resolved and every resolved IP must be a
public address. The fetcher connects to the checked IP itself, so a second DNS answer cannot
send the request somewhere else. Local test sites are named in settings and allowed only
outside production, only on 127.0.0.1 and only on their own port.
"""

import ipaddress
import re
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit

import idna

from app.core.config import Settings

MAX_URL_LENGTH = 2048
ALLOWED_PORTS = {"http": 80, "https": 443}
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_CONTROL = re.compile(r"[\x00-\x20\x7f\\]")

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Sequence[str]]

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


class UrlRefused(Exception):
    """The address may not be fetched. The message is safe to show and names no internal detail."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Target:
    scheme: str
    host: str  # lower-case ASCII (IDNA) name, or an IP address without brackets
    port: int
    path: str  # path and query, always starting with "/"

    @property
    def is_ip_literal(self) -> bool:
        return _as_ip(self.host) is not None

    @property
    def netloc(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == ALLOWED_PORTS[self.scheme] else f"{host}:{self.port}"

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{self.netloc}"

    @property
    def url(self) -> str:
        return self.origin + self.path

    def url_for_ip(self, ip: str) -> str:
        """The same address with the host replaced by the checked IP, for the actual connection."""
        host = f"[{ip}]" if ":" in ip else ip
        return f"{self.scheme}://{host}:{self.port}{self.path}"


def _as_ip(host: str) -> IpAddress | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def parse_url(raw: str) -> Target:
    """Parses and normalizes an address, refusing anything ambiguous."""
    if not isinstance(raw, str) or not raw or len(raw) > MAX_URL_LENGTH:
        raise UrlRefused("invalid_url", "The address is empty or too long.")
    if _CONTROL.search(raw):
        raise UrlRefused("invalid_url", "The address contains spaces, backslashes or control characters.")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise UrlRefused("invalid_url", "The address could not be read.") from exc

    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_PORTS:
        raise UrlRefused("scheme_not_allowed", "Only http and https addresses can be fetched.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UrlRefused("credentials_in_url", "Addresses with a user name or password are not allowed.")
    raw_host = parts.hostname or ""
    if not raw_host:
        raise UrlRefused("invalid_url", "The address has no host.")
    host = _normalize_host(raw_host)

    path = parts.path or "/"
    if not path.startswith("/"):
        raise UrlRefused("invalid_url", "The address path is not valid.")
    full_path = urlunsplit(("", "", path, parts.query, ""))
    return Target(scheme=scheme, host=host, port=port or ALLOWED_PORTS[scheme], path=full_path)


@lru_cache(maxsize=4096)
def _normalize_host(raw_host: str) -> str:
    # Remembered per name, as the answer depends on nothing else: a crawl parses thousands of
    # addresses on the same host. A refusal raises and so is never remembered.
    ip = _as_ip(raw_host)
    if ip is not None:
        return ip.compressed
    host = raw_host.rstrip(".").lower()
    try:
        host = idna.encode(host, uts46=True).decode("ascii")
    except idna.IDNAError as exc:
        raise UrlRefused("invalid_host", "The host name is not valid.") from exc
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or not all(_LABEL.match(label) for label in labels):
        raise UrlRefused("invalid_host", "The host name is not valid.")
    if labels[-1].isdigit() or _is_loose_ipv4(host):
        # Forms such as 127.1, 0x7f.0.0.1 or 2130706433 are IP addresses in disguise.
        raise UrlRefused("invalid_host", "The host name is not valid.")
    return host


def _is_loose_ipv4(host: str) -> bool:
    try:
        socket.inet_aton(host)
    except OSError:
        return False
    return True


def is_public_ip(value: str | IpAddress) -> bool:
    """True only for globally routable unicast addresses, including inside IPv6 wrappers."""
    ip = ipaddress.ip_address(value) if isinstance(value, str) else value
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_ip(ip.ipv4_mapped)
        if ip.sixtofour is not None:
            return is_public_ip(ip.sixtofour)
        if ip.teredo is not None:
            return False
        if ip in _NAT64:
            return is_public_ip(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
        if ip in _NAT64_LOCAL:
            return False
    return bool(
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_private
        and not ip.is_unspecified
    )


def system_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


class UrlPolicy:
    def __init__(self, settings: Settings, resolver: Resolver = system_resolver) -> None:
        self._settings = settings
        self._resolver = resolver

    def local_test_port(self, host: str) -> int | None:
        if self._settings.is_production:
            return None
        return self._settings.local_test_sites.get(host)

    def check_port(self, target: Target) -> None:
        test_port = self.local_test_port(target.host)
        if test_port is not None:
            if target.scheme != "http" or target.port != test_port:
                raise UrlRefused(
                    "port_not_allowed", "Local test sites are reached over http on their own port."
                )
            return
        if target.port != ALLOWED_PORTS[target.scheme]:
            raise UrlRefused("port_not_allowed", "Only the standard ports 80 and 443 can be fetched.")

    def resolve(self, target: Target) -> str:
        """Returns the one IP to connect to. Refuses unless every resolved address is public."""
        self.check_port(target)
        if self.local_test_port(target.host) is not None:
            return "127.0.0.1"
        literal = _as_ip(target.host)
        if literal is not None:
            addresses = [literal.compressed]
        else:
            try:
                addresses = list(self._resolver(target.host, target.port))
            except (OSError, UnicodeError) as exc:
                raise UrlRefused("dns_failed", "The host name could not be resolved.") from exc
        if not addresses:
            raise UrlRefused("dns_failed", "The host name could not be resolved.")
        for address in addresses:
            try:
                public = is_public_ip(address.split("%")[0])
            except ValueError:
                public = False
            if not public:
                raise UrlRefused(
                    "address_not_public", "The host points to a private or reserved network address."
                )
        return addresses[0]
