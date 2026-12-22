"""Authentication and role enforcement over EVERY business endpoint, including the floating-rate extension.

The catch-all test walks the live OpenAPI description, so an endpoint added later without protection fails here.
"""

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

PW = "correct-horse-42"
PUBLIC = {
    ("GET", "/health"), ("GET", "/api/v1/health"), ("GET", "/api/v1/auth/config"), ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"), ("POST", "/api/v1/auth/logout"),
}
CONTRACT = {
    "contract_id": "AUTHZ-1", "principal_amount": "100000.00", "annual_interest_rate": "0.095", "tenure_months": 12,
    "disbursement_date": "2025-01-01", "first_payment_date": "2025-02-01", "payment_frequency": "MONTHLY", "currency": "INR",
    "day_count_convention": "EQUAL_MONTHLY", "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
    "payment_allocation_order": "FEES_INTEREST_PRINCIPAL", "applicable_fees": [],
}


@pytest.fixture
def app_client(tmp_path: Path):
    settings = Settings(_env_file=None, app_env="testing", log_level="WARNING", auth_enforced=True,
                        database_url=f"sqlite:///{(tmp_path / 'authz.db').as_posix()}")
    with TestClient(create_app(settings)) as c:
        yield c


def sign_in(app_client: TestClient, email: str, register: bool = True) -> TestClient:
    c = TestClient(app_client.app)
    if register:
        assert c.post("/api/v1/auth/register", json={"email": email, "full_name": "T", "password": PW}).status_code == 201
    else:
        assert c.post("/api/v1/auth/login", json={"email": email, "password": PW}).status_code == 200
    return c


@pytest.fixture
def users(app_client):
    admin = sign_in(app_client, "admin@example.test")
    analyst = sign_in(app_client, "analyst@example.test")
    viewer = sign_in(app_client, "viewer@example.test")
    vid = next(u["id"] for u in admin.get("/api/v1/auth/users").json()["users"] if u["email"] == "viewer@example.test")
    assert admin.patch(f"/api/v1/auth/users/{vid}", json={"role": "viewer"}).status_code == 200
    return admin, analyst, viewer


def all_business_operations(app):
    ops = []
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if (method.upper(), path) in PUBLIC or "/auth/" in path:
                continue
            ops.append((method.upper(), path))
    return ops


def call(c: TestClient, method: str, path: str, **kw):
    url = path.replace("{contract_id}", "AUTHZ-1").replace("{loan_id}", "AUTHZ-1").replace("{pack_id}", "RP-1") \
              .replace("{benchmark_name}", "TEST").replace("{run_id}", "X") \
              .replace("{batch_id}", "X").replace("{document_id}", "DOC-X").replace("{extraction_id}", "EXT-X")
    return c.request(method, url, **kw)


def test_every_business_endpoint_rejects_anonymous_callers(app_client):
    ops = all_business_operations(app_client.app)
    assert len(ops) == 61  # 58 prior + 3 webhook sandbox endpoints (72 total less 2 health and 9 auth)
    anon = TestClient(app_client.app)
    failures = [(m, p, call(anon, m, p).status_code) for m, p in ops if call(anon, m, p).status_code != 401]
    assert failures == []


