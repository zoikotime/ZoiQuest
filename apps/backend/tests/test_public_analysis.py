"""Public Website Analysis: sites analysed without owning them. A confirmed lawful purpose records their
own source grant; crawling real third-party sites stays off (only local test sites, outside
production); a first crawl reads at most 25 pages and grows only on an admin's request; the opt-out
list is respected; owned and public data never mix, in the code or in the database."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import AuditEvent, Crawl, CrawlOptOut, PageSnapshot, SourceGrant
from app.worker import run_once
from tests.conftest import OTHER
from tests.test_crawls import ADMIN, OUTSIDER, client, make_runner, setup

__all__ = ["client", "setup"]  # fixtures shared with test_crawls

H = {"X-ZoiQuest-Test-User": ADMIN}


def base(org) -> str:
    return f"/v1/orgs/{org.id}"


def add_public(client, org, url, purpose="competitor_research", confirm=True):
    return client.post(
        f"{base(org)}/public-sites",
        json={"url": url, "purpose": purpose, "confirmLawfulPurpose": confirm},
        headers=H,
    )


def start(client, org, site_id, **limits):
    return client.post(f"{base(org)}/sites/{site_id}/crawls", json=limits, headers=H)


def test_a_public_site_needs_a_confirmed_lawful_purpose(client, setup, db, shop_origin):
    org, _site = setup
    assert (
        add_public(client, org, shop_origin, confirm=False).json()["error"]["code"] == "purpose_not_confirmed"
    )
    assert add_public(client, org, shop_origin, purpose="curiosity").status_code == 422
    response = add_public(client, org, shop_origin)
    assert response.status_code == 201, response.text
    site = response.json()
    assert (site["mode"], site["status"], site["publicPurpose"], site["dataClass"]) == (
        "public",
        "authorized",
        "competitor_research",
        "C1",
    )
    assert site["proofMethod"] is None and site["verifiedAt"] is None
    grant = db.get(SourceGrant, site["sourceGrantId"])
    assert (grant.source_kind, grant.purpose, grant.data_class) == (
        "public_site",
        "competitor_research",
        "C1",
    )
    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "public_site.register", AuditEvent.outcome == "succeeded"
        )
    )
    assert event.detail["lawful_purpose_confirmed"] is True

    # The owned record of the same address stays apart: each list shows its own mode only.
    owned = client.get(f"{base(org)}/sites", headers=H).json()
    public = client.get(f"{base(org)}/public-sites", headers=H).json()
    assert {s["mode"] for s in owned} == {"owned"} and [s["id"] for s in public] == [site["id"]]
    assert add_public(client, org, shop_origin).status_code == 409  # once per organization

    # Ownership is never claimed for a public site.
    for step in ("challenges", "verify", "authorize"):
        refused = client.post(
            f"{base(org)}/sites/{site['id']}/{step}", json={"method": "well_known_file"}, headers=H
        )
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "public_site", step


def test_crawling_real_third_party_sites_stays_off(client, setup, db):
    org, _site = setup
    availability = client.get(f"{base(org)}/public-analysis", headers=H).json()
    assert (
        availability["scope"] == "local_test_sites_only" and availability["reason"] == "legal_review_pending"
    )
    assert availability["firstCrawlMaxPages"] == 25
    site = add_public(client, org, "https://www.example.com").json()
    refused = start(client, org, site["id"])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "public_analysis_not_enabled"
    assert db.scalar(select(Crawl).where(Crawl.site_id == site["id"])) is None


def test_a_public_crawl_reads_at_most_25_pages_and_grows_only_on_request(
    client, setup, settings, db, shop_origin
):
    org, _site = setup
    site = add_public(client, org, shop_origin).json()
    assert start(client, org, site["id"], maxPages=30).json()["error"]["code"] == "expansion_not_approved"
    assert (
        start(client, org, site["id"], expand=True, maxPages=30).json()["error"]["code"]
        == "expansion_not_needed"
    )

    first = start(client, org, site["id"], maxPages=3)
    assert first.status_code == 202, first.text
    assert first.json()["mode"] == "public" and first.json()["limits"]["maxPages"] == 3
    assert first.json()["limits"]["delayMs"] >= 1000
    assert run_once(make_runner(settings))
    crawl = client.get(f"{base(org)}/crawls/{first.json()['id']}", headers=H).json()
    assert crawl["coverage"]["reason"] == "page_limit"
    snapshots = db.scalars(select(PageSnapshot).where(PageSnapshot.crawl_id == crawl["id"])).all()
    assert snapshots and {s.mode for s in snapshots} == {"public"}

    # Checks, structure and recommendations read public crawls like owned ones.
    for path in ("checks", "structure", "recommendations"):
        assert client.get(f"{base(org)}/crawls/{crawl['id']}/{path}", headers=H).status_code == 200, path

    assert start(client, org, site["id"], expand=True, maxPages=501).status_code == 422
    expanded = start(client, org, site["id"], expand=True, maxPages=40)
    assert expanded.status_code == 202 and expanded.json()["limits"]["maxPages"] == 40
    assert start(client, org, _site.id, expand=True).json()["error"]["code"] == "invalid_limit"  # owned site


def test_the_opt_out_list_is_respected(client, setup, db, shop_origin):
    org, _site = setup
    site = add_public(client, org, shop_origin).json()
    db.add(CrawlOptOut(host="zoiquest.test", reason="Owner asked by email"))  # a parent domain
    db.commit()
    assert start(client, org, site["id"]).json()["error"]["code"] == "opted_out"
    other = client.post(
        f"{base(org)}/public-sites",
        json={
            "url": OTHER.state.origin,
            "purpose": "market_research",
            "confirmLawfulPurpose": True,
        },
        headers=H,
    )
    assert other.status_code == 409 and other.json()["error"]["code"] == "opted_out"


def test_only_admins_add_public_sites_and_other_organizations_see_nothing(client, setup, shop_origin):
    org, _site = setup
    site = add_public(client, org, shop_origin).json()
    outsider = {"X-ZoiQuest-Test-User": OUTSIDER}
    assert client.get(f"{base(org)}/public-sites", headers=outsider).status_code == 404
    assert client.get(f"{base(org)}/sites/{site['id']}", headers=outsider).status_code == 404
    assert client.post(f"{base(org)}/public-sites", json={}, headers=outsider).status_code in (404, 422)


def test_the_database_refuses_a_crawl_whose_mode_is_not_its_sites(setup, db):
    org, owned_site = setup
    db.add(
        Crawl(
            organization_id=org.id,
            site_id=owned_site.id,
            requested_by=owned_site.created_by,
            status="queued",
            mode="public",
            host=owned_site.host,
            max_pages=5,
            max_depth=2,
            delay_ms=1000,
            page_timeout_seconds=10,
            max_page_bytes=100_000,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
