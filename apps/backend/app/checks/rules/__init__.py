"""Every rule module, imported so its rules are registered in app.checks.engine.RULES.

A new group of rules is a new module here; the engine does not change."""

from app.checks.rules import (
    canonical,
    content,
    headings,
    http,
    images,
    indexing,
    international,
    links,
    metadata,
    page,
    redirects,
    resources,
    sitemap_entries,
    sitemaps,
    structured_data,
)

__all__ = [
    "canonical",
    "content",
    "headings",
    "http",
    "images",
    "indexing",
    "international",
    "links",
    "metadata",
    "page",
    "redirects",
    "resources",
    "sitemap_entries",
    "sitemaps",
    "structured_data",
]
