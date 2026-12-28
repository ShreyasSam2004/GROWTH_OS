"""Rupee formatting with Indian digit grouping: 3845000 -> ₹38,45,000."""
from decimal import Decimal


def inr(value: float | int | Decimal | None) -> str:
    n = round(float(value or 0))
    digits = str(abs(n))
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if n < 0 else "") + "₹" + ",".join([*groups, tail])
