"""Decides how a page's bytes become text, in the order browsers use.

1. A byte-order mark at the start of the body.
2. The charset in the Content-Type header.
3. A charset declared in a <meta> tag near the start of the page.
4. UTF-8, when the bytes are valid UTF-8.
5. Windows-1252, the usual default for older pages that declare nothing.

Labels are mapped the way browsers map them (for example ISO-8859-1 is read as Windows-1252).
The result records which rule decided, so a report can show it, and whether any bytes could not
be decoded.
"""

import codecs
import re
from dataclasses import dataclass

PRESCAN_BYTES = 4096
_META_CHARSET = re.compile(rb"""<meta[^>]*?charset\s*=\s*["']?\s*([A-Za-z0-9_\-:.]+)""", re.IGNORECASE)
# Browser label rules that differ from Python's codec names.
_ALIASES = {
    "iso-8859-1": "cp1252",
    "iso8859-1": "cp1252",
    "latin1": "cp1252",
    "latin-1": "cp1252",
    "l1": "cp1252",
    "us-ascii": "cp1252",
    "ascii": "cp1252",
    "windows-1252": "cp1252",
    "shift_jis": "cp932",
    "shift-jis": "cp932",
    "sjis": "cp932",
    "x-sjis": "cp932",
    "gb2312": "gb18030",
    "gbk": "gb18030",
    "euc-kr": "cp949",
    "utf8": "utf-8",
    # A page that says it is UTF-16 in its own text cannot be; browsers read it as UTF-8.
    "utf-16": "utf-8",
    "utf-16le": "utf-8",
    "utf-16be": "utf-8",
}


@dataclass(frozen=True)
class Decoded:
    text: str
    encoding: str
    source: str  # bom, http, meta, utf8 or default
    had_errors: bool


def codec_for(label: str | None) -> str | None:
    """The Python codec for a charset label, or None when the label is unknown."""
    if not label:
        return None
    name = label.strip().strip("\"'").lower()
    name = _ALIASES.get(name, name)
    try:
        return codecs.lookup(name).name
    except LookupError:
        return None


def _decode(body: bytes, codec: str, source: str) -> Decoded:
    try:
        return Decoded(body.decode(codec), codec, source, had_errors=False)
    except UnicodeDecodeError:
        return Decoded(body.decode(codec, errors="replace"), codec, source, had_errors=True)


def decode_html(body: bytes, http_charset: str | None) -> Decoded:
    if body.startswith(codecs.BOM_UTF8):
        return _decode(body[len(codecs.BOM_UTF8) :], "utf-8", "bom")
    if body.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return _decode(body, "utf-16", "bom")
    codec = codec_for(http_charset)
    if codec:
        return _decode(body, codec, "http")
    match = _META_CHARSET.search(body[:PRESCAN_BYTES])
    codec = codec_for(match.group(1).decode("ascii", "ignore")) if match else None
    if codec:
        return _decode(body, codec, "meta")
    try:
        return Decoded(body.decode("utf-8"), "utf-8", "utf8", had_errors=False)
    except UnicodeDecodeError:
        return _decode(body, "cp1252", "default")
