"""Append-only SHA-256 hash-chained audit edit log service (MCA Rule 11(g))."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit_edit import AuditEditLogRecord

GENESIS_HASH = "0" * 64


def _canonical_utc_iso(dt: datetime) -> str:
    """Normalize naive/aware datetimes to UTC ISO-8601 so SQLite and PostgreSQL match."""
    normalized = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return normalized.isoformat()


def compute_edit_log_hash(
    *,
    prev_hash: str,
    actor_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    before_json: str | None,
    after_json: str,
    created_at: datetime,
) -> str:
    """Compute canonical SHA-256 hash linking this audit edit entry to its predecessor."""
    payload = {
        "prev_hash": prev_hash,
        "actor_id": actor_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "before_json": before_json,
        "after_json": after_json,
        "created_at": _canonical_utc_iso(created_at),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ChainVerificationResult:
    valid: bool
    total_entries: int
    broken_at_entry_id: str | None
    reason: str | None


class AuditEditLogService:
    """Appends and cryptographically verifies hash-chained audit edit records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def append_event(
        self,
        *,
        actor_id: str,
        action: str,
        entity_type: str,
        entity_id: str,
        before_data: dict[str, Any] | None = None,
        after_data: dict[str, Any] | None = None,
        commit: bool = True,
    ) -> AuditEditLogRecord:
        """Append a new hash-chained entry to ``audit_edit_logs``."""
        latest = self.db.scalar(
            select(AuditEditLogRecord).order_by(AuditEditLogRecord.id.desc()).limit(1)
        )
        prev_hash = latest.entry_hash if latest is not None else GENESIS_HASH

        now = datetime.now(timezone.utc)
        before_json = (
            json.dumps(before_data, sort_keys=True, default=str)
            if before_data is not None
            else None
        )
        after_json = json.dumps(after_data or {}, sort_keys=True, default=str)
        entry_hash = compute_edit_log_hash(
            prev_hash=prev_hash,
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_json=before_json,
            after_json=after_json,
            created_at=now,
        )

        record = AuditEditLogRecord(
            entry_id=f"AEL-{uuid4().hex[:12].upper()}",
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_json=before_json,
            after_json=after_json,
            created_at=now,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        self.db.add(record)
        if commit:
            self.db.commit()
            self.db.refresh(record)
        else:
            self.db.flush()
        return record

    def list_entries(self, *, entity_id: str | None = None) -> list[AuditEditLogRecord]:
        """Return ordered audit edit entries, optionally filtered to one entity_id."""
        stmt = select(AuditEditLogRecord).order_by(AuditEditLogRecord.id.asc())
        if entity_id is not None:
            stmt = stmt.where(AuditEditLogRecord.entity_id == entity_id)
        return list(self.db.scalars(stmt).all())

    def verify_chain(self) -> ChainVerificationResult:
        """Verify the entire hash chain from genesis to head."""
        entries = list(
            self.db.scalars(
                select(AuditEditLogRecord).order_by(AuditEditLogRecord.id.asc())
            ).all()
        )
        expected_prev = GENESIS_HASH
        for entry in entries:
            if entry.prev_hash != expected_prev:
                return ChainVerificationResult(
                    valid=False,
                    total_entries=len(entries),
                    broken_at_entry_id=entry.entry_id,
                    reason=(
                        f"prev_hash mismatch at {entry.entry_id}: "
                        f"expected {expected_prev[:12]}..., got {entry.prev_hash[:12]}..."
                    ),
                )
            recomputed = compute_edit_log_hash(
                prev_hash=entry.prev_hash,
                actor_id=entry.actor_id,
                action=entry.action,
                entity_type=entry.entity_type,
                entity_id=entry.entity_id,
                before_json=entry.before_json,
                after_json=entry.after_json,
                created_at=entry.created_at,
            )
            if recomputed != entry.entry_hash:
                return ChainVerificationResult(
                    valid=False,
                    total_entries=len(entries),
                    broken_at_entry_id=entry.entry_id,
                    reason=f"SHA-256 payload digest mismatch at {entry.entry_id} (tampering detected).",
                )
            expected_prev = entry.entry_hash

        return ChainVerificationResult(
            valid=True,
            total_entries=len(entries),
            broken_at_entry_id=None,
            reason=None,
        )
