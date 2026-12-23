"""One-step analysis: an address in, a running public crawl out, then a report. The address is
resolved politely (robots.txt first, then where the home page leads) through the safe fetcher; an
address that is unsafe, unconfirmed, refused by robots.txt or not allowed for public analysis
starts nothing. Real third-party sites stay off unless the development setting allows them, which
production refuses."""

import os

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import Settings
from app.models import Crawl, Organization, Site
from app.worker import run_once
from tests.conftest import OTHER
from tests.support.factories import make_identity
from tests.test_crawls import ADMIN, OUTSIDER, client, make_runner, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}
MEMBER = "member@zoiquest.test"


def analyze(client, org, url, user=ADMIN, **extra):
    body = {"url": url, "confirmLawfulPurpose": True, **extra}
    return client.post(f"/v1/orgs/{org.id}/analyses", json=body, headers={"X-ZoiQuest-Test-User": user})


def crawls(db) -> int:
    return db.scalar(select(func.count()).select_from(Crawl))


def test_an_address_starts_a_public_crawl_that_ends_in_a_report(
    client, setup, settings, db, shop, shop_origin
):
    shop.state.home_mode = "analysis"
    shop.state.sitemap_mode = "missing"
    org, owned = setup
    started = analyze(client, org, shop_origin + "/an/green?ref=x", maxPages=10)
    assert started.status_code == 202, started.text
    body = started.json()
    assert (body["entered"], body["analysed"], body["redirectedFrom"], body["alreadyRunning"]) == (
        shop_origin,
        shop_origin,
        None,
        False,
    )
    site, crawl = body["site"], body["crawl"]
    # A public site of its own, apart from the owned record of the same address.
    assert (
        site["mode"] == "public"
        and site["id"] != str(owned.id)
        and site["publicPurpose"] == "market_research"
    )
    assert (crawl["status"], crawl["mode"], crawl["limits"]["maxPages"]) == ("queued", "public", 10)
    # Resolving read robots.txt and asked for the home page, nothing else.
    assert shop.state.requests == ["/robots.txt", "/"]

    again = analyze(client, org, shop_origin).json()  # while it is queued: the same crawl
    assert again["alreadyRunning"] is True and again["crawl"]["id"] == crawl["id"] and crawls(db) == 1

    assert run_once(make_runner(settings))
    done = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}", headers=H).json()
    assert done["status"] == "completed" and done["progress"]["pagesRequested"] == 10
    report = client.get(f"/v1/orgs/{org.id}/crawls/{crawl['id']}/analysis", headers=H).json()
    assert (report["state"], report["mode"]) == ("completed", "public")
    assert report["data"]["overview"]["fetched"]["pagesRead"] >= 1

    # Once finished, the same address starts a new crawl of the same public site.
    later = analyze(client, org, shop_origin).json()
    assert later["alreadyRunning"] is False and later["site"]["id"] == site["id"]
    assert later["crawl"]["id"] != crawl["id"]


def test_a_home_page_that_redirects_to_another_site_analyses_that_site(
    client, setup, db, shop, shop_origin, other_origin
):
    shop.state.home_mode = "redirect_other"
    org, _owned = setup
    body = analyze(client, org, shop_origin).json()
    assert (body["entered"], body["analysed"], body["redirectedFrom"]) == (
        shop_origin,
        other_origin,
        shop_origin,
    )
    assert body["site"]["origin"] == other_origin
    # The site it ends on is asked first too: robots.txt, before anything is crawled.
    assert "/robots.txt" in OTHER.state.requests


def test_robots_txt_that_turns_zoiquestbot_away_starts_nothing(client, setup, db, shop, shop_origin):
    shop.state.robots_mode = "no_zoiquestbot"
    org, _owned = setup
    refused = analyze(client, org, shop_origin)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "robots_disallowed"
    assert shop.state.requests == ["/robots.txt"]  # the home page is not even asked for
    assert crawls(db) == 0 and db.scalar(select(Site).where(Site.mode == "public")) is None


@pytest.mark.parametrize(
    ("address", "code"),
    [
        ("http://127.0.0.1:{port}/", "invalid_host"),  # an IP address, not a site name
        ("ftp://shop.zoiquest.test/", None),  # a scheme that is not http or https
        ("http://user:secret@shop.zoiquest.test:{port}/", None),  # credentials in the address
        ("http://shop.zoiquest.test:5434/", None),  # a port that is not the test site's
        ("https://www.example.com/", "public_analysis_not_enabled"),  # real sites are off in tests
    ],
)
def test_unsafe_or_unallowed_addresses_start_nothing(client, setup, db, shop, address, code):
    org, _owned = setup
    refused = analyze(client, org, address.format(port=shop.port))
    assert refused.status_code in (403, 409, 422), refused.text
    if code:
        assert refused.json()["error"]["code"] == code
    assert crawls(db) == 0 and shop.state.requests == []


def test_only_admins_who_confirm_the_purpose_can_analyse(client, setup, db, shop_origin):
    org, _owned = setup
    unconfirmed = analyze(client, org, shop_origin, confirmLawfulPurpose=False)
    assert unconfirmed.status_code == 422 and unconfirmed.json()["error"]["code"] == "purpose_not_confirmed"
    make_identity(db, MEMBER, org=db.get(Organization, org.id), role="member")
    assert analyze(client, org, shop_origin, user=MEMBER).status_code == 403
    assert analyze(client, org, shop_origin, user=OUTSIDER).status_code == 404
    assert client.post(f"/v1/orgs/{org.id}/analyses", json={"url": shop_origin}).status_code == 401
    assert crawls(db) == 0


def test_real_public_sites_are_a_development_setting_that_production_refuses(monkeypatch):
    for name in [n for n in os.environ if n.startswith("ZQ_") and n != "ZQ_DATABASE_URL"]:
        monkeypatch.delenv(name)  # the test settings (local test sites, no delays) are not production's
    production = {"environment": "production", "_env_file": None}
    with pytest.raises(ValidationError, match="development only"):
        Settings(public_analysis_development_real_sites=True, **production)
    assert Settings(**production).public_analysis_development_real_sites is False
