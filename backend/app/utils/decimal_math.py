"""Decimal-safe monetary utilities for LedgerTwin.

All monetary values in LedgerTwin must use ``decimal.Decimal`` rather than
binary ``float`` to avoid IEEE-754 representation drift.
"""

from decimal import Decimal, ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_UP

from app.core.config import RoundingMode

_ROUNDING_MODE_MAP = {
    RoundingMode.ROUND_HALF_UP: ROUND_HALF_UP,
    RoundingMode.ROUND_HALF_EVEN: ROUND_HALF_EVEN,
    RoundingMode.ROUND_DOWN: ROUND_DOWN,
    RoundingMode.ROUND_UP: ROUND_UP,
}


def quantize_money(
    amount: Decimal,
    precision: int = 2,
    rounding_mode: RoundingMode = RoundingMode.ROUND_HALF_UP,
) -> Decimal:
    """Quantize a Decimal monetary amount using an explicit precision and rounding mode."""
    if not isinstance(amount, Decimal):
        raise TypeError("Monetary values must be instances of decimal.Decimal")
    quantum = Decimal("1").scaleb(-precision)
    return amount.quantize(quantum, rounding=_ROUNDING_MODE_MAP[rounding_mode])
