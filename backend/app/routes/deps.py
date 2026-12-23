"""Authentication / authorisation dependencies shared by all protected routers."""

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthError
from app.database.session import get_db
from app.models.auth import UserRecord
from app.services.auth import AuthService

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
WRITE_ROLES = {"analyst", "admin"}


def session_token(request: Request, settings: Settings) -> str | None:
    return request.cookies.get(settings.auth_cookie_name)


def get_optional_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserRecord | None:
    return AuthService(db, settings).user_for_token(session_token(request, settings))


def get_current_user(user: UserRecord | None = Depends(get_optional_user)) -> UserRecord:
    if user is None:
        raise AuthError("Sign in to continue.", status_code=401, error_code="AUTHENTICATION_REQUIRED")
    return user


def require_admin(user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if user.role != "admin":
        raise AuthError("Administrator access is required.", status_code=403, error_code="FORBIDDEN")
    return user


def enforce_signed_in(
    user: UserRecord | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
) -> None:
    """Require an authenticated user when auth is enforced (read-only/stateless routes)."""
    if not settings.auth_enforced:
        return
    if user is None:
        raise AuthError("Sign in to continue.", status_code=401, error_code="AUTHENTICATION_REQUIRED")


def enforce_access(
    request: Request,
    user: UserRecord | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
) -> None:
    """Router-level guard for every business endpoint.

    Reads require any signed-in user. Anything that creates or changes data (non-GET methods, or the
    audit-report GET that appends a REPORT_GENERATION event) requires the analyst or admin role.
    """
    if not settings.auth_enforced:
        return
    if user is None:
        raise AuthError("Sign in to continue.", status_code=401, error_code="AUTHENTICATION_REQUIRED")
    writes = request.method not in SAFE_METHODS or (
        request.query_params.get("record_audit_event", "").lower() in {"1", "true", "yes", "on"}
    )
    if writes and user.role not in WRITE_ROLES:
        raise AuthError(
            "Your role is read-only and cannot make this change.",
            status_code=403,
            error_code="FORBIDDEN",
            details={"role": user.role, "required": sorted(WRITE_ROLES)},
        )
