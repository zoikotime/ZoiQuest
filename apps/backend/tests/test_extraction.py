"""Page decoding and extraction accuracy: encodings, empty versus missing, <base>, repeated tags,
link kinds and extraction failures. No network: pages are given as bytes or text."""

from html import escape
from pathlib import Path

import pytest

from app.processing import html as html_module
from app.processing.encoding import codec_for, decode_html
from app.processing.html import EXTRACTOR_VERSION, link_kind, process_html, process_page, robots_directives

URL = "http://shop.zoiquest.test/page"


# Encodings


def test_byte_order_mark_decides_first():
    decoded = decode_html(b"\xef\xbb\xbf<title>Na\xc3\xafve</title>", "iso-8859-1")
    assert (decoded.text, decoded.source) == ("<title>Naïve</title>", "bom")


def test_http_charset_beats_meta():
    body = "<meta charset='iso-8859-1'><title>Über</title>".encode()
    decoded = decode_html(body, "utf-8")
    assert decoded.source == "http" and "Über" in decoded.text


def test_meta_charset_used_when_header_has_none():
    body = "<meta charset='windows-1252'><title>Café – crème</title>".encode("cp1252")
    decoded = decode_html(body, None)
    assert decoded.source == "meta" and "Café – crème" in decoded.text and not decoded.had_errors


def test_http_equiv_meta_is_read():
    body = '<meta http-equiv="Content-Type" content="text/html; charset=Shift_JIS"><p>日本</p>'.encode(
        "cp932"
    )
    decoded = decode_html(body, None)
    assert decoded.encoding == "cp932" and "日本" in decoded.text


def test_undeclared_bytes_use_utf8_then_windows_1252():
    assert decode_html("Señor".encode(), None).source == "utf8"
    legacy = decode_html("Señor".encode("cp1252"), None)
    assert (legacy.source, legacy.text) == ("default", "Señor")


def test_labels_follow_browser_rules():
    assert codec_for("ISO-8859-1") == "cp1252"
    assert codec_for("utf-16") == "utf-8"  # a page cannot declare UTF-16 in its own text
    assert codec_for("no-such-charset") is None
    # An unknown header label falls through to the next rule.
    assert decode_html("<meta charset='windows-1252'>é".encode("cp1252"), "bogus").source == "meta"


def test_process_page_records_encoding_and_decodes_title():
    page = process_page(URL, "<meta charset='windows-1252'><title>Café</title>".encode("cp1252"), None)
    assert (page.title, page.encoding, page.encoding_source) == ("Café", "cp1252", "meta")


# Empty versus missing


def test_empty_title_and_description_are_empty_not_missing():
    page = process_html(
        URL, "<html><head><title></title><meta name='description' content=''></head><body>x</body></html>"
    )
    assert page.title == "" and page.title_count == 1
    assert page.description == "" and page.description_count == 1


def test_absent_title_and_description_are_missing():
    page = process_html(URL, "<html><head></head><body>x</body></html>")
    assert page.title is None and page.title_count == 0
    assert page.description is None and page.description_count == 0


def test_meta_without_content_counts_as_present_and_empty():
    page = process_html(URL, "<html><head><meta name='description'></head><body>x</body></html>")
    assert page.description == "" and page.description_count == 1


# Extraction failures


def test_unparseable_html_is_a_failure_not_missing_metadata():
    page = process_html(URL, "<!-- only a comment -->")
    assert page.extraction == "failed" and page.problems
    assert page.title is None and page.title_count == 0  # not reported: the caller sees "failed"


def test_markdown_failure_keeps_the_facts(monkeypatch):
    def broken():
        raise RuntimeError("Crawl4AI failed")

    monkeypatch.setattr(html_module, "_crawl4ai", broken)
    page = process_html(URL, "<html><head><title>Kept</title></head><body><a href='/a'>a</a></body></html>")
    assert page.extraction == "partial" and page.title == "Kept" and len(page.internal_links) == 1
    assert page.markdown == "" and "Markdown" in page.problems[0]


# <base href> and repeated tags


def test_base_href_resolves_links_images_and_canonical():
    page = process_html(
        URL,
        "<html><head><base href='/products/'><link rel='canonical' href='sencha'></head>"
        "<body><a href='sencha'>s</a><img src='leaf.jpg' alt=''></body></html>",
    )
    assert page.base_url == "http://shop.zoiquest.test/products/"
    assert page.internal_links[0].url == "http://shop.zoiquest.test/products/sencha"
    assert page.images[0].src == "http://shop.zoiquest.test/products/leaf.jpg"
    assert page.canonical == "http://shop.zoiquest.test/products/sencha"


