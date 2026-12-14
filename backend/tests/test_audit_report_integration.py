"""Integration tests for Phase 4 Stage 4 discrepancies and AuditReportService."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.config import (
    DayCountConvention,
    PaymentAllocationOrder,
    RoundingMode,
    Settings,
)
from app.core.exceptions import ReconciliationError, ResourceNotFoundError
from app.database import create_db_engine, init_db
from app.services.audit import (
    AuditReportService,
    AuditStage,
    ReviewerDecisionStatus,
)
from app.services.contract import ContractValidationService
from app.services.contract.repository import ContractRepository
from app.services.discrepancy import ExceptionType
from app.services.reconciliation import (
    ExcessPaymentHandling,
    ReconciliationPolicyConfig,
    ReconciliationRepository,
    ReconciliationService,
    ReconciliationStatus,
)
from app.services.shadow_ledger import ShadowLedgerRepository, ShadowLedgerService
from app.services.transactions import (
    PostedTransaction,
    TransactionIngestionService,
    TransactionRepository,
    TransactionType,
)


def _to_domain_transactions(records) -> list[PostedTransaction]:
    return [
        PostedTransaction(
            transaction_id=r.transaction_id,
            contract_id=r.contract_id,
            external_reference=r.external_reference,
            transaction_date=r.transaction_date,
            value_date=r.value_date,
            transaction_type=TransactionType(r.transaction_type),
            amount=r.amount,
            currency=r.currency,
            description=r.description,
            source_file=r.source_file,
            source_row_number=r.source_row_number,
            ingestion_batch_id=r.ingestion_batch_id,
            row_fingerprint=r.row_fingerprint,
            created_at=r.created_at,
        )
        for r in records
    ]


def _policy(
    *,
    excess_payment_handling: ExcessPaymentHandling = (
        ExcessPaymentHandling.HOLD_UNALLOCATED
    ),
) -> ReconciliationPolicyConfig:
    return ReconciliationPolicyConfig(
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_mode=RoundingMode.ROUND_HALF_UP,
        monetary_precision=2,
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        grace_period_days=3,
        amount_tolerance=Decimal("0.01"),
        date_tolerance_days=1,
        excess_payment_handling=excess_payment_handling,
    )


def _assert_no_floats(obj: object) -> None:
    assert not isinstance(obj, float), f"Unexpected binary float in serialized report: {obj!r}"
    if isinstance(obj, dict):
        for val in obj.values():
            _assert_no_floats(val)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _assert_no_floats(item)


def test_audit_report_preserves_history_evidence_policy_and_reviewer_decisions(
    test_settings: Settings,
) -> None:
    """Verify full DB persistence of exceptions, immutable history, reviewer decisions, and explainable report."""
    root_dir = Path(__file__).resolve().parents[2]
    contract_json = json.loads(
        (root_dir / "data" / "synthetic" / "synthetic_fixed_rate_loan_001.json").read_text(
            encoding="utf-8"
        )
    )["contract"]
    csv_bytes = (
        root_dir / "data" / "synthetic" / "synthetic_statement_500k_36m.csv"
    ).read_bytes()

    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            contract = ContractValidationService().build_validated_contract(
                contract_id=contract_json["contract_id"],
                principal_amount=Decimal(contract_json["principal_amount"]),
                annual_interest_rate=Decimal(contract_json["annual_interest_rate"]),
                tenure_months=contract_json["tenure_months"],
                disbursement_date=date.fromisoformat(contract_json["disbursement_date"]),
                first_payment_date=date.fromisoformat(contract_json["first_payment_date"]),
                payment_frequency=contract_json["payment_frequency"],
                currency=contract_json["currency"],
                day_count_convention=contract_json["day_count_convention"],
                rounding_mode=contract_json["rounding_policy"]["rounding_mode"],
                monetary_precision=contract_json["rounding_policy"]["monetary_precision"],
                payment_allocation_order=contract_json["payment_allocation_order"],
            )
            contract_rec = ContractRepository(session).create(contract)
            shadow_run = ShadowLedgerService().generate_shadow_ledger(contract)
            shadow_rec = ShadowLedgerRepository(session).save_run(contract_rec, shadow_run)

            ingest_res = TransactionIngestionService().ingest_csv_bytes(
                raw_bytes=csv_bytes,
                source_filename="synthetic_statement_500k_36m.csv",
                contract=contract,
            )
            batch_rec = TransactionRepository(session).save_ingestion_result(
                contract_rec, ingest_res
            )
            posted_txs = _to_domain_transactions(batch_rec.transactions)

            recon_svc = ReconciliationService()
            recon_repo = ReconciliationRepository(session)
            audit_svc = AuditReportService(session)

            # Historical Run 1: HOLD_UNALLOCATED
            res_1 = recon_svc.run_reconciliation(
                contract=contract,
                shadow_run=shadow_run,
                transactions=posted_txs,
                policy=_policy(excess_payment_handling=ExcessPaymentHandling.HOLD_UNALLOCATED),
                as_of_date=date(2026, 7, 1),
                ingestion_batch_id=batch_rec.batch_id,
                run_id="REC-S4-HIST-001",
            )
            assert res_1.exception_count > 0
            assert len(res_1.exceptions) == res_1.exception_count
            recon_repo.save_run(
                contract_rec,
                shadow_rec,
                res_1,
                audit_entries=res_1.audit_logs,
            )

            # Historical Run 2 (latest): PRINCIPAL_CURTAILMENT
            res_2 = recon_svc.run_reconciliation(
                contract=contract,
                shadow_run=shadow_run,
                transactions=posted_txs,
                policy=_policy(
                    excess_payment_handling=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT
                ),
                as_of_date=date(2026, 7, 1),
                ingestion_batch_id=batch_rec.batch_id,
                run_id="REC-S4-CURR-002",
            )
            saved_2 = recon_repo.save_run(
                contract_rec,
                shadow_rec,
                res_2,
                audit_entries=res_2.audit_logs,
            )

            # Record immutable reviewer decisions on both exception-level and run-level
            first_exc_id = saved_2.exceptions[0].exception_id
            d1 = audit_svc.record_reviewer_decision(
                run_id="REC-S4-CURR-002",
                reviewer_id="auditor.meera",
                decision_status=ReviewerDecisionStatus.LENDER_ADJUSTMENT_REQUESTED,
                rationale="Requested lender fee reversal note for unconfigured charge.",
                exception_id=first_exc_id,
                evidence_notes={"ticket_ref": "OPS-441"},
            )
            d2 = audit_svc.record_reviewer_decision(
                run_id="REC-S4-CURR-002",
                reviewer_id="lead.arjun",
                decision_status=ReviewerDecisionStatus.ESCALATED_FOR_AUDIT_REVIEW,
                rationale="Escalated full statement variance package for senior audit sign-off.",
            )

            # Invalid cross-run/nonexistent exception_id must fail cleanly
            with pytest.raises(ResourceNotFoundError):
                audit_svc.record_reviewer_decision(
                    run_id="REC-S4-CURR-002",
                    reviewer_id="auditor.meera",
                    decision_status=ReviewerDecisionStatus.ACKNOWLEDGED,
                    rationale="Invalid link check",
                    exception_id="EXC-DOES-NOT-EXIST",
                )

            # Generate full explainable audit report on latest run (and record REPORT_GENERATION)
            report = audit_svc.generate_report(
                "REC-S4-CURR-002", record_audit_event=True
            )

            assert report.reconciliation_run_id == "REC-S4-CURR-002"
            assert report.status == ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS.value
            assert report.is_latest_run is True
            assert report.counts["exception_count"] == len(report.discrepancies)
            assert report.reconciliation_policy_snapshot["excess_payment_handling"] == (
                "PRINCIPAL_CURTAILMENT"
            )
            assert report.contract_calculation_policy["day_count_convention"] == (
                "EQUAL_MONTHLY"
            )
            assert report.shadow_ledger_summary["shadow_ledger_run_id"] == shadow_run.run_id
            assert len(report.calculation_history) == 2
            assert [h["run_id"] for h in report.calculation_history] == [
                "REC-S4-CURR-002",
                "REC-S4-HIST-001",
            ]
            assert report.calculation_history[1]["shadow_ledger_run_id"] == shadow_run.run_id
            assert report.calculation_history[1]["is_latest"] is False

            # Check discrepancies preserve links and explanations
            for item in report.discrepancies:
                assert item["explanation"]
                assert item["confidence_level"] in {"EXACT", "HIGH", "MEDIUM", "LOW", "NONE"}
                assert "balance_point_references" in item["evidence"]
                assert "fraud" not in str(item["explanation"]).lower() or "not classified as fraud" in str(item["explanation"]).lower()

            # Verify immutable reviewer decisions were appended without overwriting each other
            assert [d.decision_id for d in report.reviewer_decisions] == [
                d1.decision_id,
                d2.decision_id,
            ]
            stages = [entry.stage for entry in report.audit_trail]
            assert AuditStage.INPUT_BINDING in stages
            assert AuditStage.TRANSACTION_MATCHING in stages
            assert AuditStage.DYNAMIC_BALANCE_REPLAY in stages
            assert AuditStage.EXCEPTION_CLASSIFICATION in stages
            assert AuditStage.REVIEWER_DECISION in stages
            assert AuditStage.REPORT_GENERATION in stages

            assert "do not constitute a fraud allegation" in report.methodology_notice
            report_dict = report.to_dict()
            _assert_no_floats(report_dict)

            # Historical Run 1 remains untouched & independently reportable
            hist_report = audit_svc.generate_report("REC-S4-HIST-001")
            assert hist_report.is_latest_run is False
            assert (
                hist_report.reconciliation_policy_snapshot["excess_payment_handling"]
                == "HOLD_UNALLOCATED"
            )
            assert hist_report.reviewer_decisions == ()
    finally:
        db_engine.dispose()


def test_audit_report_in_memory_mode_and_db_required_guard() -> None:
    """Verify AuditReportService.build_report_from_result works without DB and guards DB methods."""
    contract = ContractValidationService().build_validated_contract(
        contract_id="SYNTH-INMEM-001",
        principal_amount=Decimal("500000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=12,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency="MONTHLY",
        currency="INR",
        day_count_convention="EQUAL_MONTHLY",
        rounding_mode="ROUND_HALF_UP",
        monetary_precision=2,
        payment_allocation_order="FEES_INTEREST_PRINCIPAL",
    )
    shadow = ShadowLedgerService().generate_shadow_ledger(contract)
    result = ReconciliationService().run_reconciliation(
        contract=contract,
        shadow_run=shadow,
        transactions=[],
        policy=_policy(),
        as_of_date=date(2026, 2, 10),
    )

    in_mem_report = AuditReportService.build_report_from_result(
        contract=contract,
        shadow_run=shadow,
        result=result,
    )
    assert in_mem_report.exception_breakdown_by_type[
        ExceptionType.MISSING_PAYMENT.value
    ] == 1
    assert in_mem_report.summary_balances["expected_closing_balance"] == Decimal(
        "460208.73"
    )
    _assert_no_floats(in_mem_report.to_dict())

    svc_no_db = AuditReportService()
    with pytest.raises(ReconciliationError, match="database Session"):
        svc_no_db.generate_report("REC-ANY")
