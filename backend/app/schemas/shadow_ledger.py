"""Pydantic v2 API schemas for independent Shadow Ledger runs and events."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.services.shadow_ledger.domain import ShadowEventType, ShadowLedgerStatus


class ShadowLedgerEventResponse(BaseModel):
    """Single expected contractual event on the Shadow Ledger."""

    model_config = ConfigDict(from_attributes=True)

    event_id: str
    contract_id: str
    event_sequence: int
    event_date: date
    event_type: ShadowEventType
    expected_amount: Decimal
    principal_component: Decimal | None = None
    interest_component: Decimal | None = None
    opening_principal_balance: Decimal
    closing_principal_balance: Decimal
    rounding_adjustment: Decimal
    currency: str
    policy_version: str
    schedule_reference: str
    instalment_number: int | None = None
    fee_code: str | None = None
    description: str
    created_at: datetime


class ShadowLedgerRunSummaryResponse(BaseModel):
    """Metadata and aggregate totals for a Shadow Ledger generation run."""

    run_id: str
    contract_id: str
    generated_at: datetime
    calculation_policy_id: int
    policy_version: str
    schedule_run_id: int | None = None
    contract_snapshot: dict[str, object]
    contract_snapshot_hash: str
    total_events: int
    emi_amount: Decimal
    total_expected_principal: Decimal
    total_expected_interest: Decimal
    total_expected_fees: Decimal
    total_expected_payable: Decimal
    final_instalment_adjustment: Decimal
    generation_status: ShadowLedgerStatus
    is_latest: bool


class ShadowLedgerResponse(ShadowLedgerRunSummaryResponse):
    """Complete Shadow Ledger run including ordered expected events."""

    events: list[ShadowLedgerEventResponse]


class ShadowLedgerRunListResponse(BaseModel):
    """Historical list of Shadow Ledger generation runs for a contract."""

    contract_id: str
    total_runs: int
    runs: list[ShadowLedgerRunSummaryResponse]
