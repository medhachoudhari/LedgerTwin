"""REST API endpoints for independent Shadow Ledger generation and inspection."""

import json

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.exceptions import ResourceNotFoundError
from app.database.session import get_db
from app.models.loan_contract import LoanContractRecord
from app.models.shadow_ledger import ShadowLedgerRunRecord
from app.schemas.shadow_ledger import (
    ShadowLedgerEventResponse,
    ShadowLedgerResponse,
    ShadowLedgerRunListResponse,
    ShadowLedgerRunSummaryResponse,
)
from app.services.amortization.domain import AmortizationSchedule
from app.services.amortization.repository import AmortizationRepository
from app.services.amortization.service import AmortizationService
from app.services.contract.repository import ContractRepository
from app.services.shadow_ledger.domain import ShadowEventType, ShadowLedgerStatus
from app.services.shadow_ledger.repository import ShadowLedgerRepository
from app.services.shadow_ledger.service import ShadowLedgerService

contract_shadow_ledger_router = APIRouter(
    prefix="/contracts", tags=["Shadow Ledger"]
)
shadow_ledger_runs_router = APIRouter(
    prefix="/shadow-ledger", tags=["Shadow Ledger"]
)


def _to_run_summary(record: ShadowLedgerRunRecord) -> ShadowLedgerRunSummaryResponse:
    return ShadowLedgerRunSummaryResponse(
        run_id=record.run_id,
        contract_id=record.contract_id,
        generated_at=record.generated_at,
        calculation_policy_id=record.calculation_policy_id,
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
        is_latest=record.is_latest,
    )


def _to_shadow_ledger_response(
    record: ShadowLedgerRunRecord,
) -> ShadowLedgerResponse:
    summary = _to_run_summary(record)
    events = [
        ShadowLedgerEventResponse(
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
    ]
    return ShadowLedgerResponse(**summary.model_dump(), events=events)


def _resolve_matching_schedule_run_id(
    db: Session,
    contract_record: LoanContractRecord,
    fresh_schedule: AmortizationSchedule,
) -> int:
    """Reuse an existing matching schedule run or persist a new one."""
    amort_repo = AmortizationRepository(db)
    try:
        latest = amort_repo.get_latest_schedule_for_contract(contract_record.contract_id)
    except ResourceNotFoundError:
        saved = amort_repo.save_schedule(contract_record, fresh_schedule)
        return saved.id

    matches_contract = (
        latest.calculation_policy_id == contract_record.calculation_policy_id
        and latest.emi_amount == fresh_schedule.emi_amount
        and latest.total_principal == fresh_schedule.total_principal
        and latest.total_interest == fresh_schedule.total_interest
        and len(latest.items) == len(fresh_schedule.items)
        and (
            not latest.items
            or latest.items[0].due_date == fresh_schedule.items[0].due_date
        )
    )
    if matches_contract:
        return latest.id

    saved = amort_repo.save_schedule(contract_record, fresh_schedule)
    return saved.id


@contract_shadow_ledger_router.post(
    "/{contract_id}/shadow-ledger/generate",
    response_model=ShadowLedgerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Independently generate and persist a Shadow Ledger run for a contract",
)
def generate_shadow_ledger(
    contract_id: str,
    db: Session = Depends(get_db),
) -> ShadowLedgerResponse:
    """Reconstruct expected contractual ledger events independent of lender statements."""
    contract_repo = ContractRepository(db)
    contract_record = contract_repo.get_record_by_contract_id(contract_id)
    domain_contract = contract_repo.to_domain(contract_record)

    amort_service = AmortizationService()
    expected_schedule = amort_service.build_expected_schedule(domain_contract)
    schedule_run_id = _resolve_matching_schedule_run_id(
        db, contract_record, expected_schedule
    )

    shadow_service = ShadowLedgerService(amortization_service=amort_service)
    shadow_run = shadow_service.generate_shadow_ledger(
        domain_contract,
        schedule=expected_schedule,
        schedule_run_id=schedule_run_id,
    )

    shadow_repo = ShadowLedgerRepository(db)
    run_record = shadow_repo.save_run(contract_record, shadow_run)
    return _to_shadow_ledger_response(run_record)


@contract_shadow_ledger_router.get(
    "/{contract_id}/shadow-ledger",
    response_model=ShadowLedgerResponse,
    summary="Retrieve the latest Shadow Ledger run and events for a contract",
)
def get_latest_shadow_ledger(
    contract_id: str,
    db: Session = Depends(get_db),
) -> ShadowLedgerResponse:
    """Fetch the latest generated Shadow Ledger run for a contract."""
    shadow_repo = ShadowLedgerRepository(db)
    run_record = shadow_repo.get_latest_run_for_contract(contract_id)
    return _to_shadow_ledger_response(run_record)


@contract_shadow_ledger_router.get(
    "/{contract_id}/shadow-ledger/runs",
    response_model=ShadowLedgerRunListResponse,
    summary="List all historical Shadow Ledger runs for a contract",
)
def list_shadow_ledger_runs(
    contract_id: str,
    db: Session = Depends(get_db),
) -> ShadowLedgerRunListResponse:
    """Return all preserved Shadow Ledger runs for a contract newest-first."""
    shadow_repo = ShadowLedgerRepository(db)
    records = shadow_repo.list_runs_for_contract(contract_id)
    return ShadowLedgerRunListResponse(
        contract_id=contract_id,
        total_runs=len(records),
        runs=[_to_run_summary(rec) for rec in records],
    )


@shadow_ledger_runs_router.get(
    "/runs/{run_id}",
    response_model=ShadowLedgerResponse,
    summary="Retrieve a specific historical Shadow Ledger run by run_id",
)
def get_shadow_ledger_run(
    run_id: str,
    db: Session = Depends(get_db),
) -> ShadowLedgerResponse:
    """Fetch any historical or latest Shadow Ledger run and its events by run_id."""
    shadow_repo = ShadowLedgerRepository(db)
    record = shadow_repo.get_run_by_id(run_id)
    return _to_shadow_ledger_response(record)
