"""Result types for tax computations.

A computation is a list of :class:`Line` objects in the order a chartered
accountant would lay out a "computation of total income": income under each
head, exemptions, deductions, the tax on each slice, reliefs, levies, and the
taxes already paid. Every line says *where its figure came from*
(:class:`Evidence`) so the workpaper can be audited back to the taxpayer's
profile, specific bank transactions, or a derived rule.

All money is :class:`decimal.Decimal`; nothing here uses floats.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

__all__ = [
    "ZERO",
    "Evidence",
    "Line",
    "SlabSlice",
    "TaxComputation",
    "money",
    "round_to",
]

ZERO = Decimal("0")
CENT = Decimal("0.01")


def money(value: object) -> Decimal:
    """Coerce an int/str/Decimal into a Decimal (floats are rejected)."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"money values must be int, str or Decimal, not {type(value).__name__}")
    if value is None:
        return ZERO
    return Decimal(str(value))


def round_to(value: Decimal, step: int | Decimal | None) -> Decimal:
    """Round half-up to a multiple of ``step`` (e.g. 10 for India s.288A/288B).

    ``None`` rounds to cents.
    """
    if not step:
        return value.quantize(CENT, rounding=ROUND_HALF_UP)
    step = Decimal(step)
    return (value / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step


@dataclass(frozen=True, slots=True)
class Evidence:
    """Where a figure came from.

    ``source`` is one of ``profile`` (stated by the taxpayer), ``bank``
    (summed from bank transactions, listed in ``transaction_ids``),
    ``reported`` (a third-party statement such as AIS/26AS or a 1099),
    ``derived`` (computed by a rule) or ``assumed`` (a default the taxpayer
    should confirm).
    """

    source: str
    transaction_ids: tuple[str, ...] = ()
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {"source": self.source}
        if self.transaction_ids:
            result["transaction_ids"] = list(self.transaction_ids)
        if self.note:
            result["note"] = self.note
        return result


PROFILE = Evidence("profile")
DERIVED = Evidence("derived")


@dataclass(frozen=True, slots=True)
class Line:
    """One row of the computation sheet.

    ``kind`` groups rows for display: ``income``, ``exempt``, ``deduction``,
    ``subtotal``, ``tax``, ``relief``, ``levy``, ``credit``, ``payment``,
    ``total``, ``memo`` (shown for information, not part of the arithmetic). Reliefs, deductions, credits and payments are stored as
    positive amounts and subtracted by the reader, as on a paper computation.
    """

    key: str
    label: str
    amount: Decimal
    kind: str
    section: str = ""
    evidence: Evidence = DERIVED
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "key": self.key,
            "label": self.label,
            "amount": str(self.amount),
            "kind": self.kind,
            "evidence": self.evidence.to_dict(),
        }
        if self.section:
            result["section"] = self.section
        if self.note:
            result["note"] = self.note
        return result


@dataclass(frozen=True, slots=True)
class SlabSlice:
    """The tax charged on one band of a progressive schedule."""

    lower: Decimal
    upper: Decimal | None
    rate: Decimal  # percent
    taxable: Decimal
    tax: Decimal

    def to_dict(self) -> dict[str, object]:
        return {
            "lower": str(self.lower),
            "upper": None if self.upper is None else str(self.upper),
            "rate": str(self.rate),
            "taxable": str(self.taxable),
            "tax": str(self.tax),
        }


@dataclass(slots=True)
class TaxComputation:
    """A finished computation for one regime / filing position."""

    pack_id: str
    jurisdiction: str
    tax_year: str
    currency: str
    regime: str
    regime_label: str
    lines: list[Line] = field(default_factory=list)
    gross_income: Decimal = ZERO
    total_deductions: Decimal = ZERO
    taxable_income: Decimal = ZERO
    normal_income: Decimal = ZERO
    normal_tax: Decimal = ZERO
    special_tax: Decimal = ZERO
    rebate: Decimal = ZERO
    surcharge: Decimal = ZERO
    marginal_relief: Decimal = ZERO
    cess: Decimal = ZERO
    other_levies: Decimal = ZERO
    credits: Decimal = ZERO
    total_tax: Decimal = ZERO
    taxes_paid: Decimal = ZERO
    balance_due: Decimal = ZERO  # positive: pay; negative: refund
    marginal_rate: Decimal = ZERO  # percent, on the next unit of normal income
    slab_set: str = ""
    slabs: tuple[tuple[Decimal, Decimal | None, Decimal], ...] = ()
    slab_breakdown: list[SlabSlice] = field(default_factory=list)
    deduction_caps: dict[str, Decimal | None] = field(default_factory=dict)
    deductions_claimed: dict[str, Decimal] = field(default_factory=dict)
    rounding_step: int | None = None
    warnings: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)

    @property
    def effective_rate(self) -> Decimal:
        """Total tax as a percent of gross income (0 when there is none)."""
        if self.gross_income <= 0:
            return ZERO
        return (self.total_tax * 100 / self.gross_income).quantize(Decimal("0.01"))

    def line(self, key: str) -> Line | None:
        for entry in self.lines:
            if entry.key == key:
                return entry
        return None

    def add(self, key: str, label: str, amount: Decimal, kind: str, section: str = "",
            evidence: Evidence = DERIVED, note: str = "") -> Line:
        entry = Line(key, label, amount, kind, section, evidence, note)
        self.lines.append(entry)
        return entry

    def to_dict(self) -> dict[str, object]:
        return {
            "pack_id": self.pack_id,
            "jurisdiction": self.jurisdiction,
            "tax_year": self.tax_year,
            "currency": self.currency,
            "regime": self.regime,
            "regime_label": self.regime_label,
            "lines": [entry.to_dict() for entry in self.lines],
            "gross_income": str(self.gross_income),
            "total_deductions": str(self.total_deductions),
            "taxable_income": str(self.taxable_income),
            "normal_tax": str(self.normal_tax),
            "special_tax": str(self.special_tax),
            "rebate": str(self.rebate),
            "surcharge": str(self.surcharge),
            "marginal_relief": str(self.marginal_relief),
            "cess": str(self.cess),
            "other_levies": str(self.other_levies),
            "credits": str(self.credits),
            "total_tax": str(self.total_tax),
            "taxes_paid": str(self.taxes_paid),
            "balance_due": str(self.balance_due),
            "marginal_rate": str(self.marginal_rate),
            "effective_rate": str(self.effective_rate),
            "slab_set": self.slab_set,
            "slab_breakdown": [s.to_dict() for s in self.slab_breakdown],
            "warnings": list(self.warnings),
            "assumptions": list(self.assumptions),
        }
