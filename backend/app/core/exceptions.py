"""Domain and application exception hierarchy for LedgerTwin."""

from typing import Any


class LedgerTwinError(Exception):
    """Base exception for all LedgerTwin domain and application errors."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "LEDGERTWIN_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.details = details or {}


class ConfigurationError(LedgerTwinError):
    """Raised when application or calculation-policy configuration is invalid."""


class ContractValidationError(LedgerTwinError):
    """Raised when loan contract parameters fail structural or financial validation."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "CONTRACT_VALIDATION_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, details=details)


class UnsupportedConventionError(LedgerTwinError):
    """Raised when a requested calculation or frequency convention is not implemented."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "UNSUPPORTED_CONVENTION",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, details=details)


class ContractAlreadyExistsError(LedgerTwinError):
    """Raised when attempting to create a duplicate contract_id."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "CONTRACT_ALREADY_EXISTS",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, details=details)


class ResourceNotFoundError(LedgerTwinError):
    """Raised when a requested contract or schedule resource does not exist."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "RESOURCE_NOT_FOUND",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, details=details)


class TransactionIngestionError(LedgerTwinError):
    """Raised when posted transaction records cannot be parsed or validated."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "TRANSACTION_INGESTION_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, details=details)


class ReconciliationError(LedgerTwinError):
    """Raised when shadow-ledger reconciliation encounters an unrecoverable state."""


class NotImplementedPhaseError(LedgerTwinError):
    """Raised by architectural stubs reserved for later implementation phases."""


class AuthError(LedgerTwinError):
    """Authentication / authorisation failure carrying its HTTP status code."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 401,
        error_code: str = "AUTHENTICATION_REQUIRED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, details=details)
        self.status_code = status_code
