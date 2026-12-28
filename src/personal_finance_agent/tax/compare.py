"""Compare filing positions: India's old vs new regime, US standard vs itemized.

A CA's first question for a salaried Indian client is "which regime?". The
answer is a computation under each, not a rule of thumb; this module runs
both, picks the lower total tax, and reports the break-even: how much more
in old-regime deductions would make the old regime win.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .engines import compute, regimes_for
from .model import ZERO, TaxComputation
from .profile import TaxProfile
from .rules import RulePack
from .verify import TaxVerification, verify_computation

__all__ = ["RegimeComparison", "compare_regimes", "best_computation"]


@dataclass(slots=True)
class RegimeComparison:
    pack_id: str
    currency: str
    computations: dict[str, TaxComputation]
    verifications: dict[str, TaxVerification]
    recommended: str
    saving: Decimal
    breakeven_extra_deductions: Decimal | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def best(self) -> TaxComputation:
        return self.computations[self.recommended]

    def to_dict(self) -> dict[str, object]:
        return {
            "pack_id": self.pack_id,
            "currency": self.currency,
            "recommended": self.recommended,
            "saving": str(self.saving),
            "breakeven_extra_deductions": None if self.breakeven_extra_deductions is None
            else str(self.breakeven_extra_deductions),
            "positions": {
                name: {"regime_label": comp.regime_label, "total_tax": str(comp.total_tax),
                       "taxable_income": str(comp.taxable_income), "balance_due": str(comp.balance_due),
                       "trust": self.verifications[name].trust}
                for name, comp in self.computations.items()
            },
            "notes": list(self.notes),
        }


def _india_breakeven(profile: TaxProfile, pack: RulePack, target: Decimal) -> Decimal | None:
    """Smallest extra old-regime deduction (to Rs 1,000) that brings old-regime tax to ``target``.

    The extra is modelled as an uncapped deduction (80G-style) so the answer
    is the deduction *amount* needed regardless of which section provides it.
    """
    def old_tax(extra: Decimal) -> Decimal:
        deductions = dict(profile.deductions)
        deductions["80G"] = deductions.get("80G", ZERO) + extra
        return compute(profile.with_updates(deductions=deductions), pack, "old").total_tax

    if old_tax(ZERO) <= target:
        return ZERO
    gross = compute(profile, pack, "old").gross_income
    if old_tax(gross) > target:
        return None
    low, high = ZERO, gross
    while high - low > 1000:
        mid = ((low + high) / 2).quantize(Decimal("1"))
        if old_tax(mid) <= target:
            high = mid
        else:
            low = mid
    return high


def compare_regimes(profile: TaxProfile, pack: RulePack) -> RegimeComparison:
    positions = regimes_for(pack)
    computations = {name: compute(profile, pack, name) for name in positions}
    verifications = {name: verify_computation(comp) for name, comp in computations.items()}
    ordered = sorted(computations, key=lambda name: (computations[name].total_tax, name != positions[0]))
    best = ordered[0]
    worst = max(comp.total_tax for comp in computations.values())
    comparison = RegimeComparison(
        pack_id=pack.id, currency=pack.currency, computations=computations, verifications=verifications,
        recommended=best, saving=worst - computations[best].total_tax,
    )
    if pack.engine == "india" and set(positions) >= {"old", "new"}:
        new_tax = computations["new"].total_tax
        if computations["old"].total_tax > new_tax:
            comparison.breakeven_extra_deductions = _india_breakeven(profile, pack, new_tax)
        if best == "old":
            comparison.notes.append("Salaried taxpayers choose the regime each year in the return. "
                                    "With business income, switching back from old to new is allowed only once; "
                                    "the old regime needs Form 10-IEA before the due date.")
        else:
            comparison.notes.append("The new regime is the default; no form is needed to stay in it.")
    if pack.engine == "us":
        comparison.notes.append("The engine itemizes automatically when itemized deductions exceed the "
                                "standard deduction.")
    return comparison


def best_computation(profile: TaxProfile, pack: RulePack) -> tuple[TaxComputation, RegimeComparison]:
    """The computation under the regime the profile asks for (``auto`` = cheapest)."""
    comparison = compare_regimes(profile, pack)
    wanted = profile.regime if pack.engine == "india" else "auto"
    if pack.engine == "india" and wanted in comparison.computations:
        return comparison.computations[wanted], comparison
    return comparison.best, comparison
