"""Bank-transaction tax tagging, profile derivation, and AIS/1099 reconciliation."""

from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from personal_finance_agent.cli import load_transactions
from personal_finance_agent.models import Direction, Transaction
from personal_finance_agent.tax.classify import classify_transactions, tag_transaction
from personal_finance_agent.tax.derive import derive_from_bank
from personal_finance_agent.tax.profile import load_profile, profile_from_dict
from personal_finance_agent.tax.reported import ReportedError, load_reported, reconcile_reported
from personal_finance_agent.tax.rules import get_pack

ROOT = Path(__file__).resolve().parents[1]
INDIA_CSV = ROOT / "data" / "sample" / "tax_india_transactions.csv"
D = Decimal


def tx(description, amount="100", direction=Direction.EXPENSE, category=None, day=dt.date(2025, 8, 1),
       currency="INR", tid="T1", merchant=None):
    return Transaction(transaction_id=tid, date=day, amount=D(amount), direction=direction, currency=currency,
                       description=description, merchant=merchant, category=category)


class TaggingTests(unittest.TestCase):
    def tag(self, *args, jurisdiction="IN", **kwargs):
        result = tag_transaction(tx(*args, **kwargs), jurisdiction)
        return None if result is None else (result.tag, result.confidence)

    def test_income_tags(self):
        self.assertEqual(self.tag("NEFT SAL CR ACME", direction=Direction.INCOME), ("salary", "high"))
        self.assertEqual(self.tag("SB INT CR quarterly", direction=Direction.INCOME), ("interest_savings", "high"))
        self.assertEqual(self.tag("FD interest credit", direction=Direction.INCOME), ("interest_other", "high"))
        self.assertEqual(self.tag("Dividend INFY final", direction=Direction.INCOME), ("dividend", "high"))
        self.assertEqual(self.tag("Upwork payout client invoice", direction=Direction.INCOME),
                         ("business_receipt", "high"))
        self.assertEqual(self.tag("CPC refund AY 2025-26", direction=Direction.INCOME), ("tax_refund", "high"))

    def test_deduction_and_payment_tags(self):
        self.assertEqual(self.tag("LIC premium policy 4471"), ("life_insurance", "high"))
        self.assertEqual(self.tag("Star Health premium"), ("health_insurance", "high"))
        self.assertEqual(self.tag("PPF deposit", direction=Direction.TRANSFER), ("ppf", "high"))
        self.assertEqual(self.tag("Challan 280 advance tax"), ("tax_payment", "high"))
        self.assertEqual(self.tag("IRS USATAXPYMT", jurisdiction="US"), ("tax_payment", "high"))
        self.assertEqual(self.tag("Monthly apartment rent"), ("rent_paid", "high"))
        self.assertEqual(self.tag("HDFC home loan EMI"), ("home_loan_emi", "high"))

    def test_direction_matters(self):
        # Rent *received* is income; interest *charged* on a loan is not interest income.
        self.assertEqual(self.tag("Rent from tenant", direction=Direction.INCOME), ("rent_received", "high"))
        self.assertIsNone(self.tag("Loan interest charged"))
        self.assertIsNone(self.tag("Credit card interest", direction=Direction.INCOME))

    def test_remittance_beats_tuition(self):
        self.assertEqual(self.tag("Wise outward remittance tuition", direction=Direction.TRANSFER),
                         ("foreign_remittance", "high"))

    def test_category_only_match_is_medium_and_gym_is_not_medical(self):
        self.assertEqual(self.tag("Weekly visit", category="Health"), ("medical", "medium"))
        self.assertIsNone(self.tag("Gym membership", category="Health"))

    def test_jurisdiction_specific_rules(self):
        self.assertEqual(self.tag("HSA contribution", jurisdiction="US"), ("hsa", "high"))
        self.assertNotEqual(self.tag("HSA contribution", jurisdiction="IN"), ("hsa", "high"))

    def test_classification_totals(self):
        result = classify_transactions([tx("LIC premium", "25000", tid="a"), tx("LIC premium", "5000", tid="b"),
                                        tx("Groceries", tid="c")], "IN")
        self.assertEqual(result.totals()["life_insurance"], D(30000))
        self.assertEqual(result.untagged_count, 1)


class DerivationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.transactions = load_transactions(INDIA_CSV).transactions
        cls.profile = load_profile(ROOT / "examples" / "tax" / "india_profile.json")
        cls.pack = get_pack("IN", "2025-26")
        cls.derived = derive_from_bank(cls.profile, cls.pack, cls.transactions)

    def applied(self, field):
        return next(a for a in self.derived.applied if a.field == field)

    def test_income_filled_from_bank_with_evidence(self):
        profile = self.derived.profile
        self.assertEqual(profile.interest_savings, D("9750.00"))
        self.assertEqual(profile.interest_other, D("18000.00"))
        self.assertEqual(profile.dividends, D("4200.00"))
        evidence = profile.source("interest_savings")
        self.assertEqual(evidence.source, "bank")
        self.assertEqual(len(evidence.transaction_ids), 4)

    def test_deductions_summed_and_profile_figures_win(self):
        profile = self.derived.profile
        # 25,000 LIC + 75,000 PPF + 60,000 ELSS + 48,000 school fees (cap applied later by the engine).
        self.assertEqual(profile.deductions["80C"], D("208000.00"))
        self.assertEqual(profile.deductions["80CCD1B"], D("50000.00"))
        self.assertEqual(profile.deductions["80G"], D("5000.00"))  # 50% of 10,000
        self.assertEqual(profile.deductions["80D_parents"], D(30000))  # stated in the profile, untouched
        self.assertEqual(profile.rent_paid, D("360000.00"))

    def test_tax_payments_dated(self):
        payments = self.derived.profile.payments
        self.assertEqual([p.date for p in payments], [dt.date(2025, 12, 12), dt.date(2026, 3, 14)])
        self.assertEqual(sum(p.amount for p in payments), D(35000))
        self.assertEqual(payments[0].evidence.source, "bank")

    def test_out_of_period_transaction_excluded(self):
        self.assertEqual(self.derived.out_of_period, 1)
        self.assertTrue(any("outside" in n for n in self.derived.notes))

    def test_candidates_cover_what_the_bank_cannot_settle(self):
        kinds = {(c.kind, c.title.split(":")[0]) for c in self.derived.candidates}
        titles = " | ".join(c.title for c in self.derived.candidates)
        self.assertIn("Home-loan EMI", titles)
        self.assertIn("landlord's PAN", titles)
        self.assertIn(("undeclared_income", "Receipts that look like business or freelance income"), kinds)

    def test_stated_profile_value_not_overwritten(self):
        profile = self.profile.with_updates(interest_savings=D(5000))
        derived = derive_from_bank(profile, self.pack, self.transactions)
        self.assertEqual(derived.profile.interest_savings, D(5000))
        self.assertTrue(any("exceeds the profile" in c.title for c in derived.candidates))

    def test_other_currency_ignored(self):
        foreign = [tx("SB INT CR", "100", Direction.INCOME, currency="USD", day=dt.date(2025, 9, 30))]
        derived = derive_from_bank(self.profile, self.pack, foreign)
        self.assertEqual(derived.other_currency, 1)
        self.assertIsNone(derived.profile.interest_savings)

    def test_salary_without_gross_requests_form_16(self):
        profile = profile_from_dict({"jurisdiction": "IN"})
        derived = derive_from_bank(profile, self.pack, self.transactions)
        self.assertTrue(any("no gross salary" in c.title for c in derived.candidates))


class ReportedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        transactions = load_transactions(INDIA_CSV).transactions
        profile = load_profile(ROOT / "examples" / "tax" / "india_profile.json")
        cls.profile = derive_from_bank(profile, get_pack("IN", "2025-26"), transactions).profile
        cls.items = load_reported(ROOT / "examples" / "tax" / "india_ais.csv")
        cls.result = reconcile_reported(cls.profile, cls.items)

    def row(self, item):
        return next(r for r in self.result.rows if r.item.startswith(item))

    def test_matches_and_mismatches(self):
        self.assertEqual(self.row("Salary").status, "match")
        interest = self.row("Interest")
        self.assertEqual(interest.status, "under_declared")
        self.assertEqual(interest.difference, D("6000.00"))  # FD interest accrued 24,000 vs 18,000 credited
        self.assertEqual(self.row("Business").status, "under_declared")
        self.assertEqual(self.row("Sale of shares").status, "under_declared")
        self.assertEqual(len(self.result.issues), 3)

    def test_tds_on_other_income_claimed_as_credit(self):
        # 2,400 TDS on FD interest is claimed. The 13,500 deducted u/s 194J is held back
        # because the freelance income isn't declared yet: the CPC would disallow it.
        self.assertEqual(self.result.credits_applied, D(2400))
        tds = [p for p in self.result.profile.payments if p.kind == "tds"]
        self.assertEqual(sum(p.amount for p in tds), D(2400))
        self.assertEqual(tds[0].evidence.source, "reported")
        self.assertTrue(any("13500" in n and "not claimed" in n for n in self.result.notes))

    def test_tds_claimed_once_income_declared(self):
        from personal_finance_agent.tax.profile import Business
        declared = self.profile.with_updates(business=Business(gross_receipts=D(135000), scheme="44ADA"))
        result = reconcile_reported(declared, self.items)
        self.assertEqual(result.credits_applied, D(15900))

    def test_salary_tds_mismatch_directions(self):
        profile = self.profile.with_updates(salary=self.profile.salary.__class__(gross=D(1800000),
                                                                                tax_withheld=D(100000)))
        rows = {r.item: r for r in reconcile_reported(profile, self.items).rows}
        self.assertEqual(rows["Tax withheld on salary"].status, "unclaimed_credit")
        profile = self.profile.with_updates(salary=self.profile.salary.__class__(gross=D(1800000),
                                                                                tax_withheld=D(200000)))
        rows = {r.item: r for r in reconcile_reported(profile, self.items).rows}
        self.assertEqual(rows["Tax withheld on salary"].status, "excess_credit")

    def test_bad_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "r.csv")
            path.write_text("foo,bar\n1,2\n")
            with self.assertRaisesRegex(ReportedError, "category,amount"):
                load_reported(path)
            path.write_text("category,amount\nlottery,5\n")
            with self.assertRaisesRegex(ReportedError, "unknown category"):
                load_reported(path)
            path.write_text("category,amount\ninterest,-5\n")
            with self.assertRaisesRegex(ReportedError, "negative"):
                load_reported(path)


class SampleDataTests(unittest.TestCase):
    def test_generator_is_deterministic(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("make_tax_samples", ROOT / "scripts" / "make_tax_samples.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        import csv
        with INDIA_CSV.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        generated = module.india_rows()
        self.assertEqual(len(committed), len(generated))
        self.assertEqual(committed[5], {k: str(v) for k, v in generated[5].items()})


if __name__ == "__main__":
    unittest.main()
