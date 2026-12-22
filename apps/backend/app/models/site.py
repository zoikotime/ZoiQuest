"""Websites, in one of two modes, and the challenges that prove ownership.

Owned: a site moves from pending to verified when its owner proves control, and to authorized when
an admin records a source grant. Only authorized sites with a current proof may be fetched.

Public: a site the organization analyses without owning it (Public Website Analysis). It never
carries an ownership proof; it is authorized when an admin confirms a lawful purpose, which records
its own source grant. Owned and public records of the same address are separate.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedMixin, IdMixin

SITE_STATUSES = ("pending", "verified", "authorized", "paused", "revoked")
SITE_MODES = ("owned", "public")
PROOF_METHODS = ("well_known_file", "meta_tag")


class Site(IdMixin, CreatedMixin, Base):
    __tablename__ = "sites"
    __table_args__ = (
        UniqueConstraint("organization_id", "mode", "origin"),
        UniqueConstraint("id", "mode"),
        CheckConstraint("mode IN ('owned', 'public')", name="mode"),
        CheckConstraint(
            "mode = 'owned' OR (proof_method IS NULL AND proof_digest IS NULL"
            " AND public_purpose IS NOT NULL)",
            name="public_without_proof",
        ),
        CheckConstraint("mode = 'public' OR public_purpose IS NULL", name="purpose_public_only"),
        CheckConstraint(
            "status IN ('pending', 'verified', 'authorized', 'paused', 'revoked')", name="status"
        ),
        CheckConstraint("proof_method IN ('well_known_file', 'meta_tag')", name="proof_method"),
        CheckConstraint("scheme IN ('http', 'https')", name="scheme"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    # The exact origin that was proven: scheme, host and port. Nothing else is fetched.
    mode: Mapped[str] = mapped_column(String(10), default="owned", server_default="owned")
    public_purpose: Mapped[str | None] = mapped_column(String(40))  # public sites: the confirmed purpose
    origin: Mapped[str] = mapped_column(String(300))
    scheme: Mapped[str] = mapped_column(String(5))
    host: Mapped[str] = mapped_column(String(253))
    port: Mapped[int]
    host_allowlist: Mapped[list[str]] = mapped_column(ARRAY(String(253)))
    path_allowlist: Mapped[list[str]] = mapped_column(ARRAY(String(500)))
    path_denylist: Mapped[list[str]] = mapped_column(ARRAY(String(500)))
    data_class: Mapped[str] = mapped_column(String(2), default="C2")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    proof_method: Mapped[str | None] = mapped_column(String(30))
    proof_digest: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None]
    proof_expires_at: Mapped[datetime | None]
    source_grant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_grants.id", ondelete="SET NULL", use_alter=True)
    )
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class OwnershipChallenge(IdMixin, CreatedMixin, Base):
    """A one-time token the owner places on the site. Only its SHA-256 digest is stored (data class C4)."""

    __tablename__ = "ownership_challenges"

    site_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    last_failure: Mapped[str | None] = mapped_column(String(300))
