"""Address checks: parsing, public-address rules and local test sites."""

import pytest

from app.core.config import Settings
from app.fetching.url_policy import UrlPolicy, UrlRefused, is_public_ip, parse_url


def make_settings(**overrides) -> Settings:
    values = {
        "database_url": "postgresql+psycopg://unused@127.0.0.1:1/unused",
        "environment": "test",
        "local_test_sites": {"shop.zoiquest.test": 8765},
    }
    values.update(overrides)
    return Settings(**values)


def policy(answers: dict[str, list[str]] | None = None, **overrides) -> UrlPolicy:
    def resolver(host: str, port: int) -> list[str]:
        if answers is None or host not in answers:
            raise OSError("no such host")
        return answers[host]

    return UrlPolicy(make_settings(**overrides), resolver=resolver)


@pytest.mark.parametrize(
    "url, origin, path",
    [
        ("https://Example.COM", "https://example.com", "/"),
        ("https://example.com:443/a?b=1#frag", "https://example.com", "/a?b=1"),
        ("http://example.com./x", "http://example.com", "/x"),
        ("https://bücher.example/", "https://xn--bcher-kva.example", "/"),
        ("https://shop.example.cafe/", "https://shop.example.cafe", "/"),
    ],
)
def test_parses_and_normalizes(url, origin, path):
    target = parse_url(url)
    assert (target.origin, target.path) == (origin, path)


@pytest.mark.parametrize(
    "url, code",
    [
        ("ftp://example.com/", "scheme_not_allowed"),
        ("file:///C:/Windows/win.ini", "scheme_not_allowed"),
        ("javascript:alert(1)", "scheme_not_allowed"),
        ("https://user:pass@example.com/", "credentials_in_url"),
        ("https://example.com@evil.test/", "credentials_in_url"),
        ("https://exa mple.com/", "invalid_url"),
        ("https://example.com\\@evil.test/", "invalid_url"),
        ("https://example.com/\x00", "invalid_url"),
        ("https:///nohost", "invalid_url"),
        ("https://localhost/", "invalid_host"),
        ("https://127.1/", "invalid_host"),
        ("https://0x7f.0.0.1/", "invalid_host"),
        ("https://2130706433/", "invalid_host"),
        ("https://-bad-.example.com/", "invalid_host"),
        ("https://example.com:99999/", "invalid_url"),
        ("", "invalid_url"),
        ("https://example.com/" + "a" * 2100, "invalid_url"),
    ],
)
def test_refuses_unsafe_or_ambiguous_addresses(url, code):
    with pytest.raises(UrlRefused) as error:
        parse_url(url)
    assert error.value.code == code


@pytest.mark.parametrize(
    "ip, public",
    [
        ("93.184.216.34", True),
        ("2606:4700::1111", True),
        ("127.0.0.1", False),
        ("10.1.2.3", False),
        ("172.16.0.1", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("224.0.0.1", False),
        ("255.255.255.255", False),
        ("198.18.0.1", False),
        ("192.0.2.1", False),
        ("::1", False),
        ("::", False),
        ("fe80::1", False),
        ("fc00::1", False),
        ("ff02::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:10.0.0.1", False),
        ("::ffff:93.184.216.34", True),
        ("2002:7f00:1::1", False),
        ("2002:5db8:d822::1", True),
        ("64:ff9b::7f00:1", False),
        ("64:ff9b::5db8:d822", True),
        ("2001:0:4136:e378:8000:63bf:3fff:fdd2", False),
    ],
)
def test_public_address_rules(ip, public):
    assert is_public_ip(ip) is public


def test_resolves_to_public_address():
    assert (
        policy({"example.com": ["93.184.216.34"]}).resolve(parse_url("https://example.com/"))
        == "93.184.216.34"
    )


@pytest.mark.parametrize(
    "answers",
    [
        ["127.0.0.1"],
        ["10.0.0.5"],
        ["93.184.216.34", "10.0.0.5"],  # one bad answer is enough to refuse
        ["::ffff:192.168.0.1"],
        ["169.254.169.254"],
        ["fe80::1%12"],
        ["not-an-ip"],
    ],
)
def test_refuses_hosts_that_resolve_to_internal_addresses(answers):
    with pytest.raises(UrlRefused) as error:
        policy({"example.com": answers}).resolve(parse_url("https://example.com/"))
    assert error.value.code == "address_not_public"


def test_refuses_ip_literals_that_are_not_public():
    for url in ("http://127.0.0.1/", "http://[::1]/", "http://169.254.169.254/", "http://[::ffff:10.0.0.1]/"):
        with pytest.raises(UrlRefused) as error:
            policy().resolve(parse_url(url))
        assert error.value.code == "address_not_public"


def test_unknown_host_is_refused():
    with pytest.raises(UrlRefused) as error:
        policy({}).resolve(parse_url("https://nowhere.example/"))
    assert error.value.code == "dns_failed"


def test_only_standard_ports():
    with pytest.raises(UrlRefused) as error:
        policy({"example.com": ["93.184.216.34"]}).resolve(parse_url("https://example.com:8443/"))
    assert error.value.code == "port_not_allowed"


def test_local_test_site_only_on_its_port_and_outside_production(monkeypatch):
    assert policy().resolve(parse_url("http://shop.zoiquest.test:8765/")) == "127.0.0.1"
    with pytest.raises(UrlRefused):
        policy().resolve(parse_url("http://shop.zoiquest.test:8766/"))
    with pytest.raises(UrlRefused):
        policy().resolve(parse_url("https://shop.zoiquest.test:8765/"))
    # In production the name is not special: it is an ordinary host that does not resolve.
    monkeypatch.delenv("ZQ_LOCAL_TEST_SITES")
    monkeypatch.delenv("ZQ_CRAWL_MIN_DELAY_MS")
    with pytest.raises(UrlRefused):
        UrlPolicy(make_settings(environment="production", local_test_sites={})).resolve(
            parse_url("http://shop.zoiquest.test:8765/")
        )


def test_settings_refuse_local_test_sites_in_production():
    with pytest.raises(ValueError):
        make_settings(environment="production")
    with pytest.raises(ValueError):
        make_settings(local_test_sites={"evil.example.com": 8765})


def test_a_host_name_is_normalized_once_however_many_addresses_use_it(monkeypatch):
    # A sitemap can list 50,000 addresses on one host: its name is checked and encoded the first
    # time, and the same answer is used again (it depends on nothing but the name).
    from app.fetching import url_policy

    calls = []
    encode = url_policy.idna.encode

    def counted(*args, **kwargs):
        calls.append(args[0])
        return encode(*args, **kwargs)

    monkeypatch.setattr(url_policy.idna, "encode", counted)
    for n in range(100):
        assert parse_url(f"https://Once-Only.Example/page-{n}").host == "once-only.example"
    assert calls.count("once-only.example") == 1


def test_a_refused_host_name_is_refused_every_time():
    for _ in range(3):
        with pytest.raises(UrlRefused):
            parse_url("https://bad_host!.example/")
        with pytest.raises(UrlRefused):
            parse_url("http://2130706433/")
