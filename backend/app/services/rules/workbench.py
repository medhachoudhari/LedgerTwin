"""Catala-style prose-locked Rule Workbench service with lifecycle & human sign-off."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ContractValidationError, ResourceNotFoundError
from app.models.rules import RuleClauseRecord, RulePackRecord
from app.schemas.rules import (
    RuleClauseCreateRequest,
    RuleClauseResponse,
    RulePackApproveRequest,
    RulePackCreateRequest,
    RulePackResponse,
    RuleVerifyResponse,
)
from app.services.audit.edit_log import AuditEditLogService
from app.services.rules.z3_verifier import ActuVerifyService

_SYSTEM_ACTORS = {"system", "ai", "bot", "auto", ""}


def _clause_sha256(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _serialize_opt(val: dict[str, Any] | str | None) -> str | None:
    if val is None:
        return None
    if isinstance(val, str):
        return val
    return json.dumps(val, sort_keys=True)


def _deserialize_opt(raw: str | None) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return raw


class RuleWorkbenchService:
    """Manages versioned prose-locked rule packs and enforces DRAFT -> REVIEW_REQUIRED -> APPROVED."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_pack(self, pack_id: str) -> RulePackRecord:
        record = self.db.scalar(
            select(RulePackRecord)
            .where(RulePackRecord.pack_id == pack_id)
            .options(selectinload(RulePackRecord.clauses))
            .execution_options(populate_existing=True)
        )
        if record is None:
            raise ResourceNotFoundError(
                f"Rule pack '{pack_id}' was not found.",
                details={"pack_id": pack_id},
            )
        return record

    def to_response(self, pack: RulePackRecord) -> RulePackResponse:
        clauses = [
            RuleClauseResponse(
                clause_uid=c.clause_uid,
                source_file=c.source_file,
                page=c.page,
                clause_text=c.clause_text,
                clause_sha256=c.clause_sha256,
                effective_date=c.effective_date,
                end_date=c.end_date,
                priority=c.priority,
                rounding_mode=c.rounding_mode,  # type: ignore[arg-type]
                day_count_convention=c.day_count_convention,  # type: ignore[arg-type]
                cap_or_floor=_deserialize_opt(c.cap_or_floor),
                exception_condition=_deserialize_opt(c.exception_condition),
                rule_ast=json.loads(c.rule_ast_json or "{}"),
                status=c.status,
                is_ai_suggested=c.is_ai_suggested,
                is_ambiguous=c.is_ambiguous,
                reviewed_by=c.reviewed_by,
                reviewed_at=c.reviewed_at,
            )
            for c in pack.clauses
        ]
        return RulePackResponse(
            pack_id=pack.pack_id,
            name=pack.name,
            contract_id=pack.contract_id,
            version=pack.version,
            status=pack.status,
            verification_status=pack.verification_status,
            created_by=pack.created_by,
            approved_by=pack.approved_by,
            approved_at=pack.approved_at,
            clauses=clauses,
        )

    def create_pack(self, req: RulePackCreateRequest, *, actor_id: str = "system") -> RulePackResponse:
        pack = RulePackRecord(
            pack_id=f"RP-{uuid4().hex[:12].upper()}",
            name=req.name.strip(),
            contract_id=req.contract_id.strip() if req.contract_id else None,
            version=req.version.strip(),
            status="DRAFT",
            created_by=actor_id,
        )
        self.db.add(pack)
        self.db.flush()
        AuditEditLogService(self.db).append_event(
            actor_id=actor_id,
            action="RULE_PACK_CREATE",
            entity_type="rule_pack",
            entity_id=pack.pack_id,
            before_data=None,
            after_data={"name": pack.name, "version": pack.version, "status": pack.status},
            commit=False,
        )
        self.db.commit()
        return self.to_response(self.get_pack(pack.pack_id))

    def add_clause(
        self, pack_id: str, req: RuleClauseCreateRequest, *, actor_id: str = "system"
    ) -> RulePackResponse:
        pack = self.get_pack(pack_id)
        if pack.status == "APPROVED":
            raise ContractValidationError(
                "Approved rule packs are immutable; create a new pack version to modify rules.",
                error_code="RULE_PACK_IMMUTABLE",
                details={"pack_id": pack_id},
            )

        needs_review = req.is_ai_suggested or req.is_ambiguous
        clause_status = "REVIEW_REQUIRED" if needs_review else "DRAFT"
        clause_hash = _clause_sha256(req.clause_text)

        clause = RuleClauseRecord(
            clause_uid=f"RC-{uuid4().hex[:12].upper()}",
            rule_pack_id=pack.id,
            source_file=req.source_file.strip(),
            page=req.page,
            clause_text=req.clause_text,
            clause_sha256=clause_hash,
            effective_date=req.effective_date,
            end_date=req.end_date,
            priority=req.priority,
            rounding_mode=req.rounding_mode.value,
            day_count_convention=req.day_count_convention.value,
            cap_or_floor=_serialize_opt(req.cap_or_floor),
            exception_condition=_serialize_opt(req.exception_condition),
            rule_ast_json=json.dumps(req.rule_ast, sort_keys=True),
            status=clause_status,
            is_ai_suggested=req.is_ai_suggested,
            is_ambiguous=req.is_ambiguous,
        )
        prev_pack_status = pack.status
        if needs_review and pack.status == "DRAFT":
            pack.status = "REVIEW_REQUIRED"
        # Adding a clause invalidates any previous verification snapshot.
        pack.verification_status = None
        pack.verification_result_json = None

        self.db.add(clause)
        pack.clauses.append(clause)
        self.db.flush()
        AuditEditLogService(self.db).append_event(
            actor_id=actor_id,
            action="RULE_CLAUSE_ADD",
            entity_type="rule_pack",
            entity_id=pack.pack_id,
            before_data={"pack_status": prev_pack_status},
            after_data={
                "clause_uid": clause.clause_uid,
                "clause_sha256": clause.clause_sha256,
                "clause_status": clause.status,
                "pack_status": pack.status,
            },
            commit=False,
        )
        self.db.commit()
        return self.to_response(self.get_pack(pack.pack_id))

    def verify_pack(self, pack_id: str, *, actor_id: str = "system") -> RuleVerifyResponse:
        pack = self.get_pack(pack_id)
        result = ActuVerifyService().verify_pack(pack)
        prev_status = pack.status
        pack.verification_status = result.status
        pack.verification_result_json = json.dumps(result.model_dump(), sort_keys=True)
        # Transition DRAFT -> REVIEW_REQUIRED once verified so a human reviewer can approve.
        if result.status == "VERIFIED" and pack.status == "DRAFT":
            pack.status = "REVIEW_REQUIRED"
        elif result.status != "VERIFIED" and pack.status == "DRAFT":
            pack.status = "REVIEW_REQUIRED"

        AuditEditLogService(self.db).append_event(
            actor_id=actor_id,
            action="RULE_PACK_VERIFY",
            entity_type="rule_pack",
            entity_id=pack.pack_id,
            before_data={"status": prev_status},
            after_data={"status": pack.status, "verification_status": result.status},
            commit=False,
        )
        self.db.commit()
        return RuleVerifyResponse(
            pack_id=pack.pack_id,
            status=result.status,
            logic=result.logic,
            properties_checked=result.properties_checked,
            findings=result.findings,
            pack_status=pack.status,
        )

    def approve_pack(
        self, pack_id: str, req: RulePackApproveRequest, *, actor_id: str | None = None
    ) -> RulePackResponse:
        reviewer = req.reviewer_id.strip()
        if reviewer.lower() in _SYSTEM_ACTORS:
            raise ContractValidationError(
                "An explicit human reviewer_id is required to approve a rule pack.",
                error_code="HUMAN_REVIEWER_REQUIRED",
                details={"reviewer_id": req.reviewer_id},
            )

        pack = self.get_pack(pack_id)
        if pack.status == "APPROVED":
            raise ContractValidationError(
                f"Rule pack '{pack_id}' is already APPROVED.",
                error_code="RULE_PACK_ALREADY_APPROVED",
            )
        if not pack.clauses:
            raise ContractValidationError(
                "Cannot approve an empty rule pack with zero clauses.",
                error_code="RULE_PACK_EMPTY",
            )
        if pack.status != "REVIEW_REQUIRED":
            raise ContractValidationError(
                "Rule pack must be in REVIEW_REQUIRED status (run /verify or mark clauses for review) before human approval.",
                error_code="RULE_PACK_REVIEW_REQUIRED",
                details={"current_status": pack.status},
            )
        if pack.verification_status in {"GAP_FOUND", "CONFLICT_FOUND", "INVARIANT_VIOLATION"}:
            raise ContractValidationError(
                f"Cannot approve rule pack with unresolved ActuVerify failure: {pack.verification_status}.",
                error_code="RULE_PACK_VERIFICATION_FAILED",
                details={"verification_status": pack.verification_status},
            )

        now = datetime.now(timezone.utc)
        prev_status = pack.status
        pack.status = "APPROVED"
        pack.approved_by = reviewer
        pack.approved_at = now
        for clause in pack.clauses:
            clause.status = "APPROVED"
            clause.reviewed_by = reviewer
            clause.reviewed_at = now

        AuditEditLogService(self.db).append_event(
            actor_id=actor_id or reviewer,
            action="RULE_PACK_APPROVE",
            entity_type="rule_pack",
            entity_id=pack.pack_id,
            before_data={"status": prev_status},
            after_data={
                "status": "APPROVED",
                "approved_by": reviewer,
                "approved_at": now.isoformat(),
                "clause_hashes": [c.clause_sha256 for c in pack.clauses],
                "notes": req.notes,
            },
            commit=False,
        )
        self.db.commit()
        return self.to_response(self.get_pack(pack.pack_id))
