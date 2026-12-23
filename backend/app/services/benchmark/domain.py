"""Pure benchmark-rate history model with effective-date semantics.

No benchmark value is bundled with LedgerTwin. Every point must be supplied with a source reference
by the user (for example, a citation of the RBI publication it came from); the system never infers,
interpolates or back-fills a rate that is not in the supplied history.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.exceptions import ContractValidationError

MAX_RATE_PERCENT = Decimal("50")


@dataclass(frozen=True)
class BenchmarkPoint:
    """One benchmark rate that applies from ``effective_date`` until the next point."""

    benchmark_name: str
    effective_date: date
    rate_percent: Decimal  # per cent per annum, e.g. Decimal("6.50")
    source_reference: str

    def __post_init__(self) -> None:
        if not self.benchmark_name.strip():
            raise ContractValidationError("benchmark_name is required.", error_code="BENCHMARK_INVALID")
        if not self.source_reference.strip():
            raise ContractValidationError(
                "Every benchmark rate needs a source_reference; unsourced values are not accepted.",
                error_code="BENCHMARK_SOURCE_REQUIRED",
                details={"effective_date": self.effective_date.isoformat()},
            )
        if isinstance(self.rate_percent, float) or not isinstance(self.rate_percent, Decimal):
            raise ContractValidationError("rate_percent must be a Decimal.", error_code="BENCHMARK_INVALID")
        if not self.rate_percent.is_finite() or self.rate_percent < 0 or self.rate_percent > MAX_RATE_PERCENT:
            raise ContractValidationError(
                f"rate_percent must be between 0 and {MAX_RATE_PERCENT}.",
                error_code="BENCHMARK_INVALID",
                details={"effective_date": self.effective_date.isoformat()},
            )

    @property
    def rate_fraction(self) -> Decimal:
        """Annual rate as a fraction (6.50 per cent -> 0.0650), exact."""
        return self.rate_percent / Decimal("100")


class BenchmarkHistory:
    """Immutable, date-ordered series for a single benchmark."""

    def __init__(self, benchmark_name: str, points: list[BenchmarkPoint]) -> None:
        if not points:
            raise ContractValidationError(
                f"No rate history is loaded for benchmark '{benchmark_name}'.",
                error_code="BENCHMARK_DATA_MISSING",
                details={"benchmark_name": benchmark_name},
            )
        if any(p.benchmark_name != benchmark_name for p in points):
            raise ContractValidationError("Mixed benchmark names in one history.", error_code="BENCHMARK_INVALID")
        ordered = sorted(points, key=lambda p: p.effective_date)
        dates = [p.effective_date for p in ordered]
        if len(set(dates)) != len(dates):
            raise ContractValidationError(
                "Duplicate effective dates in benchmark history.", error_code="BENCHMARK_INVALID"
            )
        self.benchmark_name = benchmark_name
        self.points: tuple[BenchmarkPoint, ...] = tuple(ordered)

    @property
    def earliest(self) -> date:
        return self.points[0].effective_date

    def rate_in_effect(self, as_of: date) -> BenchmarkPoint:
        """Latest point whose effective_date is on or before ``as_of`` (a change applies from its own date)."""
        if as_of < self.earliest:
            raise ContractValidationError(
                f"No '{self.benchmark_name}' rate is on record on or before {as_of.isoformat()} "
                f"(earliest loaded effective date is {self.earliest.isoformat()}). "
                "LedgerTwin does not assume a rate; load the earlier history.",
                error_code="BENCHMARK_DATA_MISSING",
                details={"as_of": as_of.isoformat(), "earliest": self.earliest.isoformat()},
            )
        chosen = self.points[0]
        for point in self.points:
            if point.effective_date <= as_of:
                chosen = point
            else:
                break
        return chosen

    def changes_between(self, start_exclusive: date, end_inclusive: date) -> list[BenchmarkPoint]:
        """Rate changes whose effective date falls in (start, end]."""
        return [p for p in self.points if start_exclusive < p.effective_date <= end_inclusive]
