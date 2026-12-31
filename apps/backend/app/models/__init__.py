"""All models, imported here so Alembic sees every table."""

from app.models.analysis import CrawlAnalysis
from app.models.audit import AuditEvent
from app.models.checks import (
    TechnicalCheckRun,
    TechnicalFinding,
    TechnicalFindingResolution,
    TechnicalRuleResult,
)
from app.models.collection import LinkCheck, PageRender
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
from app.models.search import (
    SearchCluster,
    SearchClusterMember,
    SearchGscConnection,
    SearchGscProperty,
    SearchImport,
    SearchKeyword,
    SearchKeywordList,
    SearchKeywordListMember,
    SearchMetricObservation,
    SearchOpportunity,
    SearchPageMapping,
    SearchPerformanceRow,
    SearchProject,
    SearchRun,
    SearchTopic,
)
from app.models.site import OwnershipChallenge, Site
from app.models.source_grant import SourceGrant
from app.models.worker import WorkerTurn

__all__ = [
    "AuditEvent",
    "ContentBlob",
    "Crawl",
    "CrawlAnalysis",
    "CrawlOptOut",
    "CrawlSitemap",
    "CrawlUrl",
    "Installation",
    "LinkCheck",
    "Membership",
    "Organization",
    "OwnershipChallenge",
    "PageImage",
    "PageLink",
    "PageRender",
    "PageSnapshot",
    "SearchCluster",
    "SearchClusterMember",
    "SearchGscConnection",
    "SearchGscProperty",
    "SearchImport",
    "SearchKeyword",
    "SearchKeywordList",
    "SearchKeywordListMember",
    "SearchMetricObservation",
    "SearchOpportunity",
    "SearchPageMapping",
    "SearchPerformanceRow",
    "SearchProject",
    "SearchRun",
    "SearchTopic",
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
    "WorkerTurn",
]
