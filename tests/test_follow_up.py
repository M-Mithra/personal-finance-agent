"""Follow-up questions and unprompted notices. All data is made up."""

from __future__ import annotations

import json
import unittest

from personal_finance_agent.cli import answer
from personal_finance_agent.follow_up import complete_question
from personal_finance_agent.notices import find_notices
from personal_finance_agent.web.browser import BrowserApp

from tests.support import tx


def rows() -> list:
    return [tx("A1", 3, "120.00", month=3, merchant="Corner Shop", category="Groceries"),
            tx("A2", 9, "45.00", month=3, merchant="Noodle Bar", category="Dining"),
            tx("B1", 4, "150.00", month=4, merchant="Corner Shop", category="Groceries"),
            tx("B2", 8, "30.00", month=4, merchant="Noodle Bar", category="Dining"),
            tx("I1", 1, "900.00", "income", month=4, merchant="Acme Labs", category="Salary"),
            tx("I0", 1, "900.00", "income", month=3, merchant="Acme Labs", category="Salary")]


class TestFollowUps(unittest.TestCase):
    TOTAL = "How much did I spend in April 2025?"

    def full(self, question: str, previous: str | None = TOTAL) -> str | None:
        return complete_question(question, previous, rows())

    def test_another_month(self) -> None:
        for question in ("and March?", "What about mar?", "the month before", "ok and for March 2025?"):
            with self.subTest(question):
                self.assertEqual(self.full(question), "How much did I spend in March 2025?")
        self.assertEqual(self.full("April", "How much did I spend last month?"), self.TOTAL)
        self.assertEqual(self.full("and March?", "How much money came in during April?"),
                         "How much money came in during March 2025?")

    def test_a_bare_month_is_the_nearest_one_in_the_data(self) -> None:
        data = rows() + [tx("Z1", 5, "10.00", month=12, year=2024), tx("Z2", 5, "10.00", month=12, year=2025)]
        self.assertEqual(complete_question("and December?", "How much did I spend in January 2025?", data),
                         "How much did I spend in December 2024?")

    def test_why_and_comparisons(self) -> None:
        why = "Why did my April 2025 spending change?"
        self.assertEqual([self.full("why?"), self.full("But why?"), self.full("why?", "Compare March and April")], [why] * 3)
        for question in ("compare with March", "vs last month"):
            self.assertEqual(self.full(question), "Compare March 2025 and April 2025")

    def test_another_view_of_the_same_month(self) -> None:
        self.assertEqual(self.full("on what?"), "Break down my April 2025 spending by category")
        self.assertEqual(self.full("where?"), "Where did I spend the most in April 2025?")
        self.assertEqual(self.full("the biggest ones?"), "What were my biggest expenses in April 2025?")
        self.assertEqual(self.full("and income?"), "How much money came in during April 2025?")
        self.assertEqual(self.full("who from?", "How much money came in during April?"), "Who paid me in April 2025?")

    def test_a_shop_category_or_payer(self) -> None:
        self.assertEqual(self.full("and at Noodle Bar?"), "How much did I spend at Noodle Bar in April 2025?")
        self.assertEqual(self.full("on groceries in March?"), "How much did I spend on groceries in March 2025?")
        self.assertEqual(self.full("from Acme?", "Who paid me in April?"), "How much did I receive from Acme Labs in April 2025?")

    def test_a_full_question_borrows_only_the_month(self) -> None:
        self.assertEqual(self.full("What were my biggest expenses?"), "What were my biggest expenses in April 2025?")
        for question in ("How much did I spend in March?", "Was I charged twice?", "How much did I spend last week?",
                         "How much came in in total?", "How much tax do I owe?"):
            with self.subTest(question):
                self.assertIsNone(self.full(question))

    def test_unclear_follow_ups_are_not_guessed(self) -> None:
        groceries = "How much did I spend on groceries in April?"
        for question, previous in (("why?", groceries), ("where?", groceries), ("and Zorro?", self.TOTAL),
                                   ("thanks", self.TOTAL), ("and May?", "Compare March and April"), ("and March?", None)):
            with self.subTest(question):
                self.assertIsNone(self.full(question, previous))

    def test_completed_questions_can_be_answered(self) -> None:
        for question in ("and March?", "why?", "on what?", "where?", "the biggest?", "and income?", "at Corner Shop?",
                         "on dining?", "compare with March"):
            with self.subTest(question):
                self.assertEqual(answer(self.full(question), rows()).response_status.value, "verified")

    def test_the_page_is_told_how_a_follow_up_was_read(self) -> None:
        def ask(**body):
            status, text = BrowserApp().handle("POST", "/api/ask", {}, json.dumps(body).encode())
            return status, json.loads(text)
        first = "How much did I spend in September 2025?"
        _, data = ask(question="and August?", previous=first)
        self.assertEqual(data["understood_as"], "How much did I spend in August 2025?")
        self.assertIn("3459.67", data["response"])
        self.assertIsNone(ask(question=first)[1]["understood_as"])
        self.assertIn("ask it in full", ask(question="and Zorro?", previous=first)[1]["response"])
        self.assertEqual(ask(question="why?", previous=["x"])[0], 400)


