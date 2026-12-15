"""Authentication, session and user-management endpoints."""

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models.auth import UserRecord
from app.routes.deps import get_current_user, require_admin, session_token
from app.schemas.auth import (
    AdminResetPasswordRequest,
    AuthConfigResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    UpdateUserRequest,
    UserListResponse,
    UserResponse,
)
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_cookie(response: Response, settings: Settings, token: str, *, remember: bool) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,  # not readable by JavaScript
        secure=settings.auth_cookie_secure,
        samesite="lax",  # not sent on cross-site POSTs (CSRF defence)
        path="/",
        max_age=settings.auth_remember_days * 86400 if remember else None,
    )


@router.get("/config", response_model=AuthConfigResponse, summary="Public authentication settings")
def auth_config(settings: Settings = Depends(get_settings)) -> AuthConfigResponse:
    return AuthConfigResponse(
        auth_enforced=settings.auth_enforced,
        registration_enabled=settings.auth_registration_enabled,
        min_password_length=settings.auth_min_password_length,
    )


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED, summary="Create an account and sign in")
def register(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserRecord:
    svc = AuthService(db, settings)
    user = svc.register(email=payload.email, full_name=payload.full_name, password=payload.password)
    token, _ = svc.create_session(user, remember=False)
    _set_cookie(response, settings, token, remember=False)
    return user


@router.post("/login", response_model=UserResponse, summary="Sign in")
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserRecord:
    svc = AuthService(db, settings)
    user = svc.authenticate(email=payload.email, password=payload.password)
    token, _ = svc.create_session(user, remember=payload.remember_me)
    _set_cookie(response, settings, token, remember=payload.remember_me)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out (revokes the session)")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    AuthService(db, settings).revoke_token(session_token(request, settings))
    response.delete_cookie(settings.auth_cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserResponse, summary="The signed-in user")
def me(user: UserRecord = Depends(get_current_user)) -> UserRecord:
    return user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT, summary="Change your password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: UserRecord = Depends(get_current_user),
) -> Response:
    AuthService(db, settings).change_password(
        user,
        current=payload.current_password,
        new=payload.new_password,
        keep_token=session_token(request, settings),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/users", response_model=UserListResponse, summary="List users (admin)")
def list_users(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _admin: UserRecord = Depends(require_admin),
) -> UserListResponse:
    users = AuthService(db, settings).list_users()
    return UserListResponse(total=len(users), users=[UserResponse.model_validate(u) for u in users])


@router.patch("/users/{user_id}", response_model=UserResponse, summary="Change a user's role or active state (admin)")
def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    admin: UserRecord = Depends(require_admin),
) -> UserRecord:
    return AuthService(db, settings).update_user(admin, user_id, role=payload.role, is_active=payload.is_active)


@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT, summary="Set a new password for a user (admin)")
def admin_reset_password(
    user_id: int,
    payload: AdminResetPasswordRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _admin: UserRecord = Depends(require_admin),
) -> Response:
    AuthService(db, settings).admin_reset_password(user_id, new_password=payload.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
