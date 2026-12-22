"""Safe fetching against the local test website: redirects, limits and refusals."""

import pytest

from app.fetching.fetcher import SafeFetcher
from app.fetching.url_policy import Target


def anywhere(target: Target) -> str | None:
    return None


def only(origin: str):
    return lambda target: None if target.origin == origin else "The address is outside the verified site."


@pytest.fixture
def fetcher(settings) -> SafeFetcher:
    return SafeFetcher(settings)


def test_fetches_a_page(fetcher, shop, shop_origin):
    result = fetcher.fetch(shop_origin + "/", only(shop_origin))
    assert result.ok, result.message
    assert result.status_code == 200
    assert result.content_type == "text/html"
    assert "Fernway Tea" in result.text()
    assert [h.status for h in result.hops] == [200]
    seen = shop.state.headers_seen[-1]
    assert seen["user-agent"].startswith("ZoiQuestBot/")
    assert seen["host"] == shop_origin.removeprefix("http://")
    assert "cookie" not in seen and "authorization" not in seen


def test_follows_and_checks_each_redirect(fetcher, shop_origin):
    result = fetcher.fetch(shop_origin + "/redirect-chain/3", only(shop_origin))
    assert result.ok
    assert result.final_url == shop_origin + "/about"
    assert [h.status for h in result.hops] == [302, 302, 302, 200]


def test_redirect_limit(fetcher, shop_origin):
    result = fetcher.fetch(shop_origin + "/redirect-chain/9", only(shop_origin))
    assert result.outcome == "redirect_limit"
    assert result.body is None


def test_no_redirects_when_asked(fetcher, shop_origin):
    assert (
        fetcher.fetch(shop_origin + "/redirect-once", only(shop_origin), max_redirects=0).outcome
        == "redirect_limit"
    )


def test_redirect_loop(fetcher, shop_origin):
    assert fetcher.fetch(shop_origin + "/loop-a", only(shop_origin)).outcome == "redirect_loop"


def test_redirect_to_another_site_is_stopped_before_connecting(fetcher, shop_origin):
    from tests.conftest import OTHER

    result = fetcher.fetch(shop_origin + "/to-other-site", only(shop_origin))
    assert result.outcome == "out_of_scope"
    assert OTHER.state.requests == []


@pytest.mark.parametrize("path", ["/to-loopback-ip", "/to-metadata", "/to-file"])
def test_redirects_to_internal_addresses_are_refused(fetcher, shop_origin, path):
    result = fetcher.fetch(shop_origin + path, anywhere)
    assert result.outcome == "refused"
    assert len(result.hops) == 1


def test_size_limit(fetcher, shop_origin):
    assert fetcher.fetch(shop_origin + "/huge", anywhere).outcome == "too_large"


def test_size_limit_counts_decompressed_bytes(fetcher, shop_origin):
    assert fetcher.fetch(shop_origin + "/gzip-bomb", anywhere).outcome == "too_large"


def test_timeout(fetcher, shop_origin):
    result = fetcher.fetch(shop_origin + "/slow", anywhere)
    assert result.outcome == "timeout"
    assert result.elapsed_ms < 4_500


def test_wrong_content_type(fetcher, shop_origin):
    result = fetcher.fetch(shop_origin + "/image.png", anywhere)
    assert result.outcome == "wrong_content_type"
    assert result.body is None


def test_http_errors_are_reported(fetcher, shop_origin):
    result = fetcher.fetch(shop_origin + "/error", anywhere)
    assert (result.outcome, result.status_code) == ("http_error", 500)
    assert fetcher.fetch(shop_origin + "/nothing-here", anywhere).status_code == 404


def test_cookies_are_never_sent_back(fetcher, shop, shop_origin):
    result = fetcher.fetch(shop_origin + "/set-cookie", anywhere)
    assert result.ok
    assert "cookie" not in shop.state.headers_seen[-1]


def test_unknown_or_unlisted_hosts_are_refused(fetcher):
    result = fetcher.fetch("http://unlisted.zoiquest.test:80/", anywhere)
    assert result.outcome == "refused"
    assert result.hops == []
