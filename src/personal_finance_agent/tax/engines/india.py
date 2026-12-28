"""Indian income tax for resident and non-resident individuals.

Follows the layout of a CA's "computation of total income":

1. Income under the five heads: salary, house property, business or
   profession, capital gains, other sources.
2. Gross total income, less Chapter VI-A deductions, gives total income,
   rounded to the nearest Rs 10 (s.288A).
3. Tax on normal income at slab rates; special-rate capital gains taxed
   separately (s.111A / 112A / 112), after using any unexhausted basic
   exemption (residents only).
4. Rebate u/s 87A (with marginal relief in the new regime), surcharge (with
   marginal relief, capped at 15% on special-rate gains), 4% health and
   education cess, rounding to the nearest Rs 10 (s.288B).
5. Less TDS, TCS and advance / self-assessment tax: payable or refund.

Simplifications are stated as warnings on the computation, never silent.
"""

from __future__ import annotations

from decimal import Decimal

from ..model import DERIVED, ZERO, Evidence, TaxComputation, round_to
from ..profile import TaxProfile
from ..rules import RulePack, slabs_from
from ..slabs import marginal_rate, nil_band, slab_tax

__all__ = ["compute_india", "india_slab_set"]

HUNDRED = Decimal(100)
# Order in which unexhausted basic exemption is applied: highest rate first.
SPECIAL_ORDER = ("stcg_111a", "ltcg_112", "ltcg_112a")


def _d(value) -> Decimal:
    return ZERO if value is None else Decimal(str(value))


def india_slab_set(regime_params: dict, age: int, pack: RulePack) -> str:
    slabs = regime_params["slabs"]
    if "all" in slabs:
        return "all"
    senior, super_senior = pack.params["senior_age"], pack.params["super_senior_age"]
    if age >= super_senior and "80_plus" in slabs:
        return "80_plus"
    if age >= senior and "60_to_79" in slabs:
        return "60_to_79"
    return "below_60"


def _pct(amount: Decimal, pct) -> Decimal:
    return amount * _d(pct) / HUNDRED


