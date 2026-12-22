"""Precision-safe SQLAlchemy column types for monetary and rate storage."""

from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Numeric, String
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class PrecisionDecimal(TypeDecorator[Decimal]):
    """Lossless Decimal persistence type avoiding binary floating-point storage.

    On SQLite, values are stored as exact decimal strings in VARCHAR/TEXT so
    SQLite never coerces numbers through IEEE-754 REAL affinity and SQLAlchemy
    emits no float-conversion warnings. On SQL databases with native fixed-point
    NUMERIC support (e.g., PostgreSQL), it uses NUMERIC(precision, scale).
    """

    impl = String(64)
    cache_ok = True

    def __init__(self, precision: int = 18, scale: int = 6, length: int | None = None) -> None:
        super().__init__()
        self.precision = precision
        self.scale = scale
        self.length = length

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        """Select native NUMERIC on supporting dialects and lossless String on SQLite."""
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(64))
        return dialect.type_descriptor(
            Numeric(precision=self.precision, scale=self.scale, asdecimal=True)
        )

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> Any:
        """Validate and serialize Decimal without passing through float."""
        if value is None:
            return None
        if isinstance(value, float):
            raise TypeError("PrecisionDecimal rejects Python float; pass Decimal instead.")
        if not isinstance(value, Decimal):
            raise TypeError(f"Expected Decimal, got {type(value).__name__}")
        if not value.is_finite():
            raise ValueError("PrecisionDecimal cannot persist non-finite Decimal values.")
        if dialect.name == "sqlite":
            return format(value, "f")
        return value

    def process_result_value(self, value: Any, dialect: Dialect) -> Decimal | None:
        """Deserialize stored value back into an exact Decimal."""
        if value is None:
            return None
        if isinstance(value, Decimal):
            return value
        try:
            return Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError(f"Invalid stored decimal value: {value!r}") from exc
