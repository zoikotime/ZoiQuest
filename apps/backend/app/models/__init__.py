"""All models, imported here so Alembic sees every table."""

from app.models.audit import AuditEvent
from app.models.checks import (
    TechnicalCheckRun,
    TechnicalFinding,
    TechnicalFindingResolution,
    TechnicalRuleResult,
)
from app.models.content import (
    ContentBlob,
    Installation,
    PageImage,
    PageLink,
    PageSnapshot,
    SiteUrl,
    StorageCleanupRun,
    StorageUsage,
)
from app.models.crawl import Crawl, CrawlOptOut, CrawlSitemap, CrawlUrl
from app.models.organization import Membership, Organization, User
from app.models.site import OwnershipChallenge, Site
from app.models.source_grant import SourceGrant

__all__ = [
    "AuditEvent",
    "ContentBlob",
    "Crawl",
    "CrawlOptOut",
    "CrawlSitemap",
    "CrawlUrl",
    "Installation",
    "Membership",
    "Organization",
    "OwnershipChallenge",
    "PageImage",
    "PageLink",
    "PageSnapshot",
    "Site",
    "SiteUrl",
    "SourceGrant",
    "StorageCleanupRun",
    "StorageUsage",
    "TechnicalCheckRun",
    "TechnicalFinding",
    "TechnicalFindingResolution",
    "TechnicalRuleResult",
    "User",
]
