"""Forms, deadlines, advance tax interest, compliance flags and the planner."""

from __future__ import annotations

import datetime as dt
import unittest
from decimal import Decimal

from personal_finance_agent.models import Direction, Transaction
from personal_finance_agent.tax.advance import advance_tax_plan
from personal_finance_agent.tax.compare import best_computation
from personal_finance_agent.tax.compliance import compliance_flags, deadline_status
from personal_finance_agent.tax.derive import derive_from_bank
from personal_finance_agent.tax.engines import compute
from personal_finance_agent.tax.forms import recommend_forms
from personal_finance_agent.tax.planner import plan_tax
from personal_finance_agent.tax.profile import profile_from_dict
from personal_finance_agent.tax.rules import get_pack

D = Decimal
IN = get_pack("IN", "2025-26")
TODAY = dt.date(2026, 12, 28)


def profile(**raw):
    raw.setdefault("jurisdiction", "IN")
    return profile_from_dict(raw)


def tx(tid, day, description, amount, direction=Direction.EXPENSE, currency="INR"):
    return Transaction(transaction_id=tid, date=day, amount=D(amount), direction=direction, currency=currency,
                       description=description)


class IndiaFormTests(unittest.TestCase):
    def form(self, p, **kwargs):
        comp, _ = best_computation(p, IN)
        return recommend_forms(p, IN, comp, **kwargs)

    def test_itr1_for_simple_salary(self):
        rec = self.form(profile(salary={"gross": 1500000}, interest_savings=5000))
        self.assertEqual(rec.form, "ITR-1")

    def test_itr2_for_capital_gains(self):
        rec = self.form(profile(salary={"gross": 1500000}, capital_gains=[{"kind": "stcg_111a", "gain": 50000}]))
        self.assertEqual(rec.form, "ITR-2")
        self.assertIn("capital gains", rec.ruled_out["ITR-1"])
        self.assertIn("Schedule CG", [s[0] for s in rec.schedules])

    def test_small_112a_gain_stays_in_itr1(self):
        rec = self.form(profile(salary={"gross": 900000}, capital_gains=[{"kind": "ltcg_112a", "gain": 100000}]))
        self.assertEqual(rec.form, "ITR-1")

    def test_itr4_for_presumptive_and_itr3_for_books(self):
        rec = self.form(profile(salary={"gross": 900000},
                                business={"gross_receipts": 1200000, "scheme": "44ADA"}))
        self.assertEqual(rec.form, "ITR-4")
        rec = self.form(profile(business={"gross_receipts": 1200000, "expenses": 300000}))
        self.assertEqual(rec.form, "ITR-3")
        rec = self.form(profile(business={"gross_receipts": 1200000, "scheme": "44ADA"},
                                capital_gains=[{"kind": "stcg_111a", "gain": 10000}]))
        self.assertEqual(rec.form, "ITR-3")
        self.assertIn("ITR-4", rec.ruled_out)

    def test_must_file_below_exemption_when_electricity_high(self):
        rec = self.form(profile(interest_savings=10000), bank_totals={"electricity": D(120000)})
        self.assertTrue(rec.must_file)
        self.assertTrue(any("Electricity" in r for r in rec.must_file_reasons))
        rec = self.form(profile(interest_savings=10000))
        self.assertFalse(rec.must_file)

    def test_pending_income_caveat(self):
        rec = self.form(profile(salary={"gross": 900000}), pending=("business", "capital_gains"))
        self.assertEqual(len(rec.caveats), 2)
        self.assertIn("ITR-4", rec.caveats[0])


class OtherFormTests(unittest.TestCase):
    def test_us_schedules(self):
        pack = get_pack("US", "2026")
        p = profile_from_dict({"jurisdiction": "US", "tax_year": "2026", "interest_savings": 2000,
                               "business": {"gross_receipts": 50000, "expenses": 10000}})
        rec = recommend_forms(p, pack, compute(p, pack))
        forms = [s[0] for s in rec.schedules]
        for expected in ("Schedule B", "Schedule C", "Schedule SE", "Schedule 1", "Schedule 2", "Form 8995"):
            self.assertIn(expected, forms)

    def test_uk_self_assessment_need(self):
        pack = get_pack("UK", "2026-27")
        paye = profile_from_dict({"jurisdiction": "UK", "salary": {"gross": 40000}})
        self.assertEqual(recommend_forms(paye, pack, compute(paye, pack)).form, "none")
        side = profile_from_dict({"jurisdiction": "UK", "salary": {"gross": 40000},
                                  "business": {"gross_receipts": 8000, "expenses": 1200}})
        rec = recommend_forms(side, pack, compute(side, pack))
        self.assertEqual(rec.form, "SA100")
        self.assertIn("SA103", [s[0] for s in rec.schedules])


