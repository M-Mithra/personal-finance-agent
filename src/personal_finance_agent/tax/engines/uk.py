"""UK income tax, CGT and National Insurance (England, Wales, Northern Ireland).

Income is taxed in the statutory order: non-savings first, then savings,
then dividends, each slice using up the bands. The personal allowance is
tapered by £1 for every £2 of adjusted net income over £100,000.
Relief-at-source pension contributions and Gift Aid are grossed up at 20%
and extend the basic-rate band (and reduce adjusted net income).
"""

from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal

from ..model import DERIVED, ZERO, TaxComputation
from ..profile import TaxProfile
from ..rules import RulePack, slabs_from
from ..slabs import marginal_rate, slab_tax

__all__ = ["compute_uk", "UK_DEDUCTION_CODES"]

HUNDRED = Decimal(100)
UK_DEDUCTION_CODES = {
    "pension_relief_at_source": "Personal pension contributions paid net (relief at source)",
    "gift_aid": "Gift Aid donations (amount paid)",
}


def _d(value) -> Decimal:
    return ZERO if value is None else Decimal(str(value))


def _pct(amount: Decimal, pct) -> Decimal:
    return amount * _d(pct) / HUNDRED


def _take(amount: Decimal, room: Decimal) -> tuple[Decimal, Decimal]:
    used = min(max(amount, ZERO), max(room, ZERO))
    return used, amount - used


