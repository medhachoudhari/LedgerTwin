"""Application configuration and explicit financial calculation-policy settings."""

from decimal import Decimal
from enum import Enum
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DayCountConvention(str, Enum):
    """Explicit day-count conventions supported by LedgerTwin calculation policies."""

    ACT_365 = "ACT_365"
    ACT_360 = "ACT_360"
    THIRTY_360 = "THIRTY_360"
    EQUAL_MONTHLY = "EQUAL_MONTHLY"


class RoundingMode(str, Enum):
    """Explicit decimal rounding modes mapped to Python's decimal module."""

    ROUND_HALF_UP = "ROUND_HALF_UP"
    ROUND_HALF_EVEN = "ROUND_HALF_EVEN"
    ROUND_DOWN = "ROUND_DOWN"
    ROUND_UP = "ROUND_UP"


class PaymentAllocationOrder(str, Enum):
    """Explicit waterfall order for allocating posted payments."""

    FEES_INTEREST_PRINCIPAL = "FEES_INTEREST_PRINCIPAL"
    INTEREST_FEES_PRINCIPAL = "INTEREST_FEES_PRINCIPAL"
    INTEREST_PRINCIPAL_FEES = "INTEREST_PRINCIPAL_FEES"
    PRINCIPAL_FIRST = "PRINCIPAL_FIRST"


class CalculationPolicySettings(BaseModel):
    """Explicit, inspectable calculation policy applied to shadow-ledger reconstruction.

    LedgerTwin never silently assumes day-count, payment-allocation, or rounding
    conventions. Every reconstruction and reconciliation run binds to an explicit
    policy record derived from these defaults or from contract-specific overrides.
    """

    currency: str = Field(default="INR", min_length=3, max_length=3)
    day_count_convention: DayCountConvention = DayCountConvention.ACT_365
    rounding_mode: RoundingMode = RoundingMode.ROUND_HALF_UP
    monetary_precision: int = Field(default=2, ge=0, le=6)
    payment_allocation_order: PaymentAllocationOrder = (
        PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL
    )
    grace_period_days: int = Field(default=0, ge=0, le=90)
    amount_tolerance: Decimal = Field(default=Decimal("0.01"), ge=Decimal("0.00"))
    date_tolerance_days: int = Field(default=0, ge=0, le=31)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        """Ensure ISO-style 3-letter uppercase currency code."""
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("currency must be a 3-letter alphabetic code")
        return cleaned


class Settings(BaseSettings):
    """Environment-backed application configuration for LedgerTwin."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="LedgerTwin", min_length=1)
    app_env: Literal["development", "testing", "staging", "production"] = "development"
    app_version: str = Field(default="0.1.0-phase0", min_length=1)
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_v1_prefix: str = Field(default="/api/v1")

    database_url: str = Field(default="sqlite:///./ledgertwin.db", min_length=1)
    database_echo: bool = False

    # Authentication & sessions (see docs/AUTHENTICATION.md)
    auth_enforced: bool = True
    auth_registration_enabled: bool = True
    auth_default_role: Literal["viewer", "analyst"] = "analyst"
    auth_cookie_name: str = Field(default="lt_session", min_length=1)
    auth_cookie_secure: bool = False  # set true behind HTTPS in staging/production
    auth_session_hours: int = Field(default=12, ge=1, le=24 * 30)
    auth_remember_days: int = Field(default=30, ge=1, le=365)
    auth_min_password_length: int = Field(default=10, ge=8, le=128)
    auth_max_failed_attempts: int = Field(default=5, ge=3, le=20)
    auth_lockout_minutes: int = Field(default=15, ge=1, le=1440)

    # CSV ingestion safety limits
    max_csv_upload_bytes: int = Field(
        default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024
    )
    max_csv_rows: int = Field(default=50_000, ge=1, le=500_000)

    # Optional HMAC-SHA256 secret for e-NACH / LMS sandbox webhook verification
    webhook_sandbox_secret: str | None = Field(default=None)

    # Explicit financial calculation policy defaults
    default_currency: str = Field(default="INR")
    default_day_count_convention: DayCountConvention = DayCountConvention.ACT_365
    default_rounding_mode: RoundingMode = RoundingMode.ROUND_HALF_UP
    default_monetary_precision: int = Field(default=2, ge=0, le=6)
    default_payment_allocation_order: PaymentAllocationOrder = (
        PaymentAllocationOrder.FEES_INTEREST_PRINCIPAL
    )
    default_grace_period_days: int = Field(default=0, ge=0, le=90)
    default_amount_tolerance: Decimal = Field(
        default=Decimal("0.01"), ge=Decimal("0.00")
    )
    default_date_tolerance_days: int = Field(default=0, ge=0, le=31)

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        """Ensure API prefix starts with '/' and has no trailing slash."""
        if not value.startswith("/"):
            raise ValueError("api_v1_prefix must start with '/'")
        return value.rstrip("/") or "/api/v1"

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Reject blank database URLs."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("database_url must not be empty")
        return cleaned

    def to_calculation_policy(self) -> CalculationPolicySettings:
        """Build an explicit CalculationPolicySettings object from environment defaults."""
        return CalculationPolicySettings(
            currency=self.default_currency,
            day_count_convention=self.default_day_count_convention,
            rounding_mode=self.default_rounding_mode,
            monetary_precision=self.default_monetary_precision,
            payment_allocation_order=self.default_payment_allocation_order,
            grace_period_days=self.default_grace_period_days,
            amount_tolerance=self.default_amount_tolerance,
            date_tolerance_days=self.default_date_tolerance_days,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
