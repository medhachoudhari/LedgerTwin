"""Integration tests for Phase 4 Stage 3 reconciliation with SQLite persistence."""

from datetime import date, datetime
from decimal import Decimal
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import (
    DayCountConvention,
    PaymentAllocationOrder,
    RoundingMode,
    Settings,
)
from app.database import create_db_engine, init_db
from app.services.audit import AuditRepository, AuditStage
from app.services.contract import ContractValidationService
from app.services.contract.repository import ContractRepository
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


def _default_policy(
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
        grace_period_days=0,
        amount_tolerance=Decimal("0.01"),
        date_tolerance_days=0,
        excess_payment_handling=excess_payment_handling,
    )


def test_stage3_full_pipeline_synthetic_csv_and_historical_runs(
    test_settings: Settings,
) -> None:
    """Verify full SQLite round-trip: Contract -> Shadow Ledger -> CSV -> Reconciliation -> DB + Audit."""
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
            validator = ContractValidationService()
            contract = validator.build_validated_contract(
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
            contract_record = ContractRepository(session).create(contract)

            shadow_run = ShadowLedgerService().generate_shadow_ledger(contract)
            shadow_record = ShadowLedgerRepository(session).save_run(
                contract_record, shadow_run
            )

            ingest_res = TransactionIngestionService().ingest_csv_bytes(
                raw_bytes=csv_bytes,
                source_filename="synthetic_statement_500k_36m.csv",
                contract=contract,
            )
            batch_record = TransactionRepository(session).save_ingestion_result(
                contract_record, ingest_res
            )
            posted_txs = _to_domain_transactions(batch_record.transactions)

            recon_service = ReconciliationService()
            recon_repo = ReconciliationRepository(session)
            audit_repo = AuditRepository(session)

            # Run 1: HOLD_UNALLOCATED as of 2026-07-01
            result_1 = recon_service.run_reconciliation(
                contract=contract,
                shadow_run=shadow_run,
                transactions=posted_txs,
                policy=_default_policy(
                    excess_payment_handling=ExcessPaymentHandling.HOLD_UNALLOCATED
                ),
                as_of_date=date(2026, 7, 1),
                ingestion_batch_id=batch_record.batch_id,
                run_id="REC-STAGE3-HOLD-001",
            )
            saved_1 = recon_repo.save_run(
                contract_record,
                shadow_record,
                result_1,
                audit_entries=result_1.audit_logs,
            )

            # Run 2: PRINCIPAL_CURTAILMENT on the same data preserves Run 1 cleanly
            result_2 = recon_service.run_reconciliation(
                contract=contract,
                shadow_run=shadow_run,
                transactions=posted_txs,
                policy=_default_policy(
                    excess_payment_handling=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT
                ),
                as_of_date=date(2026, 7, 1),
                ingestion_batch_id=batch_record.batch_id,
                run_id="REC-STAGE3-CURT-002",
            )
            recon_repo.save_run(
                contract_record,
                shadow_record,
                result_2,
                audit_entries=result_2.audit_logs,
            )
            session.commit()

            all_runs = recon_repo.list_runs_for_contract(contract.contract_id)
            assert [r.run_id for r in all_runs] == [
                "REC-STAGE3-CURT-002",
                "REC-STAGE3-HOLD-001",
            ]

            loaded_1 = recon_repo.get_run_by_id("REC-STAGE3-HOLD-001")
            assert loaded_1.status == ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS.value
            assert loaded_1.expected_closing_balance == saved_1.expected_closing_balance
            assert loaded_1.reconstructed_closing_balance == saved_1.reconstructed_closing_balance
            assert len(recon_repo.list_balance_points_for_run("REC-STAGE3-HOLD-001")) == len(
                result_1.balance_points
            )

            logs_1 = audit_repo.list_logs_for_run("REC-STAGE3-HOLD-001")
            assert any(
                log.stage == AuditStage.DYNAMIC_BALANCE_REPLAY.value for log in logs_1
            )
    finally:
        db_engine.dispose()


def test_stage3_clean_csv_reconciles_with_zero_variance_in_sqlite(
    test_settings: Settings,
) -> None:
    """Verify clean synthetic CSV produces RECONCILED_CLEAN and 0.00 balance difference in SQLite."""
    validator = ContractValidationService()
    contract = validator.build_validated_contract(
        contract_id="SYNTH-CLEAN-STAGE3",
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
    shadow_run = ShadowLedgerService().generate_shadow_ledger(contract)
    emi_events = [
        ev for ev in shadow_run.events if ev.event_type.value == "SCHEDULED_EMI"
    ][:3]
    csv_lines = [
        "external_reference,transaction_date,transaction_type,amount,currency,description"
    ]
    for idx, ev in enumerate(emi_events, start=1):
        csv_lines.append(
            f"UTR-CLN-{idx},{ev.event_date.isoformat()},PAYMENT,{ev.expected_amount},INR,EMI {idx}"
        )
    csv_bytes = "\n".join(csv_lines).encode("utf-8")

    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            contract_record = ContractRepository(session).create(contract)
            shadow_record = ShadowLedgerRepository(session).save_run(
                contract_record, shadow_run
            )
            ingest_res = TransactionIngestionService().ingest_csv_bytes(
                raw_bytes=csv_bytes,
                source_filename="clean_3m.csv",
                contract=contract,
            )
            batch_record = TransactionRepository(session).save_ingestion_result(
                contract_record, ingest_res
            )
            posted_txs = _to_domain_transactions(batch_record.transactions)

            result = ReconciliationService().run_reconciliation(
                contract=contract,
                shadow_run=shadow_run,
                transactions=posted_txs,
                policy=_default_policy(),
                as_of_date=date(2026, 4, 1),
                ingestion_batch_id=batch_record.batch_id,
                run_id="REC-CLEAN-3M",
            )
            saved = ReconciliationRepository(session).save_run(
                contract_record,
                shadow_record,
                result,
                audit_entries=result.audit_logs,
            )
            session.commit()

            assert saved.status == ReconciliationStatus.RECONCILED_CLEAN.value
            assert saved.balance_difference == Decimal("0.000000")
            assert saved.expected_closing_balance == saved.reconstructed_closing_balance
            last_pt = result.balance_points[-1]
            assert last_pt.unapplied_credit == Decimal("0.00")
            assert last_pt.advance_instalment_reserve == Decimal("0.00")
            assert last_pt.unreconciled_reversal_debit == Decimal("0.00")
            assert last_pt.unreconciled_refund_debit == Decimal("0.00")
    finally:
        db_engine.dispose()
