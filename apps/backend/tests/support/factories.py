"""Builders for test records. These are test identities, never product data."""

import uuid


def make_identity(session, email: str, org_name: str | None = None, role: str = "admin", org=None):
    """Creates a test identity and, if asked, an organization membership."""
    from app.models import Membership, Organization, User

    user = User(email=email, display_name=email.split("@")[0], is_test_identity=True)
    session.add(user)
    if org is None and org_name:
        org = Organization(name=org_name)
        session.add(org)
    session.flush()
    if org is not None:
        session.add(Membership(organization_id=org.id, user_id=user.id, role=role))
    session.commit()
    return user, org


def new_uuid() -> str:
    return str(uuid.uuid4())


def make_authorized_site(session, org, user, origin: str):
    """A site whose ownership was proven and authorized, as the API would leave it."""
    from datetime import UTC, datetime, timedelta

    from app.fetching.url_policy import parse_url
    from app.models import Site, SourceGrant

    target = parse_url(origin)
    expires = datetime.now(UTC) + timedelta(days=30)
    site = Site(
        organization_id=org.id,
        origin=target.origin,
        scheme=target.scheme,
        host=target.host,
        port=target.port,
        host_allowlist=[target.host],
        path_allowlist=["/"],
        path_denylist=[],
        data_class="C2",
        status="authorized",
        proof_method="meta_tag",
        proof_digest="0" * 64,
        verified_at=datetime.now(UTC),
        proof_expires_at=expires,
        created_by=user.id,
    )
    session.add(site)
    session.flush()
    grant = SourceGrant(
        organization_id=org.id,
        source_kind="owned_site",
        site_id=site.id,
        purpose="website_crawl",
        data_class="C2",
        status="active",
        granted_by=user.id,
        expires_at=expires,
    )
    session.add(grant)
    session.flush()
    site.source_grant_id = grant.id
    session.commit()
    return site