def test_non_web_base_is_ignored():
    page = process_html(
        URL, "<html><head><base href='javascript:alert(1)'></head><body><a href='x'>x</a></body></html>"
    )
    assert page.base_url is None and page.internal_links[0].url == "http://shop.zoiquest.test/x"


def test_repeated_head_tags_are_counted_and_svg_titles_ignored():
    page = process_html(
        URL,
        "<html><head><title>One</title><title>Two</title><meta name='description' content='a'>"
        "<meta name='description' content='b'><link rel='canonical' href='/a'>"
        "<link rel='canonical' href='/b'>"
        "</head><body><svg><title>Icon</title></svg></body></html>",
    )
    assert (page.title, page.title_count) == ("One", 2)
    assert (page.description, page.description_count) == ("a", 2)
    assert page.canonicals == ["http://shop.zoiquest.test/a", "http://shop.zoiquest.test/b"]


def test_svg_title_alone_is_not_a_page_title():
    page = process_html(URL, "<html><head></head><body><svg><title>Icon</title></svg></body></html>")
    assert page.title is None and page.title_count == 0


# Link kinds


@pytest.mark.parametrize(
    ("link", "kind"),
    [
        ("https://shop.example/a", "internal"),
        ("https://shop.example:443/a", "internal"),
        ("http://shop.example/a", "site_variant"),
        ("https://www.shop.example/a", "site_variant"),
        ("http://www.shop.example/a", "site_variant"),
        ("https://blog.shop.example/a", "external"),
        ("https://shop.example:8443/a", "external"),
        ("https://example.org/", "external"),
    ],
)
def test_link_kinds(link, kind):
    assert link_kind("https://shop.example/page", link) == kind


def test_unreadable_link_port_raises_for_the_link_only():
    with pytest.raises(ValueError):
        link_kind("https://shop.example/page", "https://shop.example:99999/a")


@pytest.mark.parametrize(
    ("bad", "note"),
    [
        (1, "1 link has an address that cannot be read and was skipped."),
        (2, "2 links have addresses that cannot be read and were skipped."),
    ],
)
def test_unreadable_links_are_skipped_without_failing_the_page(bad, note):
    links = "".join(f"<a href='https://shop.example:9999{i}/x'>bad</a>" for i in range(bad))
    page = process_html("https://shop.example/", f"<body><p>Hello</p>{links}<a href='/ok'>ok</a></body>")
    assert page.extraction == "ok" and page.problems == []
    assert note in page.notes
    assert [link.url for link in page.internal_links] == ["https://shop.example/ok"]
    assert page.external_links == []


def test_site_variant_links_are_kept_apart():
    page = process_html(
        "https://shop.example/",
        "<body><a href='http://shop.example/x'>a</a><a href='https://www.shop.example/y'>b</a>"
        "<a href='/z'>c</a><a href='https://other.example/'>d</a></body>",
    )
    assert [link.url for link in page.site_variant_links] == [
        "http://shop.example/x",
        "https://www.shop.example/y",
    ]
    assert [link.kind for link in page.internal_links] == ["internal"]
    assert [link.kind for link in page.external_links] == ["external"]


# Page signals (extractor version 2)

FIXTURE = (Path(__file__).parent / "fixtures" / "signals-full.html").read_text(encoding="utf-8")
SIGNALS_URL = "https://shop.example/signals/full"


@pytest.fixture(scope="module")
def signals():
    return process_html(SIGNALS_URL, FIXTURE)


def test_extractor_version_and_markdown_status(signals):
    assert signals.extractor_version == EXTRACTOR_VERSION == "4"
    assert (signals.extraction, signals.markdown_status) == ("ok", "generated")


def test_hreflang_alternates(signals):
    assert [(h.lang, h.url) for h in signals.hreflang] == [
        ("en-GB", "https://shop.example/en-gb/signals/full"),
        ("x-default", "https://shop.example/signals/full"),
    ]


