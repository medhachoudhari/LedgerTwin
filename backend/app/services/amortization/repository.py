"""SQLAlchemy persistence repository for amortisation schedule runs."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ResourceNotFoundError
from app.models.amortization import (
    AmortizationScheduleRunRecord,
    ExpectedScheduleItemRecord,
)
from app.models.loan_contract import LoanContractRecord
from app.services.amortization.domain import AmortizationSchedule


class AmortizationRepository:
    """Persists and retrieves generated amortisation schedules."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def save_schedule(
        self,
        contract_record: LoanContractRecord,
        schedule: AmortizationSchedule,
    ) -> AmortizationScheduleRunRecord:
        """Persist an AmortizationSchedule run and mark it as the latest run."""
        self.db.execute(
            update(AmortizationScheduleRunRecord)
            .where(AmortizationScheduleRunRecord.loan_contract_id == contract_record.id)
            .values(is_latest=False)
        )

        run_record = AmortizationScheduleRunRecord(
            loan_contract_id=contract_record.id,
            calculation_policy_id=contract_record.calculation_policy_id,
            policy_version=schedule.policy_version,
            emi_amount=schedule.emi_amount,
            total_interest=schedule.total_interest,
            total_principal=schedule.total_principal,
            total_payable=schedule.total_payable,
            final_instalment_adjustment=schedule.final_instalment_adjustment,
            is_latest=True,
        )
        for item in schedule.items:
            run_record.items.append(
                ExpectedScheduleItemRecord(
                    instalment_number=item.instalment_number,
                    due_date=item.due_date,
                    opening_balance=item.opening_balance,
                    scheduled_payment=item.scheduled_payment,
                    principal_component=item.principal_component,
                    interest_component=item.interest_component,
                    closing_balance=item.closing_balance,
                    rounding_adjustment=item.rounding_adjustment,
                )
            )

        self.db.add(run_record)
        self.db.commit()
        return self.get_latest_schedule_for_contract(contract_record.contract_id)

    def get_latest_schedule_for_contract(
        self, contract_id: str
    ) -> AmortizationScheduleRunRecord:
        """Retrieve the latest schedule run and line items for a contract_id."""
        contract_stmt = select(LoanContractRecord).where(
            LoanContractRecord.contract_id == contract_id
        )
        contract_record = self.db.scalar(contract_stmt)
        if contract_record is None:
            raise ResourceNotFoundError(
                f"Contract '{contract_id}' was not found.",
                details={"contract_id": contract_id},
            )

        run_stmt = (
            select(AmortizationScheduleRunRecord)
            .where(
                AmortizationScheduleRunRecord.loan_contract_id == contract_record.id,
                AmortizationScheduleRunRecord.is_latest.is_(True),
            )
            .options(
                selectinload(AmortizationScheduleRunRecord.items),
                selectinload(AmortizationScheduleRunRecord.calculation_policy),
                selectinload(AmortizationScheduleRunRecord.contract),
            )
            .order_by(AmortizationScheduleRunRecord.id.desc())
        )
        run_record = self.db.scalar(run_stmt)
        if run_record is None:
            raise ResourceNotFoundError(
                f"No amortisation schedule has been generated for contract '{contract_id}'.",
                details={"contract_id": contract_id},
            )
        return run_record
