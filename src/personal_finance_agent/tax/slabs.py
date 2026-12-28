"""Progressive schedules, computed two independent ways.

:func:`slab_tax` walks the bands and sums ``taxable x rate`` per band, the
way a computation sheet shows it. :func:`quick_deduction_tax` uses the
closed form ``income x marginal_rate - quick_deduction`` (the method printed
in many countries' rate tables). They share no arithmetic, so agreement
between them is a real check, in the same spirit as the analytics
verifier's independent recomputation.
"""

from __future__ import annotations

from decimal import Decimal

from .model import ZERO, SlabSlice

__all__ = ["Slabs", "marginal_rate", "quick_deduction_tax", "slab_tax", "nil_band"]

Slabs = tuple[tuple[Decimal, Decimal | None, Decimal], ...]
HUNDRED = Decimal(100)


def slab_tax(amount: Decimal, slabs: Slabs) -> tuple[Decimal, list[SlabSlice]]:
    """Tax on ``amount`` and the per-band breakdown (unrounded)."""
    total = ZERO
    breakdown: list[SlabSlice] = []
    if amount <= 0:
        return ZERO, breakdown
    for lower, upper, rate in slabs:
        if amount <= lower:
            break
        top = amount if upper is None else min(amount, upper)
        taxable = top - lower
        tax = taxable * rate / HUNDRED
        breakdown.append(SlabSlice(lower, upper, rate, taxable, tax))
        total += tax
    return total, breakdown


def quick_deduction_tax(amount: Decimal, slabs: Slabs) -> Decimal:
    """Same tax via ``amount * r_i - QD_i``, where QD is built from the rate steps."""
    if amount <= 0:
        return ZERO
    quick = ZERO
    previous_rate = ZERO
    chosen_rate, chosen_quick = ZERO, ZERO
    for lower, _upper, rate in slabs:
        quick += lower * (rate - previous_rate) / HUNDRED
        previous_rate = rate
        if amount > lower:
            chosen_rate, chosen_quick = rate, quick
        else:
            break
    return amount * chosen_rate / HUNDRED - chosen_quick


def marginal_rate(amount: Decimal, slabs: Slabs) -> Decimal:
    """Rate charged on the next unit above ``amount``."""
    for lower, upper, rate in slabs:
        if upper is None or amount < upper:
            if amount >= lower:
                return rate
    return slabs[-1][2]


def nil_band(slabs: Slabs) -> Decimal:
    """Top of the leading 0% band (the basic exemption limit), or 0."""
    lower, upper, rate = slabs[0]
    if rate == 0 and upper is not None:
        return upper
    return ZERO
