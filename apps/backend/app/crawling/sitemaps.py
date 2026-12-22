"""Reading sitemap files: XML url sets, sitemap indexes, gzip files and plain-text lists.

The XML parser never resolves entities, never loads a DTD and never uses the network, so a
sitemap cannot read local files or expand into huge text. Gzip files are expanded only up to
the size limit, and each file is limited to 50,000 addresses, as in the sitemap protocol.
"""

import zlib
from dataclasses import dataclass, field

from lxml import etree

MAX_LOCS = 50_000
SITEMAP_TYPES = (
    "application/xml",
    "text/xml",
    "application/rss+xml",
    "text/plain",
    "application/gzip",
    "application/x-gzip",
    "application/octet-stream",
)


@dataclass
class SitemapFile:
    kind: str  # "urlset", "index", "text" or "invalid"
    locations: list[str] = field(default_factory=list)
    problem: str | None = None
    truncated: bool = False


def _gunzip(body: bytes, limit: int) -> bytes | None:
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        data = inflater.decompress(body, limit + 1)
    except zlib.error:
        return None
    return data if len(data) <= limit else b""


def read(body: bytes, content_type: str | None, max_bytes: int) -> SitemapFile:
    if body[:2] == b"\x1f\x8b":
        expanded = _gunzip(body, max_bytes)
        if expanded is None:
            return SitemapFile("invalid", problem="The gzip file is damaged.")
        if expanded == b"":
            return SitemapFile("invalid", problem="The sitemap is larger than the size limit once expanded.")
        body = expanded

    stripped = body.lstrip()
    if content_type == "text/plain" and not stripped.startswith(b"<"):
        lines = [line.strip() for line in body.decode("utf-8", errors="replace").splitlines()]
        locs = [line for line in lines if line.startswith(("http://", "https://"))]
        return SitemapFile("text", locs[:MAX_LOCS], truncated=len(locs) > MAX_LOCS)

    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=False
    )
    try:
        root = etree.fromstring(body, parser=parser)
    except etree.XMLSyntaxError:
        return SitemapFile("invalid", problem="The file is not valid XML.")
    if root is None:
        return SitemapFile("invalid", problem="The file is empty.")

    name = etree.QName(root).localname
    child = {"urlset": "url", "sitemapindex": "sitemap"}.get(name)
    if child is None:
        return SitemapFile("invalid", problem=f"The file is XML but not a sitemap (<{name}>).")
    locs: list[str] = []
    truncated = False
    for entry in root:
        if not isinstance(entry.tag, str) or etree.QName(entry).localname != child:
            continue
        for item in entry:
            if isinstance(item.tag, str) and etree.QName(item).localname == "loc" and item.text:
                if len(locs) >= MAX_LOCS:
                    truncated = True
                    break
                locs.append(item.text.strip())
        if truncated:
            break
    return SitemapFile("urlset" if name == "urlset" else "index", locs, truncated=truncated)