WRITES = [
    ("PUT", "/api/v1/contracts/AUTHZ-1/rate-terms", {"json": {}}),
    ("POST", "/api/v1/contracts/AUTHZ-1/rate-terms/confirm", {}),
    ("POST", "/api/v1/contracts/AUTHZ-1/rate-terms/from-documents", {}),
    ("POST", "/api/v1/contracts/AUTHZ-1/floating-ledger/generate", {}),
    ("POST", "/api/v1/contracts/AUTHZ-1/rate-verification", {"json": {"as_of_date": "2025-05-01"}}),
    ("POST", "/api/v1/contracts/AUTHZ-1/fault-attribution", {"json": {}}),
    ("POST", "/api/v1/contracts/AUTHZ-1/floating-reconciliation", {"json": {"as_of_date": "2025-05-01"}}),
    ("POST", "/api/v1/contracts/AUTHZ-1/floating-audit-report", {}),
    ("POST", "/api/v1/contracts/AUTHZ-1/documents", {"data": {"doc_type": "OTHER"}, "files": {"file": ("a.txt", io.BytesIO(b"x"), "text/plain")}}),
    ("POST", "/api/v1/benchmarks/import", {"files": {"file": ("b.csv", io.BytesIO(b"x"), "text/csv")}}),
    ("POST", "/api/v1/documents/extractions/EXT-X/decision", {"json": {"action": "REJECT"}}),
    ("POST", "/api/v1/floating-ledger/calculate", {"json": {}}),
    ("POST", "/api/v1/reports/AUTHZ-1/evidence-pack", {}),
    ("POST", "/api/v1/rules/packs", {"json": {}}),
    ("POST", "/api/v1/rules/packs/RP-1/clauses", {"json": {}}),
    ("POST", "/api/v1/rules/packs/RP-1/verify", {}),
    ("POST", "/api/v1/rules/packs/RP-1/approve", {"json": {}}),
    ("POST", "/api/v1/colending/reconcile", {"json": {}}),
    ("POST", "/api/v1/reconcile/AUTHZ-1/fault-debug", {"json": {}}),
    ("POST", "/api/v1/webhooks/enach-sandbox", {"json": {}}),
    ("POST", "/api/v1/webhooks/simulate-batch", {"json": {}}),
]
READS = [
    "/api/v1/benchmarks", "/api/v1/benchmarks/TEST/history", "/api/v1/contracts/AUTHZ-1/rate-terms",
    "/api/v1/contracts/AUTHZ-1/rate-terms/versions", "/api/v1/contracts/AUTHZ-1/floating-ledger",
    "/api/v1/contracts/AUTHZ-1/rate-verification", "/api/v1/contracts/AUTHZ-1/fault-attribution",
    "/api/v1/contracts/AUTHZ-1/financial-impact", "/api/v1/contracts/AUTHZ-1/floating-audit-report",
    "/api/v1/contracts/AUTHZ-1/documents", "/api/v1/documents/DOC-X", "/api/v1/documents/DOC-X/text", "/api/v1/documents/DOC-X/file",
    "/api/v1/contracts/AUTHZ-1/floating-reconciliation",
    "/api/v1/webhooks/events",
]


def test_viewers_cannot_write_but_can_read(users):
    admin, analyst, viewer = users
    assert analyst.post("/api/v1/contracts", json=CONTRACT).status_code == 201
    for method, path, kw in WRITES:
        r = viewer.request(method, path, **kw)
        assert r.status_code == 403, (method, path, r.status_code)
        assert r.json()["error_code"] == "FORBIDDEN"
    for path in READS:
        r = viewer.get(path)
        assert r.status_code not in (401, 403), (path, r.status_code)  # 404/200 are fine: nothing was generated yet


def test_analysts_and_admins_pass_the_role_check_on_writes(users):
    admin, analyst, viewer = users
    analyst.post("/api/v1/contracts", json=CONTRACT)
    for who in (analyst, admin):
        for method, path, kw in WRITES:
            kw = {k: (v if k != "files" else {"file": (v["file"][0], io.BytesIO(b"x"), v["file"][2])}) for k, v in kw.items()}
            assert who.request(method, path, **kw).status_code not in (401, 403), (method, path)


def test_a_signed_out_session_is_rejected_everywhere(app_client, users):
    admin, analyst, viewer = users
    assert analyst.post("/api/v1/auth/logout").status_code == 204
    for path in READS:
        assert analyst.get(path).status_code == 401
    assert analyst.post("/api/v1/contracts/AUTHZ-1/floating-audit-report").status_code == 401


def test_deactivated_users_lose_access_to_the_floating_endpoints(users):
    admin, analyst, viewer = users
    uid = next(u["id"] for u in admin.get("/api/v1/auth/users").json()["users"] if u["email"] == "analyst@example.test")
    assert admin.patch(f"/api/v1/auth/users/{uid}", json={"is_active": False}).status_code == 200
    assert analyst.get("/api/v1/benchmarks").status_code == 401


def test_uploaded_documents_are_never_served_to_anonymous_callers(users, app_client):
    admin, analyst, viewer = users
    analyst.post("/api/v1/contracts", json=CONTRACT)
    d = analyst.post("/api/v1/contracts/AUTHZ-1/documents", data={"doc_type": "SANCTION_LETTER"},
                     files={"file": ("s.txt", io.BytesIO(b"1.1 A spread of 3% applies."), "text/plain")}).json()
    anon = TestClient(app_client.app)
    for suffix in ("", "/text", "/file"):
        assert anon.get(f"/api/v1/documents/{d['document_id']}{suffix}").status_code == 401
    assert viewer.get(f"/api/v1/documents/{d['document_id']}/file").status_code == 200  # signed-in readers may read (documented limit)
