"""Source grants: the recorded permission to collect data from a source for one purpose.

No data is collected from a source without an active grant. Owned sites get one when an admin
authorizes a verified site. AI providers will use the same table, and Search Console
connections (Search Intelligence) use it with the kind search_console.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedMixin, IdMixin

# Data classes C0 to C4 (provisional). Owned-site content is C2, tenant private.
DATA_CLASSES = ("C0", "C1", "C2", "C3", "C4")


class SourceGrant(IdMixin, CreatedMixin, Base):
    __tablename__ = "source_grants"
    __table_args__ = (
        CheckConstraint("source_kind IN ('owned_site', 'public_site', 'search_console')", name="source_kind"),
        CheckConstraint("status IN ('active', 'revoked')", name="status"),
        CheckConstraint("data_class IN ('C0', 'C1', 'C2', 'C3', 'C4')", name="data_class"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    source_kind: Mapped[str] = mapped_column(String(30))
    site_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(60))
    data_class: Mapped[str] = mapped_column(String(2))
    status: Mapped[str] = mapped_column(String(20), default="active")
    granted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