def compute_india(profile: TaxProfile, pack: RulePack, regime: str) -> TaxComputation:
    params = pack.params
    if regime not in params["regimes"]:
        raise ValueError(f"unknown regime {regime!r} for {pack.id} (use {', '.join(params['regimes'])})")
    reg = params["regimes"][regime]
    sec = pack.section
    comp = TaxComputation(
        pack_id=pack.id, jurisdiction=pack.jurisdiction, tax_year=pack.tax_year,
        currency=pack.currency, regime=regime, regime_label=reg["label"],
        rounding_step=params["rounding"]["tax"],
    )
    senior = profile.age >= params["senior_age"]

    # ---- Head 1: Salary ---------------------------------------------------
    salary_income = ZERO
    salary = profile.salary
    if salary is not None and salary.gross > 0:
        comp.add("salary_gross", "Gross salary", salary.gross, "income", "17(1)",
                 profile.source("salary.gross"), "From Form 16 Part B; bank credits show net pay.")
        hra = ZERO
        if salary.hra_received > 0:
            if not reg["hra_exemption"]:
                comp.assumptions.append("HRA is fully taxable in the new regime.")
            elif profile.rent_paid <= 0:
                comp.warnings.append("HRA received but no rent paid entered: HRA is fully taxable.")
            elif salary.basic is None:
                comp.warnings.append("HRA exemption needs basic salary + DA (salary.basic); not claimed.")
            else:
                hra_rules = params["hra"]
                pct = hra_rules["metro_pct"] if profile.metro else hra_rules["non_metro_pct"]
                candidates = (
                    salary.hra_received,
                    max(ZERO, profile.rent_paid - _pct(salary.basic, hra_rules["rent_over_basic_pct"])),
                    _pct(salary.basic, pct),
                )
                hra = min(candidates)
                comp.add("hra_exempt", "HRA exemption", hra, "exempt", sec("10(13A)"),
                         profile.source("rent_paid"),
                         f"Least of HRA received {candidates[0]}, rent - 10% of basic {candidates[1]}, "
                         f"{pct}% of basic {candidates[2]}. Keep rent receipts; landlord PAN if rent > Rs 1 lakh.")
        standard = min(_d(reg["standard_deduction"]), salary.gross - hra)
        comp.add("standard_deduction", "Standard deduction", standard, "deduction", sec("16ia"))
        professional = ZERO
        if salary.professional_tax > 0:
            if reg["professional_tax"]:
                professional = min(salary.professional_tax, _d(reg.get("professional_tax_cap")))
                comp.add("professional_tax", "Professional tax", professional, "deduction", "16(iii)",
                         profile.source("salary.professional_tax"))
            else:
                comp.assumptions.append("Professional tax is not deductible in the new regime.")
        salary_income = salary.gross - hra - standard - professional
        comp.add("salary_income", "Income from salary", salary_income, "subtotal")

    # ---- Head 2: House property --------------------------------------------
    house_total = ZERO
    for index, house in enumerate(profile.house_properties):
        name = house.label or f"Property {index + 1}"
        if house.kind == "let_out":
            annual_value = max(ZERO, house.rent_received - house.municipal_tax)
            repairs = _pct(annual_value, params["house_property"]["standard_deduction_pct"])
            income = annual_value - repairs - house.loan_interest
            note = (f"Annual value {annual_value} (rent {house.rent_received} - municipal tax "
                    f"{house.municipal_tax}), less 30% standard deduction {repairs} u/s 24(a) "
                    f"and interest {house.loan_interest} u/s 24(b).")
        else:
            cap = _d(reg["self_occupied_interest_cap"])
            allowed = min(house.loan_interest, cap)
            income = -allowed
            note = (f"Self-occupied: annual value nil; interest allowed {allowed} "
                    f"(paid {house.loan_interest}, cap {cap}).")
            if house.loan_interest > allowed:
                comp.warnings.append(f"{name}: home-loan interest above {cap} is not deductible "
                                     f"for a self-occupied property in the {regime} regime.")
        comp.add(f"house_{index}", f"{name} ({house.kind.replace('_', '-')})", income, "income",
                 sec("24b"), profile.source(f"house_properties[{index}]"), note)
        house_total += income
    if house_total < 0:
        cap = _d(reg["house_loss_setoff_cap"])
        allowed = max(house_total, -cap)
        if allowed != house_total:
            comp.warnings.append(
                f"House-property loss of {-house_total} exceeds the set-off limit of {cap}; "
                f"{allowed - house_total} is carried forward for 8 years (file the return on time to keep it).")
        house_total = allowed
    if profile.house_properties:
        comp.add("house_income", "Income from house property", house_total, "subtotal")

    # ---- Head 3: Business or profession -----------------------------------
    business_income = ZERO
    business = profile.business
    if business is not None and (business.gross_receipts > 0 or business.expenses):
        receipts = business.gross_receipts
        comp.add("business_receipts", "Gross receipts / turnover", receipts, "income", "",
                 profile.source("business.gross_receipts"))
        cash_pct = HUNDRED - business.digital_receipts_pct
        if business.scheme:
            rule = params["presumptive"][business.scheme]
            limit = _d(rule["enhanced_limit"] if cash_pct <= _d(rule["cash_share_max_pct"]) else rule["limit"])
            if receipts > limit:
                comp.warnings.append(
                    f"Receipts {receipts} exceed the s.{business.scheme} limit of {limit}: presumptive "
                    "taxation is not available; books and possibly a tax audit (s.44AB) are needed.")
            if business.scheme == "44ADA":
                deemed = _pct(receipts, rule["rate"])
                note = f"{rule['rate']}% of gross receipts deemed profit."
            else:
                digital = _pct(receipts, business.digital_receipts_pct)
                deemed = _pct(digital, rule["rate_digital"]) + _pct(receipts - digital, rule["rate_cash"])
                note = (f"{rule['rate_digital']}% of digital receipts + {rule['rate_cash']}% of cash receipts "
                        "deemed profit.")
            if business.net_profit is not None and business.net_profit > deemed:
                deemed = business.net_profit
                note += " Actual profit is higher and is offered instead."
            business_income = deemed
            comp.add("business_income", f"Presumptive income ({rule['label']})", business_income,
                     "subtotal", sec(business.scheme), DERIVED, note)
        elif business.net_profit is not None:
            business_income = business.net_profit
            comp.add("business_expenses", "Business expenses", business.expenses or ZERO, "deduction", "30-37",
                     profile.source("business.expenses"))
            comp.add("business_income", "Profits and gains of business or profession", business_income,
                     "subtotal")
        else:
            business_income = receipts
            comp.warnings.append("Business receipts entered without expenses or a presumptive scheme: "
                                 "the full receipts are treated as profit. Add expenses or choose 44ADA/44AD.")
            comp.add("business_income", "Profits and gains of business or profession", business_income,
                     "subtotal")
        if business_income < 0:
            comp.warnings.append("Business loss: set off against other heads except salary; the rest carries "
                                 "forward for 8 years if the return is filed on time.")

    # ---- Head 4: Capital gains ---------------------------------------------
    special: dict[str, Decimal] = {}
    normal_gains = ZERO
    for gain in profile.capital_gains:
        if gain.kind in params["special_rates"]:
            special[gain.kind] = special.get(gain.kind, ZERO) + gain.gain
        elif gain.kind in ("stcg_normal", "short_term", "gain"):
            normal_gains += gain.gain
        else:
            comp.warnings.append(f"Capital gain kind {gain.kind!r} is not an Indian category; treated as "
                                 "short-term gain at slab rates.")
            normal_gains += gain.gain
        if gain.kind == "ltcg_112" and gain.acquired_before and gain.acquired_before < "2024-07-23":
            comp.warnings.append(f"{gain.asset or 'Land/building'} acquired before 23 Jul 2024: a resident "
                                 "may pay 20% with indexation instead of 12.5% without if that is lower; "
                                 "compare both.")
    # Losses: short-term loss can absorb long-term gains; long-term loss only long-term gains.
    stcl = -min(ZERO, special.get("stcg_111a", ZERO)) - min(ZERO, normal_gains)
    for kind in list(special):
        if special[kind] < 0:
            special[kind] = ZERO
    normal_gains = max(normal_gains, ZERO)
    if stcl > 0:
        for kind in ("ltcg_112", "ltcg_112a", "stcg_111a"):
            if kind in special and stcl > 0:
                used = min(stcl, special[kind])
                special[kind] -= used
                stcl -= used
        if stcl > 0:
            comp.warnings.append(f"Unabsorbed capital loss of {stcl} carries forward for 8 years "
                                 "(only against capital gains; return must be filed on time).")
    for kind, amount in special.items():
        rule = params["special_rates"][kind]
        comp.add(f"cg_{kind}", rule["label"], amount, "income", sec(kind.split("_")[1].upper()),
                 profile.source("capital_gains"))
    if normal_gains:
        comp.add("cg_normal", "Short-term capital gains taxed at slab rates", normal_gains, "income", "",
                 profile.source("capital_gains"))

    # ---- Head 5: Other sources ---------------------------------------------
    other_lines = (
        ("interest_savings", "Savings-account interest", profile.interest_savings),
        ("interest_other", "Interest on deposits and bonds", profile.interest_other),
        ("dividends", "Dividends", profile.dividends),
        ("other_income", "Other income", profile.other_income),
    )
    other_total = ZERO
    for key, label, amount in other_lines:
        if amount:
            comp.add(key, label, amount, "income", "56", profile.source(key))
            other_total += amount
    if other_total:
        comp.add("other_sources", "Income from other sources", other_total, "subtotal")
    if profile.agricultural_income > 0:
        comp.warnings.append("Agricultural income is exempt but is aggregated for rate purposes (partial "
                             "integration); this computation does not apply that, so tax may be understated.")

    special_total = sum(special.values(), ZERO)
    normal_heads = salary_income + house_total + business_income + normal_gains + other_total
    gross_total = normal_heads + special_total
    comp.gross_income = max(gross_total, ZERO)
    comp.add("gross_total_income", "Gross total income", comp.gross_income, "subtotal")

    # ---- Chapter VI-A -------------------------------------------------------
    allowed_codes = set(reg["deductions"])
    catalogue = params["deductions"]
    claims: dict[str, tuple[Decimal, Evidence]] = {}
    for code, amount in profile.deductions.items():
        claims[code] = (amount, profile.source(f"deductions.{code}"))
    if salary is not None and salary.employee_retirement > 0:
        base, evidence = claims.get("80C", (ZERO, Evidence("profile")))
        claims["80C"] = (base + salary.employee_retirement, evidence)
        comp.assumptions.append(f"Employee EPF contribution {salary.employee_retirement} counted in 80C.")
    if salary is not None and salary.employer_retirement > 0:
        claims["80CCD2"] = (salary.employer_retirement, profile.source("salary.employer_retirement"))
    if "80TTA" not in claims and "80TTB" not in claims:
        if senior:
            deposit_interest = _d(profile.interest_savings) + _d(profile.interest_other)
            if deposit_interest:
                claims["80TTB"] = (deposit_interest, DERIVED)
        elif profile.interest_savings:
            claims["80TTA"] = (profile.interest_savings, profile.source("interest_savings"))

    deductions_total = ZERO
    for code, (amount, evidence) in claims.items():
        if code not in catalogue:
            comp.warnings.append(f"Deduction code {code!r} is not recognised for {pack.id}; ignored.")
            continue
        rule = catalogue[code]
        if code not in allowed_codes:
            if amount > 0:
                comp.assumptions.append(f"{sec(code)} ({rule['label']}) is not allowed in the {regime} regime.")
            continue
        if "min_age" in rule and profile.age < rule["min_age"]:
            continue
        if "max_age" in rule and profile.age > rule["max_age"]:
            continue
        cap = rule.get("cap")
        if code == "80D_self" and senior:
            cap = rule.get("senior_cap", cap)
        if code == "80D_parents" and profile.parents_senior:
            cap = rule.get("senior_cap", cap)
        if code == "80CCD2":
            if salary is not None and salary.basic is not None:
                cap = _pct(salary.basic, reg["employer_nps_pct_of_basic"])
            else:
                comp.warnings.append("Employer NPS (80CCD(2)) limit depends on basic salary; enter salary.basic.")
        cap_d = None if cap is None else _d(cap)
        comp.deduction_caps[code] = cap_d
        allowed = amount if cap_d is None else min(amount, cap_d)
        if allowed <= 0:
            continue
        note = f"Claimed {amount}" + (f", limit {cap_d}" if cap_d is not None else ", no limit")
        comp.add(f"ded_{code}", rule["label"], allowed, "deduction", sec(code), evidence, note)
        comp.deductions_claimed[code] = allowed
        deductions_total += allowed
    ceiling = max(normal_heads, ZERO)  # VI-A can't reduce special-rate gains
    if deductions_total > ceiling:
        comp.warnings.append(f"Chapter VI-A deductions {deductions_total} limited to gross total income "
                             f"excluding special-rate gains ({ceiling}).")
        deductions_total = ceiling
    comp.total_deductions = deductions_total
    if deductions_total:
        comp.add("chapter_via", "Total deductions under Chapter VI-A", deductions_total, "subtotal")

    # ---- Total income and tax -----------------------------------------------
    rounding = params["rounding"]
    total_income = round_to(max(gross_total - deductions_total, ZERO), rounding["income"])
    comp.taxable_income = total_income
    comp.add("total_income", "Total income (rounded u/s 288A)", total_income, "total", "288A")
    normal_income = max(total_income - special_total, ZERO)
    comp.normal_income = normal_income

    slab_set = india_slab_set(reg, profile.age, pack)
    slabs = slabs_from(reg["slabs"][slab_set], f"{pack.id}.{regime}.{slab_set}")
    comp.slab_set, comp.slabs = slab_set, slabs
    normal_tax, breakdown = slab_tax(normal_income, slabs)
    comp.slab_breakdown = breakdown
    comp.normal_tax = normal_tax
    comp.add("tax_normal", f"Tax on {normal_income} at slab rates", normal_tax, "tax")

    # Unexhausted basic exemption against special-rate gains (residents only).
    shortfall = max(nil_band(slabs) - normal_income, ZERO) if profile.resident else ZERO
    special_taxable: dict[str, Decimal] = {}
    for kind in SPECIAL_ORDER:
        if kind not in special:
            continue
        rule = params["special_rates"][kind]
        amount = max(special[kind] - _d(rule.get("exemption")), ZERO)
        used = min(shortfall, amount)
        shortfall -= used
        special_taxable[kind] = amount - used
        if used:
            comp.assumptions.append(f"Unused basic exemption of {used} set against {rule['label']}.")
    special_tax_by_kind = {}
    for kind, taxable in special_taxable.items():
        rule = params["special_rates"][kind]
        tax = _pct(taxable, rule["rate"])
        special_tax_by_kind[kind] = tax
        note = f"{rule['rate']}% on {taxable}"
        if rule.get("exemption"):
            note += f" after the {rule['exemption']} exemption"
        comp.add(f"tax_{kind}", f"Tax on {rule['label']}", tax, "tax", sec(kind.split("_")[1].upper()),
                 DERIVED, note)
    special_tax = sum(special_tax_by_kind.values(), ZERO)
    comp.special_tax = special_tax
    if not profile.resident:
        comp.assumptions.append("Non-resident: no s.87A rebate and no basic-exemption adjustment against "
                                "special-rate gains; DTAA relief is not modeled.")

    # Rebate u/s 87A.
    rebate_rule = reg["rebate"]
    eligible_tax = normal_tax + sum(special_tax_by_kind.get(k, ZERO)
                                    for k in rebate_rule["special_rate_eligible"])
    rebate = ZERO
    rebate_note = ""
    if profile.resident:
        limit = _d(rebate_rule["income_limit"])
        if total_income <= limit:
            rebate = min(eligible_tax, _d(rebate_rule["max"]))
            rebate_note = f"Total income {total_income} is within {limit}."
        elif rebate_rule["marginal_relief"]:
            excess = total_income - limit
            if eligible_tax > excess:
                rebate = eligible_tax - excess
                rebate_note = (f"Marginal relief: tax on income above {limit} limited to the excess "
                               f"income of {excess}.")
    if rebate:
        comp.add("rebate", "Rebate", rebate, "relief", sec("87A"), DERIVED, rebate_note)
    comp.rebate = rebate
    tax_after_rebate = normal_tax + special_tax - rebate

    # Surcharge with marginal relief.
    surcharge, relief, rate = _surcharge(params, reg, total_income, tax_after_rebate, special_tax,
                                         normal_income, special_taxable, slabs, special_tax_by_kind)
    if surcharge:
        comp.add("surcharge", f"Surcharge at {rate}%", surcharge, "levy", "",
                 DERIVED, f"Capped at {params['special_surcharge_cap_pct']}% on special-rate gains.")
    if relief:
        comp.add("surcharge_relief", "Marginal relief on surcharge", relief, "relief")
    comp.surcharge, comp.marginal_relief = surcharge, relief

    cess = _pct(tax_after_rebate + surcharge - relief, params["cess_pct"])
    comp.cess = cess
    if cess:
        comp.add("cess", f"Health and education cess at {params['cess_pct']}%", cess, "levy")
    total_tax = round_to(tax_after_rebate + surcharge - relief + cess, rounding["tax"])
    comp.total_tax = total_tax
    comp.add("total_tax", "Total tax liability (rounded u/s 288B)", total_tax, "total", "288B")

    # Taxes paid.
    paid = ZERO
    if salary is not None and salary.tax_withheld:
        comp.add("tds", "TDS on salary", salary.tax_withheld, "payment", "192",
                 profile.source("salary.tax_withheld"))
        paid += salary.tax_withheld
    if profile.tcs:
        comp.add("tcs", "TCS collected", profile.tcs, "payment", "206C", profile.source("tcs"))
        paid += profile.tcs
    for index, payment in enumerate(profile.payments):
        label = {"advance": "Advance tax", "self_assessment": "Self-assessment tax",
                 "tds": "TDS (other)", "tcs": "TCS"}.get(payment.kind, payment.kind.replace("_", " "))
        when = f" paid {payment.date.isoformat()}" if payment.date else ""
        comp.add(f"payment_{index}", f"{label}{when}", payment.amount, "payment", "", payment.evidence)
        paid += payment.amount
    comp.taxes_paid = paid
    comp.balance_due = total_tax - paid
    label = "Tax payable" if comp.balance_due >= 0 else "Refund due"
    comp.add("balance", label, abs(comp.balance_due), "total")

    base_rate = marginal_rate(normal_income, slabs)
    comp.marginal_rate = (base_rate * (HUNDRED + rate) / HUNDRED
                          * (HUNDRED + _d(params["cess_pct"])) / HUNDRED).quantize(Decimal("0.01"))
    return comp


