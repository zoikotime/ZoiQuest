"""The owned-site API: identities, tenant isolation, ownership proof, authorization and page preview."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.main import create_app
from app.models import AuditEvent, OwnershipChallenge, Site, SourceGrant
from tests.support.factories import make_identity

ADMIN, MEMBER, OUTSIDER = "admin@zoiquest.test", "member@zoiquest.test", "outsider@zoiquest.test"


@pytest.fixture
def client(db) -> TestClient:
    return TestClient(create_app())


@pytest.fixture
def org(db):
    _, org = make_identity(db, ADMIN, "Fernway test organization")
    make_identity(db, MEMBER, org=org, role="member")
    make_identity(db, OUTSIDER, "Another test organization")
    return org


def as_user(email: str) -> dict:
    return {"X-ZoiQuest-Test-User": email}


def sites_url(org) -> str:
    return f"/v1/orgs/{org.id}/sites"


def register(client, org, origin):
    response = client.post(sites_url(org), json={"url": origin}, headers=as_user(ADMIN))
    assert response.status_code == 201, response.text
    return response.json()


def verified_site(client, org, shop, origin, authorize=True):
    body = register(client, org, origin)
    shop.state.well_known = body["challenge"]["token"]
    site_id = body["site"]["id"]
    response = client.post(
        f"{sites_url(org)}/{site_id}/verify", json={"method": "well_known_file"}, headers=as_user(ADMIN)
    )
    assert response.status_code == 200, response.text
    if authorize:
        assert client.post(f"{sites_url(org)}/{site_id}/authorize", headers=as_user(ADMIN)).status_code == 200
    return site_id


# Health and identity


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"
    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["migration"] == "0012"


def test_request_id_in_header_and_errors(client):
    response = client.get("/v1/me")
    assert response.status_code == 401
    assert response.headers["x-request-id"].startswith("req_")
    assert response.json()["error"]["requestId"] == response.headers["x-request-id"]
    echoed = client.get("/health", headers={"X-Request-ID": "trace_12345678"})
    assert echoed.headers["x-request-id"] == "trace_12345678"


def test_identity_is_required(client, org):
    assert client.get(sites_url(org)).status_code == 401
    assert client.get(sites_url(org), headers=as_user("nobody@zoiquest.test")).status_code == 401
    me = client.get("/v1/me", headers=as_user(ADMIN)).json()
    assert me["user"]["testIdentity"] is True
    assert [o["role"] for o in me["organizations"]] == ["admin"]


def test_production_refuses_test_identities(client, org, monkeypatch):
    monkeypatch.delenv("ZQ_LOCAL_TEST_SITES")
    monkeypatch.delenv("ZQ_CRAWL_MIN_DELAY_MS")
    production = Settings(environment="production", database_url="postgresql+psycopg://unused@127.0.0.1:1/x")
    client.app.dependency_overrides[get_settings] = lambda: production
    response = client.get(sites_url(org), headers=as_user(ADMIN))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "sign_in_required"


# Tenant isolation and roles


def test_other_organizations_see_nothing(client, org, shop, shop_origin, db):
    site_id = register(client, org, shop_origin)["site"]["id"]
    outsider = as_user(OUTSIDER)
    assert client.get(sites_url(org), headers=outsider).status_code == 404
    assert client.get(f"{sites_url(org)}/{site_id}", headers=outsider).status_code == 404
    assert (
        client.post(
            f"{sites_url(org)}/{site_id}/verify", json={"method": "meta_tag"}, headers=outsider
        ).status_code
        == 404
    )
    # Even through the outsider's own organization, the site cannot be reached.
    _, other_org = make_identity(db, "second@zoiquest.test", "Third test organization")
    response = client.get(f"/v1/orgs/{other_org.id}/sites/{site_id}", headers=as_user("second@zoiquest.test"))
    assert response.status_code == 404


def test_members_can_read_but_not_manage(client, org, shop_origin, db):
    response = client.post(sites_url(org), json={"url": shop_origin}, headers=as_user(MEMBER))
    assert response.status_code == 403
    refused = db.scalar(select(AuditEvent).where(AuditEvent.action == "site.register"))
    assert refused.outcome == "refused" and refused.detail["code"] == "forbidden"
    register(client, org, shop_origin)
    assert len(client.get(sites_url(org), headers=as_user(MEMBER)).json()) == 1


# Registration


def test_register_returns_token_once_and_stores_only_its_digest(client, org, shop_origin, db):
    body = register(client, org, shop_origin)
    token = body["challenge"]["token"]
    assert body["site"]["status"] == "pending"
    assert body["site"]["dataClass"] == "C2"
    assert body["site"]["hostAllowlist"] == ["shop.zoiquest.test"]
    assert body["challenge"]["wellKnownUrl"] == shop_origin + "/.well-known/zoiquest-site-verification.txt"
    assert token in body["challenge"]["metaTag"]
    challenge = db.scalar(select(OwnershipChallenge))
    assert challenge.token_digest != token and len(challenge.token_digest) == 64
    for event in db.scalars(select(AuditEvent)):
        assert token not in str(event.detail)
    assert client.get(f"{sites_url(org)}/{body['site']['id']}", headers=as_user(ADMIN)).text.count(token) == 0


@pytest.mark.parametrize(
    "url, code",
    [
        ("http://127.0.0.1/", "invalid_host"),
        ("http://[::1]/", "invalid_host"),
        ("https://user:pw@example.com/", "credentials_in_url"),
        ("https://example.com:8443/", "port_not_allowed"),
        ("ftp://example.com/", "scheme_not_allowed"),
        ("https://localhost/", "invalid_host"),
    ],
)
def test_register_refuses_unsafe_addresses(client, org, url, code):
    response = client.post(sites_url(org), json={"url": url}, headers=as_user(ADMIN))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_register_twice_is_refused(client, org, shop_origin):
    register(client, org, shop_origin)
    response = client.post(sites_url(org), json={"url": shop_origin + "/"}, headers=as_user(ADMIN))
    assert response.status_code == 409


# Ownership proof


def test_verify_with_well_known_file(client, org, shop, shop_origin, db):
    site_id = verified_site(client, org, shop, shop_origin, authorize=False)
    site = client.get(f"{sites_url(org)}/{site_id}", headers=as_user(ADMIN)).json()
    assert site["status"] == "verified"
    assert site["proofMethod"] == "well_known_file"
    assert db.scalar(select(OwnershipChallenge)).used_at is not None


def test_verify_with_meta_tag(client, org, shop, shop_origin):
    body = register(client, org, shop_origin)
    shop.state.meta_token = body["challenge"]["token"]
    response = client.post(
        f"{sites_url(org)}/{body['site']['id']}/verify", json={"method": "meta_tag"}, headers=as_user(ADMIN)
    )
    assert response.status_code == 200 and response.json()["status"] == "verified"


def test_wrong_or_missing_token_fails_and_counts(client, org, shop, shop_origin, db):
    site_id = register(client, org, shop_origin)["site"]["id"]
    shop.state.well_known = "zq-site-not-the-right-token"
    response = client.post(
        f"{sites_url(org)}/{site_id}/verify", json={"method": "well_known_file"}, headers=as_user(ADMIN)
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "proof_not_found"
    shop.state.well_known = None
    response = client.post(
        f"{sites_url(org)}/{site_id}/verify", json={"method": "well_known_file"}, headers=as_user(ADMIN)
    )
    assert "status 404" in response.json()["error"]["message"]
    db.expire_all()
    assert db.scalar(select(OwnershipChallenge)).attempts == 2
    assert db.get(Site, site_id).status == "pending"


def test_proof_behind_a_redirect_is_not_accepted(client, org, shop, shop_origin):
    body = register(client, org, shop_origin)
    shop.state.well_known = body["challenge"]["token"]
    shop.state.well_known_redirect = True
    response = client.post(
        f"{sites_url(org)}/{body['site']['id']}/verify",
        json={"method": "well_known_file"},
        headers=as_user(ADMIN),
    )
    assert response.status_code == 422
    assert "redirect" in response.json()["error"]["message"]


def test_expired_challenge_cannot_be_used(client, org, shop, shop_origin, db):
    body = register(client, org, shop_origin)
    challenge = db.scalar(select(OwnershipChallenge))
    challenge.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    shop.state.well_known = body["challenge"]["token"]
    response = client.post(
        f"{sites_url(org)}/{body['site']['id']}/verify",
        json={"method": "well_known_file"},
        headers=as_user(ADMIN),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "no_active_challenge"
    fresh = client.post(f"{sites_url(org)}/{body['site']['id']}/challenges", headers=as_user(ADMIN))
    assert fresh.status_code == 201 and fresh.json()["token"] != body["challenge"]["token"]


# Authorization


def test_authorize_needs_proof_and_records_a_grant(client, org, shop, shop_origin, db):
    site_id = register(client, org, shop_origin)["site"]["id"]
    response = client.post(f"{sites_url(org)}/{site_id}/authorize", headers=as_user(ADMIN))
    assert response.status_code == 409
    db.execute(Site.__table__.delete())
    db.commit()
    site_id = verified_site(client, org, shop, shop_origin)
    grant = db.scalar(select(SourceGrant))
    assert (grant.purpose, grant.data_class, grant.status, grant.source_kind) == (
        "website_crawl",
        "C2",
        "active",
        "owned_site",
    )
    assert str(grant.site_id) == site_id
    assert client.post(f"{sites_url(org)}/{site_id}/authorize", headers=as_user(MEMBER)).status_code == 403


# Page preview


def test_preview_reports_page_signals(client, org, shop, shop_origin):
    site_id = verified_site(client, org, shop, shop_origin)
    response = client.post(
        f"{sites_url(org)}/{site_id}/page-preview", json={"url": "/signals/full"}, headers=as_user(MEMBER)
    )
    assert response.status_code == 200, response.text
    page = response.json()["page"]
    assert (page["extractorVersion"], page["extraction"], page["markdownStatus"]) == ("3", "ok", "generated")
    assert page["jsonLd"] == {
        "blocks": 2,
        "invalid": 1,
        "types": ["Organization", "Product", "Thing", "Offer"],
        "oversized": 0,
    }
    assert [h["lang"] for h in page["hreflang"]] == ["en-GB", "x-default"]
    assert page["metaRefresh"]["delay"] == 30 and page["metaRefresh"]["url"].endswith("/signals/target")
    assert page["social"]["og:title"] == "Fernway Teas"
    assert page["robotsMeta"]["googlebot"] == ["noarchive"]
    assert page["javascript"] == {"dependence": "unlikely", "reasons": [], "scripts": 0, "textWords": 7}
    assert {link["element"] for link in page["internalLinks"]} == {"a", "area"}
    assert any(image["srcset"] and image["loading"] == "lazy" for image in page["images"])
    response = client.post(
        f"{sites_url(org)}/{site_id}/page-preview", json={"url": "/signals/js-shell"}, headers=as_user(MEMBER)
    )
    assert response.json()["page"]["javascript"]["dependence"] == "likely"


def test_preview_of_an_authorized_site(client, org, shop, shop_origin, db):
    site_id = verified_site(client, org, shop, shop_origin)
    response = client.post(
        f"{sites_url(org)}/{site_id}/page-preview", json={"url": "/redirect-once"}, headers=as_user(MEMBER)
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stored"] is False
    assert body["fetch"]["outcome"] == "ok"
    assert [h["status"] for h in body["fetch"]["redirects"]] == [301, 200]
    assert body["page"]["title"] == "About Fernway Tea"
    assert body["page"]["processedBy"] == "crawl4ai"
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "site.page_preview")).one()
    assert event.detail["path"] == "/redirect-once" and event.detail["redirects"] == 1


def test_preview_refuses_unauthorized_or_expired_sites(client, org, shop, shop_origin, db):
    site_id = verified_site(client, org, shop, shop_origin, authorize=False)
    response = client.post(f"{sites_url(org)}/{site_id}/page-preview", json={}, headers=as_user(ADMIN))
    assert response.status_code == 409
    client.post(f"{sites_url(org)}/{site_id}/authorize", headers=as_user(ADMIN))
    site = db.get(Site, site_id)
    site.proof_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    response = client.post(f"{sites_url(org)}/{site_id}/page-preview", json={}, headers=as_user(ADMIN))
    assert response.status_code == 409
    assert "expired" in response.json()["error"]["message"]
    assert (
        client.get(f"{sites_url(org)}/{site_id}", headers=as_user(ADMIN)).json()["status"] == "proof_expired"
    )


def test_preview_stays_inside_the_site(client, org, shop, shop_origin, other_origin):
    from tests.conftest import OTHER

    site_id = verified_site(client, org, shop, shop_origin)
    url = f"{sites_url(org)}/{site_id}/page-preview"
    outside = client.post(url, json={"url": other_origin + "/"}, headers=as_user(ADMIN))
    assert outside.status_code == 422 and outside.json()["error"]["code"] == "out_of_scope"
    metadata = client.post(
        url, json={"url": "http://169.254.169.254/latest/meta-data/"}, headers=as_user(ADMIN)
    )
    assert metadata.status_code == 422
    redirected = client.post(url, json={"url": "/to-other-site"}, headers=as_user(ADMIN)).json()
    assert redirected["fetch"]["outcome"] == "out_of_scope" and redirected["page"] is None
    assert OTHER.state.requests == []
