"""Integration tests connecting Phase 1–3 SQLite data, matching engine, and Phase 4 persistence."""

from datetime import date, datetime, timezone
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
from app.services.audit import AuditLogEntry, AuditStage
from app.services.contract import ContractValidationService
from app.services.contract.repository import ContractRepository
from app.services.matching import MatchStatus, TransactionMatchingService
from app.services.reconciliation import (
    ReconciliationPolicyConfig,
    ReconciliationRepository,
    ReconciliationResult,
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


def test_matching_engine_with_synthetic_csv_and_sqlite_persistence(
    test_settings: Settings,
) -> None:
    """Verify end-to-end matching on synthetic_statement_500k_36m.csv and persistence."""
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
            # 1. Create contract (Phase 1)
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

            # 2. Generate Shadow Ledger (Phase 3)
            shadow_run = ShadowLedgerService().generate_shadow_ledger(contract)
            shadow_record = ShadowLedgerRepository(session).save_run(
                contract_record, shadow_run
            )

            # 3. Ingest synthetic CSV (Phase 2)
            ingest_res = TransactionIngestionService().ingest_csv_bytes(
                raw_bytes=csv_bytes,
                source_filename="synthetic_statement_500k_36m.csv",
                contract=contract,
            )
            TransactionRepository(session).save_ingestion_result(
                contract_record, ingest_res
            )
            persisted_txs = TransactionRepository(session).list_transactions(
                contract.contract_id
            )
            domain_txs = _to_domain_transactions(persisted_txs)

            # 4. Run Deterministic Matching (Phase 4 Stage 2)
            policy = ReconciliationPolicyConfig(
                currency="INR",
                day_count_convention=DayCountConvention.EQUAL_MONTHLY,
                rounding_mode=RoundingMode.ROUND_HALF_UP,
                monetary_precision=2,
                payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
                grace_period_days=0,
                amount_tolerance=Decimal("0.01"),
                date_tolerance_days=0,
            )
            match_result = TransactionMatchingService().match_transactions(
                contract=contract,
                shadow_run=shadow_run,
                transactions=domain_txs,
                policy=policy,
                as_of_date=date(2026, 5, 15),
            )

            # Synthetic CSV valid rows:
            # - 2026-02-01 PAYMENT 16133.59 (EXACT -> Inst 1)
            # - 2026-03-01 PAYMENT 16133.59 (EXACT -> Inst 2)
            # - 2026-04-01 PAYMENT 10000.00 (PARTIAL -> Inst 3)
            # - 2026-05-02 REVERSAL 10000.00 (unique exact-amount reverses 2026-04-01 partial!)
            # - 2026-05-05 FEE_CHARGE 500.00 (UNMATCHED_POSTED unexpected charge)
            # - Inst 3 (2026-04-01) and Inst 4 (2026-05-01) are UNMATCHED_EXPECTED as of 2026-05-15
            # - Remaining 32 future instalments (2026-06-01..2029-01-01) are NOT_YET_DUE
            assert match_result.unmatched_expected_count == 2
            assert match_result.not_yet_due_count == 32
            assert match_result.unmatched_posted_count == 1
            assert len(match_result.reversed_transaction_uids) == 1

            # 5. Persist match outcomes via Phase 4 Repository
            now = datetime.now(timezone.utc)
            rec_result = ReconciliationResult(
                run_id="REC-MATCH-INT-01",
                contract_id=contract.contract_id,
                shadow_ledger_run_id=shadow_run.run_id,
                policy_version="1.0.0",
                as_of_date=date(2026, 5, 15),
                policy_config=policy,
                status=ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS,
                total_expected_events=match_result.total_expected_events,
                total_posted_transactions=match_result.total_posted_transactions,
                matched_count=match_result.matched_count,
                unmatched_expected_count=match_result.unmatched_expected_count,
                unmatched_posted_count=match_result.unmatched_posted_count,
                exception_count=0,
                expected_closing_balance=Decimal("0.00"),
                reconstructed_closing_balance=Decimal("0.00"),
                balance_difference=Decimal("0.00"),
                started_at=now,
                completed_at=now,
                matches=match_result.matches,
            )
            audit_entry = AuditLogEntry(
                audit_id="AUD-MATCH-01",
                stage=AuditStage.TRANSACTION_MATCHING,
                message="Completed deterministic matching stage.",
                created_at=now,
            )
            rec_repo = ReconciliationRepository(session)
            saved_run = rec_repo.save_run(
                contract_record, shadow_record, rec_result, audit_entries=(audit_entry,)
            )
            assert len(saved_run.matches) == len(match_result.matches)

            exact_db = rec_repo.list_matches_for_run(
                "REC-MATCH-INT-01", match_status=MatchStatus.EXACT
            )
            assert len(exact_db) == 2
            assert all(m.matched_amount == Decimal("16133.59") for m in exact_db)
            assert all(
                "synthetic_statement_500k_36m.csv" in m.notes for m in exact_db
            )
    finally:
        db_engine.dispose()
