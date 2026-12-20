"""Chip denominations, rounding, and the physical chip breakdown for the dealer."""

import math

DEFAULT_CHIPS = {
    5: "#FAFAF9",
    10: "#DC2626",
    20: "#16A34A",
    50: "#2563EB",
    100: "#09090B",
}


def unit(values) -> int:
    """Smallest amount every bet must be a multiple of."""
    return math.gcd(*values)


def round_to_unit(amount: float, chip_unit: int) -> int:
    return int(round(amount / chip_unit)) * chip_unit


def breakdown(amount: int, values) -> list[tuple[int, int]]:
    """Fewest-chips breakdown as ``[(value, count), ...]`` from largest value."""
    remaining = int(amount)
    result = []
    for value in sorted(values, reverse=True):
        count, remaining = divmod(remaining, value)
        if count:
            result.append((value, count))
    if remaining:
        raise ValueError(f"{amount} cannot be made from chips {sorted(values)}")
    return result


def breakdown_text(amount: int, values) -> str:
    return " + ".join(f"{count}×{value}" for value, count in breakdown(amount, values))