class TestNotices(unittest.TestCase):
    def kinds(self, data) -> list:
        return [n["kind"] for n in find_notices(data)]

    def test_nothing_to_say(self) -> None:
        self.assertEqual(find_notices([]), [])
        self.assertEqual(find_notices([tx("a", 3, "20.00"), tx("b", 9, "31.00", merchant="Other")]), [])

    def test_double_charge_and_unusual_payment(self) -> None:
        data = [tx(f"u{day}", day, amount, merchant="Cafe") for day, amount in
                ((1, "19.00"), (5, "20.00"), (9, "20.00"), (13, "22.00"), (20, "95.00"))]
        data += [tx("d1", 7, "61.00", merchant="Gym"), tx("d2", 8, "61.00", merchant="Gym")]
        found = {n["kind"]: n for n in find_notices(data)}
        self.assertIn("USD 61.00 was paid twice between 7 August 2025 and 8 August 2025", found["double_charge"]["detail"])
        self.assertIn("USD 95.00 on 20 August 2025. The usual amount is about USD 20.00.", found["unusual"]["detail"])

    def test_price_rise_change_and_overspending(self) -> None:
        data = []
        for month, fee, other in ((6, "10.00", "100.00"), (7, "10.00", "100.00"), (8, "14.00", "300.00")):
            data += [tx(f"p{month}", 2, fee, month=month, merchant="Stream"), tx(f"o{month}", 29, other, month=month, merchant="Fuel"),
                     tx(f"i{month}", 1, "250.00", "income", month=month, merchant="Acme")]
        found = {n["kind"]: n for n in find_notices(data)}
        self.assertIn("From USD 10.00 to USD 14.00 a month. That is USD 48.00 more a year.", found["price_rise"]["detail"])
        self.assertEqual(found["overspent"]["detail"], "The difference was USD 64.00.")
        self.assertIn("Fuel changed the most: USD 200.00 more", found["change"]["detail"])

    def test_bank_fees_and_the_limit(self) -> None:
        self.assertEqual(self.kinds([tx("f", 3, "5.00", merchant="Bank", description="SMS CHARGES QTR")]), ["bank_charges"])
        self.assertEqual(self.kinds([tx("f", 3, "5.00", description="Service at Garage")]), [])
        many = [tx(f"{n}{side}", n * 5, f"{n}0.00", merchant=f"Shop {n}") for n in range(1, 6) for side in "ab"]
        self.assertLessEqual(len(find_notices(many)), 5)

    def test_every_suggested_question_is_answered(self) -> None:
        from personal_finance_agent.cli import load_transactions
        for source in (None, "data/sample/tax_india_transactions.csv"):
            data = load_transactions(source).transactions
            self.assertTrue(find_notices(data))
            for notice in find_notices(data):
                if notice["question"]:
                    self.assertEqual(answer(notice["question"], data).response_status.value, "verified", notice)


if __name__ == "__main__":
    unittest.main()
