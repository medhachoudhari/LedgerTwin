"""SQLAlchemy persistence repository for loan contracts and policy snapshots."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import DayCountConvention, PaymentAllocationOrder, RoundingMode
from app.core.exceptions import ContractAlreadyExistsError, ResourceNotFoundError
from app.models.loan_contract import (
    CalculationPolicyRecord,
    ContractFeeRecord,
    LoanContractRecord,
)
from app.services.contract.domain import (
    ContractFee,
    FeeType,
    LoanContract,
    PaymentFrequency,
    RoundingPolicy,
)


class ContractRepository:
    """Handles persistence and retrieval of LoanContract domain objects."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def create(
        self,
        contract: LoanContract,
        *,
        grace_period_days: int = 0,
        amount_tolerance: Decimal = Decimal("0.01"),
        date_tolerance_days: int = 0,
        actor_id: str = "system",
    ) -> LoanContractRecord:
        """Persist a validated LoanContract and its explicit policy snapshot."""
        existing = self.db.scalar(
            select(LoanContractRecord).where(
                LoanContractRecord.contract_id == contract.contract_id
            )
        )
        if existing is not None:
            raise ContractAlreadyExistsError(
                f"Contract '{contract.contract_id}' already exists.",
                details={"contract_id": contract.contract_id},
            )

        policy_record = CalculationPolicyRecord(
            policy_version=contract.policy_version,
            currency=contract.currency,
            day_count_convention=contract.day_count_convention.value,
            rounding_mode=contract.rounding_policy.rounding_mode.value,
            monetary_precision=contract.rounding_policy.monetary_precision,
            payment_allocation_order=contract.payment_allocation_order.value,
            grace_period_days=grace_period_days,
            amount_tolerance=amount_tolerance,
            date_tolerance_days=date_tolerance_days,
        )
        self.db.add(policy_record)
        self.db.flush()

        contract_record = LoanContractRecord(
            contract_id=contract.contract_id,
            loan_type="fixed_rate_amortising_loan",
            principal_amount=contract.principal_amount,
            annual_interest_rate=contract.annual_interest_rate,
            tenure_months=contract.tenure_months,
            disbursement_date=contract.disbursement_date,
            first_payment_date=contract.first_payment_date,
            payment_frequency=contract.payment_frequency.value,
            currency=contract.currency,
            calculation_policy_id=policy_record.id,
        )
        for fee in contract.applicable_fees:
            contract_record.applicable_fees.append(
                ContractFeeRecord(
                    fee_code=fee.fee_code,
                    fee_type=fee.fee_type.value,
                    amount=fee.amount,
                    currency=fee.currency,
                    description=fee.description,
                )
            )

        self.db.add(contract_record)
        self.db.flush()
        from app.services.audit.edit_log import AuditEditLogService

        AuditEditLogService(self.db).append_event(
            actor_id=actor_id,
            action="CREATE",
            entity_type="loan_contract",
            entity_id=contract.contract_id,
            before_data=None,
            after_data={
                "contract_id": contract.contract_id,
                "principal_amount": str(contract.principal_amount),
                "annual_interest_rate": str(contract.annual_interest_rate),
                "tenure_months": contract.tenure_months,
                "currency": contract.currency,
            },
            commit=False,
        )
        self.db.commit()
        self.db.refresh(contract_record)
        return self.get_record_by_contract_id(contract.contract_id)

    def get_record_by_contract_id(self, contract_id: str) -> LoanContractRecord:
        """Fetch LoanContractRecord with policy and fees, or raise ResourceNotFoundError."""
        stmt = (
            select(LoanContractRecord)
            .where(LoanContractRecord.contract_id == contract_id)
            .options(
                selectinload(LoanContractRecord.calculation_policy),
                selectinload(LoanContractRecord.applicable_fees),
            )
        )
        record = self.db.scalar(stmt)
        if record is None:
            raise ResourceNotFoundError(
                f"Contract '{contract_id}' was not found.",
                details={"contract_id": contract_id},
            )
        return record

    @staticmethod
    def to_domain(record: LoanContractRecord) -> LoanContract:
        """Convert an ORM LoanContractRecord into a pure LoanContract domain model."""
        policy = record.calculation_policy
        fees = tuple(
            ContractFee(
                fee_code=f.fee_code,
                fee_type=FeeType(f.fee_type),
                amount=f.amount,
                currency=f.currency,
                description=f.description,
            )
            for f in record.applicable_fees
        )
        return LoanContract(
            contract_id=record.contract_id,
            principal_amount=record.principal_amount,
            annual_interest_rate=record.annual_interest_rate,
            tenure_months=record.tenure_months,
            disbursement_date=record.disbursement_date,
            first_payment_date=record.first_payment_date,
            payment_frequency=PaymentFrequency(record.payment_frequency),
            currency=record.currency,
            day_count_convention=DayCountConvention(policy.day_count_convention),
            rounding_policy=RoundingPolicy(
                rounding_mode=RoundingMode(policy.rounding_mode),
                monetary_precision=policy.monetary_precision,
            ),
            payment_allocation_order=PaymentAllocationOrder(
                policy.payment_allocation_order
            ),
            applicable_fees=fees,
            policy_version=policy.policy_version,
        )
