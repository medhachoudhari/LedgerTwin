"""REST API endpoints for loan contract registration and amortisation schedules."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.config import (
    DayCountConvention,
    PaymentAllocationOrder,
    RoundingMode,
    Settings,
    get_settings,
)
from app.database.session import get_db
from app.models.auth import UserRecord
from app.models.amortization import AmortizationScheduleRunRecord
from app.models.loan_contract import LoanContractRecord
from app.routes.deps import get_optional_user
from app.schemas.amortization import (
    AmortizationScheduleResponse,
    ScheduleItemResponse,
)
from app.schemas.contract import (
    ContractCreateRequest,
    ContractFeeResponse,
    ContractPolicySnapshotResponse,
    ContractResponse,
)
from app.services.amortization.repository import AmortizationRepository
from app.services.amortization.service import AmortizationService
from app.services.contract.domain import PaymentFrequency
from app.services.contract.repository import ContractRepository
from app.services.contract.service import ContractValidationService

router = APIRouter(prefix="/contracts", tags=["Contracts & Amortisation"])


def _to_contract_response(record: LoanContractRecord) -> ContractResponse:
    policy = record.calculation_policy
    return ContractResponse(
        contract_id=record.contract_id,
        loan_type=record.loan_type,
        principal_amount=record.principal_amount,
        annual_interest_rate=record.annual_interest_rate,
        tenure_months=record.tenure_months,
        disbursement_date=record.disbursement_date,
        first_payment_date=record.first_payment_date,
        payment_frequency=PaymentFrequency(record.payment_frequency),
        currency=record.currency,
        calculation_policy=ContractPolicySnapshotResponse(
            id=policy.id,
            policy_version=policy.policy_version,
            currency=policy.currency,
            day_count_convention=DayCountConvention(policy.day_count_convention),
            rounding_mode=RoundingMode(policy.rounding_mode),
            monetary_precision=policy.monetary_precision,
            payment_allocation_order=PaymentAllocationOrder(
                policy.payment_allocation_order
            ),
            grace_period_days=policy.grace_period_days,
            amount_tolerance=policy.amount_tolerance,
            date_tolerance_days=policy.date_tolerance_days,
        ),
        applicable_fees=[
            ContractFeeResponse.model_validate(fee) for fee in record.applicable_fees
        ],
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_schedule_response(
    run: AmortizationScheduleRunRecord,
) -> AmortizationScheduleResponse:
    contract = run.contract
    policy = run.calculation_policy
    return AmortizationScheduleResponse(
        schedule_run_id=run.id,
        contract_id=contract.contract_id,
        loan_type=contract.loan_type,
        calculation_policy_id=run.calculation_policy_id,
        policy_version=run.policy_version,
        day_count_convention=DayCountConvention(policy.day_count_convention),
        rounding_mode=RoundingMode(policy.rounding_mode),
        monetary_precision=policy.monetary_precision,
        payment_frequency=PaymentFrequency(contract.payment_frequency),
        currency=contract.currency,
        principal_amount=contract.principal_amount,
        annual_interest_rate=contract.annual_interest_rate,
        tenure_months=contract.tenure_months,
        emi_amount=run.emi_amount,
        total_interest=run.total_interest,
        total_principal=run.total_principal,
        total_payable=run.total_payable,
        final_instalment_adjustment=run.final_instalment_adjustment,
        generated_at=run.created_at,
        items=[
            ScheduleItemResponse(
                instalment_number=item.instalment_number,
                due_date=item.due_date,
                opening_balance=item.opening_balance,
                scheduled_payment=item.scheduled_payment,
                principal_component=item.principal_component,
                interest_component=item.interest_component,
                closing_balance=item.closing_balance,
                rounding_adjustment=item.rounding_adjustment,
            )
            for item in run.items
        ],
    )


@router.post(
    "",
    response_model=ContractResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Validate and register a fixed-rate loan contract",
)
def create_contract(
    payload: ContractCreateRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserRecord | None = Depends(get_optional_user),
) -> ContractResponse:
    """Validate explicit loan contract parameters and persist the contract + policy."""
    validator = ContractValidationService()
    fees = [
        validator.build_fee(
            fee_code=f.fee_code,
            fee_type=f.fee_type,
            amount=f.amount,
            currency=f.currency,
            description=f.description,
        )
        for f in payload.applicable_fees
    ]
    domain_contract = validator.build_validated_contract(
        contract_id=payload.contract_id,
        principal_amount=payload.principal_amount,
        annual_interest_rate=payload.annual_interest_rate,
        tenure_months=payload.tenure_months,
        disbursement_date=payload.disbursement_date,
        first_payment_date=payload.first_payment_date,
        payment_frequency=payload.payment_frequency,
        currency=payload.currency,
        day_count_convention=payload.day_count_convention,
        rounding_mode=payload.rounding_policy.rounding_mode,
        monetary_precision=payload.rounding_policy.monetary_precision,
        payment_allocation_order=payload.payment_allocation_order,
        applicable_fees=fees,
    )

    repo = ContractRepository(db)
    record = repo.create(
        domain_contract,
        grace_period_days=settings.default_grace_period_days,
        amount_tolerance=settings.default_amount_tolerance,
        date_tolerance_days=settings.default_date_tolerance_days,
        actor_id=user.email if user else "system",
    )
    return _to_contract_response(record)


@router.get(
    "/{contract_id}",
    response_model=ContractResponse,
    summary="Retrieve a registered loan contract",
)
def get_contract(
    contract_id: str,
    db: Session = Depends(get_db),
) -> ContractResponse:
    """Fetch a persisted loan contract and its bound calculation policy."""
    repo = ContractRepository(db)
    record = repo.get_record_by_contract_id(contract_id)
    return _to_contract_response(record)


@router.post(
    "/{contract_id}/amortization",
    response_model=AmortizationScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate and persist the expected amortisation schedule",
)
def generate_amortization_schedule(
    contract_id: str,
    db: Session = Depends(get_db),
) -> AmortizationScheduleResponse:
    """Compute an independent contractual repayment schedule and persist the run."""
    contract_repo = ContractRepository(db)
    contract_record = contract_repo.get_record_by_contract_id(contract_id)
    domain_contract = contract_repo.to_domain(contract_record)

    engine = AmortizationService()
    schedule = engine.build_expected_schedule(domain_contract)

    amort_repo = AmortizationRepository(db)
    run_record = amort_repo.save_schedule(contract_record, schedule)
    return _to_schedule_response(run_record)


@router.get(
    "/{contract_id}/schedule",
    response_model=AmortizationScheduleResponse,
    summary="Retrieve the latest persisted amortisation schedule for a contract",
)
def get_amortization_schedule(
    contract_id: str,
    db: Session = Depends(get_db),
) -> AmortizationScheduleResponse:
    """Fetch the latest generated amortisation schedule for a loan contract."""
    amort_repo = AmortizationRepository(db)
    run_record = amort_repo.get_latest_schedule_for_contract(contract_id)
    return _to_schedule_response(run_record)