@pytest.mark.parametrize(
    ("content", "delay", "url"),
    [
        ("30; URL='/signals/target'", 30.0, "https://shop.example/signals/target"),
        ("0;url=https://other.example/", 0.0, "https://other.example/"),
        ("5", 5.0, None),
        ("url=/x", None, "https://shop.example/x"),
        ('2, URL="/y"', 2.0, "https://shop.example/y"),
    ],
)
def test_meta_refresh_forms(content, delay, url):
    attribute = escape(content, quote=True)
    page = process_html(
        SIGNALS_URL,
        f"<html><head><meta http-equiv='Refresh' content=\"{attribute}\"></head><body>x</body></html>",
    )
    assert (page.meta_refresh.delay, page.meta_refresh.url) == (delay, url)


def test_no_meta_refresh_is_none():
    assert process_html(SIGNALS_URL, "<html><body>x</body></html>").meta_refresh is None


def test_social_tags(signals):
    assert signals.social == {
        "og:title": "Fernway Teas",
        "og:image": "/img/og.jpg",
        "og:type": "website",
        "twitter:card": "summary_large_image",
    }


def test_json_ld_types_from_graph_lists_and_nesting(signals):
    assert signals.json_ld.blocks == 2 and signals.json_ld.invalid == 1
    assert signals.json_ld.types == ["Organization", "Product", "Thing", "Offer"]


def test_json_ld_limits_and_bad_input():
    deep = "[" * 5000 + "]" * 5000
    page = process_html(
        SIGNALS_URL,
        f"<html><head><script type='application/ld+json'>{deep}</script>"
        "<script type='application/ld+json'></script></head><body>x</body></html>",
    )
    assert page.json_ld.blocks == 2 and page.json_ld.invalid == 2 and page.json_ld.types == []


def test_srcset_picture_and_loading(signals):
    images = {i.src.rsplit("/", 1)[1]: i for i in signals.images}
    assert images["a.jpg"].srcset and images["a.jpg"].loading == "lazy"
    assert images["b.jpg"].srcset and images["b.jpg"].loading is None  # sizes offered by <picture>
    assert not images["c.jpg"].srcset and images["c.jpg"].alt is None


def test_area_links_and_rel_values(signals):
    internal = {link.url.rsplit("/", 1)[1]: link for link in signals.internal_links}
    assert internal["area-target"].element == "area" and internal["area-target"].text == "Area link"
    assert internal["target"].rel == ["nofollow", "ugc"] and internal["target"].nofollow
    partner = signals.external_links[0]
    assert (partner.rel, partner.nofollow) == (["sponsored"], False)


def test_robots_meta_by_crawler(signals):
    assert signals.robots_meta == {"robots": ["index, follow, max-snippet:50"], "googlebot": ["noarchive"]}
    assert signals.robots == "index, follow, max-snippet:50"


@pytest.mark.parametrize(
    ("head", "header", "expected"),
    [
        ("<meta name='robots' content='noindex, nofollow'>", None, {"noindex", "nofollow"}),
        ("<meta name='robots' content='none'>", None, {"none", "noindex", "nofollow"}),
        ("<meta name='ZoiQuestBot' content='nofollow'>", None, {"nofollow"}),
        ("<meta name='googlebot' content='nofollow'>", None, set()),
        ("", "noindex, nofollow", {"noindex", "nofollow"}),
        ("", "zoiquestbot: nofollow", {"nofollow"}),
        ("", "googlebot: noindex, nofollow", set()),
        ("", "googlebot: nofollow\nnoarchive", {"noarchive"}),  # two header lines
        ("", "googlebot: noindex, zoiquestbot: nofollow", {"nofollow"}),
        ("", "max-snippet: 20, noarchive", {"max-snippet: 20", "noarchive"}),
    ],
)
def test_robots_directives_for_zoiquestbot(head, header, expected):
    page = process_html(SIGNALS_URL, f"<html><head>{head}</head><body>x</body></html>")
    assert robots_directives(page, header) == expected


def test_javascript_shell_is_likely():
    page = process_html(
        SIGNALS_URL,
        "<html><head><script src='/a.js'></script></head><body><div id='root'></div>"
        "<noscript>Please enable JavaScript.</noscript></body></html>",
    )
    assert page.javascript.dependence == "likely" and len(page.javascript.reasons) == 2
    assert (page.javascript.scripts, page.javascript.text_words) == (1, 0)


@pytest.mark.parametrize("element_id", ["root", "app", "__next", "__nuxt", "___gatsby", "svelte", "main-app"])
def test_each_empty_app_root_is_reported(element_id):
    page = process_html(SIGNALS_URL, f"<html><body><div id='{element_id}'></div></body></html>")
    assert page.javascript.dependence == "likely"
    assert page.javascript.reasons == [
        f"An empty application root (id='{element_id}') waits for scripts to fill it."
    ]


