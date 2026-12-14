"""SQLAlchemy persistence repository for immutable Shadow Ledger runs and events."""

import json

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import LedgerTwinError, ResourceNotFoundError
from app.models.loan_contract import LoanContractRecord
from app.models.shadow_ledger import (
    ShadowLedgerEventRecord,
    ShadowLedgerRunRecord,
)
from app.services.shadow_ledger.domain import (
    ShadowEventType,
    ShadowLedgerEvent,
    ShadowLedgerRun,
    ShadowLedgerStatus,
)


class ShadowLedgerRepository:
    """Persists and retrieves historical Shadow Ledger runs without overwriting prior runs."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def save_run(
        self,
        contract_record: LoanContractRecord,
        run: ShadowLedgerRun,
    ) -> ShadowLedgerRunRecord:
        """Persist a new Shadow Ledger run and mark prior runs as non-latest."""
        snapshot_json = json.dumps(run.contract_snapshot, sort_keys=True)

        try:
            self.db.execute(
                update(ShadowLedgerRunRecord)
                .where(ShadowLedgerRunRecord.loan_contract_id == contract_record.id)
                .values(is_latest=False)
            )

            run_record = ShadowLedgerRunRecord(
                run_id=run.run_id,
                loan_contract_id=contract_record.id,
                contract_id=run.contract_id,
                calculation_policy_id=contract_record.calculation_policy_id,
                policy_version=run.policy_version,
                schedule_run_id=run.schedule_run_id,
                contract_snapshot_json=snapshot_json,
                contract_snapshot_hash=run.contract_snapshot_hash,
                total_events=run.total_events,
                emi_amount=run.emi_amount,
                total_expected_principal=run.total_expected_principal,
                total_expected_interest=run.total_expected_interest,
                total_expected_fees=run.total_expected_fees,
                total_expected_payable=run.total_expected_payable,
                final_instalment_adjustment=run.final_instalment_adjustment,
                generation_status=run.generation_status.value,
                is_latest=True,
                generated_at=run.generated_at,
            )

            for ev in run.events:
                run_record.events.append(
                    ShadowLedgerEventRecord(
                        event_id=ev.event_id,
                        loan_contract_id=contract_record.id,
                        contract_id=ev.contract_id,
                        event_sequence=ev.event_sequence,
                        event_date=ev.event_date,
                        event_type=ev.event_type.value,
                        expected_amount=ev.expected_amount,
                        principal_component=ev.principal_component,
                        interest_component=ev.interest_component,
                        opening_principal_balance=ev.opening_principal_balance,
                        closing_principal_balance=ev.closing_principal_balance,
                        rounding_adjustment=ev.rounding_adjustment,
                        currency=ev.currency,
                        policy_version=ev.policy_version,
                        schedule_reference=ev.schedule_reference,
                        instalment_number=ev.instalment_number,
                        fee_code=ev.fee_code,
                        description=ev.description,
                        created_at=ev.created_at,
                    )
                )

            self.db.add(run_record)
            self.db.commit()
        except SQLAlchemyError as exc:
            self.db.rollback()
            raise LedgerTwinError(
                "Failed to persist Shadow Ledger run; rolled back transaction.",
                error_code="SHADOW_LEDGER_PERSISTENCE_ERROR",
                details={"run_id": run.run_id, "reason": str(exc)},
            ) from exc

        return self.get_run_by_id(run.run_id)

    def get_latest_run_for_contract(self, contract_id: str) -> ShadowLedgerRunRecord:
        """Retrieve the latest Shadow Ledger run and events for a contract_id."""
        contract_id_row = self.db.scalar(
            select(LoanContractRecord.id).where(
                LoanContractRecord.contract_id == contract_id
            )
        )
        if contract_id_row is None:
            raise ResourceNotFoundError(
                f"Contract '{contract_id}' was not found.",
                details={"contract_id": contract_id},
            )

        stmt = (
            select(ShadowLedgerRunRecord)
            .where(
                ShadowLedgerRunRecord.loan_contract_id == contract_id_row,
                ShadowLedgerRunRecord.is_latest.is_(True),
            )
            .options(
                selectinload(ShadowLedgerRunRecord.events),
                selectinload(ShadowLedgerRunRecord.calculation_policy),
            )
            .order_by(ShadowLedgerRunRecord.id.desc())
        )
        record = self.db.scalar(stmt)
        if record is None:
            raise ResourceNotFoundError(
                f"No Shadow Ledger has been generated for contract '{contract_id}'.",
                details={"contract_id": contract_id},
            )
        return record

    def list_runs_for_contract(self, contract_id: str) -> list[ShadowLedgerRunRecord]:
        """List all historical Shadow Ledger runs for a contract newest-first."""
        contract_id_row = self.db.scalar(
            select(LoanContractRecord.id).where(
                LoanContractRecord.contract_id == contract_id
            )
        )
        if contract_id_row is None:
            raise ResourceNotFoundError(
                f"Contract '{contract_id}' was not found.",
                details={"contract_id": contract_id},
            )

        stmt = (
            select(ShadowLedgerRunRecord)
            .where(ShadowLedgerRunRecord.loan_contract_id == contract_id_row)
            .options(selectinload(ShadowLedgerRunRecord.calculation_policy))
            .order_by(ShadowLedgerRunRecord.id.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_run_by_id(self, run_id: str) -> ShadowLedgerRunRecord:
        """Retrieve a specific Shadow Ledger run and its events by run_id."""
        stmt = (
            select(ShadowLedgerRunRecord)
            .where(ShadowLedgerRunRecord.run_id == run_id)
            .options(
                selectinload(ShadowLedgerRunRecord.events),
                selectinload(ShadowLedgerRunRecord.calculation_policy),
            )
        )
        record = self.db.scalar(stmt)
        if record is None:
            raise ResourceNotFoundError(
                f"Shadow Ledger run '{run_id}' was not found.",
                details={"run_id": run_id},
            )
        return record

    @staticmethod
    def to_domain(record: ShadowLedgerRunRecord) -> ShadowLedgerRun:
        """Convert a persisted ShadowLedgerRunRecord into an immutable domain model."""
        return ShadowLedgerRun(
            run_id=record.run_id,
            contract_id=record.contract_id,
            generated_at=record.generated_at,
            policy_version=record.policy_version,
            schedule_run_id=record.schedule_run_id,
            contract_snapshot=json.loads(record.contract_snapshot_json),
            contract_snapshot_hash=record.contract_snapshot_hash,
            total_events=record.total_events,
            emi_amount=record.emi_amount,
            total_expected_principal=record.total_expected_principal,
            total_expected_interest=record.total_expected_interest,
            total_expected_fees=record.total_expected_fees,
            total_expected_payable=record.total_expected_payable,
            final_instalment_adjustment=record.final_instalment_adjustment,
            generation_status=ShadowLedgerStatus(record.generation_status),
            events=tuple(
                ShadowLedgerEvent(
                    event_id=ev.event_id,
                    contract_id=ev.contract_id,
                    event_sequence=ev.event_sequence,
                    event_date=ev.event_date,
                    event_type=ShadowEventType(ev.event_type),
                    expected_amount=ev.expected_amount,
                    principal_component=ev.principal_component,
                    interest_component=ev.interest_component,
                    opening_principal_balance=ev.opening_principal_balance,
                    closing_principal_balance=ev.closing_principal_balance,
                    rounding_adjustment=ev.rounding_adjustment,
                    currency=ev.currency,
                    policy_version=ev.policy_version,
                    schedule_reference=ev.schedule_reference,
                    instalment_number=ev.instalment_number,
                    fee_code=ev.fee_code,
                    description=ev.description,
                    created_at=ev.created_at,
                )
                for ev in record.events
            ),
        )
