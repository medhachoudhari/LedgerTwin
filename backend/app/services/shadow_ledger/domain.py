"""Pure domain models for independent Shadow Ledger reconstruction."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum


class ShadowEventType(str, Enum):
    """Expected contractual event types derived solely from loan terms."""

    DISBURSEMENT = "DISBURSEMENT"
    CONTRACTUAL_FEE = "CONTRACTUAL_FEE"
    SCHEDULED_EMI = "SCHEDULED_EMI"


class ShadowLedgerStatus(str, Enum):
    """Status of a Shadow Ledger generation run."""

    COMPLETED = "COMPLETED"


@dataclass(frozen=True)
class ShadowLedgerEvent:
    """Single expected contractual event on the independent Shadow Ledger."""

    event_id: str
    contract_id: str
    event_sequence: int
    event_date: date
    event_type: ShadowEventType
    expected_amount: Decimal
    principal_component: Decimal | None
    interest_component: Decimal | None
    opening_principal_balance: Decimal
    closing_principal_balance: Decimal
    rounding_adjustment: Decimal
    currency: str
    policy_version: str
    schedule_reference: str
    instalment_number: int | None
    fee_code: str | None
    description: str
    created_at: datetime


@dataclass(frozen=True)
class ShadowLedgerRun:
    """Immutable, reproducible Shadow Ledger reconstruction run."""

    run_id: str
    contract_id: str
    generated_at: datetime
    policy_version: str
    schedule_run_id: int | None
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
    events: tuple[ShadowLedgerEvent, ...]
