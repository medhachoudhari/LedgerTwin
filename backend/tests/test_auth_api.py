"""Authentication, session, role-based access and account-security tests."""

from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text

from app.core.config import Settings
from app.main import create_app

PW = "correct-horse-42"
CONTRACT = {
    "contract_id": "AUTH-T-1", "principal_amount": "1000.00", "annual_interest_rate": "0.10",
    "tenure_months": 12, "disbursement_date": "2026-01-01", "first_payment_date": "2026-02-01",
    "payment_frequency": "MONTHLY", "currency": "INR", "day_count_convention": "EQUAL_MONTHLY",
    "rounding_policy": {"rounding_mode": "ROUND_HALF_UP", "monetary_precision": 2},
    "payment_allocation_order": "FEES_INTEREST_PRINCIPAL", "applicable_fees": [],
}


def make_settings(tmp_path: Path, **kw) -> Settings:
    return Settings(
        _env_file=None, app_env="testing", log_level="WARNING", auth_enforced=True,
        database_url=f"sqlite:///{(tmp_path / 'auth.db').as_posix()}", **kw,
    )


@pytest.fixture
def secured(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(tmp_path))) as c:
        yield c


def reg(c: TestClient, email: str, name: str = "Test User", pw: str = PW):
    return c.post("/api/v1/auth/register", json={"email": email, "full_name": name, "password": pw})


def fresh(app_client: TestClient) -> TestClient:
    """A second browser (no shared cookies) against the same app."""
    return TestClient(app_client.app)


def test_business_routes_require_authentication(secured: TestClient) -> None:
    r = secured.get("/api/v1/contracts/X")
    assert r.status_code == 401
    assert r.json()["error_code"] == "AUTHENTICATION_REQUIRED"
    assert secured.post("/api/v1/contracts", json=CONTRACT).status_code == 401
    assert secured.get("/health").status_code == 200
    assert secured.get("/api/v1/health").status_code == 200
    assert secured.get("/api/v1/auth/me").status_code == 401


def test_first_user_is_admin_later_users_analyst(secured: TestClient) -> None:
    a = reg(secured, "Admin@Example.com")
    assert a.status_code == 201
    assert a.json()["role"] == "admin"
    assert a.json()["email"] == "admin@example.com"
    assert "password" not in a.text and "hash" not in a.text
    b = reg(fresh(secured), "second@example.com")
    assert b.json()["role"] == "analyst"


def test_registration_validation(secured: TestClient) -> None:
    assert reg(secured, "not-an-email").json()["error_code"] == "INVALID_EMAIL"
    weak = reg(secured, "a@example.com", pw="short1")
    assert weak.status_code == 422 and weak.json()["error_code"] == "WEAK_PASSWORD"
    assert reg(secured, "a@example.com", pw="onlyletterspassword").status_code == 422
    assert reg(secured, "a@example.com").status_code == 201
    dup = reg(fresh(secured), "A@example.com")
    assert dup.status_code == 409 and dup.json()["error_code"] == "EMAIL_ALREADY_REGISTERED"


def test_registration_can_be_disabled(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path, auth_registration_enabled=False))) as c:
        r = reg(c, "a@example.com")
        assert r.status_code == 403 and r.json()["error_code"] == "REGISTRATION_DISABLED"
        assert c.get("/api/v1/auth/config").json()["registration_enabled"] is False


def test_login_sets_httponly_cookie_and_me_persists(secured: TestClient) -> None:
    reg(secured, "u@example.com")
    c = fresh(secured)
    r = c.post("/api/v1/auth/login", json={"email": "U@example.com", "password": PW})
    assert r.status_code == 200
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header and "max-age" not in header
    assert c.get("/api/v1/auth/me").json()["email"] == "u@example.com"
    assert c.get("/api/v1/contracts/NOPE").status_code == 404  # authenticated, resource missing


def test_remember_me_sets_persistent_cookie(secured: TestClient) -> None:
    reg(secured, "u@example.com")
    r = fresh(secured).post("/api/v1/auth/login", json={"email": "u@example.com", "password": PW, "remember_me": True})
    assert "max-age=2592000" in r.headers["set-cookie"].lower()


def test_bad_credentials_do_not_reveal_which_part_was_wrong(secured: TestClient) -> None:
    reg(secured, "u@example.com")
    c = fresh(secured)
    wrong_pw = c.post("/api/v1/auth/login", json={"email": "u@example.com", "password": "nope-nope-123"})
    unknown = c.post("/api/v1/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-123"})
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()


def test_lockout_after_repeated_failures(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path, auth_max_failed_attempts=3))) as c:
        reg(c, "u@example.com")
        k = fresh(c)
        for _ in range(3):
            assert k.post("/api/v1/auth/login", json={"email": "u@example.com", "password": "bad-bad-bad1"}).status_code == 401
        locked = k.post("/api/v1/auth/login", json={"email": "u@example.com", "password": PW})
        assert locked.status_code == 429 and locked.json()["error_code"] == "ACCOUNT_LOCKED"


def test_logout_revokes_session_server_side(secured: TestClient) -> None:
    reg(secured, "u@example.com")
    c = fresh(secured)
    c.post("/api/v1/auth/login", json={"email": "u@example.com", "password": PW})
    stolen = dict(c.cookies)
    assert c.post("/api/v1/auth/logout").status_code == 204
    assert c.get("/api/v1/auth/me").status_code == 401
    replay = TestClient(secured.app, cookies=stolen)  # the old cookie value must be dead
    assert replay.get("/api/v1/auth/me").status_code == 401


