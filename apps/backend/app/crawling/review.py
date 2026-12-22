"""Supporting crawl resources, and reviews of coverage recorded under an older coverage version.

A supporting resource is robots.txt or a sitemap the crawl fetched as such and got an HTTP answer
for. A link to one is not a page to fetch: the crawler records it once with that answer, and the
checks treat an address that matches one as not a page, even in crawls made before this existed.

A review recomputes the coverage of a finished crawl from records retention keeps (the crawl, its
address list, its sitemaps and its robots.txt status), never from its stored pages. It changes no
recorded value: it adds its own result beside the recorded one, and an audit event.
- unchanged: the current coverage version gives the recorded result.
- recomputed: it gives another result.
- outdated: the records cannot establish it (the crawl did not record its sitemaps and robots.txt,
  or its address list does not match its own count); the recorded value stands.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.crawling import definitions
from app.fetching.url_policy import UrlRefused, parse_url
from app.models import Crawl, CrawlSitemap, CrawlUrl, Site

FINISHED = ("completed", "failed", "cancelled")
# End reasons a crawl gets when it stops with addresses left: if only supporting resources were
# left, its queue was done. A cancellation or a failure stays what it was.
LIMIT_END_REASONS = ("page_limit", "time_limit")


@dataclass(frozen=True)
class Resource:
    kind: str  # sitemap_file or robots_file (definitions.RESOURCE_REASONS)
    http_status: int


def resource_key(url: str) -> str | None:
    """The crawler's normal form of an address, or None when it cannot be read."""
    try:
        return parse_url(url.split("#", 1)[0]).url
    except UrlRefused:
        return None


def supporting_resources(session: Session, crawl: Crawl, origin: str) -> dict[str, Resource]:
    """robots.txt and the sitemaps this crawl fetched and got an HTTP answer for, by address.
    Empty for a crawl that did not record them (records_version None)."""
    found: dict[str, Resource] = {}
    if crawl.records_version is None:
        return found
    for url, http_status in session.execute(
        select(CrawlSitemap.url, CrawlSitemap.http_status).where(
            CrawlSitemap.crawl_id == crawl.id, CrawlSitemap.http_status.is_not(None)
        )
    ):
        key = resource_key(url)
        if key is not None:
            found[key] = Resource(definitions.SITEMAP_FILE, http_status)
    if crawl.robots_http_status is not None:
        key = resource_key(origin.rstrip("/") + "/robots.txt")
        if key is not None:
            found[key] = Resource(definitions.ROBOTS_FILE, crawl.robots_http_status)
    return found


@dataclass
class Review:
    crawl_id: uuid.UUID
    review: str  # unchanged, recomputed or outdated
    recorded: tuple[str | None, str | None]
    reviewed: tuple[str, str | None] | None
    reclassified: list[str] = field(default_factory=list)
    why: str | None = None  # for outdated: what the records lack


def needs_review(crawl: Crawl) -> bool:
    return (
        crawl.status in FINISHED
        and crawl.coverage is not None
        and crawl.coverage_version != definitions.COVERAGE_VERSION
        and crawl.reviewed_coverage_version != definitions.COVERAGE_VERSION
    )


def compute(session: Session, crawl: Crawl) -> Review:
    """What a review would record, without writing anything."""
    recorded = (crawl.coverage, crawl.coverage_reason)
    if crawl.records_version is None:
        return Review(crawl.id, "outdated", recorded, None, why="records_not_kept")
    origin = session.scalar(select(Site.origin).where(Site.id == crawl.site_id))
    resources = supporting_resources(session, crawl, origin or "")
    rows = session.execute(
        select(CrawlUrl.url, CrawlUrl.status, CrawlUrl.reason).where(CrawlUrl.crawl_id == crawl.id)
    ).all()
    if len(rows) != crawl.discovered:
        return Review(crawl.id, "outdated", recorded, None, why="address_list_incomplete")
    if any(status in ("queued", "fetching") for _url, status, _reason in rows):
        return Review(crawl.id, "outdated", recorded, None, why="addresses_unfinished")
    counts: Counter[tuple[str, str | None]] = Counter()
    reclassified, left = [], 0
    for url, status, reason in rows:
        resource = resources.get(resource_key(url) or "")
        if resource is not None and status == "skipped" and reason in definitions.LIMIT_REASONS:
            counts[("skipped", resource.kind)] += 1
            reclassified.append(url)
            continue
        counts[(status, reason)] += 1
        if status == "skipped" and reason in definitions.LIMIT_REASONS:
            left += 1
    summary = definitions.summarize([(s, r, n) for (s, r), n in counts.items()])
    end_reason = crawl.end_reason or "unknown"
    if end_reason in LIMIT_END_REASONS and left == 0:
        end_reason = "finished"  # nothing but supporting resources was left: the queue was done
    reviewed = definitions.coverage(summary, end_reason=end_reason, discovery_limited=crawl.discovery_limited)
    state = "unchanged" if reviewed == recorded else "recomputed"
    return Review(crawl.id, state, recorded, reviewed, reclassified)


def review_coverage(session: Session, crawl: Crawl, at: datetime | None = None) -> Review | None:
    """Reviews the crawl's coverage if it needs it, records the result and an audit event. The
    caller commits. None when no review is needed."""
    if not needs_review(crawl):
        return None
    result = compute(session, crawl)
    crawl.coverage_review = result.review
    crawl.reviewed_coverage, crawl.reviewed_coverage_reason = result.reviewed or (None, None)
    crawl.reviewed_coverage_version = definitions.COVERAGE_VERSION
    crawl.coverage_reviewed_at = at or datetime.now(UTC)
    audit.record(
        session,
        action="crawl.coverage_review",
        outcome="succeeded",
        organization_id=crawl.organization_id,
        actor_user_id=None,
        target_type="crawl",
        target_id=crawl.id,
        detail={
            "review": result.review,
            "version": definitions.COVERAGE_VERSION,
            "recorded": {"state": result.recorded[0], "reason": result.recorded[1]},
            "reviewed": (
                {"state": result.reviewed[0], "reason": result.reviewed[1]} if result.reviewed else None
            ),
            "supportingResources": result.reclassified[:20],
            "why": result.why,
        },
    )
    return result


def crawls_to_review(session: Session, limit: int | None = None) -> list[uuid.UUID]:
    """Finished crawls whose recorded coverage predates the current version and is not reviewed."""
    query = (
        select(Crawl.id)
        .where(
            Crawl.status.in_(FINISHED),
            Crawl.coverage.is_not(None),
            func.coalesce(Crawl.coverage_version, 1) != definitions.COVERAGE_VERSION,
            func.coalesce(Crawl.reviewed_coverage_version, 0) != definitions.COVERAGE_VERSION,
        )
        .order_by(Crawl.finished_at, Crawl.id)
    )
    if limit is not None:
        query = query.limit(limit)
    return list(session.scalars(query))
