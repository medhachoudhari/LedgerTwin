"""Independent Shadow Ledger generation engine (Phase 3)."""

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from uuid import uuid4

from app.services.amortization.domain import AmortizationSchedule
from app.services.amortization.service import AmortizationService
from app.services.contract.domain import FeeType, LoanContract
from app.services.contract.service import ContractValidationService
from app.services.shadow_ledger.domain import (
    ShadowEventType,
    ShadowLedgerEvent,
    ShadowLedgerRun,
    ShadowLedgerStatus,
)
from app.utils.decimal_math import quantize_money


def build_contract_snapshot(contract: LoanContract) -> dict[str, object]:
    """Create a canonical, JSON-serializable snapshot of contract & policy terms."""
    return {
        "contract_id": contract.contract_id,
        "loan_type": "fixed_rate_amortising_loan",
        "principal_amount": format(contract.principal_amount, "f"),
        "annual_interest_rate": format(contract.annual_interest_rate, "f"),
        "tenure_months": contract.tenure_months,
        "disbursement_date": contract.disbursement_date.isoformat(),
        "first_payment_date": contract.first_payment_date.isoformat(),
        "payment_frequency": contract.payment_frequency.value,
        "currency": contract.currency,
        "day_count_convention": contract.day_count_convention.value,
        "rounding_policy": {
            "rounding_mode": contract.rounding_policy.rounding_mode.value,
            "monetary_precision": contract.rounding_policy.monetary_precision,
        },
        "payment_allocation_order": contract.payment_allocation_order.value,
        "policy_version": contract.policy_version,
        "applicable_fees": [
            {
                "fee_code": fee.fee_code,
                "fee_type": fee.fee_type.value,
                "amount": format(fee.amount, "f"),
                "currency": fee.currency,
                "description": fee.description,
            }
            for fee in contract.applicable_fees
        ],
    }


def compute_snapshot_hash(snapshot: dict[str, object]) -> str:
    """Compute deterministic SHA-256 hash over a canonical contract snapshot."""
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


