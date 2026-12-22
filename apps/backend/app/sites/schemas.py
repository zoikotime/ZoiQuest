"""Request and response shapes for sites. JSON field names are camelCase, as in the console."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.fetching.fetcher import FetchResult
from app.models import Site
from app.processing.html import ProcessedPage
from app.sites.service import META_NAME, WELL_KNOWN_PATH, IssuedChallenge, effective_status

MARKDOWN_PREVIEW_CHARS = 20_000


class Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RegisterSite(Schema):
    url: str = Field(
        min_length=1, max_length=2048, description="The site's address, for example https://www.example.com"
    )


class VerifySite(Schema):
    method: Literal["well_known_file", "meta_tag"]


class PreviewRequest(Schema):
    url: str | None = Field(
        default=None, max_length=2048, description="A path such as /about, or a full address"
    )


class SiteOut(Schema):
    id: uuid.UUID
    # owned: ownership proven (My Website Audit); public: analysed without any claim to own it.
    mode: str
    public_purpose: str | None
    origin: str
    host: str
    status: str
    data_class: str
    host_allowlist: list[str]
    path_allowlist: list[str]
    path_denylist: list[str]
    proof_method: str | None
    verified_at: datetime | None
    proof_expires_at: datetime | None
    source_grant_id: uuid.UUID | None
    created_at: datetime

    @classmethod
    def of(cls, site: Site) -> "SiteOut":
        return cls(
            id=site.id,
            mode=site.mode,
            public_purpose=site.public_purpose,
            origin=site.origin,
            host=site.host,
            status=effective_status(site),
            data_class=site.data_class,
            host_allowlist=site.host_allowlist,
            path_allowlist=site.path_allowlist,
            path_denylist=site.path_denylist,
            proof_method=site.proof_method,
            verified_at=site.verified_at,
            proof_expires_at=site.proof_expires_at,
            source_grant_id=site.source_grant_id,
            created_at=site.created_at,
        )


class ChallengeOut(Schema):
    """Shown once. ZoiQuest keeps only a digest of the token, so it cannot be shown again."""

    token: str
    expires_at: datetime
    well_known_url: str
    meta_tag: str

    @classmethod
    def of(cls, site: Site, issued: IssuedChallenge) -> "ChallengeOut":
        return cls(
            token=issued.token,
            expires_at=issued.expires_at,
            well_known_url=site.origin + WELL_KNOWN_PATH,
            meta_tag=f'<meta name="{META_NAME}" content="{issued.token}">',
        )


class RegisteredSite(Schema):
    site: SiteOut
    challenge: ChallengeOut


class HopOut(Schema):
    url: str
    status: int | None


class FetchOut(Schema):
    requested_url: str
    final_url: str
    outcome: str
    message: str
    status_code: int | None
    redirects: list[HopOut]
    content_type: str | None
    bytes: int
    elapsed_ms: int
    headers: dict[str, str]

    @classmethod
    def of(cls, f: FetchResult) -> "FetchOut":
        return cls(
            requested_url=f.requested_url,
            final_url=f.final_url,
            outcome=f.outcome,
            message=f.message,
            status_code=f.status_code,
            redirects=[HopOut(url=h.url, status=h.status) for h in f.hops],
            content_type=f.content_type,
            bytes=f.body_bytes,
            elapsed_ms=f.elapsed_ms,
            headers=f.headers,
        )


class LinkOut(Schema):
    url: str
    text: str
    nofollow: bool
    kind: str
    rel: list[str]
    element: str


class ImageOut(Schema):
    src: str
    alt: str | None
    has_size: bool
    srcset: bool
    loading: str | None


class HreflangOut(Schema):
    lang: str
    url: str


class MetaRefreshOut(Schema):
    raw: str
    delay: float | None
    url: str | None


class JsonLdOut(Schema):
    blocks: int
    invalid: int  # not valid JSON (an empty block is one)
    types: list[str]
    oversized: int = 0  # too large to read: neither valid nor invalid


class JavaScriptOut(Schema):
    """An estimate: ZoiQuest does not run scripts, so it can only say whether content seems to need them."""

    dependence: str
    reasons: list[str]
    scripts: int
    text_words: int


class PageOut(Schema):
    url: str
    title: str | None
    description: str | None
    canonical: str | None
    robots: str | None
    language: str | None
    viewport: str | None
    headings: dict[str, list[str]]
    internal_links: list[LinkOut]
    external_links: list[LinkOut]
    site_variant_links: list[LinkOut]
    images: list[ImageOut]
    word_count: int
    markdown: str
    markdown_truncated: bool
    processed_by: str
    extraction: str
    markdown_status: str
    extractor_version: str
    problems: list[str]
    notes: list[str]
    robots_meta: dict[str, list[str]]
    hreflang: list[HreflangOut]
    meta_refresh: MetaRefreshOut | None
    social: dict[str, str]
    json_ld: JsonLdOut
    javascript: JavaScriptOut
    title_count: int
    description_count: int
    canonicals: list[str]
    base_url: str | None
    encoding: str | None
    encoding_source: str | None

    @classmethod
    def of(cls, p: ProcessedPage) -> "PageOut":
        return cls(
            url=p.url,
            title=p.title,
            description=p.description,
            canonical=p.canonical,
            robots=p.robots,
            language=p.language,
            viewport=p.viewport,
            headings=p.headings,
            internal_links=[LinkOut(**vars(link)) for link in p.internal_links],
            external_links=[LinkOut(**vars(link)) for link in p.external_links],
            site_variant_links=[LinkOut(**vars(link)) for link in p.site_variant_links],
            images=[ImageOut(**vars(i)) for i in p.images],
            word_count=p.word_count,
            markdown=p.markdown[:MARKDOWN_PREVIEW_CHARS],
            markdown_truncated=len(p.markdown) > MARKDOWN_PREVIEW_CHARS,
            processed_by=p.processed_by,
            extraction=p.extraction,
            markdown_status=p.markdown_status,
            extractor_version=p.extractor_version,
            problems=p.problems,
            notes=p.notes,
            robots_meta=p.robots_meta,
            hreflang=[HreflangOut(**vars(h)) for h in p.hreflang],
            meta_refresh=MetaRefreshOut(**vars(p.meta_refresh)) if p.meta_refresh else None,
            social=p.social,
            json_ld=JsonLdOut(**vars(p.json_ld)),
            javascript=JavaScriptOut(**vars(p.javascript)),
            title_count=p.title_count,
            description_count=p.description_count,
            canonicals=p.canonicals,
            base_url=p.base_url,
            encoding=p.encoding,
            encoding_source=p.encoding_source,
        )


class PreviewOut(Schema):
    """One page, fetched and processed now. Not stored: storage of pages comes with crawls."""

    stored: bool = False
    fetch: FetchOut
    page: PageOut | None
