"""Search Intelligence settings, read from the environment and apps/backend/.env (names start with
ZQ_SEARCH_). Kept apart from app.core.config so the module can change its limits on its own.

Limits marked "measured" were set from the benchmarks in tests/support/search_benchmark.py on the
development computer; see DEVELOPMENT_PROGRESS.md for the figures.
"""

from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import BACKEND_DIR, get_settings

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - an address, not a secret
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_API_BASE = "https://searchconsole.googleapis.com"
GSC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"


class SearchSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ZQ_SEARCH_",
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # A refused value stops the server with an error, which would otherwise quote part of the settings
        # it was given: the client secret or the token key among them.
        hide_input_in_errors=True,
    )

    # Uploads and imports. One file of at most 5 MB, 50,000 rows and 50 columns.
    upload_max_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)
    import_max_rows: int = Field(default=50_000, ge=1)
    import_max_columns: int = Field(default=50, ge=1)
    import_max_cell_chars: int = 2_000
    import_staged_hours: int = Field(default=24, ge=1)
    import_invalid_rows_kept: int = 1_000
    # A file with more rows is checked and imported by the Search worker, not in the request: the console's
    # server waits at most 30 s for an answer, and a 50,000-row file takes longer than that (measured).
    import_inline_max_rows: int = Field(default=5_000, ge=1)
    # An XLSX file is a zip: refuse one that would unpack to more than this, or compresses suspiciously.
    xlsx_max_unpacked_bytes: int = 50 * 1024 * 1024
    xlsx_max_ratio: int = 100
    xlsx_max_parts: int = 1_000
    # One that unpacks to more than this is read by the Search worker, not in its upload request: reading
    # takes about half a second for each MB (measured), and keeps the API from answering others meanwhile.
    xlsx_inline_max_bytes: int = Field(default=2_000_000, ge=0)
    # Filled cells an XLSX file may hold (about 50,000 rows of 16 columns). openpyxl reads about 12,000
    # cells a second on a busy computer (50,000 rows of 15 columns took 64 s, measured), ten times
    # slower than CSV. A larger table can be imported as CSV.
    xlsx_max_cells: int = Field(default=800_000, ge=1)

    project_max_keywords: int = Field(default=50_000, ge=1)
    discovery_max_candidates: int = Field(default=500, ge=1)

    # Clustering (measured): the largest keyword set one run may cluster, and the default threshold.
    cluster_max_keywords: int = Field(default=10_000, ge=10)
    cluster_default_threshold: float = Field(default=0.6, gt=0, lt=1)
    cluster_runs_kept: int = Field(default=20, ge=2)

    export_max_rows: int = Field(default=100_000, ge=1)

    # The Search worker's jobs: how long one stays with a worker that no longer renews its hold, because it
    # was stopped; a job is failed after this many attempts.
    run_lease_seconds: int = Field(default=120, ge=30)
    run_max_attempts: int = Field(default=3, ge=1)

    # Google Search Console. Without a client ID and secret the integration shows "not connected".
    gsc_client_id: str | None = Field(default=None, repr=False)
    gsc_client_secret: str | None = Field(default=None, repr=False)
    gsc_redirect_uri: str | None = None
    # Fernet keys, comma-separated; the first encrypts, all decrypt, so keys can be rotated.
    token_keys: str | None = Field(default=None, repr=False)
    # Overridable outside production only, for the local fake Google service used in tests.
    gsc_auth_url: str = GOOGLE_AUTH_URL
    gsc_token_url: str = GOOGLE_TOKEN_URL
    gsc_revoke_url: str = GOOGLE_REVOKE_URL
    gsc_api_base: str = GOOGLE_API_BASE
    gsc_initial_days: int = Field(default=90, ge=1, le=480)
    gsc_resync_days: int = Field(default=4, ge=1, le=10)  # recent days re-read for late data
    # Google: "Data is typically available after 2-3 days". A day it has no figures for counts as a day
    # without impressions only once it has been over this long.
    gsc_publish_days: int = Field(default=3, ge=0, le=7)
    gsc_rows_per_day: int = Field(default=5_000, ge=1, le=25_000)
    gsc_request_pause_ms: int = Field(default=200, ge=0)
    gsc_retention_days: int = Field(default=490, ge=30)  # about 16 months, as Search Console keeps
    gsc_pending_minutes: int = Field(default=10, ge=1)
    # The job that has waited longest goes first, but a sync that has waited this long is given one slice
    # before the others.
    gsc_max_wait_minutes: int = Field(default=60, ge=5, le=1440)

    @model_validator(mode="after")
    def _google_only_in_production(self) -> "SearchSettings":
        if get_settings().is_production:
            official = (GOOGLE_AUTH_URL, GOOGLE_TOKEN_URL, GOOGLE_REVOKE_URL, GOOGLE_API_BASE)
            if (self.gsc_auth_url, self.gsc_token_url, self.gsc_revoke_url, self.gsc_api_base) != official:
                raise ValueError("Production may only call Google's own Search Console addresses.")
        return self

    @property
    def gsc_configured(self) -> bool:
        return bool(
            self.gsc_client_id and self.gsc_client_secret and self.gsc_redirect_uri and self.token_keys
        )


@lru_cache
def get_search_settings() -> SearchSettings:
    return SearchSettings()