def test_app_root_with_content_or_media_is_not_reported():
    page = process_html(
        SIGNALS_URL,
        "<html><body><div id='root'><img src='/a.png' alt=''></div><div id='app'>Hi</div>"
        "<div id='other'></div></body></html>",
    )
    assert page.javascript.dependence == "unlikely" and page.javascript.reasons == []


def test_few_words_with_scripts_is_only_possible():
    page = process_html(
        SIGNALS_URL, "<html><head><script>var a=1;</script></head><body><p>Short.</p></body></html>"
    )
    assert page.javascript.dependence == "possible" and page.javascript.reasons == [
        "Only 1 word of text, and 1 script."
    ]


def test_server_rendered_page_with_scripts_is_unlikely():
    words = " ".join(f"w{i}" for i in range(80))
    page = process_html(
        SIGNALS_URL,
        f"<html><head><script src='/a.js'></script></head>"
        f"<body><div id='__next'><p>{words}</p></div></body></html>",
    )
    assert page.javascript.dependence == "unlikely" and page.javascript.reasons == []


def test_short_static_page_is_unlikely():
    page = process_html(SIGNALS_URL, "<html><body><p>Contact us.</p></body></html>")
    assert page.javascript.dependence == "unlikely"


def test_json_ld_is_not_counted_as_a_script():
    page = process_html(SIGNALS_URL, FIXTURE)
    assert page.javascript.scripts == 0


def test_large_pages_skip_markdown_but_keep_facts():
    body = ("<html><head><title>Big</title></head><body>" + "<p>word </p>" * 2000 + "</body></html>").encode()
    page = process_page(SIGNALS_URL, body, "utf-8", markdown_max_bytes=10_000)
    assert page.markdown_status == "skipped_large" and page.markdown == ""
    assert page.extraction == "ok" and page.title == "Big" and page.word_count == 2000
    assert "over the 10,000-byte setting" in page.notes[0] and page.problems == []
    small = process_page(SIGNALS_URL, body, "utf-8", markdown_max_bytes=len(body))
    assert small.markdown_status == "generated" and small.markdown


def test_markdown_threshold_counts_bytes_not_characters():
    body = ("<html><body>" + "é" * 6000 + "</body></html>").encode()  # 2 bytes per character
    assert (
        process_page(SIGNALS_URL, body, "utf-8", markdown_max_bytes=10_000).markdown_status == "skipped_large"
    )


def test_failed_and_empty_pages_have_no_markdown_attempt():
    assert process_html(SIGNALS_URL, "<!-- only a comment -->").markdown_status == "not_attempted"
    assert process_html(SIGNALS_URL, "   ").markdown_status == "not_attempted"


# Version 4: links named by their images, and microdata and RDFa


def test_a_link_whose_only_content_is_an_image_is_named_by_its_alt_text():
    page = process_html(
        URL,
        "<html><body><a href='/'><img src='/logo.png' alt='Tea House'></a>"
        "<a href='/two'><img src='/a.png' alt=' Two '><img src='/b.png' alt='rooms'></a>"
        "<a href='/blank'><img src='/c.png' alt=''></a><a href='/text'>Text <img src='/d.png' alt='x'></a>"
        "</body></html>",
    )
    texts = {link.url.rsplit("/", 1)[1]: link.text for link in page.internal_links}
    assert texts == {"": "Tea House", "two": "Two rooms", "blank": "", "text": "Text"}


def test_microdata_and_rdfa_items_are_counted_with_their_types():
    page = process_html(
        URL,
        "<html><head><meta property='og:title' content='Not RDFa structured data'></head><body>"
        "<div itemscope itemtype='https://schema.org/Product'><span itemprop='name'>Tea</span>"
        "<div itemprop='offers' itemscope itemtype='https://schema.org/Offer'></div></div>"
        "<div vocab='https://schema.org/' typeof='Organization'><span property='name'>Shop</span>"
        "<div property='address' typeof='PostalAddress'></div></div>"
        "</body></html>",
    )
    assert page.structured_data == {"microdata": 1, "rdfa": 1, "types": ["Product", "Organization"]}
    plain = process_html(URL, "<html><head><meta property='og:type' content='website'></head></html>")
    assert plain.structured_data == {"microdata": 0, "rdfa": 0, "types": []}