def compute_uk(profile: TaxProfile, pack: RulePack, regime: str = "standard") -> TaxComputation:
    params = pack.params
    comp = TaxComputation(pack_id=pack.id, jurisdiction="UK", tax_year=pack.tax_year, currency="GBP",
                          regime="standard", regime_label="England, Wales and NI rates")
    claims = profile.deductions
    for code in claims:
        if code not in UK_DEDUCTION_CODES:
            comp.warnings.append(f"Deduction code {code!r} is not recognised for {pack.id}; ignored "
                                 f"(use {', '.join(UK_DEDUCTION_CODES)}).")

    # ---- Income ---------------------------------------------------------------
    employment = ZERO
    if profile.salary and profile.salary.gross:
        employment = profile.salary.gross - profile.salary.employee_retirement
        note = "P60 pay"
        if profile.salary.employee_retirement:
            note += f", less net-pay pension contributions {profile.salary.employee_retirement}"
        comp.add("employment", "Employment income", employment, "income", "ITEPA 2003",
                 profile.source("salary.gross"), note)
    trading_allowance = _d(params["allowances"]["trading"])
    self_employment = ZERO
    business = profile.business
    if business is not None and business.gross_receipts:
        if business.expenses is None or business.expenses < min(trading_allowance, business.gross_receipts):
            allowance = min(trading_allowance, business.gross_receipts)
            self_employment = business.gross_receipts - allowance
            note = f"Trading allowance {allowance} used instead of expenses."
        else:
            self_employment = business.gross_receipts - business.expenses
            note = f"Receipts {business.gross_receipts} less expenses {business.expenses}."
        comp.add("self_employment", "Self-employment profit", self_employment, "income", "ITTOIA 2005",
                 profile.source("business.gross_receipts"), note)
    property_profit = ZERO
    finance_costs = ZERO
    let = [h for h in profile.house_properties if h.kind == "let_out"]
    if let:
        rent = sum((h.rent_received for h in let), ZERO)
        expenses = sum((h.expenses + h.municipal_tax for h in let), ZERO)
        finance_costs = sum((h.loan_interest for h in let), ZERO)
        property_allowance = min(_d(params["allowances"]["property"]), rent)
        if expenses < property_allowance and not finance_costs:
            property_profit = rent - property_allowance
            note = f"Property allowance {property_allowance} used."
        else:
            property_profit = rent - expenses
            note = (f"Rent {rent} less expenses {expenses}. Mortgage interest {finance_costs} gets a 20% "
                    "tax reduction instead of a deduction.")
        comp.add("property", "UK property profit", property_profit, "income", "ITTOIA 2005 Part 3",
                 profile.source("house_properties"), note)
    pensions = profile.pension_income + profile.other_income
    if pensions:
        comp.add("other_income", "Pensions and other taxable income", pensions, "income", "",
                 profile.source("other_income"))
    non_savings = employment + max(self_employment, ZERO) + max(property_profit, ZERO) + pensions
    savings = _d(profile.interest_savings) + _d(profile.interest_other)
    if savings:
        comp.add("savings", "Savings interest", savings, "income", "ITTOIA 2005 Part 4",
                 profile.source("interest_savings"))
    dividends = _d(profile.dividends)
    if dividends:
        comp.add("dividends", "Dividends", dividends, "income", "ITTOIA 2005 Part 4",
                 profile.source("dividends"))
    total_income = non_savings + savings + dividends
    comp.gross_income = total_income
    comp.add("total_income", "Total income", total_income, "subtotal")

    # ---- Allowances and band extension -------------------------------------------
    pension_gross = _d(claims.get("pension_relief_at_source")) * HUNDRED / 80
    gift_aid_gross = _d(claims.get("gift_aid")) * HUNDRED / 80
    extension = pension_gross + gift_aid_gross
    adjusted_net = total_income - extension
    allowance = _d(params["personal_allowance"])
    taper = params["allowance_taper"]
    if adjusted_net > _d(taper["threshold"]):
        reduction = ((adjusted_net - _d(taper["threshold"])) * _d(taper["pct"]) / HUNDRED).to_integral_value(ROUND_FLOOR)
        allowance = max(ZERO, allowance - reduction)
        comp.warnings.append(f"Adjusted net income {adjusted_net} is over {taper['threshold']}: personal "
                             f"allowance reduced to {allowance}. Pension contributions can restore it.")
    comp.add("personal_allowance", "Personal allowance", allowance, "deduction", "ITA 2007 s.35")
    if extension:
        comp.add("band_extension", "Memo: basic-rate band extended by grossed-up pension and Gift Aid", extension,
                 "memo", "ITA 2007 s.192, s.414", profile.source("deductions.pension_relief_at_source"),
                 "Higher-rate relief arrives through the wider basic band, not a deduction.")
        comp.deductions_claimed["pension_relief_at_source"] = pension_gross
        comp.deductions_claimed["gift_aid"] = gift_aid_gross

    left = allowance
    ns_allow, _ = _take(non_savings, left)
    left -= ns_allow
    sv_allow, _ = _take(savings, left)
    left -= sv_allow
    dv_allow, _ = _take(dividends, left)
    taxable_ns = non_savings - ns_allow
    taxable_sv = savings - sv_allow
    taxable_dv = dividends - dv_allow
    taxable = taxable_ns + taxable_sv + taxable_dv
    comp.taxable_income = taxable
    comp.total_deductions = allowance - left
    comp.normal_income = taxable_ns
    comp.add("taxable_income", "Taxable income", taxable, "total")

    brackets = slabs_from(params["brackets"], f"{pack.id}.brackets")
    basic_top = brackets[0][1] + extension
    higher_top = brackets[1][1] + extension
    bands = ((ZERO, basic_top, "basic"), (basic_top, higher_top, "higher"), (higher_top, None, "additional"))
    rates = {name: rate for (_l, _u, rate), (_a, _b, name) in zip(brackets, bands)}
    comp.slab_set = "rUK"
    comp.slabs = ((ZERO, basic_top, rates["basic"]), (basic_top, higher_top, rates["higher"]),
                  (higher_top, None, rates["additional"]))
    _, comp.slab_breakdown = slab_tax(taxable_ns, comp.slabs)

    def band_of(position: Decimal) -> str:
        if position < basic_top:
            return "basic"
        if position < higher_top:
            return "higher"
        return "additional"

    def charge(amount: Decimal, start: Decimal, rate_for) -> tuple[Decimal, list[str]]:
        tax, notes, position, remaining = ZERO, [], start, amount
        for lower, upper, name in bands:
            if remaining <= 0:
                break
            if upper is not None and position >= upper:
                continue
            room = remaining if upper is None else min(remaining, upper - position)
            rate = rate_for(name)
            tax += _pct(room, rate)
            notes.append(f"{room} at {rate}%")
            position += room
            remaining -= room
        return tax, notes

    # Non-savings.
    ns_tax, ns_notes = charge(taxable_ns, ZERO, lambda name: rates[name])
    if taxable_ns:
        comp.add("tax_non_savings", "Tax on non-savings income", ns_tax, "tax", "", DERIVED, ", ".join(ns_notes))
    position = taxable_ns
    # Savings: starting rate band, then the personal savings allowance.
    sv_tax = ZERO
    if taxable_sv:
        starting = max(ZERO, _d(params["savings"]["starting_rate_band"]) - taxable_ns)
        at_starting, rest = _take(taxable_sv, starting)
        psa = _d(params["savings"]["personal_savings_allowance"][band_of(taxable)])
        at_psa, rest = _take(rest, psa)
        position += at_starting + at_psa
        sv_tax, sv_notes = charge(rest, position, lambda name: rates[name])
        position += rest
        note = f"Starting rate 0% on {at_starting}, savings allowance 0% on {at_psa}"
        if sv_notes:
            note += "; " + ", ".join(sv_notes)
        comp.add("tax_savings", "Tax on savings interest", sv_tax, "tax", "", DERIVED, note)
    # Dividends.
    dv_tax = ZERO
    if taxable_dv:
        at_allowance, rest = _take(taxable_dv, _d(params["dividends"]["allowance"]))
        position += at_allowance
        div_rates = params["dividends"]["rates"]
        dv_tax, dv_notes = charge(rest, position, lambda name: _d(div_rates[name]))
        note = f"Dividend allowance 0% on {at_allowance}"
        if dv_notes:
            note += "; " + ", ".join(dv_notes)
        comp.add("tax_dividends", "Tax on dividends", dv_tax, "tax", "", DERIVED, note)
    income_tax = ns_tax + sv_tax + dv_tax
    comp.normal_tax = ns_tax
    reduction = ZERO
    if finance_costs:
        reduction = min(_pct(finance_costs, 20), income_tax)
        comp.add("finance_cost_relief", "Residential finance-cost reduction (20%)", reduction, "relief",
                 "ITTOIA 2005 s.272A")
    comp.rebate = reduction

    # Capital gains.
    gains = sum((g.gain for g in profile.capital_gains), ZERO)
    cgt = ZERO
    if profile.capital_gains:
        exempt = _d(params["capital_gains"]["annual_exempt"])
        chargeable = max(ZERO, gains - exempt)
        basic_left = max(ZERO, basic_top - taxable)
        at_basic = min(chargeable, basic_left)
        cgt = _pct(at_basic, params["capital_gains"]["basic_rate"]) + _pct(chargeable - at_basic,
                                                                           params["capital_gains"]["higher_rate"])
        comp.add("capital_gains", "Capital gains (after annual exempt amount)", chargeable, "income",
                 "TCGA 1992", profile.source("capital_gains"), f"Gains {gains}, exempt amount {exempt}.")
        comp.add("tax_cgt", "Capital gains tax", cgt, "tax", "", DERIVED,
                 f"{at_basic} at {params['capital_gains']['basic_rate']}%, "
                 f"{chargeable - at_basic} at {params['capital_gains']['higher_rate']}%")
    comp.special_tax = sv_tax + dv_tax + cgt

    # National Insurance.
    nic = params["nic"]
    class1 = ZERO
    if employment:
        c1 = nic["class1"]
        pay = profile.salary.gross if profile.salary else ZERO
        main = max(ZERO, min(pay, _d(c1["upper_limit"])) - _d(c1["primary_threshold"]))
        upper = max(ZERO, pay - _d(c1["upper_limit"]))
        class1 = _pct(main, c1["main_pct"]) + _pct(upper, c1["upper_pct"])
        if class1:
            comp.add("nic_class1", "Class 1 employee NIC (estimated, annual basis)", class1, "levy", "SSCBA 1992")
    class4 = ZERO
    if self_employment > 0:
        c4 = nic["class4"]
        main = max(ZERO, min(self_employment, _d(c4["upper_limit"])) - _d(c4["lower_limit"]))
        upper = max(ZERO, self_employment - _d(c4["upper_limit"]))
        class4 = _pct(main, c4["main_pct"]) + _pct(upper, c4["upper_pct"])
        if class4:
            comp.add("nic_class4", "Class 4 NIC", class4, "levy", "SSCBA 1992")
    comp.other_levies = class1 + class4

    total = income_tax - reduction + cgt + class1 + class4
    comp.total_tax = total
    comp.add("total_tax", "Total income tax, CGT and NIC", total, "total")

    paid = ZERO
    if profile.tax_withheld:
        comp.add("paye", "Income tax deducted under PAYE", profile.tax_withheld, "payment", "",
                 profile.source("salary.tax_withheld"))
        paid += profile.tax_withheld
    if class1:
        comp.add("nic_paid", "Class 1 NIC deducted through payroll (assumed)", class1, "payment")
        paid += class1
        comp.assumptions.append("Class 1 NIC is assumed to have been deducted by the employer.")
    for index, payment in enumerate(profile.payments):
        when = f" ({payment.date.isoformat()})" if payment.date else ""
        comp.add(f"payment_{index}", f"Payment on account{when}", payment.amount, "payment", "", payment.evidence)
        paid += payment.amount
    comp.taxes_paid = paid
    comp.balance_due = total - paid
    comp.add("balance", "Self Assessment balance to pay" if comp.balance_due >= 0 else "Repayment due",
             abs(comp.balance_due), "total")
    comp.marginal_rate = marginal_rate(taxable, comp.slabs) if taxable else ZERO
    if allowance < _d(params["personal_allowance"]) and allowance > 0:
        comp.marginal_rate = Decimal(60)  # 40% plus loss of allowance at 20%
    return comp