class DeadlineTests(unittest.TestCase):
    def test_belated_return_due_in_three_days(self):
        statuses = {d.key: d for d in deadline_status(IN, TODAY)}
        self.assertEqual(statuses["itr_due"].status, "passed")
        self.assertEqual(statuses["belated"].status, "due_soon")
        self.assertEqual(statuses["belated"].days_left, 3)
        self.assertEqual(statuses["updated"].status, "upcoming")


class AdvanceTaxTests(unittest.TestCase):
    BASE = dict(other_income=3000000)  # new regime: tax 4,80,000 + cess 19,200 = 4,99,200

    def test_234c_with_safe_harbour_for_september(self):
        p = profile(**self.BASE, payments=[
            {"date": "2025-06-15", "amount": 50000}, {"date": "2025-09-15", "amount": 150000},
            {"date": "2025-12-15", "amount": 150000}, {"date": "2026-03-15", "amount": 149200}])
        comp = compute(p, IN, "new")
        self.assertEqual(comp.total_tax, D(499200))
        plan = advance_tax_plan(p, IN, comp, TODAY)
        # June: 74,880 due, 50,000 paid (< 12%) -> 24,800 x 1% x 3 = 744.
        # Sept: 2,00,000 paid >= 36% -> none. Dec: 24,400 x 3% = 732. March: paid in full.
        self.assertEqual([i.interest for i in plan.installments], [D(744), D(0), D(732), D(0)])
        self.assertEqual(plan.interest_234c, D(1476))
        self.assertEqual(plan.interest_234b, D(0))

    def test_234b_when_under_90_percent_paid(self):
        p = profile(**self.BASE, payments=[{"date": "2025-09-10", "amount": 200000}])
        plan = advance_tax_plan(p, IN, compute(p, IN, "new"), TODAY)
        # Shortfall 2,99,200 x 1% x 9 months (April-December 2026) = 26,928.
        self.assertEqual(plan.interest_234b, D(26928))
        # June 74,800 x 3% = 2,244; Sept none (>= 36%); Dec 1,74,400 x 3% = 5,232; March 2,99,200 x 1% = 2,992.
        self.assertEqual(plan.interest_234c, D(10468))

    def test_no_advance_tax_below_10000(self):
        p = profile(salary={"gross": 1300000, "tax_withheld": 20000})
        plan = advance_tax_plan(p, IN, compute(p, IN, "new"), TODAY)
        self.assertFalse(plan.applicable)

    def test_upcoming_installments_have_no_interest(self):
        p = profile(**self.BASE)
        plan = advance_tax_plan(p, IN, compute(p, IN, "new"), dt.date(2025, 10, 1))
        self.assertEqual(plan.next_due.due, dt.date(2025, 12, 15))
        self.assertEqual(plan.installments[2].interest, D(0))
        self.assertEqual(plan.interest_234b, D(0))

    def test_us_prior_year_safe_harbor(self):
        pack = get_pack("US", "2026")
        p = profile_from_dict({"jurisdiction": "US", "tax_year": "2026", "other_income": 100000,
                               "prior_year_tax": 8000, "prior_year_agi": 90000})
        comp = compute(p, pack)
        self.assertEqual(comp.total_tax, D(13170))
        plan = advance_tax_plan(p, pack, comp, dt.date(2026, 5, 1))
        self.assertEqual(plan.basis, D(8000))  # 100% of last year beats 90% of 13,170
        self.assertEqual([i.required for i in plan.installments], [D(2000), D(4000), D(6000), D(8000)])
        self.assertEqual(plan.installments[0].status, "short")

    def test_uk_payments_on_account(self):
        pack = get_pack("UK", "2026-27")
        p = profile_from_dict({"jurisdiction": "UK", "salary": {"gross": 30000, "tax_withheld": 3486},
                               "dividends": 20000})
        comp = compute(p, pack)
        self.assertEqual(comp.total_tax, D("6976.65"))
        plan = advance_tax_plan(p, pack, comp, TODAY)
        self.assertTrue(plan.applicable)
        self.assertEqual(plan.basis, D("2096.25"))


