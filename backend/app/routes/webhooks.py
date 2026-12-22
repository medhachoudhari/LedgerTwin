"""REST API endpoints for Sandbox e-NACH / LMS Webhook Receiver."""

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models.auth import UserRecord
from app.routes.deps import get_optional_user
from app.schemas.webhooks import (
    ENachWebhookPayload,
    SimulateBatchRequest,
    SimulateBatchResponse,
    WebhookEventListResponse,
    WebhookIngestResponse,
)
from app.services.audit.webhooks import WebhookSandboxService, verify_hmac_signature

router = APIRouter(prefix="/webhooks", tags=["Sandbox Webhooks (e-NACH / LMS)"])


@router.post(
    "/enach-sandbox",
    response_model=WebhookIngestResponse,
    summary="Ingest a simulated e-NACH / AutoCollect / LMS webhook event idempotently",
)
async def ingest_enach_sandbox(
    request: Request,
    payload: ENachWebhookPayload,
    x_ledgertwin_signature: str | None = Header(default=None, alias="X-LedgerTwin-Signature"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserRecord | None = Depends(get_optional_user),
) -> WebhookIngestResponse:
    raw_body = await request.body()
    verify_hmac_signature(raw_body, x_ledgertwin_signature, settings.webhook_sandbox_secret)
    actor = user.email if user else f"webhook:{payload.provider}"
    return WebhookSandboxService(db).ingest_webhook(payload, actor_id=actor)


@router.get(
    "/events",
    response_model=WebhookEventListResponse,
    summary="List normalized sandbox webhook events chronologically",
)
def list_webhook_events(
    loan_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> WebhookEventListResponse:
    return WebhookSandboxService(db).list_events(loan_id=loan_id)


@router.post(
    "/simulate-batch",
    response_model=SimulateBatchResponse,
    summary="Simulate a batch containing 1 EMI debit, 1 NACH bounce + GST, and 1 duplicate retry",
)
def simulate_webhook_batch(
    payload: SimulateBatchRequest,
    db: Session = Depends(get_db),
    user: UserRecord | None = Depends(get_optional_user),
) -> SimulateBatchResponse:
    actor = user.email if user else "sandbox_simulator"
    return WebhookSandboxService(db).simulate_batch(payload, actor_id=actor)
