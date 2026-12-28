"""Generic progressive income tax, driven entirely by a rule pack.

Covers what most national personal income taxes share: aggregate income,
subtract allowed deductions (each with an optional cap) and a standard
deduction, apply a progressive schedule, subtract tapered tax offsets,
add flat levies on taxable income and a cess on tax. Countries with
special mechanics get their own engine; everything else can be expressed
as a ``generic`` pack (see ``packs/TEMPLATE.generic.json``).
"""

from __future__ import annotations

from decimal import Decimal

from ..model import DERIVED, ZERO, TaxComputation
from ..profile import TaxProfile
from ..rules import RulePack, slabs_from
from ..slabs import marginal_rate, slab_tax

__all__ = ["compute_generic", "offset_amount"]

HUNDRED = Decimal(100)


def _d(value) -> Decimal:
    return ZERO if value is None else Decimal(str(value))


def offset_amount(rule: dict, taxable: Decimal) -> Decimal:
    """A tax offset of ``max`` reduced by ``rate%`` of income above each taper start."""
    amount = _d(rule.get("max"))
    taper = sorted(([_d(s), _d(r)] for s, r in rule.get("taper", [])), key=lambda x: x[0])
    for index, (start, rate) in enumerate(taper):
        end = taper[index + 1][0] if index + 1 < len(taper) else None
        if taxable <= start:
            break
        span = taxable - start if end is None else min(taxable, end) - start
        amount -= span * rate / HUNDRED
    return max(amount, ZERO)


def compute_generic(profile: TaxProfile, pack: RulePack, regime: str = "standard") -> TaxComputation:
    params = pack.params
    comp = TaxComputation(pack_id=pack.id, jurisdiction=pack.jurisdiction, tax_year=pack.tax_year,
                          currency=pack.currency, regime="standard", regime_label=pack.country)
    incomes = []
    if profile.salary and profile.salary.gross:
        incomes.append(("salary", "Salary and wages", profile.salary.gross, "salary.gross"))
    interest = _d(profile.interest_savings) + _d(profile.interest_other)
    if interest:
        incomes.append(("interest", "Interest", interest, "interest_savings"))
    if profile.dividends:
        incomes.append(("dividends", "Dividends", profile.dividends, "dividends"))
    rent = sum((h.rent_received - h.expenses - h.municipal_tax - h.loan_interest
                for h in profile.house_properties if h.kind == "let_out"), ZERO)
    if rent:
        incomes.append(("rent", "Net rental income", rent, "house_properties"))
    if profile.business and profile.business.gross_receipts:
        net = profile.business.net_profit
        if net is None:
            net = profile.business.gross_receipts
            comp.warnings.append("Business receipts without expenses: full receipts treated as profit.")
        incomes.append(("business", "Business income", net, "business.gross_receipts"))
    gains = sum((g.gain for g in profile.capital_gains), ZERO)
    if gains:
        incomes.append(("capital_gains", "Capital gains (taxed as ordinary income)", gains, "capital_gains"))
        comp.assumptions.append("Capital gains are taxed as ordinary income in the generic engine; "
                                "discounts or special rates are not applied.")
    other = profile.other_income + profile.pension_income
    if other:
        incomes.append(("other", "Other income", other, "other_income"))
    total = ZERO
    for key, label, amount, source in incomes:
        comp.add(key, label, amount, "income", "", profile.source(source))
        total += amount
    comp.gross_income = max(total, ZERO)
    comp.add("total_income", "Total income", total, "subtotal")

    catalogue = params.get("deductions", {})
    deductions = ZERO
    for code, amount in profile.deductions.items():
        rule = catalogue.get(code)
        if rule is None:
            comp.warnings.append(f"Deduction code {code!r} is not defined in {pack.id}; ignored "
                                 f"(defined: {', '.join(catalogue) or 'none'}).")
            continue
        cap = None if rule.get("cap") is None else _d(rule["cap"])
        allowed = amount if cap is None else min(amount, cap)
        comp.deduction_caps[code] = cap
        comp.deductions_claimed[code] = allowed
        comp.add(f"ded_{code}", rule["label"], allowed, "deduction", "", profile.source(f"deductions.{code}"))
        deductions += allowed
    standard = _d(params.get("standard_deduction"))
    if standard:
        comp.add("standard_deduction", "Standard deduction", standard, "deduction")
        deductions += standard
    comp.total_deductions = deductions
    taxable = max(ZERO, total - deductions)
    comp.taxable_income = comp.normal_income = taxable
    comp.add("taxable_income", "Taxable income", taxable, "total")

    slab_set = profile.slab_set or params.get("default_slab_set") or next(iter(params["slabs"]))
    if slab_set not in params["slabs"]:
        raise ValueError(f"unknown slab set {slab_set!r} for {pack.id} (use {', '.join(params['slabs'])})")
    slabs = slabs_from(params["slabs"][slab_set], f"{pack.id}.{slab_set}")
    comp.slab_set, comp.slabs = slab_set, slabs
    tax, breakdown = slab_tax(taxable, slabs)
    comp.slab_breakdown, comp.normal_tax = breakdown, tax
    comp.add("tax_slabs", f"Tax on {taxable}", tax, "tax")

    offsets = ZERO
    for rule in params.get("offsets", []):
        amount = min(offset_amount(rule, taxable), tax - offsets)
        if amount > 0:
            comp.add(f"offset_{rule['key']}", rule["label"], amount, "relief")
            offsets += amount
    comp.rebate = offsets
    net_tax = tax - offsets

    levies = ZERO
    for rule in params.get("levies", []):
        amount = taxable * _d(rule["pct"]) / HUNDRED
        if amount:
            comp.add(f"levy_{rule['key']}", f"{rule['label']} ({rule['pct']}%)", amount, "levy")
            levies += amount
    comp.other_levies = levies
    cess = net_tax * _d(params.get("cess_pct")) / HUNDRED
    if cess:
        comp.add("cess", f"Cess ({params['cess_pct']}%)", cess, "levy")
    comp.cess = cess
    comp.total_tax = net_tax + levies + cess
    comp.add("total_tax", "Total tax", comp.total_tax, "total")

    paid = profile.tax_withheld + profile.total_payments
    if profile.tax_withheld:
        comp.add("withholding", "Tax withheld", profile.tax_withheld, "payment", "",
                 profile.source("salary.tax_withheld"))
    for index, payment in enumerate(profile.payments):
        comp.add(f"payment_{index}", "Tax paid", payment.amount, "payment", "", payment.evidence)
    comp.taxes_paid = paid
    comp.balance_due = comp.total_tax - paid
    comp.add("balance", "Tax payable" if comp.balance_due >= 0 else "Refund", abs(comp.balance_due), "total")
    comp.marginal_rate = marginal_rate(taxable, slabs)
    return comp
