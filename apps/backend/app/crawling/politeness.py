"""How the crawler and the link and image checks slow down or stop when a site asks them to.

Retry-After (RFC 9110, section 10.2.3) is a number of seconds or an HTTP date. The next request to
that site waits as long as it asks, up to crawl_retry_after_max_seconds. A site that answers 403
(refused) or 429 (too many requests) crawl_max_consecutive_refusals times in a row is not asked
again during that crawl: its refusals are not a passing problem, and asking on would only add load.
"""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

# Answers that refuse the crawler or ask it to slow down. Any other answer ends a run of them.
REFUSALS = frozenset({403, 429})
_SECONDS = re.compile(r"[0-9]{1,10}")


def retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    """The wait a Retry-After value asks for, in seconds (0 for a date already past). None when
    there is no value or it cannot be read."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if _SECONDS.fullmatch(value):
        return float(int(value))
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max((when - (now or datetime.now(UTC))).total_seconds(), 0.0)


class RefusalCount:
    """Answers in a row that refused the crawler (403) or asked it to slow down (429)."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.count = 0

    def answer(self, status: int | None) -> bool:
        """Counts one answer (None: no answer, which neither adds nor resets). True once the limit
        is reached."""
        if status is not None:
            self.count = self.count + 1 if status in REFUSALS else 0
        return self.count >= self.limit
