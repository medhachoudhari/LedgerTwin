"""Account registration, authentication, session and role management."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AuthError
from app.core.security import (
    burn_password_check,
    hash_password,
    hash_token,
    is_valid_email,
    new_session_token,
    password_problems,
    verify_password,
)
from app.models.auth import SessionRecord, UserRecord

ROLES = ("viewer", "analyst", "admin")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; everything stored is UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class AuthService:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # ---- helpers -------------------------------------------------------------------------
    @staticmethod
    def normalize_email(email: str) -> str:
        return email.strip().lower()

    def _by_email(self, email: str) -> UserRecord | None:
        return self.db.scalar(select(UserRecord).where(UserRecord.email == email))

    def _check_password_policy(self, password: str, email: str) -> None:
        problems = password_problems(
            password, min_length=self.settings.auth_min_password_length, email=email
        )
        if problems:
            raise AuthError(
                "The password does not meet the policy.",
                status_code=422,
                error_code="WEAK_PASSWORD",
                details={"problems": problems},
            )

    # ---- registration --------------------------------------------------------------------
    def register(self, *, email: str, full_name: str, password: str) -> UserRecord:
        if not self.settings.auth_registration_enabled:
            raise AuthError("Registration is disabled.", status_code=403, error_code="REGISTRATION_DISABLED")
        email = self.normalize_email(email)
        full_name = full_name.strip()
        if not is_valid_email(email):
            raise AuthError("Enter a valid email address.", status_code=422, error_code="INVALID_EMAIL")
        if not full_name:
            raise AuthError("Full name is required.", status_code=422, error_code="INVALID_NAME")
        self._check_password_policy(password, email)
        if self._by_email(email) is not None:
            raise AuthError("An account with this email already exists.", status_code=409, error_code="EMAIL_ALREADY_REGISTERED")
        count = self.db.scalar(select(func.count()).select_from(UserRecord)) or 0
        user = UserRecord(
            email=email,
            full_name=full_name,
            password_hash=hash_password(password),
            # The first account bootstraps the system as administrator.
            role="admin" if count == 0 else self.settings.auth_default_role,
            is_active=True,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    # ---- authentication ------------------------------------------------------------------
    def authenticate(self, *, email: str, password: str) -> UserRecord:
        email = self.normalize_email(email)
        user = self._by_email(email)
        invalid = AuthError("Invalid email or password.", status_code=401, error_code="INVALID_CREDENTIALS")
        if user is None:
            burn_password_check(password)
            raise invalid
        now = _now()
        locked_until = _aware(user.locked_until)
        if locked_until and locked_until > now:
            minutes = max(1, int((locked_until - now).total_seconds() // 60) + 1)
            raise AuthError(
                f"Too many failed attempts. Try again in about {minutes} minute(s).",
                status_code=429,
                error_code="ACCOUNT_LOCKED",
                details={"retry_after_minutes": minutes},
            )
        if not verify_password(password, user.password_hash):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= self.settings.auth_max_failed_attempts:
                user.locked_until = now + timedelta(minutes=self.settings.auth_lockout_minutes)
                user.failed_login_attempts = 0
            self.db.commit()
            raise invalid
        if not user.is_active:
            raise AuthError("This account has been disabled.", status_code=403, error_code="ACCOUNT_DISABLED")
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        self.db.commit()
        return user

    # ---- sessions ------------------------------------------------------------------------
    def create_session(self, user: UserRecord, *, remember: bool) -> tuple[str, datetime]:
        now = _now()
        self.db.execute(delete(SessionRecord).where(SessionRecord.expires_at < now))
        lifetime = (
            timedelta(days=self.settings.auth_remember_days)
            if remember
            else timedelta(hours=self.settings.auth_session_hours)
        )
        token = new_session_token()
        self.db.add(
            SessionRecord(
                user_id=user.id,
                token_hash=hash_token(token),
                created_at=now,
                expires_at=now + lifetime,
                remember=remember,
            )
        )
        self.db.commit()
        return token, now + lifetime

    def user_for_token(self, token: str | None) -> UserRecord | None:
        if not token:
            return None
        row = self.db.scalar(select(SessionRecord).where(SessionRecord.token_hash == hash_token(token)))
        if row is None:
            return None
        if _aware(row.expires_at) <= _now():  # type: ignore[operator]
            self.db.delete(row)
            self.db.commit()
            return None
        user = self.db.get(UserRecord, row.user_id)
        if user is None or not user.is_active:
            return None
        return user

    def revoke_token(self, token: str | None) -> None:
        if token:
            self.db.execute(delete(SessionRecord).where(SessionRecord.token_hash == hash_token(token)))
            self.db.commit()

    # ---- account management --------------------------------------------------------------
    def change_password(self, user: UserRecord, *, current: str, new: str, keep_token: str | None) -> None:
        if not verify_password(current, user.password_hash):
            raise AuthError("The current password is incorrect.", status_code=400, error_code="INVALID_CURRENT_PASSWORD")
        self._check_password_policy(new, user.email)
        user.password_hash = hash_password(new)
        # Sign out every other device.
        stmt = delete(SessionRecord).where(SessionRecord.user_id == user.id)
        if keep_token:
            stmt = stmt.where(SessionRecord.token_hash != hash_token(keep_token))
        self.db.execute(stmt)
        self.db.commit()

    def list_users(self) -> list[UserRecord]:
        return list(self.db.scalars(select(UserRecord).order_by(UserRecord.created_at)))

    def update_user(self, actor: UserRecord, user_id: int, *, role: str | None, is_active: bool | None) -> UserRecord:
        target = self.db.get(UserRecord, user_id)
        if target is None:
            raise AuthError("User not found.", status_code=404, error_code="USER_NOT_FOUND")
        if role is not None and role not in ROLES:
            raise AuthError("Unknown role.", status_code=422, error_code="INVALID_ROLE")
        demoting = target.role == "admin" and (
            (role is not None and role != "admin") or is_active is False
        )
        if demoting:
            other_admins = self.db.scalar(
                select(func.count())
                .select_from(UserRecord)
                .where(UserRecord.role == "admin", UserRecord.is_active.is_(True), UserRecord.id != target.id)
            ) or 0
            if other_admins == 0:
                raise AuthError(
                    "At least one active administrator must remain.",
                    status_code=409,
                    error_code="LAST_ADMIN",
                )
        if role is not None:
            target.role = role
        if is_active is not None:
            target.is_active = is_active
            if not is_active:
                self.db.execute(delete(SessionRecord).where(SessionRecord.user_id == target.id))
        self.db.commit()
        self.db.refresh(target)
        return target

    def admin_reset_password(self, user_id: int, *, new_password: str) -> UserRecord:
        """Admin-initiated reset (no email service): sets the password, ends all sessions, clears lockout."""
        target = self.db.get(UserRecord, user_id)
        if target is None:
            raise AuthError("User not found.", status_code=404, error_code="USER_NOT_FOUND")
        self._check_password_policy(new_password, target.email)
        target.password_hash = hash_password(new_password)
        target.failed_login_attempts = 0
        target.locked_until = None
        self.db.execute(delete(SessionRecord).where(SessionRecord.user_id == target.id))
        self.db.commit()
        self.db.refresh(target)
        return target
