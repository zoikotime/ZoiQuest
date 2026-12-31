"""The background workers running now (app.core.turns). No customer data and no organization."""

from datetime import datetime

from sqlalchemy import CheckConstraint, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WorkerTurn(Base):
    """One running worker: what it does, the memory its job needs and holds, and since when."""

    __tablename__ = "worker_turns"
    __table_args__ = (CheckConstraint("state IN ('idle', 'waiting', 'working')", name="state"),)

    worker: Mapped[str] = mapped_column(String(80), primary_key=True)  # as in its jobs' lease_owner
    computer: Mapped[str] = mapped_column(String(100), index=True)
    module: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(8))
    job: Mapped[str | None] = mapped_column(String(20))
    needs_mb: Mapped[int] = mapped_column(server_default="0")
    uses_mb: Mapped[int] = mapped_column(server_default="0")
    since: Mapped[datetime] = mapped_column(server_default=func.now())  # in this state
    turn_started_at: Mapped[datetime | None]
    served_seconds: Mapped[float] = mapped_column(server_default="0")  # worked while others waited
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
