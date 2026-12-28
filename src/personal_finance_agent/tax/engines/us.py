"""US federal individual income tax (Form 1040), tax years 2025-2026.

Order of computation, as on the return:

1. Total income: wages, interest, dividends, Schedule C profit, Schedule D
   net gain (losses limited to $3,000), Schedule E rental, other income.
2. Adjustments (Schedule 1 part II): half of self-employment tax, HSA,
   traditional IRA, student-loan interest. Gives AGI.
3. The larger of the standard deduction (plus the age-65 addition) and
   itemized deductions (Schedule A: SALT cap with its high-income
   phase-down, mortgage interest, charity, medical over 7.5% of AGI); the
   OBBBA senior deduction; the 2026 non-itemizer charitable deduction; the
   QBI deduction (simplified). Gives taxable income.
4. Ordinary brackets on ordinary income, 0/15/20% on qualified dividends
   and net long-term gains stacked on top.
5. Child tax credit, then Schedule 2 taxes: SE tax, Additional Medicare
   Tax, NIIT. Less withholding, estimated payments and refundable ACTC.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal

from ..model import DERIVED, ZERO, TaxComputation
from ..profile import TaxProfile
from ..rules import RulePack, slabs_from
from ..slabs import marginal_rate, slab_tax

__all__ = ["compute_us", "US_DEDUCTION_CODES"]

HUNDRED = Decimal(100)
US_DEDUCTION_CODES = {
    "hsa": "HSA contributions (not through payroll)",
    "ira": "Traditional IRA contributions",
    "student_loan_interest": "Student-loan interest",
    "mortgage_interest": "Home mortgage interest (Form 1098)",
    "salt": "State and local taxes paid (income/sales + property)",
    "charity": "Charitable contributions",
    "medical": "Medical and dental expenses",
    "other_itemized": "Other itemized deductions",
}


def _d(value) -> Decimal:
    return ZERO if value is None else Decimal(str(value))


def _pct(amount: Decimal, pct) -> Decimal:
    return amount * _d(pct) / HUNDRED


def compute_us(profile: TaxProfile, pack: RulePack, regime: str) -> TaxComputation:
    """``regime`` is ``standard``, ``itemized`` or ``auto`` (the larger)."""
    params = pack.params
    status = profile.filing_status
    if status not in params["filing_statuses"]:
        raise ValueError(f"unknown filing status {status!r}")
    fs = params["filing_statuses"][status]
    comp = TaxComputation(
        pack_id=pack.id, jurisdiction="US", tax_year=pack.tax_year, currency="USD",
        regime=regime, regime_label=f"{fs['label']}, {regime} deduction",
    )
    claims = profile.deductions
    known = set(US_DEDUCTION_CODES)
    for code in claims:
        if code not in known:
            comp.warnings.append(f"Deduction code {code!r} is not recognised for {pack.id}; ignored "
                                 f"(use {', '.join(sorted(known))}).")

    # ---- Income -------------------------------------------------------------
    wages = profile.salary.gross if profile.salary else ZERO
    if wages:
        comp.add("wages", "Wages, salaries, tips (W-2 box 1)", wages, "income", "1040 line 1a",
                 profile.source("salary.gross"))
    interest = _d(profile.interest_savings) + _d(profile.interest_other)
    if interest:
        comp.add("interest", "Taxable interest", interest, "income", "1040 line 2b",
                 profile.source("interest_savings"))
    dividends = _d(profile.dividends)
    qualified = min(_d(profile.qualified_dividends), dividends)
    if dividends:
        comp.add("dividends", "Ordinary dividends", dividends, "income", "1040 line 3b",
                 profile.source("dividends"), f"of which qualified: {qualified}")
        if profile.qualified_dividends is None:
            comp.assumptions.append("No qualified dividends entered: all dividends taxed as ordinary income. "
                                    "Form 1099-DIV box 1b shows the qualified amount.")

    business_net = ZERO
    business = profile.business
    if business is not None and (business.gross_receipts or business.expenses):
        if business.net_profit is None:
            business_net = business.gross_receipts
            comp.warnings.append("Schedule C receipts entered without expenses: full receipts treated as profit.")
        else:
            business_net = business.net_profit
        comp.add("schedule_c", "Business income (Schedule C)", business_net, "income", "Schedule 1 line 3",
                 profile.source("business.gross_receipts"))

    short = sum((g.gain for g in profile.capital_gains if g.kind == "short_term"), ZERO)
    long = sum((g.gain for g in profile.capital_gains if g.kind in ("long_term", "gain")), ZERO)
    other_kinds = [g.kind for g in profile.capital_gains if g.kind not in ("short_term", "long_term", "gain")]
    if other_kinds:
        comp.warnings.append(f"Capital gain kinds {sorted(set(other_kinds))} are not US categories; ignored. "
                             "Use short_term or long_term.")
    net_capital = short + long
    capital_income = net_capital
    if net_capital < 0:
        limit = Decimal(1500) if status == "mfs" else Decimal(3000)
        capital_income = max(net_capital, -limit)
        if capital_income != net_capital:
            comp.warnings.append(f"Capital loss of {-net_capital}: {limit} deducted this year, "
                                 f"{capital_income - net_capital} carries forward.")
    net_ltcg = max(ZERO, min(long, net_capital))  # net LTCG after net short-term loss
    if profile.capital_gains:
        comp.add("capital_gains", "Capital gain or loss (Schedule D)", capital_income, "income",
                 "1040 line 7", profile.source("capital_gains"),
                 f"Short-term {short}, long-term {long}.")

    rental = ZERO
    for index, house in enumerate(profile.house_properties):
        if house.kind != "let_out":
            continue
        net = house.rent_received - house.expenses - house.municipal_tax - house.loan_interest
        rental += net
    if rental < 0:
        allowed = max(rental, Decimal(-25000))
        comp.warnings.append("Rental loss: passive-activity rules apply; up to $25,000 is allowed for active "
                             "participation, phased out between $100,000 and $150,000 MAGI (not modeled).")
        rental = allowed
    if any(h.kind == "let_out" for h in profile.house_properties):
        comp.add("schedule_e", "Rental real estate (Schedule E)", rental, "income", "Schedule 1 line 5",
                 profile.source("house_properties"),
                 "Depreciation is not modeled; add it to expenses.")
    other = profile.other_income + profile.pension_income
    if other:
        comp.add("other_income", "Other income and pensions", other, "income", "", profile.source("other_income"))

    total_income = wages + interest + dividends + business_net + capital_income + rental + other
    comp.gross_income = max(total_income, ZERO)
    comp.add("total_income", "Total income", total_income, "subtotal", "1040 line 9")

    # ---- Self-employment tax (needed for the adjustment) --------------------
    se = params["self_employment"]
    se_tax = ZERO
    se_earnings = ZERO
    if business_net > 0:
        se_earnings = _pct(business_net, se["net_earnings_factor"])
        if se_earnings >= _d(se["min_net_earnings"]):
            ss_room = max(ZERO, _d(se["wage_base"]) - wages)
            se_tax = _pct(min(se_earnings, ss_room), se["ss_rate"]) + _pct(se_earnings, se["medicare_rate"])
        else:
            se_earnings = ZERO

    # ---- Adjustments ---------------------------------------------------------
    adjustments = ZERO
    half_se = se_tax / 2
    if half_se:
        comp.add("adj_half_se", "Deductible part of self-employment tax", half_se, "deduction", "Schedule 1 line 15")
        adjustments += half_se
    hsa_rule = params["hsa"]
    if claims.get("hsa"):
        cap = _d(hsa_rule["family"] if profile.hsa_family else hsa_rule["self"])
        if profile.age >= hsa_rule["catch_up_age"]:
            cap += _d(hsa_rule["catch_up"])
        allowed = min(claims["hsa"], cap)
        comp.add("adj_hsa", "HSA deduction (Form 8889)", allowed, "deduction", "Schedule 1 line 13",
                 profile.source("deductions.hsa"), f"Limit {cap}.")
        comp.deduction_caps["hsa"] = cap
        comp.deductions_claimed["hsa"] = allowed
        adjustments += allowed
    ira_rule = params["ira"]
    if claims.get("ira"):
        cap = _d(ira_rule["cap"]) + (_d(ira_rule["catch_up"]) if profile.age >= ira_rule["catch_up_age"] else ZERO)
        earned = wages + max(business_net - half_se, ZERO)
        cap = min(cap, earned)
        allowed = min(claims["ira"], cap)
        comp.add("adj_ira", "Traditional IRA deduction", allowed, "deduction", "Schedule 1 line 20",
                 profile.source("deductions.ira"),
                 f"Limit {cap}. Phase-out for workplace-plan participants is not modeled.")
        comp.deduction_caps["ira"] = cap
        comp.deductions_claimed["ira"] = allowed
        adjustments += allowed
    if claims.get("student_loan_interest"):
        cap = _d(params["student_loan_interest_cap"])
        allowed = min(claims["student_loan_interest"], cap)
        comp.add("adj_student_loan", "Student-loan interest deduction", allowed, "deduction",
                 "Schedule 1 line 21", profile.source("deductions.student_loan_interest"),
                 "Income phase-out not modeled.")
        comp.deduction_caps["student_loan_interest"] = cap
        comp.deductions_claimed["student_loan_interest"] = allowed
        adjustments += allowed
    agi = total_income - adjustments
    comp.add("agi", "Adjusted gross income", agi, "subtotal", "1040 line 11")

    # ---- Standard vs itemized -----------------------------------------------
    standard = _d(fs["standard_deduction"])
    extra = params["additional_standard_deduction"]
    married = status in ("mfj", "mfs")
    older = int(profile.age >= extra["age"])
    if status == "mfj" and profile.spouse_age is not None and profile.spouse_age >= extra["age"]:
        older += 1
    standard += older * _d(extra["married" if married else "unmarried"])

    salt_rule = params["salt"]
    salt_cap = _d(salt_rule["cap_mfs" if status == "mfs" else "cap"])
    start = _d(salt_rule["phaseout_start_mfs" if status == "mfs" else "phaseout_start"])
    floor = _d(salt_rule["floor_mfs" if status == "mfs" else "floor"])
    if agi > start:
        salt_cap = max(floor, salt_cap - _pct(agi - start, salt_rule["phaseout_pct"]))
    salt = min(_d(claims.get("salt")), salt_cap)
    medical = max(ZERO, _d(claims.get("medical")) - _pct(agi, params["medical_floor_pct"]))
    charity_paid = _d(claims.get("charity"))
    charity = max(ZERO, charity_paid - _pct(agi, params.get("charity_floor_pct", 0)))
    mortgage = _d(claims.get("mortgage_interest"))
    other_itemized = _d(claims.get("other_itemized"))
    itemized = salt + medical + charity + mortgage + other_itemized

    if regime == "auto":
        regime = "itemized" if itemized > standard else "standard"
        comp.regime = regime
        comp.regime_label = f"{fs['label']}, {regime} deduction"
    if regime == "itemized":
        parts = [("salt", "State and local taxes (SALT cap)", salt, f"Paid {_d(claims.get('salt'))}, cap {salt_cap}."),
                 ("mortgage_interest", "Home mortgage interest", mortgage, ""),
                 ("charity", "Charitable contributions", charity,
                  f"Paid {charity_paid}" + (f", less {params.get('charity_floor_pct')}% of AGI floor"
                                            if params.get("charity_floor_pct") else "")),
                 ("medical", "Medical expenses over 7.5% of AGI", medical, ""),
                 ("other_itemized", "Other itemized deductions", other_itemized, "")]
        for code, label, amount, note in parts:
            if amount:
                comp.add(f"item_{code}", label, amount, "deduction", "Schedule A",
                         profile.source(f"deductions.{code}"), note)
        deduction = itemized
        comp.add("deduction", "Itemized deductions (Schedule A)", itemized, "subtotal", "1040 line 12")
        comp.deduction_caps["salt"] = salt_cap
    else:
        deduction = standard
        note = f"Includes {older} age-65 addition(s)." if older else ""
        comp.add("deduction", "Standard deduction", standard, "deduction", "1040 line 12", DERIVED, note)
    comp.assumptions.append(f"Standard deduction {standard}; itemized total {itemized}.")

    below = ZERO
    senior = params["senior_deduction"]
    seniors = int(profile.age >= senior["age"])
    if status == "mfj" and profile.spouse_age is not None and profile.spouse_age >= senior["age"]:
        seniors += 1
    if seniors and status != "mfs":
        amount = seniors * _d(senior["amount"])
        start = _d(senior["phaseout_start"][status])
        if agi > start:
            amount = max(ZERO, amount - _pct(agi - start, senior["phaseout_pct"]))
        if amount:
            comp.add("senior_deduction", "Enhanced deduction for seniors (65+)", amount, "deduction",
                     "Schedule 1-A", DERIVED, "Temporary, 2025-2028.")
            below += amount
    if regime == "standard" and params.get("nonitemizer_charity") and charity_paid:
        cap = _d(params["nonitemizer_charity"][status])
        amount = min(charity_paid, cap)
        comp.add("nonitemizer_charity", "Charitable deduction for non-itemizers (cash gifts)", amount,
                 "deduction", "", profile.source("deductions.charity"), f"Limit {cap}.")
        below += amount

    preferential = qualified + net_ltcg
    before_qbi = max(ZERO, agi - deduction - below)
    qbi = ZERO
    if business_net > 0:
        qbi_rule = params["qbi"]
        qbi = min(_pct(business_net - half_se, qbi_rule["rate"]),
                  _pct(max(ZERO, before_qbi - preferential), qbi_rule["rate"]))
        qbi = max(qbi, ZERO)
        if qbi:
            comp.add("qbi", "Qualified business income deduction", qbi, "deduction", "Form 8995", DERIVED,
                     "Simplified: 20% of Schedule C profit less half of SE tax.")
            if before_qbi > _d(qbi_rule["threshold"][status]):
                comp.warnings.append("Taxable income is above the QBI threshold: the W-2 wage / property limits "
                                     "and the specified-service phase-out apply and are not modeled.")
    total_deductions = adjustments + deduction + below + qbi
    comp.total_deductions = total_deductions
    taxable = max(ZERO, agi - deduction - below - qbi)
    comp.taxable_income = taxable
    comp.add("taxable_income", "Taxable income", taxable, "total", "1040 line 15")

    # ---- Tax ------------------------------------------------------------------
    preferential = min(preferential, taxable)
    ordinary = taxable - preferential
    comp.normal_income = ordinary
    slabs = slabs_from(fs["brackets"], f"{pack.id}.{status}")
    comp.slab_set, comp.slabs = status, slabs
    ordinary_tax, breakdown = slab_tax(ordinary, slabs)
    comp.slab_breakdown = breakdown
    comp.normal_tax = ordinary_tax
    comp.add("tax_ordinary", f"Tax on ordinary income of {ordinary}", ordinary_tax, "tax", "Tax rate schedule")
    pref_tax = ZERO
    if preferential:
        zero_top, fifteen_top = (_d(x) for x in params["capital_gains"][status])
        at_zero = min(preferential, max(ZERO, zero_top - ordinary))
        at_fifteen = min(preferential - at_zero, max(ZERO, fifteen_top - max(ordinary, zero_top)))
        at_twenty = preferential - at_zero - at_fifteen
        pref_tax = _pct(at_fifteen, 15) + _pct(at_twenty, 20)
        comp.add("tax_preferential", "Tax on qualified dividends and long-term gains", pref_tax, "tax",
                 "QDCG worksheet", DERIVED, f"0% on {at_zero}, 15% on {at_fifteen}, 20% on {at_twenty}.")
    comp.special_tax = pref_tax
    income_tax = ordinary_tax + pref_tax

    # Child tax credit.
    credits = ZERO
    refundable = ZERO
    if profile.dependents:
        ctc = params["child_tax_credit"]
        amount = profile.dependents * _d(ctc["amount"])
        over = agi - _d(ctc["phaseout_start"][status])
        if over > 0:
            steps = (over / _d(ctc["step"])).to_integral_value(rounding=ROUND_CEILING)
            amount = max(ZERO, amount - steps * _d(ctc["reduction"]))
        credits = min(amount, income_tax)
        earned = wages + max(se_earnings, ZERO)
        refundable = min(amount - credits, profile.dependents * _d(ctc["refundable_max"]),
                         max(ZERO, _pct(earned - 2500, 15)))
        if credits:
            comp.add("ctc", "Child tax credit", credits, "credit", "Schedule 8812")
    comp.credits = credits

    other_taxes = ZERO
    if se_tax:
        comp.add("se_tax", "Self-employment tax", se_tax, "levy", "Schedule SE", DERIVED,
                 f"On net earnings {se_earnings} ({se['net_earnings_factor']}% of profit).")
        other_taxes += se_tax
    addl = params["additional_medicare"]
    medicare_wages = wages + se_earnings
    threshold = _d(addl["thresholds"][status])
    if medicare_wages > threshold:
        amount = _pct(medicare_wages - threshold, addl["rate"])
        comp.add("additional_medicare", "Additional Medicare Tax", amount, "levy", "Form 8959")
        other_taxes += amount
    niit = params["niit"]
    investment = interest + dividends + max(net_capital, ZERO) + max(rental, ZERO)
    over = agi - _d(niit["thresholds"][status])
    if investment and over > 0:
        amount = _pct(min(investment, over), niit["rate"])
        comp.add("niit", "Net investment income tax", amount, "levy", "Form 8960")
        other_taxes += amount
    comp.other_levies = other_taxes

    total_tax = income_tax - credits + other_taxes
    comp.total_tax = total_tax
    comp.add("total_tax", "Total tax", total_tax, "total", "1040 line 24")

    paid = ZERO
    withheld = profile.tax_withheld
    if withheld:
        comp.add("withholding", "Federal income tax withheld", withheld, "payment", "1040 line 25",
                 profile.source("salary.tax_withheld"))
        paid += withheld
    for index, payment in enumerate(profile.payments):
        when = f" ({payment.date.isoformat()})" if payment.date else ""
        comp.add(f"payment_{index}", f"Estimated tax payment{when}", payment.amount, "payment",
                 "1040 line 26", payment.evidence)
        paid += payment.amount
    if refundable:
        comp.add("actc", "Additional child tax credit (refundable)", refundable, "payment", "1040 line 28")
        paid += refundable
    comp.taxes_paid = paid
    comp.balance_due = total_tax - paid
    comp.add("balance", "Amount you owe" if comp.balance_due >= 0 else "Refund", abs(comp.balance_due), "total",
             "1040 line 37" if comp.balance_due >= 0 else "1040 line 34")
    comp.marginal_rate = marginal_rate(ordinary, slabs)
    return comp