class FlagTests(unittest.TestCase):
    def flags(self, p, transactions, pack=IN):
        derivation = derive_from_bank(p, pack, transactions)
        comp, _ = best_computation(derivation.profile, pack)
        return {f.title: f for f in compliance_flags(derivation.profile, pack, comp, derivation, TODAY)}

    def test_india_high_value_flags(self):
        day = dt.date(2025, 10, 1)
        transactions = [
            tx("c1", day, "Cash deposit CDM", "600000", Direction.INCOME),
            tx("c2", day, "Cash deposit CDM", "600000", Direction.INCOME),
            tx("r1", day, "Wise outward remittance", "1500000", Direction.TRANSFER),
            tx("h1", day, "Rent to landlord", "60000"),
            tx("v1", day, "WazirX deposit", "50000", Direction.TRANSFER),
            tx("u1", day, "Upwork payout client", "90000", Direction.INCOME),
        ]
        flags = self.flags(profile(salary={"gross": 2000000}), transactions)
        self.assertEqual(flags["Cash deposits of Rs 10 lakh or more in the year"].severity, "high")
        lrs = flags["Foreign remittances above Rs 10 lakh (LRS)"]
        self.assertIn("100000", lrs.detail)  # 20% of the 5 lakh above the threshold
        self.assertIn("Rent above Rs 50,000 a month: you must deduct TDS", flags)
        self.assertIn("Crypto (virtual digital asset) transactions", flags)
        critical = [f for f in flags.values() if f.severity == "critical"]
        self.assertEqual(len(critical), 1)
        self.assertEqual(critical[0].transaction_ids, ("u1",))

    def test_us_structuring_pattern(self):
        pack = get_pack("US", "2025")
        transactions = [tx("d1", dt.date(2025, 3, 1), "Cash deposit", "9500", Direction.INCOME, "USD"),
                        tx("d2", dt.date(2025, 3, 4), "Cash deposit", "9000", Direction.INCOME, "USD")]
        flags = self.flags(profile_from_dict({"jurisdiction": "US", "tax_year": "2025"}), transactions, pack)
        self.assertEqual(flags["Repeated cash deposits just under $10,000"].severity, "high")


class PlannerTests(unittest.TestCase):
    def test_80c_saving_is_exact_and_missed_after_year_end(self):
        p = profile(regime="old", salary={"gross": 1500000}, deductions={"80C": 50000})
        plan = plan_tax(p, IN, today=dt.date(2026, 1, 10))
        top_up = next(s for s in plan.suggestions if s.key == "invest_80C")
        # 1,00,000 more at 30% + 4% cess = 31,200.
        self.assertEqual(top_up.amount, D(100000))
        self.assertEqual(top_up.saving, D(31200))
        self.assertEqual(top_up.return_pct, D("31.2"))
        later = plan_tax(p, IN, today=TODAY)
        self.assertNotIn("invest_80C", [s.key for s in later.suggestions])
        self.assertIn("invest_80C", [s.key for s in later.missed])

    def test_no_80c_suggestion_when_new_regime_wins(self):
        p = profile(salary={"gross": 1000000})
        plan = plan_tax(p, IN, today=dt.date(2026, 1, 10))
        self.assertNotIn("invest_80C", [s.key for s in plan.suggestions])

    def test_uk_pension_restores_allowance(self):
        pack = get_pack("UK", "2026-27")
        p = profile_from_dict({"jurisdiction": "UK", "salary": {"gross": 110000}})
        plan = plan_tax(p, pack, today=dt.date(2026, 6, 1))
        suggestion = plan.suggestions[0]
        self.assertEqual(suggestion.key, "pension_taper")
        self.assertEqual(suggestion.amount, D(8000))  # 10,000 gross
        # 10,000 gross: 40% on the band shift (2,000 via extension... ) and 5,000 of allowance restored.
        # Saving = 20% of 10,000 extension at 40-20 + 5,000 allowance at 40% = 2,000 + 2,000 = 4,000.
        self.assertEqual(suggestion.saving, D(4000))

    def test_us_ira_until_filing_deadline(self):
        pack = get_pack("US", "2025")
        p = profile_from_dict({"jurisdiction": "US", "tax_year": "2025", "salary": {"gross": 90000}})
        plan = plan_tax(p, pack, today=dt.date(2026, 3, 1))
        ira = next(s for s in plan.suggestions if s.key == "ira")
        self.assertEqual(ira.deadline, dt.date(2026, 4, 15))
        self.assertEqual(ira.saving, D(1540))  # 7,000 at 22%


if __name__ == "__main__":
    unittest.main()
