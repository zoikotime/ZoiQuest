"""Settings, read from the environment and apps/backend/.env. Every name starts with ZQ_."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
CRAWLER_TOKEN = "ZoiQuestBot/1.0"  # noqa: S105 - the crawler's name, not a secret
CRAWLER_INFO_URL = re.compile(r"^https?://[^/?#\s]+(?:[/?#]\S*)?$", re.IGNORECASE)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ZQ_", env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    # Hidden from repr so a password in the URL never appears in logs or test output.
    database_url: str = Field(repr=False)
    test_database_url: str | None = Field(default=None, repr=False)

    # Folders for Crawl4AI and Playwright. Kept on D: so nothing large lands on C:.
    local_directory: Path = Path(r"D:\ZoiQuestLocal")

    # How ZoiQuestBot names itself: its product token, followed by its information page when one is
    # set (see user_agent). Robots.txt groups for "ZoiQuestBot" match whatever the version.
    # The information page says what the crawler does and how a site owner opts out, and the
    # contact is how owners reach the operator. In production the page must be https.
    crawler_info_url: str | None = Field(default=None, max_length=300)
    crawler_contact: str | None = Field(default=None, max_length=200)

    # Fetching limits. Every fetch is checked against these, whatever a caller asks for.
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 10.0
    total_timeout_seconds: float = 20.0
    max_response_bytes: int = 5_000_000
    # Pages larger than this get no Markdown (the most expensive processing step, measured at up to
    # about 4 s at 2 MB and 11 s at 5 MB on link-dense pages). All other page facts are still read.
    markdown_max_html_bytes: int = 2_000_000
    max_redirects: int = 5

    # Crawls. A crawl may ask for less than these ceilings, never more. Measured on the generated
    # 1,000-page site: about 0.2 s of work a page, so a crawl is paced by its delay; 100 pages 1 s
    # apart took 108 s, and 1,000 pages about 18 minutes. The page limit counts requests, including
    # broken links and redirects (1,017 for that site).
    crawl_default_max_pages: int = 100
    crawl_max_pages_limit: int = 1000
    crawl_default_max_depth: int = 5
    crawl_max_depth_limit: int = 10
    crawl_default_delay_ms: int = 1000
    crawl_min_delay_ms: int = 500
    crawl_max_delay_ms: int = 30_000
    crawl_max_duration_minutes: int = 60  # room for slower sites at 1.5 to 3 s a page
    crawl_max_discovered: int = 5000  # addresses recorded per crawl, including skipped ones
    crawl_max_sitemaps: int = 20
    crawl_max_consecutive_failures: int = 10
    # A site's Retry-After (with 429 or 503) is waited for up to this long before its next request;
    # this many 403 or 429 answers in a row stop the crawl (app.crawling.politeness).
    crawl_retry_after_max_seconds: int = Field(default=60, ge=0, le=120)
    crawl_max_consecutive_refusals: int = Field(default=5, ge=1, le=50)
    # Ask for pages with If-None-Match / If-Modified-Since when an earlier crawl stored them, so an
    # unchanged page is answered with 304 and its stored copy is used.
    crawl_conditional_requests: bool = True
    # Rows stored per page. A page with more keeps its totals, so the shortfall is visible.
    crawl_max_links_stored_per_page: int = 5000
    crawl_max_images_stored_per_page: int = 2000
    # A worker's hold on a crawl. It must outlast the longest page cycle: the longest wait between
    # requests, plus the longest fetch, plus time to process the page (see the check below).
    crawl_lease_seconds: int = 180
    crawl_processing_allowance_seconds: int = 60

    # Page content storage. Owned and public content are kept apart, each with its own budget,
    # and each organization has its own folder within a mode.
    content_root: Path = Path(r"D:\ZoiQuestLocal\content")
    content_gzip_level: int = Field(default=6, ge=1, le=9)
    content_grace_seconds: int = Field(default=3600, ge=60)  # before unreferenced content is removed
    storage_owned_bytes: int = 10_000_000_000
    storage_public_bytes: int = 5_000_000_000
    storage_owned_organization_bytes: int = 5_000_000_000
    storage_public_organization_bytes: int = 2_000_000_000
    # Free space on the content drive: warn below, refuse new crawls below, stop writing below.
    disk_warn_free_bytes: int = 25_000_000_000
    disk_refuse_free_bytes: int = 15_000_000_000
    disk_pause_free_bytes: int = 8_000_000_000

    # Retention (app.storage.retention). Each owned site keeps the stored pages of its latest
    # completed crawls plus one pinned baseline; public analyses keep fewer, and not for long. When
    # pages are removed, the crawl's summary (counts, coverage, address list) stays until it expires.
    retention_owned_full_crawls: int = Field(default=5, ge=1)
    retention_public_full_crawls: int = Field(default=3, ge=1)
    retention_public_full_days: int = Field(default=90, ge=1)
    retention_owned_unfinished_days: int = Field(default=30, ge=1)  # failed or cancelled crawls
    retention_public_unfinished_days: int = Field(default=7, ge=1)
    retention_owned_summary_days: int = Field(default=730, ge=30)
    retention_public_summary_days: int = Field(default=365, ge=30)
    # Files that failed their check are kept this long for inspection, then deleted.
    content_quarantine_days: int = Field(default=30, ge=1)
    # Files of an organization that no longer exists are set aside this long before deletion.
    content_removed_organization_days: int = Field(default=7, ge=1)
    # How often an idle worker runs the storage clean-up; 0 leaves it to the command.
    storage_cleanup_interval_hours: float = Field(default=24, ge=0)

    # Worker memory (the process's RAM in use): a warning above the first, and the crawl pauses before
    # its next page above the second, after one attempt to free memory.
    worker_memory_warn_bytes: int = 350_000_000
    worker_memory_pause_bytes: int = 500_000_000
    # The background workers of one computer share its memory (app.core.turns). When there is not enough
    # for two jobs at once, they take turns of this length. The reserve stays free for other programs. A
    # total limits what the workers use together; without one, the memory that is free decides.
    worker_turn_seconds: int = Field(default=300, ge=1, le=3600)
    worker_memory_reserve_mb: int = Field(default=150, ge=0)
    worker_memory_total_mb: int | None = Field(default=None, ge=1)
    # Database connections per process: kept, and extra ones opened only while needed.
    database_pool_size: int = Field(default=2, ge=1)
    database_max_overflow: int = Field(default=3, ge=0)
    # How long to wait for a free one. The console waits 30 seconds for an answer; before that, a request
    # that got none can still say that ZoiQuest is busy.
    database_pool_timeout_seconds: int = Field(default=10, ge=1)

    # Site ownership proof.
    challenge_valid_hours: int = 72
    proof_valid_days: int = 30

    # Public Website Analysis. Crawling real third-party sites stays off until the legal review, the
    # crawler information page and the opt-out process are approved; until then, outside production,
    # only the local test sites below can be analysed. Switching it on also needs the approved
    # policy's version (recorded with every public crawl), the information page and the contact:
    # without them public crawls are refused as not ready. A first public crawl reads at most
    # public_first_max_pages pages; a larger one, up to public_max_pages, needs an admin's request.
    public_analysis_enabled: bool = False
    public_policy_version: str | None = Field(default=None, max_length=40)
    public_first_max_pages: int = Field(default=25, ge=1, le=100)
    public_max_pages: int = Field(default=500, ge=1, le=1000)
    public_min_delay_ms: int = Field(default=1000, ge=500)
    # Quotas, over the last 24 hours: per organization, public crawls at once, public sites added and
    # pages requested; per analysed host, public crawls from all organizations together, so many
    # customers cannot load one site.
    public_max_active_crawls_per_organization: int = Field(default=1, ge=1, le=20)
    public_max_new_sites_per_day: int = Field(default=10, ge=1, le=1000)
    public_max_pages_per_day: int = Field(default=2000, ge=1, le=100_000)
    public_max_crawls_per_host_per_day: int = Field(default=3, ge=1, le=100)
    # Whether customers may download the full stored copy of a public page. Off: they see what was
    # extracted from it, never the copy itself.
    public_content_downloads: bool = False
    # Development only: real public websites can be analysed without the switch above, so the
    # product can be built and tested locally. Refused in production, where the switch and its
    # prerequisites still apply.
    public_analysis_development_real_sites: bool = False

    # JavaScript rendering (app.collection.rendering): Crawl4AI drives an installed browser to render
    # pages whose content may need JavaScript. auto renders the home page, pages that look
    # JavaScript-dependent, and every page once the home page shows that the site needs it; all
    # renders every page; off never starts a browser. At most render_max_pages pages per crawl.
    render_mode: Literal["auto", "all", "off"] = "auto"
    render_browser_channel: Literal["msedge", "chrome"] = "msedge"
    render_max_pages: int = Field(default=30, ge=0, le=1000)
    render_timeout_seconds: float = Field(default=25.0, ge=5, le=90)
    # Requests one rendered page may make (scripts and data), and their combined size.
    render_max_subrequests: int = Field(default=120, ge=0, le=1000)
    render_max_bytes: int = Field(default=25_000_000, ge=1_000_000, le=200_000_000)

    # Link and image checks after a crawl (app.collection.verification), run with Crawlee: at most
    # verify_max_requests external links and images per crawl, each tried up to twice more after a
    # failure that may be temporary, and each other host asked no more often than verify_host_delay_ms
    # (or its robots.txt Crawl-delay, if longer). The crawled site's own images are asked as its pages
    # are: one at a time, at the crawl's pause.
    verify_enabled: bool = True
    verify_max_requests: int = Field(default=300, ge=0, le=5000)
    verify_concurrency: int = Field(default=6, ge=1, le=32)
    verify_host_delay_ms: int = Field(default=1000, ge=500, le=30_000)
    verify_timeout_seconds: float = Field(default=10.0, ge=2, le=30)

    # Live results while a crawl runs (app.checks.live): the checks and the analysis of the pages
    # read so far, updated at most every live_analysis_min_interval_seconds, and less often when an
    # update takes long.
    live_analysis_enabled: bool = True
    live_analysis_min_interval_seconds: float = Field(default=2.0, ge=0.5, le=300)

    # Host names of local test websites and their ports on 127.0.0.1. Outside production only.
    local_test_sites: dict[str, int] = Field(default_factory=dict)

    @field_validator("local_test_sites")
    @classmethod
    def _test_site_names(cls, value: dict[str, int]) -> dict[str, int]:
        for host, port in value.items():
            if not host.endswith(".test") or host != host.lower():
                raise ValueError(f"Local test site '{host}' must be a lower-case name ending in .test")
            if not 1024 <= port <= 65535:
                raise ValueError(f"Local test site '{host}' needs a port from 1024 to 65535")
        return value

    @field_validator("crawler_info_url", "crawler_contact", "public_policy_version")
    @classmethod
    def _plain_text(cls, value: str | None) -> str | None:
        """Blank means unset. These go into request headers and audit records: no spaces or control
        characters inside."""
        value = (value or "").strip() or None
        if value is not None and any(c.isspace() or not c.isprintable() for c in value):
            raise ValueError("must not contain spaces or control characters")
        return value

    @field_validator("crawler_info_url")
    @classmethod
    def _info_url(cls, value: str | None) -> str | None:
        if value is not None and not CRAWLER_INFO_URL.match(value):
            raise ValueError("must be an http or https address")
        return value

    @field_validator("crawler_contact")
    @classmethod
    def _contact(cls, value: str | None) -> str | None:
        if value is not None and not (EMAIL.match(value) or CRAWLER_INFO_URL.match(value)):
            raise ValueError("must be an e-mail address or an http or https address")
        return value

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.environment == "production" and self.local_test_sites:
            raise ValueError("Local test sites cannot be used in production")
        if self.environment == "production" and self.public_analysis_development_real_sites:
            raise ValueError("public_analysis_development_real_sites is for development only")
        if self.environment == "production":
            for name in ("crawler_info_url", "crawler_contact"):
                value = getattr(self, name)
                if value is not None and value.lower().startswith("http://"):
                    raise ValueError(f"In production, {name} must be https")
        if self.environment == "production" and self.crawl_min_delay_ms < 500:
            raise ValueError("In production, crawls wait at least 500 ms between requests")
        longest_cycle = (
            max(self.crawl_max_delay_ms / 1000, self.crawl_retry_after_max_seconds)
            + self.total_timeout_seconds
            + self.crawl_processing_allowance_seconds
        )
        if self.crawl_lease_seconds <= longest_cycle:
            raise ValueError(
                f"crawl_lease_seconds must be more than {longest_cycle:.0f}: the longest wait, fetch and "
                "processing of one page"
            )
        if not self.disk_pause_free_bytes < self.disk_refuse_free_bytes < self.disk_warn_free_bytes:
            raise ValueError("Disk thresholds must rise from pause to refuse to warn")
        if self.storage_owned_organization_bytes > self.storage_owned_bytes:
            raise ValueError("An organization's owned storage budget cannot exceed the owned total")
        if self.storage_public_organization_bytes > self.storage_public_bytes:
            raise ValueError("An organization's public storage budget cannot exceed the public total")
        if not self.worker_memory_warn_bytes < self.worker_memory_pause_bytes:
            raise ValueError("The worker memory warning must be below the pause level")
        if not self.content_root.is_absolute():
            raise ValueError("content_root must be an absolute path")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def user_agent(self) -> str:
        """ZoiQuestBot/1.0, followed by "(+information page)" when the page is set."""
        return f"{CRAWLER_TOKEN} (+{self.crawler_info_url})" if self.crawler_info_url else CRAWLER_TOKEN


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