def _surcharge_rate(bands, income: Decimal) -> tuple[Decimal, Decimal]:
    """(rate, threshold) for ``income``; (0, 0) below the first band."""
    rate, threshold = ZERO, ZERO
    for lower, pct in bands:
        if income > _d(lower):
            rate, threshold = _d(pct), _d(lower)
    return rate, threshold


def _surcharge(params, reg, total_income, tax_after_rebate, special_tax, normal_income,
               special_taxable, slabs, special_tax_by_kind):
    bands = reg["surcharge"]
    cap = _d(params["special_surcharge_cap_pct"])
    rate, threshold = _surcharge_rate(bands, total_income)
    if rate == 0:
        return ZERO, ZERO, ZERO
    normal_part = tax_after_rebate - special_tax
    surcharge = _pct(normal_part, rate) + _pct(special_tax, min(rate, cap))
    # Marginal relief: the extra tax+surcharge over the threshold may not exceed
    # the extra income over the threshold. Tax at the threshold is recomputed with
    # the excess removed from normal income first.
    excess = total_income - threshold
    reduced_normal = max(normal_income - excess, ZERO)
    left = excess - (normal_income - reduced_normal)
    reduced_special_tax = ZERO
    for kind, taxable in special_taxable.items():
        cut = min(left, taxable)
        left -= cut
        rule_rate = special_tax_by_kind[kind] / taxable * HUNDRED if taxable else ZERO
        reduced_special_tax += _pct(taxable - cut, rule_rate)
    tax_at_threshold, _ = slab_tax(reduced_normal, slabs)
    lower_rate, _ = _surcharge_rate(bands, threshold)
    at_threshold = (tax_at_threshold + reduced_special_tax
                    + _pct(tax_at_threshold, lower_rate) + _pct(reduced_special_tax, min(lower_rate, cap)))
    relief = max(ZERO, tax_after_rebate + surcharge - (at_threshold + excess))
    relief = min(relief, surcharge)
    return surcharge, relief, rate
