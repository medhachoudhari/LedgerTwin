"""Sandbox e-NACH / LMS webhook ingestion, HMAC verification, and batch simulator."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import hashlib
import hmac
import json
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import RoundingMode
from app.core.exceptions import AuthError
from app.models.loan_contract import LoanContractRecord
from app.models.normalized_event import NormalizedEventRecord
from app.schemas.webhooks import (
    ENachWebhookPayload,
    SimulateBatchRequest,
    SimulateBatchResponse,
    WebhookEventListResponse,
    WebhookIngestResponse,
)
from app.services.audit.edit_log import AuditEditLogService
from app.services.audit.normalized_events import NormalizedEventService
from app.utils.decimal_math import quantize_money


def _q2(val: Decimal) -> Decimal:
    return quantize_money(val, precision=2, rounding_mode=RoundingMode.ROUND_HALF_UP)


def tokenize_umrn(umrn: str | None) -> str | None:
    """Deterministically tokenize UMRN/mandate IDs so raw values are never persisted."""
    if umrn is None or not umrn.strip():
        return None
    cleaned = umrn.strip()
    if cleaned.startswith("UMRN_TOK:"):
        return cleaned
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]
    return f"UMRN_TOK:{digest}"


def compute_hmac_signature(raw_body: bytes, secret: str) -> str:
    """Compute hex HMAC-SHA256 signature for sandbox webhook verification."""
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_hmac_signature(
    raw_body: bytes, signature_header: str | None, secret: str | None
) -> None:
    """Verify ``X-LedgerTwin-Signature`` when ``webhook_sandbox_secret`` is configured."""
    if not secret:
        return
    if not signature_header or not signature_header.strip():
        raise AuthError(
            "Missing X-LedgerTwin-Signature header.",
            status_code=401,
            error_code="WEBHOOK_SIGNATURE_INVALID",
        )
    provided = signature_header.strip()
    if provided.lower().startswith("sha256="):
        provided = provided[7:].strip()
    expected = compute_hmac_signature(raw_body, secret)
    if not hmac.compare_digest(provided.lower(), expected.lower()):
        raise AuthError(
            "Invalid X-LedgerTwin-Signature HMAC digest.",
            status_code=401,
            error_code="WEBHOOK_SIGNATURE_INVALID",
        )


class WebhookSandboxService:
    """Routes simulated e-NACH / LMS webhooks through NormalizedEventService idempotency."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._events = NormalizedEventService(db)

    def ingest_webhook(
        self, payload: ENachWebhookPayload, *, actor_id: str = "webhook_sandbox"
    ) -> WebhookIngestResponse:
        contract_pk = self.db.scalar(
            select(LoanContractRecord.id).where(
                LoanContractRecord.contract_id == payload.loan_id.strip()
            )
        )
        base_amount = _q2(payload.amount)
        gst_amount = _q2(payload.gst_amount) if payload.gst_amount is not None else None
        total_amount = _q2(base_amount + (gst_amount or Decimal("0.00")))
        umrn_token = tokenize_umrn(payload.umrn)
        currency = payload.currency.strip().upper()
        loan_id = payload.loan_id.strip()

        event_payload = {
            "loan_id": loan_id,
            "provider": payload.provider,
            "base_amount": format(base_amount, "f"),
            "gst_amount": format(gst_amount, "f") if gst_amount is not None else None,
            "total_amount_with_gst": format(total_amount, "f"),
            "bounce_reason_code": payload.bounce_reason_code.strip()
            if payload.bounce_reason_code
            else None,
            "umrn_token": umrn_token,
            "notes": payload.notes.strip() if payload.notes else None,
        }

        record, created = self._events.ingest_idempotent(
            portfolio_id=payload.portfolio_id.strip(),
            correlation_id=payload.correlation_id.strip(),
            reference_type=payload.provider.upper(),
            reference_id=payload.reference_id.strip(),
            event_type=payload.event_type,
            event_date=payload.event_date,
            amount=total_amount,
            currency=currency,
            loan_contract_id=contract_pk,
            payload=event_payload,
        )

        status_label = "INGESTED" if created else "DUPLICATE_IGNORED"
        AuditEditLogService(self.db).append_event(
            actor_id=actor_id,
            action="WEBHOOK_INGEST" if created else "WEBHOOK_DUPLICATE_IGNORED",
            entity_type="normalized_event",
            entity_id=loan_id,
            before_data=None,
            after_data={
                "event_uid": record.event_uid,
                "status": status_label,
                "provider": payload.provider,
                "event_type": payload.event_type,
                "correlation_id": payload.correlation_id.strip(),
                "reference_id": payload.reference_id.strip(),
                "total_amount_with_gst": format(total_amount, "f"),
                "umrn_token": umrn_token,
            },
        )

        return self._to_response(record, status=status_label)

    @staticmethod
    def _to_response(
        rec: NormalizedEventRecord, *, status: str = "INGESTED"
    ) -> WebhookIngestResponse:
        meta = json.loads(rec.payload_json or "{}")
        base_amt = Decimal(str(meta.get("base_amount", format(rec.amount, "f"))))
        raw_gst = meta.get("gst_amount")
        gst_amt = Decimal(str(raw_gst)) if raw_gst is not None else None
        total_amt = Decimal(str(meta.get("total_amount_with_gst", format(rec.amount, "f"))))

        return WebhookIngestResponse(
            status=status,  # type: ignore[arg-type]
            event_uid=rec.event_uid,
            loan_id=str(meta.get("loan_id", "")),
            portfolio_id=rec.portfolio_id,
            provider=str(meta.get("provider", rec.reference_type.lower())),
            event_type=rec.event_type,
            correlation_id=rec.correlation_id,
            reference_id=rec.reference_id,
            event_date=rec.event_date,
            amount=base_amt,
            gst_amount=gst_amt,
            total_amount_with_gst=total_amt,
            currency=rec.currency,
            bounce_reason_code=meta.get("bounce_reason_code"),
            umrn_token=meta.get("umrn_token"),
            created_at=rec.created_at,
        )

    def list_events(self, *, loan_id: str | None = None) -> WebhookEventListResponse:
        stmt = select(NormalizedEventRecord).order_by(
            NormalizedEventRecord.event_date.asc(),
            NormalizedEventRecord.id.asc(),
        )
        rows = list(self.db.scalars(stmt).all())
        items = [self._to_response(r, status="INGESTED") for r in rows]
        if loan_id is not None and loan_id.strip():
            target = loan_id.strip()
            items = [i for i in items if i.loan_id == target]
        return WebhookEventListResponse(
            loan_id=loan_id.strip() if loan_id and loan_id.strip() else None,
            total=len(items),
            events=items,
        )

    def simulate_batch(
        self, req: SimulateBatchRequest, *, actor_id: str = "sandbox_simulator"
    ) -> SimulateBatchResponse:
        batch_tag = uuid4().hex[:8].upper()
        loan_id = req.loan_id.strip()
        emi = _q2(req.emi_amount)
        penalty = _q2(req.bounce_penalty)
        with localcontext() as ctx:
            ctx.prec = 18
            ctx.rounding = ROUND_HALF_EVEN
            gst_raw = penalty * (req.gst_rate_pct / Decimal("100"))
        gst = _q2(gst_raw)

        # 1. Normal EMI debit
        ev_emi = ENachWebhookPayload(
            portfolio_id=req.portfolio_id,
            loan_id=loan_id,
            provider=req.provider,
            event_type="EMI_DEBIT_SUCCESS",
            correlation_id=f"SIM-{batch_tag}-EMI",
            reference_id=f"REF-{batch_tag}-001",
            event_date=req.event_date,
            amount=emi,
            currency="INR",
            umrn=f"SBIN0000{batch_tag}9912",
            notes="Sandbox simulated EMI auto-debit",
        )
        # 2. NACH bounce + penalty with GST
        ev_bounce = ENachWebhookPayload(
            portfolio_id=req.portfolio_id,
            loan_id=loan_id,
            provider=req.provider,
            event_type="NACH_BOUNCE",
            correlation_id=f"SIM-{batch_tag}-BOUNCE",
            reference_id=f"REF-{batch_tag}-002",
            event_date=date.fromordinal(req.event_date.toordinal() + 5),
            amount=penalty,
            gst_amount=gst,
            bounce_reason_code="R01_INSUFFICIENT_FUNDS",
            currency="INR",
            umrn=f"SBIN0000{batch_tag}9912",
            notes="Sandbox simulated NACH bounce charge + 18% GST",
        )
        # 3. Duplicate retry of event #1 to demonstrate composite idempotency
        ev_retry = ev_emi.model_copy()

        results = [
            self.ingest_webhook(ev_emi, actor_id=actor_id),
            self.ingest_webhook(ev_bounce, actor_id=actor_id),
            self.ingest_webhook(ev_retry, actor_id=actor_id),
        ]
        ingested = sum(1 for r in results if r.status == "INGESTED")
        dups = sum(1 for r in results if r.status == "DUPLICATE_IGNORED")

        return SimulateBatchResponse(
            loan_id=loan_id,
            ingested_count=ingested,
            duplicate_ignored_count=dups,
            results=results,
        )
