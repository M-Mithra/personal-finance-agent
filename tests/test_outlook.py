"""What to expect next. All data is made up."""

from __future__ import annotations

import datetime as dt
import unittest
from decimal import Decimal

from personal_finance_agent.cli import answer
from personal_finance_agent.models import Direction
from personal_finance_agent.outlook import build_outlook, outlook_to_dict, outlook_topic
from tests.support import tx


def bill(name: str, day: int, amount: str, months=(6, 7, 8), **kw):
    return [tx(f"{name}{m}", day, amount, month=m, merchant=name, **kw) for m in months]


def everyday(last: int, month: int = 8):
    return [tx(f"e{d}", d, "10.00", month=month, merchant=f"Shop {d}") for d in range(1, last + 1)]


class TestOutlook(unittest.TestCase):
    def test_next_bills_and_income(self) -> None:
        rows = bill("Rent", 31, "900.00", months=(7, 8)) + bill("Gym", 12, "30.00") \
            + bill("Test Employer", 28, "2000.00", direction="income")
        found = build_outlook(rows)
        self.assertEqual([(e.payee, e.date, e.confirmed) for e in found.bills],
                         [("Gym", dt.date(2025, 9, 12), True), ("Rent", dt.date(2025, 9, 30), False)])
        self.assertEqual([(e.payee, e.date) for e in found.income], [("Test Employer", dt.date(2025, 9, 28))])

    def test_december_goes_to_january(self) -> None:
        self.assertEqual(build_outlook(bill("Gym", 12, "30.00", months=(10, 11, 12))).bills[0].date, dt.date(2026, 1, 12))

    def test_a_missed_payment_is_said(self) -> None:
        rows = bill("Gym", 3, "30.00", months=(5, 6, 7)) + everyday(12)
        self.assertTrue(build_outlook(rows).bills[0].late)
        self.assertIn("but not in your data", answer("What bills are coming up?", rows).response)

    def test_estimate_adds_up(self) -> None:
        rows = everyday(15) + bill("Rent", 20, "900.00", months=(5, 6, 7)) + [tx("sofa", 9, "700.00", merchant="Sofas")]
        e = build_outlook(rows).estimate
        self.assertEqual((e.spent, e.regular, e.everyday, e.one_offs), tuple(map(Decimal, ("850", "900", "160", "700"))))
        self.assertEqual(e.total, Decimal("1910"))
        said = answer("How much will I spend this month?", rows).response
        self.assertIn("estimate", said)
        self.assertIn("USD 1910.00 by 31 August 2025", said)

    def test_no_estimate_without_enough_to_go_on(self) -> None:
        for rows in (everyday(8), everyday(31), [tx("a", 15, "9.00")], everyday(20)[8:]):
            self.assertIsNone(build_outlook(rows).estimate)
        self.assertIn("can't estimate", answer("How much will I spend this month?", everyday(8)).response)

    def test_next_month_is_not_estimated(self) -> None:
        self.assertIn("only estimate the month", answer("How much will I spend next month?", everyday(15)).response)
        self.assertIn("only estimate the month", answer("Forecast my spending for October", everyday(15)).response)

    def test_nothing_regular(self) -> None:
        self.assertIsNone(outlook_to_dict(build_outlook(everyday(4))))
        self.assertIn("can't see any monthly income", answer("When is my next salary?", everyday(4)).response)

    def test_transfers_are_not_bills(self) -> None:
        self.assertEqual(build_outlook(bill("Me", 5, "50.00", direction=Direction.TRANSFER)).bills, ())

    def test_which_questions(self) -> None:
        for question, topic in (("What bills are coming up?", "bills"), ("upcoming payments", "bills"), ("What's due next month?", "bills"),
                                ("When will I get paid?", "income"), ("when is my next salary", "income"),
                                ("Estimate my spending this month", "estimate"), ("how much will i spend by the end of the month", "estimate"),
                                ("How much did I spend in August?", None), ("Predict the stock market next month", None),
                                ("What if I spend less next month?", None), ("Should I pay my next bill?", None),
                                ("What were my payments last month?", None), ("What are my regular payments?", None),
                                ("Who paid me in August?", None), ("How much will I save?", None)):
            with self.subTest(question):
                self.assertEqual(outlook_topic(question), topic)


if __name__ == "__main__":
    unittest.main()
