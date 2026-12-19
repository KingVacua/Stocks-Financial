"""One rounding rule for trader money values.

Money values are rounded half-up to cents with Decimal. The existing risk,
config and broker inputs stay Python floats for compatibility; the ledger
converts them through Decimal(str(value)) before any rounding or total.
Whole-share position sizing floors the exact Decimal share count so it can
never size above the risk limit.
"""
from decimal import Decimal, DecimalException, ROUND_FLOOR, ROUND_HALF_UP
import math
import re

MONEY_PLACES = Decimal("0.01")
ROUNDING = ROUND_HALF_UP
_DECIMAL_TEXT = re.compile(r"^[+-]?(?:\d+)(?:\.\d+)?$")


def to_decimal(value):
    if isinstance(value, bool):
        raise ValueError("not a number")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("not a finite number")
        result = Decimal(str(value))
    elif isinstance(value, str):
        text = value.strip()
        if not _DECIMAL_TEXT.match(text):
            raise ValueError("not a number")
        result = Decimal(text)
    else:
        raise ValueError("not a number")
    if not result.is_finite():
        raise ValueError("not a finite number")
    return result


def round_money(value):
    """Round one money value to cents with the single project rule."""
    return to_decimal(value).quantize(MONEY_PLACES, rounding=ROUNDING)


def floor_shares(value):
    """Exact whole-share sizing round-down (never size above the risk cap)."""
    return int(to_decimal(value).to_integral_value(rounding=ROUND_FLOOR))


def format_money(value):
    rounded = round_money(value)
    if rounded == 0:
        rounded = Decimal("0.00")
    return f"{rounded:.2f}"


def format_qty(value):
    number = to_decimal(value)
    if number == 0:
        return "0"
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text
