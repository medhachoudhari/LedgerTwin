"""Explicit day-count year fractions (exact Decimal)."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from app.core.config import DayCountConvention

_PREC = 34


def days_30_360(start: date, end: date) -> int:
    """30/360 US (bond basis) day count.

    d1 -> min(d1, 30); if d1 is then 30 and d2 is 31, d2 -> 30. Other 30/360 variants (e.g. 30E/360)
    differ in month-end handling and are not implemented; a contract that names one must be flagged.
    """
    d1 = min(start.day, 30)
    d2 = end.day
    if d1 == 30 and d2 == 31:
        d2 = 30
    return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)


def year_fraction(start: date, end: date, convention: DayCountConvention) -> Decimal:
    """Fraction of a year between two dates under an explicit day-count convention.

    EQUAL_MONTHLY has no day basis and is intentionally not handled here (it is 1/12 per instalment
    period and is applied by the engine, which refuses to split such a period).
    """
    if end < start:
        raise ValueError("end must not precede start")
    with localcontext() as ctx:
        ctx.prec = _PREC
        ctx.rounding = ROUND_HALF_EVEN
        if convention == DayCountConvention.ACT_365:
            return Decimal((end - start).days) / Decimal(365)
        if convention == DayCountConvention.ACT_360:
            return Decimal((end - start).days) / Decimal(360)
        if convention == DayCountConvention.THIRTY_360:
            return Decimal(days_30_360(start, end)) / Decimal(360)
    raise ValueError(f"year_fraction does not handle {convention.value}")
