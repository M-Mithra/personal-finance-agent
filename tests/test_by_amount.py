"""Single payments above or below an amount. All data is made up."""

from __future__ import annotations

import unittest

from personal_finance_agent.by_amount import answer_by_amount
from personal_finance_agent.cli import answer
from personal_finance_agent.llm import FakeLLMClient

from tests.support import tx


def rows() -> list:
    shops = [tx(f"S{n}", n, f"{n}00.00", month=3, merchant=f"Shop {n}", currency="INR") for n in range(1, 13)]
    return shops + [tx("T1", 20, "17000.00", "transfer", month=3, merchant="Asha Test", currency="INR"),
                    tx("I1", 21, "42000.00", "income", month=3, merchant="Test Co", currency="INR"),
                    tx("F1", 2, "5500.00", month=2, merchant="Shop 1", currency="INR")]


class TestByAmount(unittest.TestCase):
    def ask(self, question: str) -> str:
        state = answer(question, rows(), FakeLLMClient([]))  # a model call would fail
        self.assertEqual(state.response_status.value, "verified", state.response)
        return state.response

    def test_none_says_so_and_mentions_the_transfer(self) -> None:
        text = self.ask("Did I make any single payment bigger than 5000 in March 2025?")
        self.assertIn("no payment bigger than INR 5000.00 in 2025-03. The largest was INR 1200.00 at Shop 12", text)
        self.assertIn("Not counted: INR 17000.00 (Asha Test, 20 March 2025)", text)
        self.assertNotIn("42000", text)

    def test_lists_and_adds_up_the_matches(self) -> None:
        text = self.ask("Show expenses above Rs. 1,000 in March")
        self.assertIn("2 payments are above INR 1000.00 in 2025-03, INR 2300.00 in total:", text)
        self.assertIn("1. INR 1200.00 at Shop 12, 12 March 2025", text)

    def test_limits_scales_and_directions(self) -> None:
        self.assertIn("3 payments are at least", self.ask("payments of at least 1k in march"))
        self.assertIn("1 payment is under INR 200.00", self.ask("any payments under 200 in march"))
        self.assertIn("2 payments are at most", self.ask("list transactions at most 200 in march"))

    def test_no_month_means_all_the_data(self) -> None:
        self.assertIn("1 payment is over INR 5000.00 in all your data", self.ask("Any payments over 5000?"))

    def test_long_lists_are_cut_and_say_so(self) -> None:
        text = self.ask("payments over 50 in march")
        self.assertIn("12 payments are", text)
        self.assertIn("These are the 10 largest of them.", text)

    def test_month_without_data(self) -> None:
        self.assertIn("No spending is recorded for 2025-06", self.ask("any payment over 100 in June 2025"))

    def test_other_questions_are_left_alone(self) -> None:
        for question in ("Did I spend more than 5000 in March?", "Did my expenses go over 5000 in March?",
                         "Should I make payments over 5000?", "Did I make more than 5 payments in March?",
                         "Payments over 500 at Shop 3 in March", "What was my largest expense in March?"):
            with self.subTest(question):
                self.assertIsNone(answer_by_amount(question, rows()))


if __name__ == "__main__":
    unittest.main()
