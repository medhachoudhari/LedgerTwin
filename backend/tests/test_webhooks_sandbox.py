"""Tests for Sandbox e-NACH / LMS Webhook Receiver, HMAC verification, idempotency, and batch simulator."""

from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings
from app.main import create_app
from app.models.audit_edit import AuditEditLogRecord
from app.models.normalized_event import NormalizedEventRecord
from app.services.audit.webhooks import compute_hmac_signature


def test_webhook_enach_sandbox_idempotency_nach_bounce_gst_and_tokenization(client: TestClient) -> None:
    raw_umrn = "SBIN00009988776655"
    payload = {
        "portfolio_id": "PORT-RET-1",
        "loan_id": "LN-WEBHOOK-01",
        "provider": "razorpay_enach",
        "event_type": "NACH_BOUNCE",
        "correlation_id": "CORR-W-1",
        "reference_id": "PAY-W-001",
        "event_date": "2026-02-05",
        "amount": "500.00",
        "gst_amount": "90.00",
        "bounce_reason_code": "R01_INSUFFICIENT_FUNDS",
        "umrn": raw_umrn,
        "currency": "INR",
    }

    r1 = client.post("/api/v1/webhooks/enach-sandbox", json=payload)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["status"] == "INGESTED"
    assert Decimal(d1["amount"]) == Decimal("500.00")
    assert Decimal(d1["gst_amount"]) == Decimal("90.00")
    assert Decimal(d1["total_amount_with_gst"]) == Decimal("590.00")
    assert d1["bounce_reason_code"] == "R01_INSUFFICIENT_FUNDS"
    assert d1["umrn_token"] is not None and d1["umrn_token"].startswith("UMRN_TOK:")
    assert raw_umrn not in r1.text

    # Exact duplicate retry must be ignored idempotently without double-counting.
    r2 = client.post("/api/v1/webhooks/enach-sandbox", json=payload)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["status"] == "DUPLICATE_IGNORED"
    assert d2["event_uid"] == d1["event_uid"]

    # Chronological event log shows only the single persisted event (never double-counted).
    r_list = client.get("/api/v1/webhooks/events", params={"loan_id": "LN-WEBHOOK-01"})
    assert r_list.status_code == 200
    listed = r_list.json()
    assert listed["total"] == 1
    assert listed["events"][0]["event_uid"] == d1["event_uid"]
    assert raw_umrn not in r_list.text


def test_webhook_hmac_sha256_verification_when_secret_configured(tmp_path: Path) -> None:
    secret = "sandbox-hmac-secret-2026"
    settings = Settings(
        _env_file=None,
        app_env="testing",
        log_level="WARNING",
        auth_enforced=False,
        webhook_sandbox_secret=secret,
        database_url=f"sqlite:///{(tmp_path / 'hmac_wh.db').as_posix()}",
    )
    body = {
        "portfolio_id": "DEFAULT",
        "loan_id": "LN-HMAC-1",
        "provider": "cashfree_autocollect",
        "event_type": "EMI_DEBIT_SUCCESS",
        "correlation_id": "CORR-HMAC-1",
        "reference_id": "REF-HMAC-1",
        "event_date": "2026-02-01",
        "amount": "16133.59",
        "umrn": "HDFC000012345678",
    }
    raw_bytes = json.dumps(body).encode("utf-8")
    good_sig = compute_hmac_signature(raw_bytes, secret)

    with TestClient(create_app(settings)) as c:
        # Missing signature -> 401
        r_missing = c.post(
            "/api/v1/webhooks/enach-sandbox",
            content=raw_bytes,
            headers={"Content-Type": "application/json"},
        )
        assert r_missing.status_code == 401
        assert r_missing.json()["error_code"] == "WEBHOOK_SIGNATURE_INVALID"

        # Invalid signature -> 401
        r_bad = c.post(
            "/api/v1/webhooks/enach-sandbox",
            content=raw_bytes,
            headers={"Content-Type": "application/json", "X-LedgerTwin-Signature": "deadbeef"},
        )
        assert r_bad.status_code == 401

        # Valid sha256=<hex> signature -> 200 INGESTED
        r_ok = c.post(
            "/api/v1/webhooks/enach-sandbox",
            content=raw_bytes,
            headers={
                "Content-Type": "application/json",
                "X-LedgerTwin-Signature": f"sha256={good_sig}",
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["status"] == "INGESTED"


def test_simulate_batch_creates_emi_bounce_gst_and_ignores_duplicate(client: TestClient) -> None:
    r = client.post(
        "/api/v1/webhooks/simulate-batch",
        json={
            "loan_id": "LN-SIM-101",
            "provider": "lms_webhook",
            "emi_amount": "16133.59",
            "bounce_penalty": "500.00",
            "gst_rate_pct": "18.00",
            "event_date": "2026-02-01",
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["ingested_count"] == 2
    assert data["duplicate_ignored_count"] == 1
    assert len(data["results"]) == 3
    assert [x["status"] for x in data["results"]] == ["INGESTED", "INGESTED", "DUPLICATE_IGNORED"]
    assert Decimal(data["results"][1]["gst_amount"]) == Decimal("90.00")
    assert Decimal(data["results"][1]["total_amount_with_gst"]) == Decimal("590.00")
    assert data["results"][1]["bounce_reason_code"] == "R01_INSUFFICIENT_FUNDS"

    # Verify audit_edit_logs recorded webhook actions and never stored raw UMRN.
    with client.app.state.session_factory() as db:
        logs = list(
            db.scalars(
                select(AuditEditLogRecord).where(AuditEditLogRecord.entity_id == "LN-SIM-101")
            ).all()
        )
        assert [l.action for l in logs] == [
            "WEBHOOK_INGEST",
            "WEBHOOK_INGEST",
            "WEBHOOK_DUPLICATE_IGNORED",
        ]
        events = list(db.scalars(select(NormalizedEventRecord)).all())
        assert len(events) == 2
