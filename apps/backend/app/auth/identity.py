"""Who is calling, and what they may do in an organization.

Until real sign-in exists, development and test use test identities: a header naming a
user created as a test identity. Production refuses them. Every request is checked the same way
a real sign-in will be: the caller must be a member of the organization in the address, and
anyone who is not gets "not found", so other tenants' records are never revealed.
"""

import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ApiError
from app.db.session import get_session
from app.models import Membership, Organization, User

TEST_IDENTITY_HEADER = "X-ZoiQuest-Test-User"


@dataclass(frozen=True)
class Principal:
    user: User


@dataclass(frozen=True)
class OrgAccess:
    principal: Principal
    organization: Organization
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


def get_principal(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Principal:
    if settings.is_production:
        raise ApiError(401, "sign_in_required", "Sign-in is not available yet.")
    email = request.headers.get(TEST_IDENTITY_HEADER, "").strip().lower()
    if not email:
        raise ApiError(
            401, "sign_in_required", f"Send the {TEST_IDENTITY_HEADER} header with a test identity."
        )
    user = session.scalar(select(User).where(User.email == email, User.is_test_identity.is_(True)))
    if user is None:
        raise ApiError(401, "sign_in_required", "That test identity does not exist.")
    return Principal(user=user)


def org_access(session: Session, principal: Principal, organization_id: uuid.UUID) -> OrgAccess:
    row = session.execute(
        select(Organization, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Organization.id == organization_id, Membership.user_id == principal.user.id)
    ).first()
    if row is None:
        raise ApiError(404, "not_found", "Not found.")
    return OrgAccess(principal=principal, organization=row[0], role=row[1])


def require_admin(access: OrgAccess) -> None:
    if not access.is_admin:
        raise ApiError(403, "forbidden", "Only an organization admin can do this.")
