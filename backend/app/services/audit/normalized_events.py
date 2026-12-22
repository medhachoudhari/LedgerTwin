"""Idempotent ingestion service for NormalizedEventRecord."""

from datetime import date
from decimal import Decimal
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.normalized_event import NormalizedEventRecord


class NormalizedEventService:
    """Persists normalized events idempotently using the composite unique index."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def ingest_idempotent(
        self,
        *,
        portfolio_id: str,
        correlation_id: str,
        reference_type: str,
        reference_id: str,
        event_type: str,
        event_date: date,
        amount: Decimal,
        currency: str = "INR",
        loan_contract_id: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> tuple[NormalizedEventRecord, bool]:
        """Insert a normalized event or return the existing row on duplicate retry.

        Returns ``(record, created)`` where ``created`` is ``False`` on retry.
        """
        existing = self.db.scalar(
            select(NormalizedEventRecord).where(
                NormalizedEventRecord.portfolio_id == portfolio_id,
                NormalizedEventRecord.correlation_id == correlation_id,
                NormalizedEventRecord.reference_type == reference_type,
                NormalizedEventRecord.reference_id == reference_id,
            )
        )
        if existing is not None:
            return existing, False

        record = NormalizedEventRecord(
            event_uid=f"NEV-{uuid4().hex[:12].upper()}",
            portfolio_id=portfolio_id,
            correlation_id=correlation_id,
            reference_type=reference_type,
            reference_id=reference_id,
            loan_contract_id=loan_contract_id,
            event_type=event_type,
            event_date=event_date,
            amount=amount,
            currency=currency,
            payload_json=json.dumps(payload or {}, sort_keys=True, default=str),
        )
        try:
            with self.db.begin_nested():
                self.db.add(record)
                self.db.flush()
            self.db.commit()
            self.db.refresh(record)
            return record, True
        except IntegrityError:
            self.db.rollback()
            existing = self.db.scalar(
                select(NormalizedEventRecord).where(
                    NormalizedEventRecord.portfolio_id == portfolio_id,
                    NormalizedEventRecord.correlation_id == correlation_id,
                    NormalizedEventRecord.reference_type == reference_type,
                    NormalizedEventRecord.reference_id == reference_id,
                )
            )
            if existing is not None:
                return existing, False
            raise
