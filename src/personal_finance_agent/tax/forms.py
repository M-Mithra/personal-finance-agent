"""Which return to file, and which schedules it needs.

India: ITR-1 (Sahaj), ITR-2, ITR-3 or ITR-4 (Sugam), chosen by the
eligibility rules for the assessment year, with the reason each simpler
form was ruled out. US: Form 1040 and the schedules/forms its lines
require. UK: whether a Self Assessment return is needed at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .model import ZERO, TaxComputation
from .profile import TaxProfile
from .rules import RulePack

__all__ = ["FormRecommendation", "recommend_forms"]


@dataclass(slots=True)
class FormRecommendation:
    form: str
    title: str
    reasons: list[str] = field(default_factory=list)
    ruled_out: dict[str, str] = field(default_factory=dict)
    schedules: list[tuple[str, str]] = field(default_factory=list)
    must_file: bool = True
    must_file_reasons: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "form": self.form, "title": self.title, "reasons": list(self.reasons),
            "ruled_out": dict(self.ruled_out),
            "schedules": [{"form": f, "why": why} for f, why in self.schedules],
            "must_file": self.must_file, "must_file_reasons": list(self.must_file_reasons),
            "caveats": list(self.caveats),
        }


def _india(profile: TaxProfile, pack: RulePack, comp: TaxComputation, bank_totals: dict[str, Decimal]):
    rules = pack.params["compliance"]
    gains = {g.kind: g.gain for g in profile.capital_gains}
    ltcg_112a = sum((g.gain for g in profile.capital_gains if g.kind == "ltcg_112a"), ZERO)
    other_gains = [g for g in profile.capital_gains if g.kind != "ltcg_112a"]
    business = profile.business
    has_business = business is not None and (business.gross_receipts > 0 or bool(business.expenses))
    presumptive = has_business and business.scheme in ("44AD", "44ADA")
    houses = len(profile.house_properties)
    total_income = comp.taxable_income
    limit = Decimal(rules["itr1_income_limit"])

    blockers_itr1: list[str] = []
    if not profile.resident:
        blockers_itr1.append("not a resident (ordinarily resident)")
    if total_income > limit:
        blockers_itr1.append(f"total income {total_income} exceeds {limit}")
    if houses > rules["itr1_max_houses"]:
        blockers_itr1.append(f"more than {rules['itr1_max_houses']} house properties")
    if other_gains:
        blockers_itr1.append("capital gains other than small s.112A gains")
    if ltcg_112a > Decimal(rules["itr1_ltcg_112a_limit"]):
        blockers_itr1.append(f"s.112A gains {ltcg_112a} exceed {rules['itr1_ltcg_112a_limit']}")
    if has_business:
        blockers_itr1.append("business or professional income")
    if profile.foreign_assets or profile.foreign_income:
        blockers_itr1.append("foreign assets or income (Schedule FA)")
    if profile.director:
        blockers_itr1.append("director in a company")
    if profile.unlisted_shares:
        blockers_itr1.append("holds unlisted equity shares")
    if profile.agricultural_income > 5000:
        blockers_itr1.append("agricultural income above Rs 5,000")
    if bank_totals.get("crypto"):
        blockers_itr1.append("crypto (VDA) transactions need Schedule VDA")

    if not blockers_itr1:
        rec = FormRecommendation("ITR-1", "ITR-1 (Sahaj)", ["Resident individual with salary, up to two house "
                                                            "properties and other-source income, total income "
                                                            f"within {limit}."])
    elif has_business and not presumptive:
        rec = FormRecommendation("ITR-3", "ITR-3", ["Business or professional income computed from books."])
    elif presumptive:
        blockers_itr4 = [b for b in blockers_itr1 if b != "business or professional income"]
        if not blockers_itr4:
            rec = FormRecommendation("ITR-4", "ITR-4 (Sugam)", [f"Presumptive income u/s {business.scheme} "
                                                                "with no other disqualifying income."])
        else:
            rec = FormRecommendation("ITR-3", "ITR-3", [f"Presumptive income u/s {business.scheme}, but ITR-4 is "
                                                        "ruled out: " + "; ".join(blockers_itr4) + "."])
            rec.ruled_out["ITR-4"] = "; ".join(blockers_itr4)
    else:
        rec = FormRecommendation("ITR-2", "ITR-2", ["No business income, but ITR-1 is not available."])
    if rec.form != "ITR-1":
        rec.ruled_out["ITR-1"] = "; ".join(blockers_itr1)

    if comp.regime == "old" and has_business:
        rec.schedules.append(("Form 10-IEA", "Opting out of the new regime with business income: file before "
                                             "the due date."))
    if any(k in gains for k in ("stcg_111a", "ltcg_112a", "ltcg_112", "stcg_normal")) and rec.form != "ITR-1":
        rec.schedules.append(("Schedule CG", "Capital gains; s.112A gains are reported scrip-wise / fund-wise."))
    if bank_totals.get("crypto"):
        rec.schedules.append(("Schedule VDA", "Crypto transfers, taxed at 30% with no loss set-off."))
    if profile.foreign_assets or profile.foreign_income:
        rec.schedules.append(("Schedule FA / FSI / TR", "Foreign assets held at any time in the calendar year, "
                                                       "foreign income and tax relief."))
    if comp.taxable_income > Decimal(5000000):
        rec.schedules.append(("Schedule AL", "Assets and liabilities: total income above Rs 50 lakh."))

    # Who must file even with income below the exemption limit (s.139(1), seventh proviso).
    nil = comp.slabs[0][1] if comp.slabs and comp.slabs[0][2] == 0 else ZERO
    must = rules["must_file"]
    if comp.gross_income > nil:
        rec.must_file_reasons.append(f"Gross total income {comp.gross_income} exceeds the exemption limit {nil}.")
    electricity = bank_totals.get("electricity", ZERO)
    if electricity > Decimal(must["electricity"]):
        rec.must_file_reasons.append(f"Electricity bills {electricity} exceed Rs 1 lakh in the year.")
    credits_cap = Decimal(must["tds_tcs_senior" if profile.age >= 60 else "tds_tcs"])
    tds_tcs = profile.tax_withheld + profile.tcs + sum((p.amount for p in profile.payments if p.kind == "tds"), ZERO)
    if tds_tcs >= credits_cap:
        rec.must_file_reasons.append(f"TDS/TCS of {tds_tcs} is at least {credits_cap}.")
    if profile.foreign_assets:
        rec.must_file_reasons.append("Holds foreign assets (residents must file regardless of income).")
    if comp.balance_due < 0:
        rec.must_file_reasons.append(f"A refund of {-comp.balance_due} can only be claimed by filing.")
    if any("carried forward" in w or "carries forward" in w for w in comp.warnings):
        rec.must_file_reasons.append("Losses carry forward only if the return is filed by the due date.")
    rec.must_file = bool(rec.must_file_reasons)
    return rec


def _us(profile: TaxProfile, pack: RulePack, comp: TaxComputation, bank_totals: dict[str, Decimal]):
    rec = FormRecommendation("1040", "Form 1040 (U.S. Individual Income Tax Return)",
                             [f"Filing status: {pack.params['filing_statuses'][profile.filing_status]['label']}."])
    keys = {line.key for line in comp.lines}
    interest = (profile.interest_savings or ZERO) + (profile.interest_other or ZERO)
    if interest > 1500 or (profile.dividends or ZERO) > 1500 or profile.foreign_assets:
        rec.schedules.append(("Schedule B", "Interest or ordinary dividends over $1,500, or foreign accounts."))
    if "schedule_c" in keys:
        rec.schedules.append(("Schedule C", "Profit or loss from business."))
    if "se_tax" in keys:
        rec.schedules.append(("Schedule SE", "Net self-employment earnings of $400 or more."))
    if "capital_gains" in keys:
        rec.schedules.append(("Schedule D + Form 8949", "Sales of capital assets."))
    if "schedule_e" in keys:
        rec.schedules.append(("Schedule E", "Rental real estate."))
    if keys & {"schedule_c", "schedule_e", "other_income", "adj_hsa", "adj_ira", "adj_student_loan", "adj_half_se"}:
        rec.schedules.append(("Schedule 1", "Additional income and adjustments to income."))
    if keys & {"se_tax", "additional_medicare", "niit"}:
        rec.schedules.append(("Schedule 2", "Additional taxes (SE tax, Additional Medicare, NIIT)."))
    if comp.regime == "itemized":
        rec.schedules.append(("Schedule A", "Itemized deductions."))
    if "senior_deduction" in keys:
        rec.schedules.append(("Schedule 1-A", "Enhanced deduction for seniors."))
    for key, form, why in (("qbi", "Form 8995", "Qualified business income deduction."),
                           ("adj_hsa", "Form 8889", "HSA contributions."),
                           ("ctc", "Schedule 8812", "Child tax credit."),
                           ("additional_medicare", "Form 8959", "Additional Medicare Tax."),
                           ("niit", "Form 8960", "Net investment income tax.")):
        if key in keys:
            rec.schedules.append((form, why))
    if profile.foreign_assets:
        rec.schedules.append(("FinCEN 114 (FBAR)", "Foreign accounts above $10,000 in aggregate at any time."))
        rec.schedules.append(("Form 8938", "Specified foreign assets above the FATCA thresholds."))
    if bank_totals.get("crypto"):
        rec.schedules.append(("Digital-asset question + Form 8949", "Answer 'Yes' on Form 1040 and report each "
                                                                   "disposal (1099-DA from brokers)."))
    rec.must_file_reasons.append("Gross income above the filing threshold, self-employment earnings of $400 or "
                                 "more, or a refund to claim (check IRS Publication 501).")
    return rec


def _uk(profile: TaxProfile, pack: RulePack, comp: TaxComputation, bank_totals: dict[str, Decimal]):
    sa = pack.params["self_assessment"]
    reasons = []
    business = profile.business
    if business is not None and business.gross_receipts > Decimal(pack.params["allowances"]["trading"]):
        reasons.append("Self-employment income above the £1,000 trading allowance.")
    rent = sum((h.rent_received for h in profile.house_properties if h.kind == "let_out"), ZERO)
    if rent > Decimal(pack.params["allowances"]["property"]):
        reasons.append("Property income above the £1,000 property allowance.")
    if (profile.dividends or ZERO) > Decimal(sa["dividends_limit"]):
        reasons.append("Dividends above £10,000.")
    savings = (profile.interest_savings or ZERO) + (profile.interest_other or ZERO)
    if savings > Decimal(sa["savings_limit"]):
        reasons.append("Savings interest above £10,000.")
    gains = sum((g.gain for g in profile.capital_gains), ZERO)
    proceeds = sum((g.proceeds or ZERO for g in profile.capital_gains), ZERO)
    if gains > Decimal(pack.params["capital_gains"]["annual_exempt"]) or proceeds > Decimal(sa["capital_gains_proceeds_limit"]):
        reasons.append("Capital gains above the annual exempt amount, or disposals above £50,000.")
    if profile.foreign_income:
        reasons.append("Untaxed foreign income.")
    if comp.line("tax_savings") and comp.line("tax_savings").amount > 0 and not reasons:
        reasons.append("Tax is due on savings interest; HMRC usually collects this through your tax code, "
                       "check your PAYE coding notice.")
    if reasons:
        rec = FormRecommendation("SA100", "Self Assessment tax return (SA100)", reasons)
        if business is not None:
            rec.schedules.append(("SA103", "Self-employment."))
        if rent:
            rec.schedules.append(("SA105", "UK property."))
        if profile.capital_gains:
            rec.schedules.append(("Capital gains summary", "Disposals and gains."))
        if profile.foreign_income:
            rec.schedules.append(("SA106", "Foreign income."))
        rec.must_file_reasons = list(reasons)
    else:
        rec = FormRecommendation("none", "No Self Assessment return needed",
                                 ["PAYE income only; HMRC collects any tax through your tax code."], must_file=False)
    return rec


PENDING_EFFECT = {
    "india": {"business": "Undeclared business/professional receipts: once declared, ITR-4 (s.44ADA/44AD) or ITR-3 "
                          "replaces ITR-1/ITR-2.",
              "capital_gains": "Sales reported in the AIS with no capital gain computed: once declared, ITR-2 "
                               "(or ITR-1 only for s.112A gains up to Rs 1.25 lakh)."},
    "us": {"business": "Undeclared self-employment receipts: add Schedule C and Schedule SE.",
           "capital_gains": "Reported sales: add Schedule D and Form 8949."},
    "uk": {"business": "Undeclared trading income: a Self Assessment return with SA103 is needed.",
           "capital_gains": "Disposals: add the capital gains summary pages."},
}


def recommend_forms(profile: TaxProfile, pack: RulePack, comp: TaxComputation,
                    bank_totals: dict[str, Decimal] | None = None,
                    pending: tuple[str, ...] = ()) -> FormRecommendation:
    """``pending``: kinds of income found in bank/third-party data but not yet declared."""
    bank_totals = bank_totals or {}
    rec = _recommend(profile, pack, comp, bank_totals)
    for kind in pending:
        effect = PENDING_EFFECT.get(pack.engine, {}).get(kind)
        if effect:
            rec.caveats.append(effect)
    return rec


def _recommend(profile: TaxProfile, pack: RulePack, comp: TaxComputation,
               bank_totals: dict[str, Decimal]) -> FormRecommendation:
    if pack.engine == "india":
        return _india(profile, pack, comp, bank_totals)
    if pack.engine == "us":
        return _us(profile, pack, comp, bank_totals)
    if pack.engine == "uk":
        return _uk(profile, pack, comp, bank_totals)
    return FormRecommendation("annual return", f"{pack.country} individual income tax return",
                              ["Generic engine: check the local filing requirements."])
