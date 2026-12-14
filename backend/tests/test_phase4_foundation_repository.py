"""Integration tests for Phase 4 ORM models, foreign keys, cascades, and repositories."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ReconciliationError, ResourceNotFoundError
from app.database import create_db_engine, init_db
from app.services.audit import AuditLogEntry, AuditRepository, AuditStage
from app.services.contract import ContractValidationService
from app.services.contract.repository import ContractRepository
from app.services.discrepancy import (
    ExceptionSeverity,
    ExceptionType,
    ReconciliationException,
)
from app.services.matching import MatchConfidence, MatchStatus, TransactionMatch
from app.services.reconciliation import (
    BalancePointSource,
    ExcessPaymentHandling,
    ReconciliationBalancePoint,
    ReconciliationPolicyConfig,
    ReconciliationRepository,
    ReconciliationResult,
    ReconciliationStatus,
)
from app.services.shadow_ledger import ShadowLedgerRepository, ShadowLedgerService
from app.services.transactions import TransactionIngestionService, TransactionRepository


def _seed_contract_shadow_and_tx(
    session: Session,
    contract_id: str,
) -> tuple[object, object, list[str], list[str]]:
    """Create a contract, Shadow Ledger run, and 2 ingested transactions."""
    validator = ContractValidationService()
    contract = validator.build_validated_contract(
        contract_id=contract_id,
        principal_amount=Decimal("500000.00"),
        annual_interest_rate=Decimal("0.10"),
        tenure_months=36,
        disbursement_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 1),
        payment_frequency="MONTHLY",
        currency="INR",
        day_count_convention="EQUAL_MONTHLY",
        rounding_mode="ROUND_HALF_UP",
        monetary_precision=2,
        payment_allocation_order="FEES_INTEREST_PRINCIPAL",
    )
    c_repo = ContractRepository(session)
    contract_record = c_repo.create(contract)

    sl_service = ShadowLedgerService()
    shadow_run = sl_service.generate_shadow_ledger(contract)
    sl_repo = ShadowLedgerRepository(session)
    shadow_record = sl_repo.save_run(contract_record, shadow_run)
    event_uids = [ev.event_id for ev in shadow_record.events]

    csv_bytes = (
        "external_reference,transaction_date,transaction_type,amount,currency,description\n"
        "UTR-01,2026-02-01,PAYMENT,16133.59,INR,EMI 1\n"
        "UTR-02,2026-03-01,PAYMENT,10000.00,INR,Partial EMI 2\n"
    ).encode("utf-8")
    tx_service = TransactionIngestionService()
    ingest_res = tx_service.ingest_csv_bytes(
        raw_bytes=csv_bytes,
        source_filename="seed.csv",
        contract=contract,
    )
    tx_repo = TransactionRepository(session)
    batch_record = tx_repo.save_ingestion_result(contract_record, ingest_res)
    tx_uids = [tx.transaction_id for tx in batch_record.transactions]

    return contract_record, shadow_record, event_uids, tx_uids


def _build_reconciliation_result(
    *,
    run_id: str,
    contract_id: str,
    shadow_run_id: str,
    event_uids: list[str],
    tx_uids: list[str],
    excess_mode: ExcessPaymentHandling = ExcessPaymentHandling.HOLD_UNALLOCATED,
) -> ReconciliationResult:
    now = datetime.now(timezone.utc)
    from app.core.config import (
        DayCountConvention,
        PaymentAllocationOrder,
        RoundingMode,
    )

    policy_cfg = ReconciliationPolicyConfig(
        currency="INR",
        day_count_convention=DayCountConvention.EQUAL_MONTHLY,
        rounding_mode=RoundingMode.ROUND_HALF_UP,
        monetary_precision=2,
        payment_allocation_order=PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL,
        grace_period_days=0,
        amount_tolerance=Decimal("0.01"),
        date_tolerance_days=0,
        excess_payment_handling=excess_mode,
    )

    m1 = TransactionMatch(
        match_id=f"{run_id}-M1",
        shadow_event_uid=event_uids[1],
        posted_transaction_uid=tx_uids[0],
        match_status=MatchStatus.EXACT,
        confidence_level=MatchConfidence.EXACT,
        matched_amount=Decimal("16133.59"),
        difference_amount=Decimal("0.00"),
        difference_days=0,
        allocated_principal=Decimal("11966.92"),
        allocated_interest=Decimal("4166.67"),
        allocated_fees=Decimal("0.00"),
        notes="Inst 1 exact payment",
    )
    m2 = TransactionMatch(
        match_id=f"{run_id}-M2",
        shadow_event_uid=event_uids[2],
        posted_transaction_uid=tx_uids[1],
        match_status=MatchStatus.PARTIAL,
        confidence_level=MatchConfidence.MEDIUM,
        matched_amount=Decimal("10000.00"),
        difference_amount=Decimal("-6133.59"),
        difference_days=0,
        allocated_principal=Decimal("5933.06"),
        allocated_interest=Decimal("4066.94"),
        allocated_fees=Decimal("0.00"),
        notes="Inst 2 partial payment",
    )
    m3 = TransactionMatch(
        match_id=f"{run_id}-M3",
        shadow_event_uid=event_uids[3],
        posted_transaction_uid=None,
        match_status=MatchStatus.UNMATCHED_EXPECTED,
        confidence_level=MatchConfidence.NONE,
        matched_amount=Decimal("0.00"),
        difference_amount=Decimal("-16133.59"),
        difference_days=None,
        allocated_principal=Decimal("0.00"),
        allocated_interest=Decimal("0.00"),
        allocated_fees=Decimal("0.00"),
        notes="Inst 3 missing",
    )
    exc = ReconciliationException(
        exception_id=f"{run_id}-E1",
        exception_type=ExceptionType.PARTIAL_PAYMENT,
        severity=ExceptionSeverity.MEDIUM,
        explanation="Instalment 2 paid 10000.00 vs 16133.59 expected.",
        shadow_event_uid=event_uids[2],
        posted_transaction_uid=tx_uids[1],
        expected_amount=Decimal("16133.59"),
        actual_amount=Decimal("10000.00"),
        difference_amount=Decimal("-6133.59"),
        expected_date=date(2026, 3, 1),
        actual_date=date(2026, 3, 1),
        difference_days=0,
        evidence={"source_file": "seed.csv", "source_row_number": 3},
    )
    bp = ReconciliationBalancePoint(
        sequence_number=1,
        event_date=date(2026, 3, 1),
        source_kind=BalancePointSource.POSTED_TX,
        source_reference=tx_uids[1],
        expected_principal_balance=Decimal("475966.43"),
        reconstructed_principal_balance=Decimal("482100.02"),
        interest_due=Decimal("0.00"),
        fee_due=Decimal("0.00"),
        unapplied_credit=Decimal("0.00"),
        advance_instalment_reserve=Decimal("0.00"),
        unreconciled_reversal_debit=Decimal("0.00"),
        unreconciled_refund_debit=Decimal("0.00"),
    )
    return ReconciliationResult(
        run_id=run_id,
        contract_id=contract_id,
        shadow_ledger_run_id=shadow_run_id,
        policy_version="1.0.0",
        as_of_date=date(2026, 4, 15),
        policy_config=policy_cfg,
        status=ReconciliationStatus.RECONCILED_WITH_EXCEPTIONS,
        total_expected_events=3,
        total_posted_transactions=2,
        matched_count=2,
        unmatched_expected_count=1,
        unmatched_posted_count=0,
        exception_count=1,
        expected_closing_balance=Decimal("475966.43"),
        reconstructed_closing_balance=Decimal("482100.02"),
        balance_difference=Decimal("6133.59"),
        started_at=now,
        completed_at=now,
        matches=(m1, m2, m3),
        exceptions=(exc,),
        balance_points=(bp,),
    )


def test_phase4_tables_and_foreign_keys_created(test_settings: Settings) -> None:
    """Verify init_db creates all 5 Phase 4 tables with foreign-key constraints."""
    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with db_engine.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert {
                "reconciliation_runs",
                "transaction_matches",
                "reconciliation_exceptions",
                "reconciliation_balance_points",
                "audit_logs",
            }.issubset(tables)

            run_fks = conn.execute(
                text("PRAGMA foreign_key_list(reconciliation_runs)")
            ).fetchall()
            fk_targets = {row[2]: row[6] for row in run_fks}
            assert fk_targets["loan_contracts"] == "CASCADE"
            assert fk_targets["shadow_ledger_runs"] == "CASCADE"
            assert fk_targets["calculation_policies"] == "RESTRICT"
    finally:
        db_engine.dispose()


def test_reconciliation_repository_save_query_history_and_filters(
    test_settings: Settings,
) -> None:
    """Verify atomic save, exact Decimal persistence, history preservation, and queries."""
    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            contract_rec, shadow_rec, event_uids, tx_uids = _seed_contract_shadow_and_tx(
                session, "SYNTH-P4-REPO-001"
            )
            repo = ReconciliationRepository(session)
            audit_repo = AuditRepository(session)

            res_1 = _build_reconciliation_result(
                run_id="REC-RUN-001",
                contract_id="SYNTH-P4-REPO-001",
                shadow_run_id=shadow_rec.run_id,  # type: ignore[attr-defined]
                event_uids=event_uids,
                tx_uids=tx_uids,
            )
            log_1 = AuditLogEntry(
                audit_id="AUD-RUN1-01",
                stage=AuditStage.PERSISTENCE,
                message="Saved historical reconciliation run 1.",
                created_at=datetime.now(timezone.utc),
                details={"run_id": "REC-RUN-001"},
            )
            saved_1 = repo.save_run(contract_rec, shadow_rec, res_1, audit_entries=(log_1,))  # type: ignore[arg-type]

            assert saved_1.run_id == "REC-RUN-001"
            assert saved_1.is_latest is True
            assert saved_1.excess_payment_handling == "HOLD_UNALLOCATED"
            assert isinstance(saved_1.balance_difference, Decimal)
            assert saved_1.balance_difference == Decimal("6133.59")
            assert len(saved_1.matches) == 3
            assert len(saved_1.exceptions) == 1
            assert len(saved_1.balance_points) == 1
            assert len(saved_1.audit_logs) == 1

            # Save second run -> Run 1 preserved with is_latest=False
            res_2 = _build_reconciliation_result(
                run_id="REC-RUN-002",
                contract_id="SYNTH-P4-REPO-001",
                shadow_run_id=shadow_rec.run_id,  # type: ignore[attr-defined]
                event_uids=event_uids,
                tx_uids=tx_uids,
                excess_mode=ExcessPaymentHandling.PRINCIPAL_CURTAILMENT,
            )
            saved_2 = repo.save_run(contract_rec, shadow_rec, res_2)  # type: ignore[arg-type]
            assert saved_2.is_latest is True
            assert saved_2.excess_payment_handling == "PRINCIPAL_CURTAILMENT"

            runs = repo.list_runs_for_contract("SYNTH-P4-REPO-001")
            assert [r.run_id for r in runs] == ["REC-RUN-002", "REC-RUN-001"]
            assert runs[0].is_latest is True
            assert runs[1].is_latest is False

            latest = repo.get_latest_run_for_contract("SYNTH-P4-REPO-001")
            assert latest.run_id == "REC-RUN-002"

            # Historical Run 1 still accessible and intact
            hist_1 = repo.get_run_by_id("REC-RUN-001")
            assert hist_1.is_latest is False
            assert json.loads(hist_1.policy_snapshot_json)["excess_payment_handling"] == "HOLD_UNALLOCATED"

            # Filters on matches, unmatched, exceptions, balance points, and audit logs
            assert len(repo.list_matches_for_run("REC-RUN-001", match_status=MatchStatus.EXACT)) == 1
            assert len(repo.list_matches_for_run("REC-RUN-001", confidence_level=MatchConfidence.MEDIUM)) == 1
            unmatched = repo.list_unmatched_for_run("REC-RUN-001")
            assert len(unmatched) == 1
            assert unmatched[0].match_id == "REC-RUN-001-M3"

            excs = repo.list_exceptions_for_run(
                "REC-RUN-001",
                exception_type=ExceptionType.PARTIAL_PAYMENT,
                severity=ExceptionSeverity.MEDIUM,
            )
            assert len(excs) == 1
            assert json.loads(excs[0].evidence_json)["source_row_number"] == 3

            assert len(repo.list_balance_points_for_run("REC-RUN-001")) == 1
            assert len(audit_repo.list_logs_for_run("REC-RUN-001")) == 1

            # Append incremental audit log
            audit_repo.append_log(
                hist_1.id,
                AuditLogEntry(
                    audit_id="AUD-RUN1-02",
                    stage=AuditStage.EXCEPTION_CLASSIFICATION,
                    message="Follow-up audit note.",
                    created_at=datetime.now(timezone.utc),
                ),
            )
            assert len(audit_repo.list_logs_for_run("REC-RUN-001")) == 2
    finally:
        db_engine.dispose()


def test_reconciliation_repository_cross_contract_isolation_and_rollback(
    test_settings: Settings,
    monkeypatch,
) -> None:
    """Verify cross-contract reference rejection, 404 lookups, and commit rollback."""
    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            c1, sl1, ev1, tx1 = _seed_contract_shadow_and_tx(session, "SYNTH-ISO-A")
            c2, sl2, ev2, tx2 = _seed_contract_shadow_and_tx(session, "SYNTH-ISO-B")
            repo = ReconciliationRepository(session)

            # Unknown contract or run raises ResourceNotFoundError
            with pytest.raises(ResourceNotFoundError):
                repo.get_latest_run_for_contract("NO-SUCH-CONTRACT")
            with pytest.raises(ResourceNotFoundError):
                repo.get_latest_run_for_contract("SYNTH-ISO-A")
            with pytest.raises(ResourceNotFoundError):
                repo.get_run_by_id("REC-NO-SUCH-RUN")

            # Cross-contract shadow run mismatch rejected
            bad_shadow_res = _build_reconciliation_result(
                run_id="REC-BAD-SHADOW",
                contract_id="SYNTH-ISO-A",
                shadow_run_id=sl2.run_id,  # type: ignore[attr-defined]
                event_uids=ev1,
                tx_uids=tx1,
            )
            with pytest.raises(ReconciliationError) as exc_cross:
                repo.save_run(c1, sl2, bad_shadow_res)  # type: ignore[arg-type]
            assert exc_cross.value.error_code == "CROSS_CONTRACT_MISMATCH"

            # Cross-contract posted transaction UID rejected
            bad_tx_res = _build_reconciliation_result(
                run_id="REC-BAD-TX",
                contract_id="SYNTH-ISO-A",
                shadow_run_id=sl1.run_id,  # type: ignore[attr-defined]
                event_uids=ev1,
                tx_uids=[tx2[0], tx1[1]],
            )
            with pytest.raises(ReconciliationError) as exc_tx:
                repo.save_run(c1, sl1, bad_tx_res)  # type: ignore[arg-type]
            assert exc_tx.value.error_code == "INVALID_POSTED_TRANSACTION_REFERENCE"

            # Rollback on DB commit error leaves zero rows
            valid_res = _build_reconciliation_result(
                run_id="REC-ROLLBACK",
                contract_id="SYNTH-ISO-A",
                shadow_run_id=sl1.run_id,  # type: ignore[attr-defined]
                event_uids=ev1,
                tx_uids=tx1,
            )
            monkeypatch.setattr(
                session,
                "commit",
                lambda: (_ for _ in ()).throw(SQLAlchemyError("simulated failure")),
            )
            with pytest.raises(ReconciliationError) as exc_db:
                repo.save_run(c1, sl1, valid_res)  # type: ignore[arg-type]
            assert exc_db.value.error_code == "RECONCILIATION_PERSISTENCE_ERROR"
            monkeypatch.undo()

            assert repo.list_runs_for_contract("SYNTH-ISO-A") == []
    finally:
        db_engine.dispose()


def test_reconciliation_cascade_delete_on_contract_removal(
    test_settings: Settings,
) -> None:
    """Verify deleting loan_contracts cascades cleanly to all 5 Phase 4 tables."""
    db_engine = create_db_engine(test_settings)
    try:
        init_db(db_engine)
        with Session(db_engine) as session:
            c1, sl1, ev1, tx1 = _seed_contract_shadow_and_tx(session, "SYNTH-P4-CASCADE")
            repo = ReconciliationRepository(session)
            res = _build_reconciliation_result(
                run_id="REC-CASCADE-1",
                contract_id="SYNTH-P4-CASCADE",
                shadow_run_id=sl1.run_id,  # type: ignore[attr-defined]
                event_uids=ev1,
                tx_uids=tx1,
            )
            log = AuditLogEntry(
                audit_id="AUD-CAS-1",
                stage=AuditStage.PERSISTENCE,
                message="Cascade test run.",
                created_at=datetime.now(timezone.utc),
            )
            repo.save_run(c1, sl1, res, audit_entries=(log,))  # type: ignore[arg-type]

        with db_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM loan_contracts WHERE contract_id = 'SYNTH-P4-CASCADE'")
            )
            for tbl in (
                "reconciliation_runs",
                "transaction_matches",
                "reconciliation_exceptions",
                "reconciliation_balance_points",
                "audit_logs",
            ):
                count = conn.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar()
                assert count == 0, f"Expected 0 rows in {tbl} after cascade delete"
    finally:
        db_engine.dispose()
