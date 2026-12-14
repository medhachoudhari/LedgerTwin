"""SQLAlchemy persistence repository for immutable Phase 4 reconciliation runs."""

from collections.abc import Iterable
import json

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ReconciliationError, ResourceNotFoundError
from app.models.loan_contract import LoanContractRecord
from app.models.reconciliation import (
    AuditLogRecord,
    ReconciliationBalancePointRecord,
    ReconciliationExceptionRecord,
    ReconciliationRunRecord,
    TransactionMatchRecord,
)
from app.models.shadow_ledger import ShadowLedgerEventRecord, ShadowLedgerRunRecord
from app.models.transaction import PostedTransactionRecord
from app.services.audit.domain import AuditLogEntry
from app.services.discrepancy.domain import ExceptionSeverity, ExceptionType
from app.services.matching.domain import MatchConfidence, MatchStatus
from app.services.reconciliation.domain import ReconciliationResult


class ReconciliationRepository:
    """Persists and retrieves historical reconciliation runs without overwriting prior runs."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _resolve_event_id_map(
        self, shadow_run_record: ShadowLedgerRunRecord
    ) -> dict[str, int]:
        rows = self.db.execute(
            select(ShadowLedgerEventRecord.event_id, ShadowLedgerEventRecord.id).where(
                ShadowLedgerEventRecord.shadow_ledger_run_id == shadow_run_record.id
            )
        ).all()
        return {event_uid: pk for event_uid, pk in rows}

    def _resolve_tx_id_map(self, loan_contract_id: int) -> dict[str, int]:
        rows = self.db.execute(
            select(
                PostedTransactionRecord.transaction_id, PostedTransactionRecord.id
            ).where(PostedTransactionRecord.loan_contract_id == loan_contract_id)
        ).all()
        return {tx_uid: pk for tx_uid, pk in rows}

    def save_run(
        self,
        contract_record: LoanContractRecord,
        shadow_run_record: ShadowLedgerRunRecord,
        result: ReconciliationResult,
        audit_entries: Iterable[AuditLogEntry] = (),
    ) -> ReconciliationRunRecord:
        """Persist a ReconciliationResult and its children atomically."""
        if shadow_run_record.loan_contract_id != contract_record.id:
            raise ReconciliationError(
                "Cross-contract mismatch between contract_record and shadow_run_record.",
                error_code="CROSS_CONTRACT_MISMATCH",
                details={
                    "contract_id": contract_record.contract_id,
                    "shadow_contract_id": shadow_run_record.contract_id,
                },
            )

        event_map = self._resolve_event_id_map(shadow_run_record)
        tx_map = self._resolve_tx_id_map(contract_record.id)

        def _map_shadow_event(uid: str | None) -> int | None:
            if uid is None:
                return None
            if uid not in event_map:
                raise ReconciliationError(
                    f"Shadow Ledger event '{uid}' does not belong to run '{shadow_run_record.run_id}'.",
                    error_code="INVALID_SHADOW_EVENT_REFERENCE",
                )
            return event_map[uid]

        def _map_posted_tx(uid: str | None) -> int | None:
            if uid is None:
                return None
            if uid not in tx_map:
                raise ReconciliationError(
                    f"Posted transaction '{uid}' does not belong to contract '{contract_record.contract_id}'.",
                    error_code="INVALID_POSTED_TRANSACTION_REFERENCE",
                )
            return tx_map[uid]

        policy_cfg = result.policy_config
        policy_snapshot_json = json.dumps(policy_cfg.to_snapshot_dict(), sort_keys=True)

        try:
            self.db.execute(
                update(ReconciliationRunRecord)
                .where(ReconciliationRunRecord.loan_contract_id == contract_record.id)
                .values(is_latest=False)
            )

            run_record = ReconciliationRunRecord(
                run_id=result.run_id,
                loan_contract_id=contract_record.id,
                contract_id=contract_record.contract_id,
                shadow_ledger_run_id=shadow_run_record.id,
                calculation_policy_id=contract_record.calculation_policy_id,
                policy_version=result.policy_version,
                ingestion_batch_id=result.ingestion_batch_id,
                as_of_date=result.as_of_date,
                disbursement_mode=policy_cfg.disbursement_mode.value,
                processing_fee_treatment=policy_cfg.processing_fee_treatment.value,
                excess_payment_handling=policy_cfg.excess_payment_handling.value,
                ambiguous_reversal_policy=policy_cfg.ambiguous_reversal_policy.value,
                principal_adjustment_mode=policy_cfg.principal_adjustment_mode.value,
                status=result.status.value,
                total_expected_events=result.total_expected_events,
                total_posted_transactions=result.total_posted_transactions,
                matched_count=result.matched_count,
                unmatched_expected_count=result.unmatched_expected_count,
                unmatched_posted_count=result.unmatched_posted_count,
                exception_count=result.exception_count,
                expected_closing_balance=result.expected_closing_balance,
                reconstructed_closing_balance=result.reconstructed_closing_balance,
                balance_difference=result.balance_difference,
                policy_snapshot_json=policy_snapshot_json,
                is_latest=True,
                started_at=result.started_at,
                completed_at=result.completed_at,
            )

            for match in result.matches:
                run_record.matches.append(
                    TransactionMatchRecord(
                        match_id=match.match_id,
                        shadow_event_id=_map_shadow_event(match.shadow_event_uid),
                        posted_transaction_id=_map_posted_tx(match.posted_transaction_uid),
                        match_status=match.match_status.value,
                        confidence_level=match.confidence_level.value,
                        matched_amount=match.matched_amount,
                        difference_amount=match.difference_amount,
                        difference_days=match.difference_days,
                        allocated_principal=match.allocated_principal,
                        allocated_interest=match.allocated_interest,
                        allocated_fees=match.allocated_fees,
                        notes=match.notes,
                    )
                )

            for exc in result.exceptions:
                run_record.exceptions.append(
                    ReconciliationExceptionRecord(
                        exception_id=exc.exception_id,
                        exception_type=exc.exception_type.value,
                        severity=exc.severity.value,
                        shadow_event_id=_map_shadow_event(exc.shadow_event_uid),
                        posted_transaction_id=_map_posted_tx(exc.posted_transaction_uid),
                        expected_amount=exc.expected_amount,
                        actual_amount=exc.actual_amount,
                        difference_amount=exc.difference_amount,
                        expected_date=exc.expected_date,
                        actual_date=exc.actual_date,
                        difference_days=exc.difference_days,
                        explanation=exc.explanation,
                        evidence_json=json.dumps(exc.evidence, sort_keys=True),
                    )
                )

            for point in result.balance_points:
                run_record.balance_points.append(
                    ReconciliationBalancePointRecord(
                        sequence_number=point.sequence_number,
                        event_date=point.event_date,
                        source_kind=point.source_kind.value,
                        source_reference=point.source_reference,
                        expected_principal_balance=point.expected_principal_balance,
                        reconstructed_principal_balance=point.reconstructed_principal_balance,
                        interest_due=point.interest_due,
                        fee_due=point.fee_due,
                        unapplied_credit=point.unapplied_credit,
                        advance_instalment_reserve=point.advance_instalment_reserve,
                        unreconciled_reversal_debit=point.unreconciled_reversal_debit,
                        unreconciled_refund_debit=point.unreconciled_refund_debit,
                    )
                )

            for log in audit_entries:
                run_record.audit_logs.append(
                    AuditLogRecord(
                        audit_id=log.audit_id,
                        stage=log.stage.value,
                        message=log.message,
                        details_json=json.dumps(log.details, sort_keys=True),
                        created_at=log.created_at,
                    )
                )

            self.db.add(run_record)
            self.db.commit()
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise ReconciliationError(
                "Database error while persisting reconciliation run; rolled back transaction.",
                error_code="RECONCILIATION_PERSISTENCE_ERROR",
                details={"run_id": result.run_id, "reason": str(exc)},
            ) from exc

        return self.get_run_by_id(result.run_id)

    def _require_contract_pk(self, contract_id: str) -> int:
        pk = self.db.scalar(
            select(LoanContractRecord.id).where(
                LoanContractRecord.contract_id == contract_id
            )
        )
        if pk is None:
            raise ResourceNotFoundError(
                f"Contract '{contract_id}' was not found.",
                details={"contract_id": contract_id},
            )
        return pk

    def get_latest_run_for_contract(self, contract_id: str) -> ReconciliationRunRecord:
        """Retrieve the latest reconciliation run for a contract."""
        contract_pk = self._require_contract_pk(contract_id)
        stmt = (
            select(ReconciliationRunRecord)
            .where(
                ReconciliationRunRecord.loan_contract_id == contract_pk,
                ReconciliationRunRecord.is_latest.is_(True),
            )
            .options(
                selectinload(ReconciliationRunRecord.matches),
                selectinload(ReconciliationRunRecord.exceptions),
                selectinload(ReconciliationRunRecord.balance_points),
                selectinload(ReconciliationRunRecord.audit_logs),
            )
            .order_by(ReconciliationRunRecord.id.desc())
        )
        record = self.db.scalar(stmt)
        if record is None:
            raise ResourceNotFoundError(
                f"No reconciliation run has been executed for contract '{contract_id}'.",
                details={"contract_id": contract_id},
            )
        return record

    def list_runs_for_contract(self, contract_id: str) -> list[ReconciliationRunRecord]:
        """List all historical reconciliation runs for a contract newest-first."""
        contract_pk = self._require_contract_pk(contract_id)
        stmt = (
            select(ReconciliationRunRecord)
            .where(ReconciliationRunRecord.loan_contract_id == contract_pk)
            .options(selectinload(ReconciliationRunRecord.shadow_ledger_run))
            .order_by(ReconciliationRunRecord.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_run_by_id(self, run_id: str) -> ReconciliationRunRecord:
        """Retrieve a specific reconciliation run by run_id with all related records."""
        stmt = (
            select(ReconciliationRunRecord)
            .where(ReconciliationRunRecord.run_id == run_id)
            .options(
                selectinload(ReconciliationRunRecord.calculation_policy),
                selectinload(ReconciliationRunRecord.shadow_ledger_run),
                selectinload(ReconciliationRunRecord.matches).selectinload(
                    TransactionMatchRecord.shadow_event
                ),
                selectinload(ReconciliationRunRecord.matches).selectinload(
                    TransactionMatchRecord.posted_transaction
                ),
                selectinload(ReconciliationRunRecord.exceptions).selectinload(
                    ReconciliationExceptionRecord.shadow_event
                ),
                selectinload(ReconciliationRunRecord.exceptions).selectinload(
                    ReconciliationExceptionRecord.posted_transaction
                ),
                selectinload(ReconciliationRunRecord.balance_points),
                selectinload(ReconciliationRunRecord.audit_logs),
            )
            .execution_options(populate_existing=True)
        )
        record = self.db.scalar(stmt)
        if record is None:
            raise ResourceNotFoundError(
                f"Reconciliation run '{run_id}' was not found.",
                details={"run_id": run_id},
            )
        return record

    def list_matches_for_run(
        self,
        run_id: str,
        *,
        match_status: MatchStatus | None = None,
        confidence_level: MatchConfidence | None = None,
    ) -> list[TransactionMatchRecord]:
        """List persisted matches for a reconciliation run with optional filters."""
        run_pk = self.get_run_by_id(run_id).id
        stmt = select(TransactionMatchRecord).where(
            TransactionMatchRecord.reconciliation_run_id == run_pk
        )
        if match_status is not None:
            stmt = stmt.where(TransactionMatchRecord.match_status == match_status.value)
        if confidence_level is not None:
            stmt = stmt.where(
                TransactionMatchRecord.confidence_level == confidence_level.value
            )
        stmt = stmt.order_by(TransactionMatchRecord.id.asc())
        return list(self.db.scalars(stmt).all())

    def list_unmatched_for_run(self, run_id: str) -> list[TransactionMatchRecord]:
        """List unmatched expected and unmatched posted items for a reconciliation run."""
        run_pk = self.get_run_by_id(run_id).id
        stmt = (
            select(TransactionMatchRecord)
            .where(
                TransactionMatchRecord.reconciliation_run_id == run_pk,
                TransactionMatchRecord.match_status.in_(
                    [
                        MatchStatus.UNMATCHED_EXPECTED.value,
                        MatchStatus.UNMATCHED_POSTED.value,
                    ]
                ),
            )
            .order_by(TransactionMatchRecord.id.asc())
        )
        return list(self.db.scalars(stmt).all())

    def list_exceptions_for_run(
        self,
        run_id: str,
        *,
        exception_type: ExceptionType | None = None,
        severity: ExceptionSeverity | None = None,
    ) -> list[ReconciliationExceptionRecord]:
        """List persisted exceptions for a reconciliation run with optional filters."""
        run_pk = self.get_run_by_id(run_id).id
        stmt = select(ReconciliationExceptionRecord).where(
            ReconciliationExceptionRecord.reconciliation_run_id == run_pk
        )
        if exception_type is not None:
            stmt = stmt.where(
                ReconciliationExceptionRecord.exception_type == exception_type.value
            )
        if severity is not None:
            stmt = stmt.where(ReconciliationExceptionRecord.severity == severity.value)
        stmt = stmt.order_by(ReconciliationExceptionRecord.id.asc())
        return list(self.db.scalars(stmt).all())

    def list_balance_points_for_run(
        self, run_id: str
    ) -> list[ReconciliationBalancePointRecord]:
        """List chronological balance reconstruction checkpoints for a run."""
        run_pk = self.get_run_by_id(run_id).id
        stmt = (
            select(ReconciliationBalancePointRecord)
            .where(ReconciliationBalancePointRecord.reconciliation_run_id == run_pk)
            .order_by(ReconciliationBalancePointRecord.sequence_number.asc())
        )
        return list(self.db.scalars(stmt).all())
