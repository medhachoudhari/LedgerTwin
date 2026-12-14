"""SQLAlchemy persistence repository for immutable audit trail logs."""

import json

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.exceptions import ReconciliationError, ResourceNotFoundError
from app.models.reconciliation import AuditLogRecord, ReconciliationRunRecord
from app.services.audit.domain import AuditLogEntry


class AuditRepository:
    """Appends and queries immutable audit trail records for reconciliation runs."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def append_log(
        self, reconciliation_run_id: int, entry: AuditLogEntry
    ) -> AuditLogRecord:
        """Persist a single immutable AuditLogRecord."""
        record = AuditLogRecord(
            audit_id=entry.audit_id,
            reconciliation_run_id=reconciliation_run_id,
            stage=entry.stage.value,
            message=entry.message,
            details_json=json.dumps(entry.details, sort_keys=True),
            created_at=entry.created_at,
        )
        try:
            self.db.add(record)
            self.db.commit()
            self.db.refresh(record)
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise ReconciliationError(
                "Failed to persist audit log entry; rolled back transaction.",
                error_code="AUDIT_LOG_PERSISTENCE_ERROR",
                details={"audit_id": entry.audit_id, "reason": str(exc)},
            ) from exc
        return record

    def list_logs_for_run(self, run_id: str) -> list[AuditLogRecord]:
        """Retrieve ordered audit logs for a reconciliation run_id."""
        run_pk = self.db.scalar(
            select(ReconciliationRunRecord.id).where(
                ReconciliationRunRecord.run_id == run_id
            )
        )
        if run_pk is None:
            raise ResourceNotFoundError(
                f"Reconciliation run '{run_id}' was not found.",
                details={"run_id": run_id},
            )
        stmt = (
            select(AuditLogRecord)
            .where(AuditLogRecord.reconciliation_run_id == run_pk)
            .order_by(AuditLogRecord.id.asc())
        )
        return list(self.db.scalars(stmt).all())
