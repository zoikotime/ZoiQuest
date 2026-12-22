"""Writes audit events. Details never include tokens, passwords or page content."""

import uuid

from sqlalchemy.orm import Session

from app.core.request_id import current_request_id
from app.models import AuditEvent


def record(
    session: Session,
    *,
    action: str,
    outcome: str,
    organization_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
    target_type: str | None = None,
    target_id: uuid.UUID | str | None = None,
    detail: dict | None = None,
) -> None:
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action,
            outcome=outcome,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            detail=detail or {},
            request_id=current_request_id() or None,
        )
    )
