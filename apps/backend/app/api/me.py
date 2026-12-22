"""The caller and the organizations they belong to."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.identity import Principal, get_principal
from app.db.session import get_session
from app.models import Membership, Organization

router = APIRouter(prefix="/v1", tags=["identity"])


@router.get("/me")
def me(principal: Principal = Depends(get_principal), session: Session = Depends(get_session)) -> dict:
    rows = session.execute(
        select(Organization.id, Organization.name, Membership.role)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == principal.user.id)
        .order_by(Organization.name)
    ).all()
    return {
        "user": {
            "id": str(principal.user.id),
            "email": principal.user.email,
            "displayName": principal.user.display_name,
            "testIdentity": principal.user.is_test_identity,
        },
        "organizations": [{"id": str(r.id), "name": r.name, "role": r.role} for r in rows],
    }
