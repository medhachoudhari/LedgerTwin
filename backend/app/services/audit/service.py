"""Audit trail and explainable reconciliation report generation service (Phase 4 Stage 4)."""

from datetime import datetime, timezone
from decimal import Decimal
import json
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.exceptions import ReconciliationError, ResourceNotFoundError
from app.services.audit.domain import (
    AuditLogEntry,
    AuditStage,
    ExplainableAuditReport,
    ReviewerDecision,
    ReviewerDecisionStatus,
)
from app.services.audit.repository import AuditRepository

if TYPE_CHECKING:
    from app.services.contract.domain import LoanContract
    from app.services.reconciliation.domain import ReconciliationResult
    from app.services.shadow_ledger.domain import ShadowLedgerRun

_METHODOLOGY_NOTICE = (
    "LedgerTwin analytical reconciliation report generated strictly under explicit "
    "contractual calculation policy settings (EQUAL_MONTHLY). Discrepancies represent "
    "deterministic accounting or timing variances requiring human audit review, and "
    "do not constitute a fraud allegation, statutory audit opinion, or blanket RBI "
    "compliance certification."
)


def _fmt_dec(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


class AuditReportService:
    """Preserves immutable calculation history, evidence, policies, and reviewer decisions."""

    def __init__(self, db: Session | None = None) -> None:
        self.db = db

    def _require_db(self) -> Session:
        if self.db is None:
            raise ReconciliationError(
                "A database Session is required for persisted audit report operations.",
                error_code="AUDIT_DB_SESSION_REQUIRED",
            )
        return self.db

    def record_reviewer_decision(
        self,
        *,
        run_id: str,
        reviewer_id: str,
        decision_status: ReviewerDecisionStatus,
        rationale: str,
        exception_id: str | None = None,
        evidence_notes: dict[str, object] | None = None,
    ) -> ReviewerDecision:
        """Append an immutable reviewer decision to a reconciliation run's audit log."""
        db = self._require_db()
        from app.services.reconciliation.repository import ReconciliationRepository

        recon_repo = ReconciliationRepository(db)
        run_record = recon_repo.get_run_by_id(run_id)

        if exception_id is not None:
            valid_exc_ids = {exc.exception_id for exc in run_record.exceptions}
            if exception_id not in valid_exc_ids:
                raise ResourceNotFoundError(
                    f"Exception '{exception_id}' was not found on reconciliation run '{run_id}'.",
                    details={"run_id": run_id, "exception_id": exception_id},
                )

        now = datetime.now(timezone.utc)
        decision = ReviewerDecision(
            decision_id=f"REV-{uuid4().hex[:12].upper()}",
            reconciliation_run_id=run_record.run_id,
            reviewer_id=reviewer_id,
            decision_status=decision_status,
            rationale=rationale,
            created_at=now,
            exception_id=exception_id,
            evidence_notes=dict(evidence_notes or {}),
        )
        msg_target = f" on exception '{exception_id}'" if exception_id else ""
        msg = (
            f"Reviewer '{decision.reviewer_id}' recorded {decision.decision_status.value}"
            f"{msg_target}: {decision.rationale}"
        )
        entry = AuditLogEntry(
            audit_id=decision.decision_id,
            stage=AuditStage.REVIEWER_DECISION,
            message=msg[:500],
            created_at=now,
            details=decision.to_dict(),
        )
        AuditRepository(db).append_log(run_record.id, entry)
        from app.services.audit.edit_log import AuditEditLogService

        AuditEditLogService(db).append_event(
            actor_id=decision.reviewer_id,
            action="REVIEWER_DECISION",
            entity_type="reconciliation_run",
            entity_id=run_record.contract_id,
            before_data=None,
            after_data=decision.to_dict(),
        )
        return decision

    def list_reviewer_decisions(self, run_id: str) -> tuple[ReviewerDecision, ...]:
        """Return chronological immutable reviewer decisions recorded for a run."""
        db = self._require_db()
        logs = AuditRepository(db).list_logs_for_run(run_id)
        decisions: list[ReviewerDecision] = []
        for log in logs:
            if log.stage != AuditStage.REVIEWER_DECISION.value:
                continue
            payload = json.loads(log.details_json or "{}")
            decisions.append(
                ReviewerDecision(
                    decision_id=str(payload.get("decision_id", log.audit_id)),
                    reconciliation_run_id=str(
                        payload.get("reconciliation_run_id", run_id)
                    ),
                    reviewer_id=str(payload.get("reviewer_id", "unknown")),
                    decision_status=ReviewerDecisionStatus(
                        payload["decision_status"]
                    ),
                    rationale=str(payload.get("rationale", log.message)),
                    created_at=log.created_at,
                    exception_id=payload.get("exception_id"),
                    evidence_notes=dict(payload.get("evidence_notes") or {}),
                )
            )
        return tuple(decisions)

    def generate_report(
        self,
        reconciliation_run_id: str,
        *,
        record_audit_event: bool = False,
    ) -> ExplainableAuditReport:
        """Compile a full traceable report from persisted SQLite reconciliation state."""
        db = self._require_db()
        from app.services.reconciliation.repository import ReconciliationRepository

        recon_repo = ReconciliationRepository(db)
        run_record = recon_repo.get_run_by_id(reconciliation_run_id)
        if record_audit_event:
            now_evt = datetime.now(timezone.utc)
            AuditRepository(db).append_log(
                run_record.id,
                AuditLogEntry(
                    audit_id=f"AUD-{uuid4().hex[:12].upper()}",
                    stage=AuditStage.REPORT_GENERATION,
                    message=(
                        f"Generated explainable audit report for run '{run_record.run_id}'."
                    ),
                    created_at=now_evt,
                    details={"status": run_record.status},
                ),
            )
            run_record = recon_repo.get_run_by_id(reconciliation_run_id)

        history_records = recon_repo.list_runs_for_contract(run_record.contract_id)

        calc_policy = run_record.calculation_policy
        contract_calc_policy: dict[str, object] = {
            "policy_version": calc_policy.policy_version,
            "currency": calc_policy.currency,
            "day_count_convention": calc_policy.day_count_convention,
            "rounding_mode": calc_policy.rounding_mode,
            "monetary_precision": calc_policy.monetary_precision,
            "payment_allocation_order": calc_policy.payment_allocation_order,
            "grace_period_days": calc_policy.grace_period_days,
            "amount_tolerance": format(calc_policy.amount_tolerance, "f"),
            "date_tolerance_days": calc_policy.date_tolerance_days,
        }
        recon_policy_snapshot: dict[str, object] = json.loads(
            run_record.policy_snapshot_json or "{}"
        )

        sl = run_record.shadow_ledger_run
        shadow_summary: dict[str, object] = {
            "shadow_ledger_run_id": sl.run_id,
            "policy_version": sl.policy_version,
            "contract_snapshot_hash": sl.contract_snapshot_hash,
            "emi_amount": format(sl.emi_amount, "f"),
            "total_expected_principal": format(sl.total_expected_principal, "f"),
            "total_expected_interest": format(sl.total_expected_interest, "f"),
            "total_expected_fees": format(sl.total_expected_fees, "f"),
            "total_events": sl.total_events,
            "generated_at": sl.generated_at.isoformat(),
        }

        discrepancy_items: list[dict[str, object]] = []
        by_type: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        for exc in run_record.exceptions:
            by_type[exc.exception_type] = by_type.get(exc.exception_type, 0) + 1
            by_severity[exc.severity] = by_severity.get(exc.severity, 0) + 1
            evidence_dict: dict[str, object] = json.loads(exc.evidence_json or "{}")
            discrepancy_items.append(
                {
                    "exception_id": exc.exception_id,
                    "exception_type": exc.exception_type,
                    "severity": exc.severity,
                    "confidence_level": evidence_dict.get("confidence_level"),
                    "shadow_event_uid": (
                        exc.shadow_event.event_id if exc.shadow_event else None
                    ),
                    "posted_transaction_uid": (
                        exc.posted_transaction.transaction_id
                        if exc.posted_transaction
                        else None
                    ),
                    "expected_amount": _fmt_dec(exc.expected_amount),
                    "actual_amount": _fmt_dec(exc.actual_amount),
                    "difference_amount": _fmt_dec(exc.difference_amount),
                    "expected_date": (
                        exc.expected_date.isoformat() if exc.expected_date else None
                    ),
                    "actual_date": (
                        exc.actual_date.isoformat() if exc.actual_date else None
                    ),
                    "difference_days": exc.difference_days,
                    "explanation": exc.explanation,
                    "evidence": evidence_dict,
                }
            )

        timeline_items = tuple(
            {
                "sequence_number": pt.sequence_number,
                "event_date": pt.event_date.isoformat(),
                "source_kind": pt.source_kind,
                "source_reference": pt.source_reference,
                "expected_principal_balance": format(
                    pt.expected_principal_balance, "f"
                ),
                "reconstructed_principal_balance": format(
                    pt.reconstructed_principal_balance, "f"
                ),
                "interest_due": format(pt.interest_due, "f"),
                "fee_due": format(pt.fee_due, "f"),
                "unapplied_credit": format(pt.unapplied_credit, "f"),
                "advance_instalment_reserve": format(
                    pt.advance_instalment_reserve, "f"
                ),
                "unreconciled_reversal_debit": format(
                    pt.unreconciled_reversal_debit, "f"
                ),
                "unreconciled_refund_debit": format(
                    pt.unreconciled_refund_debit, "f"
                ),
            }
            for pt in run_record.balance_points
        )

        last_bp = run_record.balance_points[-1] if run_record.balance_points else None
        zero = Decimal("0.00")
        summary_balances: dict[str, Decimal] = {
            "expected_closing_balance": Decimal(run_record.expected_closing_balance),
            "reconstructed_closing_balance": Decimal(
                run_record.reconstructed_closing_balance
            ),
            "balance_difference": Decimal(run_record.balance_difference),
            "interest_due": Decimal(last_bp.interest_due) if last_bp else zero,
            "fee_due": Decimal(last_bp.fee_due) if last_bp else zero,
            "unapplied_credit": (
                Decimal(last_bp.unapplied_credit) if last_bp else zero
            ),
            "advance_instalment_reserve": (
                Decimal(last_bp.advance_instalment_reserve) if last_bp else zero
            ),
            "unreconciled_reversal_debit": (
                Decimal(last_bp.unreconciled_reversal_debit) if last_bp else zero
            ),
            "unreconciled_refund_debit": (
                Decimal(last_bp.unreconciled_refund_debit) if last_bp else zero
            ),
        }

        history_items = tuple(
            {
                "run_id": hr.run_id,
                "shadow_ledger_run_id": hr.shadow_ledger_run.run_id,
                "as_of_date": hr.as_of_date.isoformat(),
                "status": hr.status,
                "policy_version": hr.policy_version,
                "excess_payment_handling": hr.excess_payment_handling,
                "exception_count": hr.exception_count,
                "balance_difference": format(hr.balance_difference, "f"),
                "is_latest": hr.is_latest,
                "completed_at": hr.completed_at.isoformat(),
            }
            for hr in history_records
        )

        audit_entries: list[AuditLogEntry] = []
        reviewer_decisions: list[ReviewerDecision] = []
        for log in run_record.audit_logs:
            details_dict: dict[str, object] = json.loads(log.details_json or "{}")
            stage = AuditStage(log.stage)
            audit_entries.append(
                AuditLogEntry(
                    audit_id=log.audit_id,
                    stage=stage,
                    message=log.message,
                    created_at=log.created_at,
                    details=details_dict,
                )
            )
            if stage == AuditStage.REVIEWER_DECISION:
                reviewer_decisions.append(
                    ReviewerDecision(
                        decision_id=str(
                            details_dict.get("decision_id", log.audit_id)
                        ),
                        reconciliation_run_id=str(
                            details_dict.get(
                                "reconciliation_run_id", run_record.run_id
                            )
                        ),
                        reviewer_id=str(details_dict.get("reviewer_id", "unknown")),
                        decision_status=ReviewerDecisionStatus(
                            details_dict["decision_status"]
                        ),
                        rationale=str(details_dict.get("rationale", log.message)),
                        created_at=log.created_at,
                        exception_id=details_dict.get("exception_id"),
                        evidence_notes=dict(details_dict.get("evidence_notes") or {}),
                    )
                )

        return ExplainableAuditReport(
            report_id=f"RPT-{uuid4().hex[:12].upper()}",
            generated_at=datetime.now(timezone.utc),
            reconciliation_run_id=run_record.run_id,
            contract_id=run_record.contract_id,
            shadow_ledger_run_id=sl.run_id,
            ingestion_batch_id=run_record.ingestion_batch_id,
            as_of_date=run_record.as_of_date,
            status=run_record.status,
            is_latest_run=run_record.is_latest,
            policy_version=run_record.policy_version,
            contract_calculation_policy=contract_calc_policy,
            reconciliation_policy_snapshot=recon_policy_snapshot,
            shadow_ledger_summary=shadow_summary,
            counts={
                "total_expected_events": run_record.total_expected_events,
                "total_posted_transactions": run_record.total_posted_transactions,
                "matched_count": run_record.matched_count,
                "unmatched_expected_count": run_record.unmatched_expected_count,
                "unmatched_posted_count": run_record.unmatched_posted_count,
                "exception_count": run_record.exception_count,
            },
            summary_balances=summary_balances,
            exception_breakdown_by_type=by_type,
            exception_breakdown_by_severity=by_severity,
            discrepancies=tuple(discrepancy_items),
            balance_timeline=timeline_items,
            calculation_history=history_items,
            audit_trail=tuple(audit_entries),
            reviewer_decisions=tuple(reviewer_decisions),
            methodology_notice=_METHODOLOGY_NOTICE,
        )

    @staticmethod
    def build_report_from_result(
        *,
        contract: "LoanContract",
        shadow_run: "ShadowLedgerRun",
        result: "ReconciliationResult",
        reviewer_decisions: tuple[ReviewerDecision, ...] = (),
        calculation_history: tuple[dict[str, object], ...] = (),
    ) -> ExplainableAuditReport:
        """Pure in-memory report builder requiring no database session."""
        by_type: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        discrepancy_items: list[dict[str, object]] = []
        for exc in result.exceptions:
            by_type[exc.exception_type.value] = (
                by_type.get(exc.exception_type.value, 0) + 1
            )
            by_severity[exc.severity.value] = (
                by_severity.get(exc.severity.value, 0) + 1
            )
            discrepancy_items.append(
                {
                    "exception_id": exc.exception_id,
                    "exception_type": exc.exception_type.value,
                    "severity": exc.severity.value,
                    "confidence_level": (
                        exc.confidence_level.value
                        if exc.confidence_level
                        else exc.evidence.get("confidence_level")
                    ),
                    "shadow_event_uid": exc.shadow_event_uid,
                    "posted_transaction_uid": exc.posted_transaction_uid,
                    "expected_amount": _fmt_dec(exc.expected_amount),
                    "actual_amount": _fmt_dec(exc.actual_amount),
                    "difference_amount": _fmt_dec(exc.difference_amount),
                    "expected_date": (
                        exc.expected_date.isoformat() if exc.expected_date else None
                    ),
                    "actual_date": (
                        exc.actual_date.isoformat() if exc.actual_date else None
                    ),
                    "difference_days": exc.difference_days,
                    "explanation": exc.explanation,
                    "evidence": exc.evidence,
                }
            )

        last_bp = result.balance_points[-1] if result.balance_points else None
        zero = Decimal("0.00")
        history = calculation_history or (
            {
                "run_id": result.run_id,
                "shadow_ledger_run_id": shadow_run.run_id,
                "as_of_date": result.as_of_date.isoformat(),
                "status": result.status.value,
                "policy_version": result.policy_version,
                "excess_payment_handling": result.policy_config.excess_payment_handling.value,
                "exception_count": result.exception_count,
                "balance_difference": format(result.balance_difference, "f"),
                "is_latest": True,
                "completed_at": result.completed_at.isoformat(),
            },
        )

        return ExplainableAuditReport(
            report_id=f"RPT-{uuid4().hex[:12].upper()}",
            generated_at=datetime.now(timezone.utc),
            reconciliation_run_id=result.run_id,
            contract_id=contract.contract_id,
            shadow_ledger_run_id=shadow_run.run_id,
            ingestion_batch_id=result.ingestion_batch_id,
            as_of_date=result.as_of_date,
            status=result.status.value,
            is_latest_run=True,
            policy_version=result.policy_version,
            contract_calculation_policy={
                "currency": contract.currency,
                "day_count_convention": contract.day_count_convention.value,
                "rounding_mode": contract.rounding_policy.rounding_mode.value,
                "monetary_precision": contract.rounding_policy.monetary_precision,
                "payment_allocation_order": contract.payment_allocation_order.value,
            },
            reconciliation_policy_snapshot=result.policy_config.to_snapshot_dict(),
            shadow_ledger_summary={
                "shadow_ledger_run_id": shadow_run.run_id,
                "policy_version": shadow_run.policy_version,
                "emi_amount": format(shadow_run.emi_amount, "f"),
                "total_expected_principal": format(
                    shadow_run.total_expected_principal, "f"
                ),
                "total_expected_interest": format(
                    shadow_run.total_expected_interest, "f"
                ),
                "total_events": len(shadow_run.events),
            },
            counts={
                "total_expected_events": result.total_expected_events,
                "total_posted_transactions": result.total_posted_transactions,
                "matched_count": result.matched_count,
                "unmatched_expected_count": result.unmatched_expected_count,
                "unmatched_posted_count": result.unmatched_posted_count,
                "exception_count": result.exception_count,
            },
            summary_balances={
                "expected_closing_balance": result.expected_closing_balance,
                "reconstructed_closing_balance": result.reconstructed_closing_balance,
                "balance_difference": result.balance_difference,
                "interest_due": last_bp.interest_due if last_bp else zero,
                "fee_due": last_bp.fee_due if last_bp else zero,
                "unapplied_credit": last_bp.unapplied_credit if last_bp else zero,
                "advance_instalment_reserve": (
                    last_bp.advance_instalment_reserve if last_bp else zero
                ),
                "unreconciled_reversal_debit": (
                    last_bp.unreconciled_reversal_debit if last_bp else zero
                ),
                "unreconciled_refund_debit": (
                    last_bp.unreconciled_refund_debit if last_bp else zero
                ),
            },
            exception_breakdown_by_type=by_type,
            exception_breakdown_by_severity=by_severity,
            discrepancies=tuple(discrepancy_items),
            balance_timeline=tuple(
                {
                    "sequence_number": pt.sequence_number,
                    "event_date": pt.event_date.isoformat(),
                    "source_kind": pt.source_kind.value,
                    "source_reference": pt.source_reference,
                    "expected_principal_balance": format(
                        pt.expected_principal_balance, "f"
                    ),
                    "reconstructed_principal_balance": format(
                        pt.reconstructed_principal_balance, "f"
                    ),
                    "interest_due": format(pt.interest_due, "f"),
                    "fee_due": format(pt.fee_due, "f"),
                    "unapplied_credit": format(pt.unapplied_credit, "f"),
                    "advance_instalment_reserve": format(
                        pt.advance_instalment_reserve, "f"
                    ),
                    "unreconciled_reversal_debit": format(
                        pt.unreconciled_reversal_debit, "f"
                    ),
                    "unreconciled_refund_debit": format(
                        pt.unreconciled_refund_debit, "f"
                    ),
                }
                for pt in result.balance_points
            ),
            calculation_history=history,
            audit_trail=result.audit_logs,
            reviewer_decisions=reviewer_decisions,
            methodology_notice=_METHODOLOGY_NOTICE,
        )
