"""Advance tax / estimated tax / payments on account.

India (s.208-211, 234B, 234C): advance tax is due when the year's tax after
TDS/TCS is Rs 10,000 or more, in four cumulative installments (15/45/75/100%;
presumptive 44AD/44ADA taxpayers pay 100% by 15 March). Interest:

- s.234C: 1% a month on each installment shortfall, for 3 months (1 month
  for the last); no interest for June/September if at least 12%/36% was paid.
- s.234B: if advance tax paid is under 90% of the assessed tax, 1% a month
  on the shortfall from 1 April after the year until the return is filed
  (part of a month counts as a month).

US (Form 2210): a penalty applies unless withholding plus timely estimates
cover the smaller of 90% of this year's tax or 100% of last year's (110% if
last year's AGI exceeded $150,000), with four equal installments.

UK: payments on account of 50% of the Self Assessment liability each on
31 January and 31 July, unless that liability is under £1,000 or at least
80% of the tax was collected at source.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

from .model import ZERO, TaxComputation, round_to
from .profile import TaxProfile
from .rules import RulePack

__all__ = ["Installment", "AdvanceTaxPlan", "advance_tax_plan"]

HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class Installment:
    label: str
    due: _dt.date
    cumulative_pct: Decimal
    required: Decimal          # cumulative amount due by this date
    paid_by_due: Decimal       # cumulative amount paid by this date
    shortfall: Decimal
    interest: Decimal = ZERO
    status: str = ""           # paid | short | upcoming

    def to_dict(self) -> dict[str, object]:
        return {"label": self.label, "due": self.due.isoformat(), "cumulative_pct": str(self.cumulative_pct),
                "required": str(self.required), "paid_by_due": str(self.paid_by_due),
                "shortfall": str(self.shortfall), "interest": str(self.interest), "status": self.status}


@dataclass(slots=True)
class AdvanceTaxPlan:
    applicable: bool
    basis: Decimal                    # tax that must be paid in advance
    installments: list[Installment] = field(default_factory=list)
    interest_234c: Decimal = ZERO
    interest_234b: Decimal = ZERO
    next_due: Installment | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def total_interest(self) -> Decimal:
        return self.interest_234b + self.interest_234c

    def to_dict(self) -> dict[str, object]:
        return {"applicable": self.applicable, "basis": str(self.basis),
                "installments": [i.to_dict() for i in self.installments],
                "interest_234c": str(self.interest_234c), "interest_234b": str(self.interest_234b),
                "total_interest": str(self.total_interest),
                "next_due": None if self.next_due is None else self.next_due.to_dict(),
                "notes": list(self.notes)}


def _months_between(start: _dt.date, end: _dt.date) -> int:
    """Months from ``start`` to ``end`` counting a part month as a full month (s.234B)."""
    if end < start:
        return 0
    months = (end.year - start.year) * 12 + (end.month - start.month) + 1
    return max(months, 0)


def _floor_100(amount: Decimal) -> Decimal:
    """Interest is computed on amounts rounded down to the nearest Rs 100 (Rule 119A)."""
    return (amount / 100).to_integral_value(rounding=ROUND_DOWN) * 100


def _paid_by(profile: TaxProfile, day: _dt.date, kinds: tuple[str, ...]) -> Decimal:
    return sum((p.amount for p in profile.payments if p.kind in kinds and p.date is not None and p.date <= day),
               ZERO)


def _india(profile: TaxProfile, pack: RulePack, comp: TaxComputation, today: _dt.date) -> AdvanceTaxPlan:
    rules = pack.params["interest"]
    credits = profile.tax_withheld + profile.tcs + sum((p.amount for p in profile.payments if p.kind in ("tds", "tcs")), ZERO)
    basis = max(comp.total_tax - credits, ZERO)
    plan = AdvanceTaxPlan(applicable=basis >= Decimal(rules["advance_tax_threshold"]), basis=basis)
    if not plan.applicable:
        plan.notes.append(f"Tax after TDS/TCS is {basis}, under Rs {rules['advance_tax_threshold']}: no advance tax "
                          "due and no s.234B/234C interest.")
        return plan
    presumptive = profile.business is not None and profile.business.scheme in ("44AD", "44ADA")
    if presumptive and comp.line("salary_income") is None:
        plan.notes.append("Presumptive taxpayer: the whole advance tax is due by 15 March.")
    if profile.salary is not None and profile.business is None:
        plan.notes.append("Salaried: ask the employer to deduct more TDS (declare other income to them) instead of "
                          "paying advance tax yourself.")
    kinds = ("advance",)
    rate = Decimal(rules["monthly_pct"]) / HUNDRED
    deadlines = [d for d in pack.deadlines if d.kind == "installment"]
    for index, deadline in enumerate(deadlines):
        pct = deadline.share_pct or ZERO
        if presumptive and comp.line("salary_income") is None:
            pct = HUNDRED if index == len(deadlines) - 1 else ZERO
        required = round_to(basis * pct / HUNDRED, None)
        paid = _paid_by(profile, deadline.date, kinds)
        shortfall = max(required - paid, ZERO)
        months = 1 if index == len(deadlines) - 1 else 3
        safe = {0: Decimal(12), 1: Decimal(36)}.get(index)
        interest = ZERO
        if shortfall and not (safe is not None and paid >= basis * safe / HUNDRED):
            interest = _floor_100(shortfall) * rate * months
        status = "upcoming" if deadline.date > today else ("short" if shortfall else "paid")
        if status == "upcoming":
            interest = ZERO
        plan.installments.append(Installment(deadline.label, deadline.date, pct, required, paid, shortfall,
                                             interest, status))
        plan.interest_234c += interest
    upcoming = [i for i in plan.installments if i.status == "upcoming"]
    plan.next_due = upcoming[0] if upcoming else None

    paid_total = sum((p.amount for p in profile.payments if p.kind == "advance"), ZERO)
    if today > pack.end and paid_total < basis * Decimal(rules["advance_tax_shortfall_pct"]) / HUNDRED:
        shortfall = basis - paid_total
        start = pack.end + _dt.timedelta(days=1)
        months = _months_between(start, today)
        plan.interest_234b = _floor_100(shortfall) * rate * months
        plan.notes.append(f"Advance tax paid ({paid_total}) is under 90% of the tax due ({basis}): s.234B interest "
                          f"of 1% a month on {_floor_100(shortfall)} for {months} month(s) from {start} to "
                          f"{today} (grows each month until the self-assessment tax is paid).")
    if plan.interest_234c:
        plan.notes.append(f"s.234C interest of {plan.interest_234c} on installment shortfalls.")
    return plan


def _us(profile: TaxProfile, pack: RulePack, comp: TaxComputation, today: _dt.date) -> AdvanceTaxPlan:
    rules = pack.params["estimated_tax"]
    current = comp.total_tax * Decimal(rules["current_year_pct"]) / HUNDRED
    required_annual = current
    if profile.prior_year_tax is not None:
        high = Decimal(rules["high_income_agi_mfs" if profile.filing_status == "mfs" else "high_income_agi"])
        pct = rules["prior_year_high_income_pct"] if (profile.prior_year_agi or ZERO) > high else rules["prior_year_pct"]
        prior = profile.prior_year_tax * Decimal(pct) / HUNDRED
        required_annual = min(current, prior)
    withheld = profile.tax_withheld
    basis = max(required_annual - withheld, ZERO)
    owed_after_withholding = comp.total_tax - withheld
    plan = AdvanceTaxPlan(applicable=owed_after_withholding >= Decimal(rules["min_balance"]) and basis > 0, basis=basis)
    if not plan.applicable:
        plan.notes.append("Withholding covers the safe-harbor amount (or the balance is under $1,000): no "
                          "estimated payments needed.")
        return plan
    plan.notes.append(f"Safe harbor: pay {required_annual.quantize(Decimal('1'))} for the year through withholding "
                      "and estimates (the smaller of 90% of this year's tax or 100%/110% of last year's).")
    if profile.prior_year_tax is None:
        plan.notes.append("Enter prior_year_tax (and prior_year_agi) to use the prior-year safe harbor, which is "
                          "often lower.")
    for deadline in (d for d in pack.deadlines if d.kind == "installment"):
        pct = deadline.share_pct or ZERO
        required = basis * pct / HUNDRED
        paid = _paid_by(profile, deadline.date, ("estimated", "advance"))
        shortfall = max(required - paid, ZERO)
        status = "upcoming" if deadline.date > today else ("short" if shortfall else "paid")
        plan.installments.append(Installment(deadline.label, deadline.date, pct, required, paid, shortfall,
                                             ZERO, status))
    upcoming = [i for i in plan.installments if i.status == "upcoming"]
    plan.next_due = upcoming[0] if upcoming else None
    if any(i.status == "short" for i in plan.installments):
        plan.notes.append("Underpaid installments attract the Form 2210 penalty (interest at the IRS underpayment "
                          "rate for each day late). Withholding is treated as paid evenly through the year, so "
                          "raising W-4 withholding late in the year can cure earlier shortfalls.")
    return plan


def _uk(profile: TaxProfile, pack: RulePack, comp: TaxComputation, today: _dt.date) -> AdvanceTaxPlan:
    rules = pack.params["payments_on_account"]
    at_source = profile.tax_withheld + sum((l.amount for l in comp.lines if l.key == "nic_paid"), ZERO)
    sa_liability = max(comp.total_tax - at_source, ZERO)
    share_at_source = at_source / comp.total_tax * HUNDRED if comp.total_tax else HUNDRED
    applicable = sa_liability >= Decimal(rules["min_liability"]) and share_at_source < Decimal(rules["collected_at_source_pct"])
    plan = AdvanceTaxPlan(applicable=applicable, basis=sa_liability)
    if not applicable:
        plan.notes.append(f"Self Assessment liability {sa_liability.quantize(Decimal('0.01'))}: no payments on "
                          "account needed (under £1,000 or at least 80% collected at source).")
        return plan
    each = (sa_liability / 2).quantize(Decimal("0.01"))
    plan.notes.append(f"Payments on account for next year: {each} on 31 January and {each} on 31 July, based on "
                      "this year's liability. Claim a reduction (SA303) if next year's income will be lower.")
    for deadline in (d for d in pack.deadlines if d.kind in ("installment",)):
        required = sa_liability * (deadline.share_pct or ZERO) / HUNDRED
        paid = _paid_by(profile, deadline.date, ("poa",))
        shortfall = max(required - paid, ZERO)
        status = "upcoming" if deadline.date > today else ("short" if shortfall else "paid")
        plan.installments.append(Installment(deadline.label, deadline.date, deadline.share_pct or ZERO, required,
                                             paid, shortfall, ZERO, status))
    upcoming = [i for i in plan.installments if i.status == "upcoming"]
    plan.next_due = upcoming[0] if upcoming else None
    return plan


def advance_tax_plan(profile: TaxProfile, pack: RulePack, comp: TaxComputation,
                     today: _dt.date | None = None) -> AdvanceTaxPlan:
    today = today or _dt.date.today()
    if pack.engine == "india":
        return _india(profile, pack, comp, today)
    if pack.engine == "us":
        return _us(profile, pack, comp, today)
    if pack.engine == "uk":
        return _uk(profile, pack, comp, today)
    return AdvanceTaxPlan(applicable=False, basis=ZERO,
                          notes=[f"Prepayment rules for {pack.country} are not modeled; check the local rules."])