class ShadowLedgerService:
    """Independently reconstructs expected loan events solely from contractual terms.

    Never reads or depends on imported lender transaction statements.
    """

    def __init__(
        self,
        contract_validator: ContractValidationService | None = None,
        amortization_service: AmortizationService | None = None,
    ) -> None:
        self._validator = contract_validator or ContractValidationService()
        self._amortization = amortization_service or AmortizationService()

    def generate_shadow_ledger(
        self,
        contract: LoanContract,
        *,
        schedule: AmortizationSchedule | None = None,
        schedule_run_id: int | None = None,
        run_id: str | None = None,
    ) -> ShadowLedgerRun:
        """Reconstruct the complete independent Shadow Ledger for a validated contract."""
        validated = self._validator.validate_contract(contract)
        expected_schedule = schedule or self._amortization.build_expected_schedule(
            validated
        )

        precision = validated.rounding_policy.monetary_precision
        r_mode = validated.rounding_policy.rounding_mode
        zero = quantize_money(Decimal("0"), precision=precision, rounding_mode=r_mode)
        principal = quantize_money(
            validated.principal_amount, precision=precision, rounding_mode=r_mode
        )

        generated_at = datetime.now(timezone.utc)
        assigned_run_id = run_id or f"SLR-{uuid4().hex[:12].upper()}"
        snapshot = build_contract_snapshot(validated)
        snapshot_hash = compute_snapshot_hash(snapshot)

        events: list[ShadowLedgerEvent] = []
        seq = 0

        # 1. Principal disbursement event on disbursement_date
        seq += 1
        events.append(
            ShadowLedgerEvent(
                event_id=f"SLE-{uuid4().hex[:16].upper()}",
                contract_id=validated.contract_id,
                event_sequence=seq,
                event_date=validated.disbursement_date,
                event_type=ShadowEventType.DISBURSEMENT,
                expected_amount=principal,
                principal_component=principal,
                interest_component=None,
                opening_principal_balance=zero,
                closing_principal_balance=principal,
                rounding_adjustment=zero,
                currency=validated.currency,
                policy_version=validated.policy_version,
                schedule_reference="DISBURSEMENT",
                instalment_number=None,
                fee_code=None,
                description="Contractual principal disbursement",
                created_at=generated_at,
            )
        )

        # 2. Unconditional origination fees (PROCESSING_FEE only); contingent fees such as
        #    LATE_PAYMENT_FEE or BOUNCE_FEE cannot be invented without a trigger event.
        total_fees = zero
        for fee in validated.applicable_fees:
            if fee.fee_type != FeeType.PROCESSING_FEE:
                continue
            fee_amount = quantize_money(
                fee.amount, precision=precision, rounding_mode=r_mode
            )
            total_fees = quantize_money(
                total_fees + fee_amount, precision=precision, rounding_mode=r_mode
            )
            seq += 1
            events.append(
                ShadowLedgerEvent(
                    event_id=f"SLE-{uuid4().hex[:16].upper()}",
                    contract_id=validated.contract_id,
                    event_sequence=seq,
                    event_date=validated.disbursement_date,
                    event_type=ShadowEventType.CONTRACTUAL_FEE,
                    expected_amount=fee_amount,
                    principal_component=None,
                    interest_component=None,
                    opening_principal_balance=principal,
                    closing_principal_balance=principal,
                    rounding_adjustment=zero,
                    currency=fee.currency,
                    policy_version=validated.policy_version,
                    schedule_reference=f"FEE:{fee.fee_code}",
                    instalment_number=None,
                    fee_code=fee.fee_code,
                    description=fee.description or f"Contractual {fee.fee_type.value}",
                    created_at=generated_at,
                )
            )

        # 3. Scheduled monthly EMI events derived from the amortisation engine
        total_items = len(expected_schedule.items)
        for item in expected_schedule.items:
            seq += 1
            ref_prefix = (
                f"RUN-{schedule_run_id}:INST-{item.instalment_number:03d}"
                if schedule_run_id is not None
                else f"INST-{item.instalment_number:03d}"
            )
            desc = (
                f"Scheduled EMI {item.instalment_number}/{total_items}"
                if item.instalment_number < total_items
                else f"Final scheduled EMI {item.instalment_number}/{total_items} "
                f"(rounding adjustment {format(item.rounding_adjustment, 'f')})"
            )
            events.append(
                ShadowLedgerEvent(
                    event_id=f"SLE-{uuid4().hex[:16].upper()}",
                    contract_id=validated.contract_id,
                    event_sequence=seq,
                    event_date=item.due_date,
                    event_type=ShadowEventType.SCHEDULED_EMI,
                    expected_amount=item.scheduled_payment,
                    principal_component=item.principal_component,
                    interest_component=item.interest_component,
                    opening_principal_balance=item.opening_balance,
                    closing_principal_balance=item.closing_balance,
                    rounding_adjustment=item.rounding_adjustment,
                    currency=validated.currency,
                    policy_version=validated.policy_version,
                    schedule_reference=ref_prefix,
                    instalment_number=item.instalment_number,
                    fee_code=None,
                    description=desc,
                    created_at=generated_at,
                )
            )

        total_payable = quantize_money(
            expected_schedule.total_payable + total_fees,
            precision=precision,
            rounding_mode=r_mode,
        )

        return ShadowLedgerRun(
            run_id=assigned_run_id,
            contract_id=validated.contract_id,
            generated_at=generated_at,
            policy_version=validated.policy_version,
            schedule_run_id=schedule_run_id,
            contract_snapshot=snapshot,
            contract_snapshot_hash=snapshot_hash,
            total_events=len(events),
            emi_amount=expected_schedule.emi_amount,
            total_expected_principal=expected_schedule.total_principal,
            total_expected_interest=expected_schedule.total_interest,
            total_expected_fees=total_fees,
            total_expected_payable=total_payable,
            final_instalment_adjustment=expected_schedule.final_instalment_adjustment,
            generation_status=ShadowLedgerStatus.COMPLETED,
            events=tuple(events),
        )
