"""Tax planning: legitimate ways to pay less, each with an exact saving.

A suggestion is only made with a number attached, and the number is not a
rule of thumb ("30% of what you invest"): the whole computation is rerun
with the change applied, under whichever regime/filing position is
cheapest afterwards, and the saving is the difference in total tax. That
captures rebates, surcharge thresholds, tapers and regime flips exactly.

Suggestions use deductions and allowances the law provides; they are
ordered by saving, and each states its conditions and lock-ins.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field, replace
from decimal import Decimal

from .compare import compare_regimes
from .derive import BankDerivation
from .engines import compute
from .model import ZERO, TaxComputation
from .profile import Business, TaxProfile
from .rules import RulePack

__all__ = ["Suggestion", "TaxPlan", "plan_tax"]

HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class Suggestion:
    key: str
    title: str
    action: str
    amount: Decimal | None       # what to invest / contribute / declare
    saving: Decimal              # reduction in total tax (negative: extra tax, for disclosure items)
    position: str                # regime / filing position the saving assumes
    conditions: str = ""
    deadline: _dt.date | None = None  # last day the action counts for this tax year

    @property
    def return_pct(self) -> Decimal | None:
        if not self.amount or self.amount <= 0 or self.saving <= 0:
            return None
        return (self.saving * HUNDRED / self.amount).quantize(Decimal("0.1"))

    def to_dict(self) -> dict[str, object]:
        return {"key": self.key, "title": self.title, "action": self.action,
                "amount": None if self.amount is None else str(self.amount), "saving": str(self.saving),
                "return_pct": None if self.return_pct is None else str(self.return_pct),
                "position": self.position, "conditions": self.conditions,
                "deadline": None if self.deadline is None else self.deadline.isoformat()}


@dataclass(slots=True)
class TaxPlan:
    baseline_tax: Decimal
    baseline_position: str
    suggestions: list[Suggestion] = field(default_factory=list)
    ideas: list[str] = field(default_factory=list)
    missed: list[Suggestion] = field(default_factory=list)

    @property
    def total_saving(self) -> Decimal:
        return sum((s.saving for s in self.suggestions if s.saving > 0), ZERO)

    def to_dict(self) -> dict[str, object]:
        return {"baseline_tax": str(self.baseline_tax), "baseline_position": self.baseline_position,
                "suggestions": [s.to_dict() for s in self.suggestions], "ideas": list(self.ideas),
                "missed": [s.to_dict() for s in self.missed],
                "total_saving_if_all": str(self.total_saving)}


def _best(profile: TaxProfile, pack: RulePack) -> TaxComputation:
    """Cheapest position, honouring a fixed India regime choice."""
    if pack.engine == "india" and profile.regime in ("old", "new"):
        return compute(profile, pack, profile.regime)
    return compare_regimes(profile, pack).best


def _with_deduction(profile: TaxProfile, code: str, extra: Decimal) -> TaxProfile:
    deductions = dict(profile.deductions)
    deductions[code] = deductions.get(code, ZERO) + extra
    return profile.with_updates(deductions=deductions)


def _saving(profile: TaxProfile, changed: TaxProfile, pack: RulePack) -> tuple[Decimal, TaxComputation]:
    before = _best(profile, pack)
    after = _best(changed, pack)
    return before.total_tax - after.total_tax, after


def _india(profile: TaxProfile, pack: RulePack, base: TaxComputation, plan: TaxPlan,
           derivation: BankDerivation | None) -> None:
    catalogue = pack.params["deductions"]
    old = compute(profile, pack, "old")
    claimed = old.deductions_claimed
    senior = profile.age >= pack.params["senior_age"]
    headroom_items = [
        ("80C", "Top up 80C (PPF, ELSS, life cover, EPF/VPF, tuition, home-loan principal)",
         "ELSS has a 3-year lock-in, PPF 15 years; prefer what you'd invest anyway."),
        ("80CCD1B", "Contribute to NPS Tier 1 under 80CCD(1B)", "Locked in until 60; 60% can be withdrawn "
                                                                "tax-free at retirement, the rest buys an annuity."),
        ("80D_self", "Health insurance for yourself and family (80D)", "Includes up to Rs 5,000 of preventive "
                                                                         "health check-ups."),
        ("80D_parents", "Health insurance for your parents (80D)",
         "Rs 50,000 limit if a parent is 60 or older (set parents_senior)."),
    ]
    for code, title, conditions in headroom_items:
        rule = catalogue[code]
        cap = rule.get("cap")
        if code == "80D_self" and senior:
            cap = rule.get("senior_cap", cap)
        if code == "80D_parents" and profile.parents_senior:
            cap = rule.get("senior_cap", cap)
        room = Decimal(cap) - claimed.get(code, ZERO)
        if room <= 0:
            continue
        saving, after = _saving(profile, _with_deduction(profile, code, room), pack)
        position = after.regime
        if saving > 0:
            plan.suggestions.append(Suggestion(f"invest_{code}", title,
                                               f"Invest {room} more under {pack.section(code)} before {pack.end}.",
                                               room, saving, position, conditions, pack.end))
        elif base.regime == "new":
            plan.ideas.append(f"{pack.section(code)}: {room} of room left, but it saves nothing while the new regime "
                              "is cheaper for you.")
    # Employer NPS works in both regimes (14% of basic in the new regime).
    if profile.salary is not None and profile.salary.basic:
        pct = Decimal(pack.params["regimes"][base.regime]["employer_nps_pct_of_basic"])
        limit = profile.salary.basic * pct / HUNDRED
        room = limit - profile.salary.employer_retirement
        if room > 0:
            salary = replace(profile.salary, employer_retirement=limit)
            saving, after = _saving(profile, profile.with_updates(salary=salary), pack)
            if saving > 0:
                plan.suggestions.append(Suggestion(
                    "employer_nps", "Restructure salary: employer NPS contribution (80CCD(2))",
                    f"Ask your employer to pay up to {limit} ({pct}% of basic) into NPS out of your CTC.", room,
                    saving, after.regime, "Works in the new regime too. Employer contributions to NPS, EPF and "
                    "superannuation above Rs 7.5 lakh a year are taxable.", pack.end))
    # Declaring freelance receipts under 44ADA instead of as full profit.
    if derivation is not None and profile.business is None:
        receipts = next((c for c in derivation.candidates if c.kind == "undeclared_income"
                         and "business" in c.title), None)
        if receipts is not None:
            as_profit = profile.with_updates(business=Business(gross_receipts=receipts.amount))
            presumptive = profile.with_updates(business=Business(gross_receipts=receipts.amount, scheme="44ADA",
                                                                 nature="profession"))
            tax_profit = _best(as_profit, pack).total_tax
            tax_44ada = _best(presumptive, pack).total_tax
            plan.suggestions.append(Suggestion(
                "declare_44ada", "Declare the freelance receipts under s.44ADA",
                f"Declare {receipts.amount} as professional receipts with 50% deemed profit: extra tax "
                f"{tax_44ada - base.total_tax} instead of {tax_profit - base.total_tax} if taxed in full.",
                receipts.amount, tax_profit - tax_44ada, "presumptive",
                "Only for specified professions (IT/consulting, design, legal, medical, ...); receipts under Rs 75 "
                "lakh with at most 5% in cash. Needs ITR-4 or ITR-3. Undeclared, it is a notice waiting to happen."))
    # Harvesting the 112A exemption.
    has_112a = any(g.kind == "ltcg_112a" for g in profile.capital_gains)
    exemption = Decimal(pack.params["compliance"]["ltcg_112a_exemption"])
    if not has_112a:
        plan.ideas.append(f"If you hold equity funds or shares with long-term gains, selling and rebuying up to "
                          f"{exemption} of gains each year is tax-free (s.112A exemption) and resets your cost.")
    if base.regime == "new" and compute(profile, pack, "old").total_tax > base.total_tax:
        plan.ideas.append("The new regime is cheaper for you even after your deductions, so tax-saving products "
                          "(80C/80D) only make sense for their own merits.")


def _us(profile: TaxProfile, pack: RulePack, base: TaxComputation, plan: TaxPlan) -> None:
    params = pack.params
    ira = params["ira"]
    cap = Decimal(ira["cap"]) + (Decimal(ira["catch_up"]) if profile.age >= ira["catch_up_age"] else ZERO)
    room = cap - profile.deductions.get("ira", ZERO)
    if room > 0:
        saving, after = _saving(profile, _with_deduction(profile, "ira", room), pack)
        if saving > 0:
            plan.suggestions.append(Suggestion("ira", "Contribute to a traditional IRA",
                                               f"Contribute {room} by the filing deadline (April 15).", room, saving,
                                               after.regime, "Deductibility phases out if you or a spouse have a "
                                               "workplace plan and income is above the IRS limits.", _filing_day(pack)))
    hsa = params["hsa"]
    cap = Decimal(hsa["family"] if profile.hsa_family else hsa["self"])
    if profile.age >= hsa["catch_up_age"]:
        cap += Decimal(hsa["catch_up"])
    room = cap - profile.deductions.get("hsa", ZERO)
    if room > 0:
        saving, after = _saving(profile, _with_deduction(profile, "hsa", room), pack)
        if saving > 0:
            plan.suggestions.append(Suggestion("hsa", "Fund your HSA", f"Contribute {room} (limit {cap}).", room,
                                               saving, after.regime, "Only with a high-deductible health plan. "
                                               "Payroll contributions also avoid FICA.", _filing_day(pack)))
    deferral = params.get("elective_deferral")
    if deferral and profile.salary is not None and profile.salary.gross > 0:
        limit = Decimal(deferral["limit"]) + (Decimal(deferral["catch_up"]) if profile.age >= deferral["catch_up_age"] else ZERO)
        amount = min(limit, profile.salary.gross)
        salary = replace(profile.salary, gross=profile.salary.gross - amount)
        saving, after = _saving(profile, profile.with_updates(salary=salary), pack)
        if saving > 0:
            plan.suggestions.append(Suggestion("401k", "Defer salary into a 401(k) / 403(b)",
                                               f"Up to {amount} of pre-tax deferrals (if not already deducted from "
                                               "W-2 box 1).", amount, saving, after.regime,
                                               "Only if your employer offers a plan; W-2 box 1 already excludes "
                                               "deferrals you made.", pack.end))
    zero_top = Decimal(params["capital_gains"][profile.filing_status][0])
    room = zero_top - base.taxable_income
    if room > 0:
        plan.ideas.append(f"Taxable income is {room} under the 0% capital-gains ceiling: you could realise up to "
                          "that much in long-term gains tax-free (gain harvesting).")
    standard = Decimal(params["filing_statuses"][profile.filing_status]["standard_deduction"])
    itemized_gap = standard - sum((profile.deductions.get(k, ZERO) for k in ("mortgage_interest", "salt", "charity",
                                                                             "medical", "other_itemized")), ZERO)
    if base.regime == "standard" and ZERO < itemized_gap < standard * Decimal("0.3"):
        plan.ideas.append("Your itemized deductions are close to the standard deduction: bunching two years of "
                          "charitable gifts into one year (e.g. via a donor-advised fund) lets you itemize "
                          "every other year.")


def _uk(profile: TaxProfile, pack: RulePack, base: TaxComputation, plan: TaxPlan) -> None:
    adjusted = base.gross_income - base.deductions_claimed.get("pension_relief_at_source", ZERO) \
        - base.deductions_claimed.get("gift_aid", ZERO)
    if adjusted > Decimal(100000):
        gross_needed = min(adjusted - Decimal(100000), Decimal(25140))
        net = (gross_needed * Decimal("0.8")).quantize(Decimal("1"))
        saving, after = _saving(profile, _with_deduction(profile, "pension_relief_at_source", net), pack)
        if saving > 0:
            plan.suggestions.append(Suggestion(
                "pension_taper", "Pension contribution to restore your personal allowance",
                f"Pay {net} net into a personal pension (HMRC adds 20% to make {gross_needed} gross); claim the "
                "higher-rate relief in your return.", net, saving, "standard",
                "Annual allowance £60,000 (tapered for very high incomes); money is locked until minimum pension age.",
                pack.end))
    elif base.marginal_rate >= 40:
        net = Decimal(2000)
        saving, _ = _saving(profile, _with_deduction(profile, "pension_relief_at_source", net), pack)
        if saving > 0:
            plan.suggestions.append(Suggestion(
                "pension_higher", "Higher-rate relief on pension contributions",
                f"Every {net} paid net into a pension saves {saving} more tax through the return, on top of the "
                "20% HMRC adds.", net, saving, "standard", "Locked until minimum pension age.", pack.end))
    savings_tax = base.line("tax_savings")
    dividend_tax = base.line("tax_dividends")
    isa = pack.params.get("isa_allowance", 20000)
    if (savings_tax and savings_tax.amount > 0) or (dividend_tax and dividend_tax.amount > 0):
        taxed = (savings_tax.amount if savings_tax else ZERO) + (dividend_tax.amount if dividend_tax else ZERO)
        plan.ideas.append(f"You pay {taxed} on interest/dividends: holding savings and investments in an ISA "
                          f"(up to £{isa} a year) makes future income tax-free.")


def plan_tax(profile: TaxProfile, pack: RulePack, derivation: BankDerivation | None = None,
             today: _dt.date | None = None) -> TaxPlan:
    base = _best(profile, pack)
    plan = TaxPlan(baseline_tax=base.total_tax, baseline_position=base.regime)
    if pack.engine == "india":
        _india(profile, pack, base, plan, derivation)
    elif pack.engine == "us":
        _us(profile, pack, base, plan)
    elif pack.engine == "uk":
        _uk(profile, pack, base, plan)
    else:
        for code, rule in pack.params.get("deductions", {}).items():
            cap = rule.get("cap")
            if cap is None:
                continue
            room = Decimal(cap) - profile.deductions.get(code, ZERO)
            if room > 0:
                saving, after = _saving(profile, _with_deduction(profile, code, room), pack)
                if saving > 0:
                    plan.suggestions.append(Suggestion(f"deduction_{code}", rule["label"], f"Use the remaining {room}.",
                                                       room, saving, after.regime, "", pack.end))
    if today is not None:
        open_now = [s for s in plan.suggestions if s.deadline is None or s.deadline >= today]
        plan.missed = [s for s in plan.suggestions if s not in open_now]
        plan.suggestions = open_now
        if plan.missed:
            plan.ideas.insert(0, f"{len(plan.missed)} saving(s) for {pack.label} needed action by "
                                 f"{plan.missed[0].deadline}; they are listed as missed. The same limits apply to "
                                 "the current tax year, so act on them this year.")
    plan.suggestions.sort(key=lambda s: s.saving, reverse=True)
    plan.missed.sort(key=lambda s: s.saving, reverse=True)
    return plan


def _filing_day(pack: RulePack) -> _dt.date:
    """US IRA/HSA contributions count until the return due date (no extensions)."""
    for deadline in pack.deadlines:
        if deadline.key == "file":
            return deadline.date
    return pack.end
