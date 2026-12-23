"""Append-only, SHA-256 hash-chained audit edit log ORM model (MCA Rule 11(g))."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, Text, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.exceptions import ReconciliationError
from app.database.base import Base


class AuditEditLogRecord(Base):
    """Append-only hash-chained log of stateful mutations and exports."""

    __tablename__ = "audit_edit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entry_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    before_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)


@event.listens_for(AuditEditLogRecord, "before_update")
def _forbid_audit_edit_update(_mapper, _connection, _target) -> None:
    raise ReconciliationError(
        "audit_edit_logs is append-only; updating existing audit records is prohibited.",
        error_code="AUDIT_LOG_APPEND_ONLY",
    )


@event.listens_for(AuditEditLogRecord, "before_delete")
def _forbid_audit_edit_delete(_mapper, _connection, _target) -> None:
    raise ReconciliationError(
        "audit_edit_logs is append-only; deleting existing audit records is prohibited.",
        error_code="AUDIT_LOG_APPEND_ONLY",
    )