def test_passwords_and_tokens_are_never_stored_in_plain_text(tmp_path: Path) -> None:
    s = make_settings(tmp_path)
    with TestClient(create_app(s)) as c:
        reg(c, "u@example.com")
        token = c.cookies.get("lt_session")
    eng = create_engine(s.database_url)
    with eng.connect() as conn:
        pw_hash = conn.execute(text("select password_hash from users")).scalar_one()
        tok_hash = conn.execute(text("select token_hash from user_sessions")).scalar_one()
    assert PW not in pw_hash and pw_hash.startswith("scrypt$")
    assert token and token != tok_hash and len(tok_hash) == 64


def test_viewer_can_read_but_not_write_analyst_can(secured: TestClient, tmp_path: Path) -> None:
    admin = secured
    reg(admin, "admin@example.com")
    other = fresh(secured)
    other_user = reg(other, "v@example.com").json()
    # While an analyst, create a contract.
    assert other.post("/api/v1/contracts", json=CONTRACT).status_code == 201
    # Admin demotes to viewer.
    assert admin.patch(f"/api/v1/auth/users/{other_user['id']}", json={"role": "viewer"}).status_code == 200
    assert other.get("/api/v1/contracts/AUTH-T-1").status_code == 200
    denied = other.post("/api/v1/contracts/AUTH-T-1/shadow-ledger/generate")
    assert denied.status_code == 403 and denied.json()["error_code"] == "FORBIDDEN"
    # The audit-report GET that records an event is a write.
    assert other.get("/api/v1/reconciliation/runs/NOPE/audit-report?record_audit_event=true").status_code == 403


def test_admin_endpoints_are_admin_only_and_keep_one_admin(secured: TestClient) -> None:
    me = reg(secured, "admin@example.com").json()
    analyst = fresh(secured)
    reg(analyst, "a@example.com")
    assert analyst.get("/api/v1/auth/users").status_code == 403
    assert secured.get("/api/v1/auth/users").json()["total"] == 2
    last = secured.patch(f"/api/v1/auth/users/{me['id']}", json={"role": "viewer"})
    assert last.status_code == 409 and last.json()["error_code"] == "LAST_ADMIN"
    assert secured.patch(f"/api/v1/auth/users/{me['id']}", json={"is_active": False}).status_code == 409


def test_disabling_a_user_ends_their_sessions(secured: TestClient) -> None:
    reg(secured, "admin@example.com")
    victim = fresh(secured)
    v = reg(victim, "v@example.com").json()
    assert victim.get("/api/v1/auth/me").status_code == 200
    secured.patch(f"/api/v1/auth/users/{v['id']}", json={"is_active": False})
    assert victim.get("/api/v1/auth/me").status_code == 401
    login = fresh(secured).post("/api/v1/auth/login", json={"email": "v@example.com", "password": PW})
    assert login.status_code == 403 and login.json()["error_code"] == "ACCOUNT_DISABLED"


def test_change_password_signs_out_other_devices(secured: TestClient) -> None:
    reg(secured, "u@example.com")
    laptop = fresh(secured)
    laptop.post("/api/v1/auth/login", json={"email": "u@example.com", "password": PW})
    bad = secured.post("/api/v1/auth/change-password", json={"current_password": "wrong-wrong-1", "new_password": "brand-new-pass-77"})
    assert bad.status_code == 400 and bad.json()["error_code"] == "INVALID_CURRENT_PASSWORD"
    weak = secured.post("/api/v1/auth/change-password", json={"current_password": PW, "new_password": "short"})
    assert weak.status_code == 422
    ok = secured.post("/api/v1/auth/change-password", json={"current_password": PW, "new_password": "brand-new-pass-77"})
    assert ok.status_code == 204
    assert secured.get("/api/v1/auth/me").status_code == 200   # this device stays signed in
    assert laptop.get("/api/v1/auth/me").status_code == 401    # the other device is signed out
    assert fresh(secured).post("/api/v1/auth/login", json={"email": "u@example.com", "password": "brand-new-pass-77"}).status_code == 200


def test_auth_is_unenforced_only_when_explicitly_disabled(tmp_path: Path) -> None:
    s = Settings(_env_file=None, app_env="testing", log_level="WARNING", database_url=f"sqlite:///{(tmp_path / 'x.db').as_posix()}", auth_enforced=False)
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/contracts/NOPE").status_code == 404


def test_default_configuration_enforces_authentication(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTH_ENFORCED", raising=False)
    assert Settings(_env_file=None).auth_enforced is True


def test_admin_can_reset_a_forgotten_password_and_clear_lockout(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path, auth_max_failed_attempts=3))) as admin:
        reg(admin, "admin@example.com")
        user = fresh(admin)
        uid = reg(user, "u@example.com").json()["id"]
        k = fresh(admin)
        for _ in range(3):
            k.post("/api/v1/auth/login", json={"email": "u@example.com", "password": "bad-bad-bad1"})
        assert k.post("/api/v1/auth/login", json={"email": "u@example.com", "password": PW}).status_code == 429
        assert user.post(f"/api/v1/auth/users/{uid}/reset-password", json={"new_password": "temporary-pass-9"}).status_code == 403
        assert admin.post(f"/api/v1/auth/users/{uid}/reset-password", json={"new_password": "short"}).status_code == 422
        assert admin.post(f"/api/v1/auth/users/{uid}/reset-password", json={"new_password": "temporary-pass-9"}).status_code == 204
        assert user.get("/api/v1/auth/me").status_code == 401  # old sessions ended
        assert fresh(admin).post("/api/v1/auth/login", json={"email": "u@example.com", "password": "temporary-pass-9"}).status_code == 200
