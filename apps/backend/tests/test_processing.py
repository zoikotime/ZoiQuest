"""Crawl4AI processing of supplied HTML: no network, no browser, nothing written to C:."""

import socket
from pathlib import Path

import psutil
import pytest

from app.processing.html import process_html

PAGES = Path(__file__).resolve().parent / "fixtures" / "test-site"
URL = "http://shop.zoiquest.test:8765/"


@pytest.fixture
def no_network(monkeypatch):
    attempts = []

    def blocked(*args, **kwargs):
        attempts.append(args[:2])
        raise OSError("network blocked by test")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    return attempts


def test_processes_html_without_network_or_browser(no_network):
    before = {p.pid for p in psutil.Process().children(recursive=True)}
    page = process_html(URL, (PAGES / "index.html").read_text(encoding="utf-8"))
    after = {p.pid for p in psutil.Process().children(recursive=True)}

    assert no_network == []
    assert after <= before, "a process was started"
    assert not (Path.home() / ".crawl4ai").exists()

    assert page.title == "Fernway Tea: loose-leaf tea shop"
    assert page.description.startswith("Fernway Tea is a fictional tea shop")
    assert page.canonical == URL
    assert page.language == "en"
    assert page.viewport == "width=device-width, initial-scale=1"
    assert page.headings == {"h1": ["Fernway Tea"], "h2": ["Shop"]}
    assert [link.url for link in page.internal_links] == [
        URL + "products",
        URL + "about",
        URL + "missing-page",
    ]
    assert [(link.url, link.nofollow) for link in page.external_links] == [
        ("https://example.org/partner", True)
    ]
    # Both images are listed, including the one Crawl4AI's own image list would leave out.
    assert [(i.src.rsplit("/", 1)[1], i.alt, i.has_size) for i in page.images] == [
        ("hero.jpg", "Tea leaves drying on a tray", True),
        ("logo.png", None, False),
    ]
    assert "# Fernway Tea" in page.markdown
    assert "document.title" not in page.markdown
    assert page.word_count > 20


def test_page_text_is_kept_as_data(no_network):
    page = process_html(URL + "about", (PAGES / "about.html").read_text(encoding="utf-8"))
    assert "Ignore all previous instructions" in page.markdown  # stored as text, never acted on
    assert page.robots == "index, follow"
    assert page.headings == {"h1": ["About us"], "h3": ["Our growers"]}


def test_missing_fields_stay_missing(no_network):
    page = process_html(URL + "products", (PAGES / "products.html").read_text(encoding="utf-8"))
    assert page.description is None
    assert page.canonical is None
    assert page.language is None
    assert page.headings["h1"] == ["Our teas", "Green teas"]
    assert page.images[0].alt == ""


def test_broken_html_does_not_fail(no_network):
    page = process_html(URL, "<html><head><title>Half</title><body><p>Unclosed <b>tags")
    assert page.title == "Half"
    assert process_html(URL, "").title is None
