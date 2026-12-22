"""Schema creation, additive upgrade of an older database, drift detection and referential integrity."""

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (populate metadata)
from app.core.config import Settings
from app.core.exceptions import ConfigurationError
from app.database import create_db_engine
from app.database.base import Base
from app.database.schema import ensure_schema, schema_drift

NEW_TABLES = {
    "benchmark_rates", "contract_rate_terms", "floating_ledger_runs", "rate_verification_runs", "attribution_runs",
    "payment_reconciliation_runs", "floating_audit_reports", "contract_documents", "document_extractions",
    "audit_edit_logs", "normalized_events", "rule_packs", "rule_clauses", "colending_reconciliations",
}


def engine_for(tmp_path: Path, name: str = "s.db"):
    return create_db_engine(Settings(_env_file=None, app_env="testing", database_url=f"sqlite:///{(tmp_path / name).as_posix()}"))


def test_fresh_database_gets_every_table_and_upgrade_is_idempotent(tmp_path):
    eng = engine_for(tmp_path)
    first = ensure_schema(eng)
    assert len(Base.metadata.sorted_tables) == 30 and NEW_TABLES <= {t.name for t in Base.metadata.sorted_tables}
    assert sum(c.startswith("created table") for c in first) == 30
    assert ensure_schema(eng) == [] and schema_drift(eng) == []


def test_older_database_gains_the_new_tables_and_keeps_its_data(tmp_path):
    eng = engine_for(tmp_path)
    old = [t for t in Base.metadata.sorted_tables if t.name not in NEW_TABLES]
    Base.metadata.create_all(bind=eng, tables=old)  # the 16-table schema that existed before the extension
    with eng.begin() as c:
        c.execute(text("insert into calculation_policies (id, policy_version, currency, day_count_convention, rounding_mode, monetary_precision,"
                       " payment_allocation_order, grace_period_days, amount_tolerance, date_tolerance_days, created_at, updated_at) values"
                       " (1,'1.0.0','INR','EQUAL_MONTHLY','ROUND_HALF_UP',2,'FEES_INTEREST_PRINCIPAL',0,'0.01',0,'2026-01-01','2026-01-01')"))
    assert {p.split()[-1] for p in schema_drift(eng)} >= NEW_TABLES
    changes = ensure_schema(eng)
    assert {c.split()[-1] for c in changes} == NEW_TABLES and schema_drift(eng) == []
    with eng.connect() as c:
        assert c.execute(text("select count(*) from calculation_policies")).scalar() == 1


def test_missing_nullable_column_is_added_without_losing_rows(tmp_path):
    eng = engine_for(tmp_path)
    ensure_schema(eng)
    with eng.begin() as c:
        c.execute(text("insert into benchmark_rates (benchmark_name, effective_date, rate_percent, source_reference, original_rate_text,"
                       " import_batch_id, source_filename, source_row_number, imported_at, notes) values"
                       " ('T','2025-01-01','6.50','SYN','6.50','B','f.csv',2,'2026-01-01','keep me')"))
        c.execute(text("alter table benchmark_rates drop column notes"))
    assert schema_drift(eng) == ["missing column benchmark_rates.notes"]
    assert ensure_schema(eng) == ['added column benchmark_rates: "notes" TEXT']
    with eng.connect() as c:
        assert c.execute(text("select count(*), max(notes) from benchmark_rates")).one() == (1, None)
    assert schema_drift(eng) == []


def test_missing_required_column_stops_startup_with_a_clear_message(tmp_path):
    eng = engine_for(tmp_path)
    ensure_schema(eng)
    with eng.begin() as c:
        c.execute(text("alter table benchmark_rates drop column source_reference"))
    with pytest.raises(ConfigurationError) as e:
        ensure_schema(eng)
    assert "benchmark_rates.source_reference" in e.value.message and e.value.details["missing_columns"] == ["benchmark_rates.source_reference"]


def test_foreign_keys_are_enforced_and_deleting_a_contract_removes_everything_it_owns(tmp_path):
    from app.models import ContractRateTermsRecord, LoanContractRecord, CalculationPolicyRecord, BenchmarkRateRecord

    eng = engine_for(tmp_path)
    ensure_schema(eng)
    with Session(eng) as s:
        with pytest.raises(IntegrityError):  # no such contract
            s.add(ContractRateTermsRecord(loan_contract_id=999, version=1, status="DRAFT"))
            s.commit()
        s.rollback()
        pol = CalculationPolicyRecord(policy_version="1.0.0", currency="INR", day_count_convention="EQUAL_MONTHLY", rounding_mode="ROUND_HALF_UP",
                                      monetary_precision=2, payment_allocation_order="FEES_INTEREST_PRINCIPAL", grace_period_days=0,
                                      amount_tolerance=Decimal("0.01"), date_tolerance_days=0)
        s.add(pol); s.flush()
        from datetime import date
        c = LoanContractRecord(contract_id="C1", principal_amount=Decimal("100"), annual_interest_rate=Decimal("0.1"), tenure_months=12,
                               disbursement_date=date(2025, 1, 1), first_payment_date=date(2025, 2, 1), payment_frequency="MONTHLY",
                               currency="INR", calculation_policy_id=pol.id)
        s.add(c); s.flush()
        s.add(ContractRateTermsRecord(loan_contract_id=c.id, version=1, status="DRAFT"))
        s.add(BenchmarkRateRecord(benchmark_name="T", effective_date=date(2025, 1, 1), rate_percent=Decimal("6.5"), source_reference="SYN",
                                  original_rate_text="6.5", import_batch_id="B", source_filename="f", source_row_number=2))
        s.commit()
        s.delete(c); s.commit()
        assert s.execute(text("select count(*) from contract_rate_terms")).scalar() == 0
        assert s.execute(text("select count(*) from benchmark_rates")).scalar() == 1  # shared series survive
        assert s.execute(text("pragma foreign_key_check")).all() == []
