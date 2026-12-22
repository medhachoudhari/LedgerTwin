"""Pydantic v2 schemas for Sandbox e-NACH / LMS Webhook Receiver."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

WebhookProvider = Literal["razorpay_enach", "cashfree_autocollect", "lms_webhook"]
WebhookEventType = Literal[
    "EMI_DEBIT_SUCCESS",
    "NACH_BOUNCE",
    "FEE_CHARGED",
    "RATE_RESET",
    "PREPAYMENT",
]


def _ensure_finite(val: Decimal | None) -> Decimal | None:
    if val is not None and not val.is_finite():
        raise ValueError("Monetary values must be finite decimals.")
    return val


class ENachWebhookPayload(BaseModel):
    """Simulated webhook payload from an e-NACH, AutoCollect, or LMS provider."""

    model_config = ConfigDict(extra="forbid")

    portfolio_id: str = Field(default="DEFAULT", min_length=1, max_length=64)
    loan_id: str = Field(min_length=1, max_length=64)
    provider: WebhookProvider
    event_type: WebhookEventType
    correlation_id: str = Field(min_length=1, max_length=128)
    reference_id: str = Field(min_length=1, max_length=128)
    event_date: date
    amount: Decimal = Field(ge=Decimal("0"))
    currency: str = Field(default="INR", min_length=3, max_length=3)
    bounce_reason_code: str | None = Field(default=None, max_length=32)
    gst_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    umrn: str | None = Field(default=None, max_length=128)
    notes: str | None = Field(default=None, max_length=255)

    @field_validator("amount", "gst_amount", mode="after")
    @classmethod
    def check_finite(cls, v: Decimal | None) -> Decimal | None:
        return _ensure_finite(v)


class WebhookIngestResponse(BaseModel):
    """Normalized sandbox webhook event record with idempotency status."""

    status: Literal["INGESTED", "DUPLICATE_IGNORED"]
    event_uid: str
    loan_id: str
    portfolio_id: str
    provider: str
    event_type: str
    correlation_id: str
    reference_id: str
    event_date: date
    amount: Decimal
    gst_amount: Decimal | None
    total_amount_with_gst: Decimal
    currency: str
    bounce_reason_code: str | None
    umrn_token: str | None
    created_at: datetime


class WebhookEventListResponse(BaseModel):
    loan_id: str | None
    total: int
    events: list[WebhookIngestResponse]


class SimulateBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    loan_id: str = Field(min_length=1, max_length=64)
    portfolio_id: str = Field(default="DEFAULT", min_length=1, max_length=64)
    provider: WebhookProvider = "razorpay_enach"
    emi_amount: Decimal = Field(default=Decimal("16133.59"), gt=Decimal("0"))
    bounce_penalty: Decimal = Field(default=Decimal("500.00"), ge=Decimal("0"))
    gst_rate_pct: Decimal = Field(default=Decimal("18.00"), ge=Decimal("0"), le=Decimal("100"))
    event_date: date = Field(default_factory=lambda: date(2026, 2, 1))

    @field_validator("emi_amount", "bounce_penalty", "gst_rate_pct", mode="after")
    @classmethod
    def check_finite(cls, v: Decimal) -> Decimal:
        res = _ensure_finite(v)
        assert res is not None
        return res


class SimulateBatchResponse(BaseModel):
    loan_id: str
    ingested_count: int
    duplicate_ignored_count: int
    results: list[WebhookIngestResponse]
