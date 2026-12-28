"""Independent checks on a finished :class:`TaxComputation`.

The engines compute; this module re-derives. A computation is labelled
``verified`` only when every check passes, ``failed`` when any check finds
a discrepancy. These are the same trust labels the spending analytics use.

Checks:

- ``slab_tax``: the slab tax recomputed with the quick-deduction formula
  (no per-band summation) matches the engine's band walk.
- ``slab_breakdown``: band slices are contiguous and sum to the slab tax.
- ``deduction_caps``: no deduction exceeds its statutory cap.
- ``tax_identity``: total tax equals its components (tax - reliefs + levies
  - credits), allowing only the statutory rounding.
- ``balance``: balance due equals total tax less every payment line.
- ``non_negative``: taxable income and total tax are not negative.
- ``ledger``: every payment line on the sheet is counted in taxes paid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .model import ZERO, TaxComputation, round_to
from .slabs import quick_deduction_tax

__all__ = ["TaxCheck", "TaxVerification", "verify_computation"]

TOLERANCE = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class TaxCheck:
    name: str
    ok: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass(slots=True)
class TaxVerification:
    checks: list[TaxCheck] = field(default_factory=list)

    @property
    def trust(self) -> str:
        return "verified" if self.checks and all(c.ok for c in self.checks) else "failed"

    @property
    def failures(self) -> list[TaxCheck]:
        return [c for c in self.checks if not c.ok]

    def to_dict(self) -> dict[str, object]:
        return {"trust": self.trust, "checks": [c.to_dict() for c in self.checks]}


def _close(a: Decimal, b: Decimal, tolerance: Decimal = TOLERANCE) -> bool:
    return abs(a - b) <= tolerance


def verify_computation(comp: TaxComputation) -> TaxVerification:
    result = TaxVerification()
    add = result.checks.append

    if comp.slabs:
        alternative = quick_deduction_tax(comp.normal_income, comp.slabs)
        add(TaxCheck("slab_tax", _close(alternative, comp.normal_tax),
                     f"band walk {comp.normal_tax:.2f}, quick-deduction formula {alternative:.2f}"))
        expected_lower = ZERO
        contiguous = True
        for piece in comp.slab_breakdown:
            if piece.lower != expected_lower or piece.taxable < 0:
                contiguous = False
            expected_lower = piece.upper if piece.upper is not None else expected_lower
        summed = sum((piece.tax for piece in comp.slab_breakdown), ZERO)
        taxed = sum((piece.taxable for piece in comp.slab_breakdown), ZERO)
        add(TaxCheck("slab_breakdown", contiguous and _close(summed, comp.normal_tax)
                     and _close(taxed, max(comp.normal_income, ZERO)),
                     f"{len(comp.slab_breakdown)} band(s) covering {taxed:.2f}, tax {summed:.2f}"))

    over = [f"{code} {comp.deductions_claimed[code]} > cap {cap}"
            for code, cap in comp.deduction_caps.items()
            if cap is not None and comp.deductions_claimed.get(code, ZERO) > cap + TOLERANCE]
    add(TaxCheck("deduction_caps", not over,
                 "; ".join(over) if over else f"{len(comp.deductions_claimed)} deduction(s) within limits"))

    components = (comp.normal_tax + comp.special_tax - comp.rebate + comp.surcharge
                  - comp.marginal_relief + comp.cess + comp.other_levies - comp.credits)
    expected_total = round_to(components, comp.rounding_step) if comp.rounding_step else components
    tolerance = TOLERANCE if not comp.rounding_step else Decimal(comp.rounding_step) / 2
    add(TaxCheck("tax_identity", _close(expected_total, comp.total_tax, tolerance),
                 f"components {components:.2f} -> {expected_total:.2f}; total {comp.total_tax:.2f}"))

    payment_lines = sum((line.amount for line in comp.lines if line.kind == "payment"), ZERO)
    add(TaxCheck("ledger", _close(payment_lines, comp.taxes_paid),
                 f"payment lines {payment_lines:.2f}, taxes paid {comp.taxes_paid:.2f}"))
    add(TaxCheck("balance", _close(comp.total_tax - payment_lines, comp.balance_due),
                 f"{comp.total_tax:.2f} - {payment_lines:.2f} = {comp.balance_due:.2f}"))
    add(TaxCheck("non_negative", comp.taxable_income >= 0 and comp.total_tax >= 0 and comp.rebate >= 0,
                 f"taxable {comp.taxable_income:.2f}, total tax {comp.total_tax:.2f}"))
    return result
