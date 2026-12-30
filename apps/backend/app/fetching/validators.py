"""HTTP validators (ETag and Last-Modified) and the conditional request headers built from them.

A validator is used only when it is well formed. An ETag must be a quoted entity tag, optionally
weak (W/"..."), of visible ASCII characters. A Last-Modified date must parse as an HTTP date and
must not lie in the future, which would make If-Modified-Since meaningless. Anything else is
treated as missing, so the page is simply fetched in full.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime, parsedate_to_datetime

ETAG_MAX = 512
_ETAG = re.compile(r'^(W/)?"[\x21\x23-\x7e]*"$')
# Allowance for clocks that differ between this computer and the site.
CLOCK_SKEW = timedelta(minutes=5)


@dataclass(frozen=True)
class Validators:
    etag: str | None = None
    last_modified: datetime | None = None

    def __bool__(self) -> bool:
        return self.etag is not None or self.last_modified is not None

    def request_headers(self) -> dict[str, str]:
        """If-None-Match and If-Modified-Since. A server that supports ETags uses If-None-Match
        and ignores If-Modified-Since (RFC 9110, section 13.2.2)."""
        headers = {}
        if self.etag is not None:
            headers["If-None-Match"] = self.etag
        if self.last_modified is not None:
            headers["If-Modified-Since"] = http_date(self.last_modified)
        return headers


def http_date(value: datetime) -> str:
    """An HTTP date, always in GMT. A date read from the database is in the database's time zone."""
    return format_datetime(value.astimezone(UTC), usegmt=True)


def valid_etag(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value if len(value) <= ETAG_MAX and _ETAG.match(value) else None


def valid_last_modified(value: str | None, now: datetime) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError, IndexError):
        return None
    if parsed is None or parsed.tzinfo is None:  # HTTP dates are always in GMT
        return None
    if parsed > now + CLOCK_SKEW:
        return None
    return parsed.astimezone(UTC)


def read_validators(headers: dict[str, str], now: datetime) -> Validators:
    return Validators(
        etag=valid_etag(headers.get("etag")),
        last_modified=valid_last_modified(headers.get("last-modified"), now),
    )
