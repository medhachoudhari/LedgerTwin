"""MCA Rule 11(g) tamper-evident Evidence Pack & Draft Refund exporter."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import io
import json
from typing import Any
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RoundingMode
from app.models.loan_contract import LoanContractRecord
from app.models.rate_terms import ContractRateTermsRecord, FloatingAuditReportRecord, PaymentReconciliationRunRecord
from app.models.reconciliation import ReconciliationRunRecord
from app.models.transaction import PostedTransactionRecord
from app.services.audit.edit_log import AuditEditLogService, _canonical_utc_iso
from app.services.audit.service import AuditReportService
from app.services.contract.repository import ContractRepository
from app.utils.decimal_math import quantize_money

DRAFT_REFUND_STATUS = "STATUS: DRAFT — REQUIRES AUDITOR & CUSTOMER APPROVAL"
_OVERCHARGE_TYPES = {
    "UNEXPECTED_CHARGE",
    "DUPLICATE_PAYMENT",
    "EXCESS_PAYMENT",
    "INTEREST_CALCULATION_DIFFERENCE",
    "INCORRECT_AMOUNT_OR_DATE",
}


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, indent=2, default=_json_default).encode("utf-8")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class EvidencePackResult:
    loan_id: str
    zip_bytes: bytes
    manifest: dict[str, Any]


class EvidencePackService:
    """Compiles a reproducible MCA Rule 11(g) ZIP evidence pack for a loan contract."""

    def __init__(self, db: Session, *, app_version: str = "0.1.0") -> None:
        self.db = db
        self.app_version = app_version

    def _contract_snapshot(self, contract: LoanContractRecord) -> dict[str, Any]:
        pol = contract.calculation_policy
        return {
            "contract_id": contract.contract_id,
            "loan_type": contract.loan_type,
            "principal_amount": format(contract.principal_amount, "f"),
            "annual_interest_rate": format(contract.annual_interest_rate, "f"),
            "tenure_months": contract.tenure_months,
            "disbursement_date": contract.disbursement_date.isoformat(),
            "first_payment_date": contract.first_payment_date.isoformat(),
            "payment_frequency": contract.payment_frequency,
            "currency": contract.currency,
            "calculation_policy": {
                "policy_version": pol.policy_version,
                "day_count_convention": pol.day_count_convention,
                "rounding_mode": pol.rounding_mode,
                "monetary_precision": pol.monetary_precision,
                "payment_allocation_order": pol.payment_allocation_order,
                "grace_period_days": pol.grace_period_days,
                "amount_tolerance": format(pol.amount_tolerance, "f"),
                "date_tolerance_days": pol.date_tolerance_days,
            },
            "applicable_fees": [
                {
                    "fee_code": f.fee_code,
                    "fee_type": f.fee_type,
                    "amount": format(f.amount, "f"),
                    "currency": f.currency,
                    "description": f.description,
                }
                for f in contract.applicable_fees
            ],
        }

    def _statement_rows_snapshot(self, contract: LoanContractRecord) -> list[dict[str, Any]]:
        txs = list(
            self.db.scalars(
                select(PostedTransactionRecord)
                .where(PostedTransactionRecord.loan_contract_id == contract.id)
                .order_by(PostedTransactionRecord.source_row_number.asc(), PostedTransactionRecord.id.asc())
            ).all()
        )
        return [
            {
                "transaction_id": tx.transaction_id,
                "external_reference": tx.external_reference,
                "transaction_date": tx.transaction_date.isoformat(),
                "value_date": tx.value_date.isoformat() if tx.value_date else None,
                "transaction_type": tx.transaction_type,
                "amount": format(tx.amount, "f"),
                "currency": tx.currency,
                "row_fingerprint": tx.row_fingerprint,
            }
            for tx in txs
        ]

    def _build_reconciliation_report_and_refunds(
        self, contract: LoanContractRecord
    ) -> tuple[dict[str, Any], list[dict[str, str]], str | None]:
        latest_run = self.db.scalar(
            select(ReconciliationRunRecord)
            .where(ReconciliationRunRecord.loan_contract_id == contract.id)
            .order_by(ReconciliationRunRecord.is_latest.desc(), ReconciliationRunRecord.id.desc())
            .limit(1)
        )

        refund_rows: list[dict[str, str]] = []
        run_id: str | None = None
        fixed_report_payload: dict[str, Any] | None = None

        if latest_run is not None:
            run_id = latest_run.run_id
            report = AuditReportService(self.db).generate_report(
                latest_run.run_id, record_audit_event=False
            )
            fixed_report_payload = {
                "report_id": report.report_id,
                "generated_at": report.generated_at.isoformat(),
                "reconciliation_run_id": report.reconciliation_run_id,
                "contract_id": report.contract_id,
                "shadow_ledger_run_id": report.shadow_ledger_run_id,
                "ingestion_batch_id": report.ingestion_batch_id,
                "as_of_date": report.as_of_date.isoformat(),
                "status": report.status,
                "policy_version": report.policy_version,
                "contract_calculation_policy": report.contract_calculation_policy,
                "reconciliation_policy_snapshot": report.reconciliation_policy_snapshot,
                "counts": report.counts,
                "summary_balances": report.summary_balances,
                "exception_breakdown_by_type": report.exception_breakdown_by_type,
                "exception_breakdown_by_severity": report.exception_breakdown_by_severity,
                "matched_entries": [
                    {
                        "match_id": m.match_id,
                        "shadow_event_uid": m.shadow_event.event_id if m.shadow_event else None,
                        "posted_transaction_uid": m.posted_transaction.transaction_id if m.posted_transaction else None,
                        "match_status": m.match_status,
                        "confidence_level": m.confidence_level,
                        "matched_amount": format(m.matched_amount, "f"),
                        "difference_amount": format(m.difference_amount, "f"),
                        "allocated_principal": format(m.allocated_principal, "f"),
                        "allocated_interest": format(m.allocated_interest, "f"),
                        "allocated_fees": format(m.allocated_fees, "f"),
                    }
                    for m in latest_run.matches
                ],
                "discrepancies": list(report.discrepancies),
                "reviewer_decisions": [d.to_dict() for d in report.reviewer_decisions],
                "methodology_notice": report.methodology_notice,
            }

            precision = contract.calculation_policy.monetary_precision
            r_mode = RoundingMode(contract.calculation_policy.rounding_mode)

            for exc in latest_run.exceptions:
                exp = exc.expected_amount if exc.expected_amount is not None else Decimal("0.00")
                act = exc.actual_amount if exc.actual_amount is not None else Decimal("0.00")
                overcharge: Decimal | None = None

                if exc.exception_type in {"UNEXPECTED_CHARGE", "DUPLICATE_PAYMENT"}:
                    candidate = act if act > Decimal("0") else (
                        exc.difference_amount.copy_abs() if exc.difference_amount is not None else Decimal("0")
                    )
                    if candidate > Decimal("0"):
                        overcharge = candidate
                elif exc.exception_type in _OVERCHARGE_TYPES:
                    diff = act - exp
                    if diff > Decimal("0"):
                        overcharge = diff
                    elif exc.difference_amount is not None and exc.difference_amount > Decimal("0"):
                        overcharge = exc.difference_amount

                if overcharge is not None and overcharge > Decimal("0"):
                    refund_amt = quantize_money(overcharge, precision=precision, rounding_mode=r_mode)
                    disc_date = exc.actual_date or exc.expected_date
                    refund_rows.append(
                        {
                            "contract_id": contract.contract_id,
                            "run_id": latest_run.run_id,
                            "item_reference": exc.exception_id,
                            "exception_type": exc.exception_type,
                            "discrepancy_date": disc_date.isoformat() if disc_date else "",
                            "expected_amount": format(quantize_money(exp, precision=precision, rounding_mode=r_mode), "f"),
                            "actual_amount": format(quantize_money(act, precision=precision, rounding_mode=r_mode), "f"),
                            "overcharge_refund_amount": format(refund_amt, "f"),
                            "currency": contract.currency,
                            "rationale": exc.explanation,
                            "status": DRAFT_REFUND_STATUS,
                        }
                    )

        # Include floating-rate audit report / confirmed terms evidence if present.
        floating_report = self.db.scalar(
            select(FloatingAuditReportRecord)
            .where(FloatingAuditReportRecord.loan_contract_id == contract.id)
            .order_by(FloatingAuditReportRecord.id.desc())
            .limit(1)
        )
        confirmed_terms = self.db.scalar(
            select(ContractRateTermsRecord)
            .where(
                ContractRateTermsRecord.loan_contract_id == contract.id,
                ContractRateTermsRecord.status == "CONFIRMED",
            )
            .order_by(ContractRateTermsRecord.version.desc())
            .limit(1)
        )
        floating_recon = self.db.scalar(
            select(PaymentReconciliationRunRecord)
            .where(PaymentReconciliationRunRecord.loan_contract_id == contract.id)
            .order_by(PaymentReconciliationRunRecord.id.desc())
            .limit(1)
        )

        report_doc = {
            "contract_id": contract.contract_id,
            "fixed_rate_reconciliation": fixed_report_payload
            or {
                "status": "NO_RECONCILIATION_RUN_YET",
                "discrepancies": [],
                "matched_entries": [],
            },
            "floating_rate_evidence": {
                "confirmed_rate_terms_version": confirmed_terms.version if confirmed_terms else None,
                "floating_audit_report": json.loads(floating_report.report_json)
                if floating_report and floating_report.report_json
                else None,
                "floating_reconciliation_run_id": floating_recon.run_id if floating_recon else None,
            },
        }
        return report_doc, refund_rows, run_id

    def build_evidence_pack(self, loan_id: str, *, actor_id: str = "system") -> EvidencePackResult:
        """Build a ZIP archive containing manifest, hash-chained audit log, report, and draft refund CSV."""
        contract = ContractRepository(self.db).get_record_by_contract_id(loan_id)
        contract_snap = self._contract_snapshot(contract)
        statement_snap = self._statement_rows_snapshot(contract)

        contract_sha256 = _sha256_bytes(_canonical_json_bytes(contract_snap))
        statement_sha256 = _sha256_bytes(_canonical_json_bytes(statement_snap))

        # Record export event in the append-only hash chain before serializing audit_edit_log.json.
        edit_svc = AuditEditLogService(self.db)
        edit_svc.append_event(
            actor_id=actor_id,
            action="EVIDENCE_PACK_EXPORT",
            entity_type="loan_contract",
            entity_id=contract.contract_id,
            before_data=None,
            after_data={
                "contract_sha256": contract_sha256,
                "statement_sha256": statement_sha256,
            },
        )
        chain_check = edit_svc.verify_chain()
        entries = edit_svc.list_entries(entity_id=contract.contract_id)

        audit_edit_log_doc = {
            "contract_id": contract.contract_id,
            "verification": {
                "valid": chain_check.valid,
                "total_entries": chain_check.total_entries,
                "broken_at_entry_id": chain_check.broken_at_entry_id,
                "reason": chain_check.reason,
            },
            "entries": [
                {
                    "entry_id": e.entry_id,
                    "actor_id": e.actor_id,
                    "action": e.action,
                    "entity_type": e.entity_type,
                    "entity_id": e.entity_id,
                    "before_json": json.loads(e.before_json) if e.before_json else None,
                    "after_json": json.loads(e.after_json),
                    "created_at": _canonical_utc_iso(e.created_at),
                    "prev_hash": e.prev_hash,
                    "entry_hash": e.entry_hash,
                }
                for e in entries
            ],
        }

        recon_report_doc, refund_rows, run_id = self._build_reconciliation_report_and_refunds(contract)

        csv_buf = io.StringIO()
        csv_fields = [
            "contract_id",
            "run_id",
            "item_reference",
            "exception_type",
            "discrepancy_date",
            "expected_amount",
            "actual_amount",
            "overcharge_refund_amount",
            "currency",
            "rationale",
            "status",
        ]
        writer = csv.DictWriter(csv_buf, fieldnames=csv_fields)
        writer.writeheader()
        writer.writerows(refund_rows)
        refund_csv_bytes = csv_buf.getvalue().encode("utf-8")

        audit_edit_bytes = _canonical_json_bytes(audit_edit_log_doc)
        recon_report_bytes = _canonical_json_bytes(recon_report_doc)

        generated_at = datetime.now(timezone.utc).isoformat()
        manifest = {
            "schema_version": "mca-rule-11g-v1",
            "loan_id": contract.contract_id,
            "generated_at": generated_at,
            "rule_version": {
                "policy_version": contract.calculation_policy.policy_version,
                "app_version": self.app_version,
            },
            "contract_sha256": contract_sha256,
            "statement_sha256": statement_sha256,
            "statement_row_count": len(statement_snap),
            "reconciliation_run_id": run_id,
            "audit_edit_log_verified": chain_check.valid,
            "draft_refund_item_count": len(refund_rows),
            "draft_refund_notice": DRAFT_REFUND_STATUS,
            "file_hashes": {
                "audit_edit_log.json": _sha256_bytes(audit_edit_bytes),
                "reconciliation_report.json": _sha256_bytes(recon_report_bytes),
                "draft_refund_schedule.csv": _sha256_bytes(refund_csv_bytes),
            },
        }
        manifest_bytes = _canonical_json_bytes(manifest)

        zip_buf = io.BytesIO()
        fixed_zip_dt = (2026, 1, 1, 0, 0, 0)
        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, content in (
                ("manifest.json", manifest_bytes),
                ("audit_edit_log.json", audit_edit_bytes),
                ("reconciliation_report.json", recon_report_bytes),
                ("draft_refund_schedule.csv", refund_csv_bytes),
            ):
                info = zipfile.ZipInfo(filename=name, date_time=fixed_zip_dt)
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, content)

        return EvidencePackResult(
            loan_id=contract.contract_id,
            zip_bytes=zip_buf.getvalue(),
            manifest=manifest,
        )
