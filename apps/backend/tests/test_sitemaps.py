"""Sitemap reading, including hostile files."""

import gzip

from app.crawling import sitemaps

NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
LIMIT = 1_000_000


def urlset(*locs: str) -> bytes:
    return f"<urlset {NS}>{''.join(f'<url><loc> {u} </loc></url>' for u in locs)}</urlset>".encode()


def test_urlset_and_index():
    result = sitemaps.read(urlset("https://a.example/", "https://a.example/b"), "application/xml", LIMIT)
    assert (result.kind, result.locations) == ("urlset", ["https://a.example/", "https://a.example/b"])
    index = f"<sitemapindex {NS}><sitemap><loc>https://a.example/s1.xml</loc></sitemap></sitemapindex>"
    result = sitemaps.read(index.encode(), "text/xml", LIMIT)
    assert (result.kind, result.locations) == ("index", ["https://a.example/s1.xml"])


def test_gzip_and_its_size_limit():
    body = gzip.compress(urlset("https://a.example/x"))
    assert sitemaps.read(body, "application/x-gzip", LIMIT).locations == ["https://a.example/x"]
    bomb = gzip.compress(b"<urlset>" + b" " * 5_000_000 + b"</urlset>")
    result = sitemaps.read(bomb, "application/x-gzip", LIMIT)
    assert result.kind == "invalid" and "size limit" in result.problem
    assert sitemaps.read(b"\x1f\x8bnot gzip", None, LIMIT).kind == "invalid"


def test_invalid_files():
    assert sitemaps.read(b"<urlset><url>", "application/xml", LIMIT).kind == "invalid"
    assert "not a sitemap" in sitemaps.read(b"<html><body/></html>", "application/xml", LIMIT).problem
    assert sitemaps.read(b"", "application/xml", LIMIT).kind == "invalid"


def test_external_entities_are_never_resolved():
    xxe = (
        b'<?xml version="1.0"?><!DOCTYPE urlset [<!ENTITY xxe SYSTEM "file:///C:/Windows/win.ini">]>'
        b"<urlset " + NS.encode() + b"><url><loc>https://a.example/&xxe;</loc></url></urlset>"
    )
    result = sitemaps.read(xxe, "application/xml", LIMIT)
    assert all("fonts" not in loc and "[" not in loc for loc in result.locations)


def test_entity_expansion_is_not_performed():
    laughs = (
        b'<?xml version="1.0"?><!DOCTYPE urlset [<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]>'
        b"<urlset " + NS.encode() + b"><url><loc>https://a.example/&c;</loc></url></urlset>"
    )
    result = sitemaps.read(laughs, "application/xml", LIMIT)
    assert all(len(loc) < 100 for loc in result.locations)


def test_plain_text_sitemap_and_entry_limit():
    text = b"https://a.example/1\nnot a url\nhttps://a.example/2\n"
    assert sitemaps.read(text, "text/plain", LIMIT).locations == [
        "https://a.example/1",
        "https://a.example/2",
    ]
    many = urlset(*(f"https://a.example/{i}" for i in range(sitemaps.MAX_LOCS + 5)))
    result = sitemaps.read(many, "application/xml", 10_000_000)
    assert len(result.locations) == sitemaps.MAX_LOCS and result.truncated
