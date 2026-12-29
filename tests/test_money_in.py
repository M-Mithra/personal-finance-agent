"""Questions about money that came in, and the month view without spending. All data is made up."""

from __future__ import annotations

import unittest

from personal_finance_agent.cli import answer
from personal_finance_agent.llm import FakeLLMClient
from personal_finance_agent.money_in import answer_money_in
from personal_finance_agent.web.overview import month_overview

from tests.support import tx


def rows() -> list:
    def row(name: str, day: int, amount: str, direction: str, month: int, who: str, text: str = "Transfer"):
        return tx(name, day, amount, direction, month=month, merchant=who, currency="INR", description=text)
    return [row("S1", 1, "4.00", "expense", 1, "Shop"),
            row("I1", 2, "41000.00", "income", 2, "Test Co", "Salary February"),
            row("I2", 1, "41000.00", "income", 3, "Test Co", "Salary March"),
            row("I3", 9, "730.00", "income", 3, "Asha Test"), row("I4", 12, "270.50", "income", 3, "ASHA TEST"),
            row("R1", 13, "99.00", "refund", 3, "Shop"), row("T1", 14, "5000.00", "transfer", 3, "Own Savings"),
            row("S2", 15, "640.00", "expense", 3, "Shop")]


class TestMoneyIn(unittest.TestCase):
    def ask(self, question: str, status: str = "verified") -> str:
        state = answer(question, rows(), FakeLLMClient([]))  # a model call would fail
        self.assertEqual((state.termination_reason, state.response_status.value), ("money_in", status), question)
        return state.response

    def test_totals_leave_out_refunds_and_own_transfers(self) -> None:
        for question in ("How much money came in during March 2025?", "how much money did i get in march",
                         "What credits did I get in Mar?"):
            text = self.ask(question)
            self.assertIn("INR 42000.50 came in during 2025-03, in 3 payments. The most came from Test Co", text)
            self.assertIn("Not counted: INR 99.00 in refunds.", text)
        self.assertIn("INR 83000.50 came in across all your data", self.ask("How much came in?"))

    def test_who_paid_groups_the_same_name(self) -> None:
        for question in ("Who paid me in March?", "Where did my money come from in March?"):
            text = self.ask(question)
            self.assertIn("1. INR 41000.00 from Test Co, 1 payment\n", text)
            self.assertIn("2. INR 1000.50 from Asha Test, 2 payments", text)

    def test_biggest(self) -> None:
        self.assertIn("during 2025-03 was INR 41000.00 from Test Co, 1 March 2025",
                      self.ask("What was my biggest deposit in March?"))

    def test_one_payer_or_kind_is_never_answered_with_the_total(self) -> None:
        for question in ("How much did Asha send me in March?", "How much did I receive from Asha Test in March?",
                         "Did Asha Test pay me in March?"):
            self.assertIn("INR 1000.50 came in from Asha", self.ask(question))
        self.assertEqual("No money from Ravi is recorded as coming in during 2025-03.",
                         self.ask("How much did I receive from Ravi in March?"))
        self.assertIn("INR 41000.00 came in as salary", self.ask("What was my salary in March?"))
        self.assertEqual("No money marked as interest came in during 2025-03.",
                         self.ask("How much interest did I earn in March?"))
        self.assertIn("one payer at a time", self.ask("How much did I receive from Asha and Ravi in March?", "ambiguous"))

    def test_several_months(self) -> None:
        text = self.ask("How much did I receive from January to March?")
        self.assertIn("No money is recorded as coming in during 2025-01.", text)
        self.assertTrue(text.endswith("Together: INR 83000.50."), text)

    def test_an_unclear_time_is_asked_about_and_a_month_without_data_is_not_zero(self) -> None:
        for question in ("How much did I receive last month?", "How much came in in 2024?", "How much came in this month?"):
            self.assertIn("Which month do you mean? Your data covers 2025-01 to 2025-03.", self.ask(question, "ambiguous"))
        self.assertIn("Your data has nothing for 2025-07", self.ask("How much came in during July?"))

    def test_other_questions_are_left_alone(self) -> None:
        for question in ("How much did I spend in March?", "Is my income enough to invest?", "Did I get a refund in March?",
                         "How much did I pay Asha?", "How much more did I receive in March than February?",
                         "How much did I receive on 9th March?", "What is my credit card limit?"):
            with self.subTest(question):
                self.assertIsNone(answer_money_in(question, rows()))

    def test_a_received_amount_is_not_answered_from_spending(self) -> None:
        self.assertNotIn("Shop", answer("Did I receive any payment over 5000 in March?", rows()).response)

    def test_month_view_without_spending(self) -> None:
        data = month_overview(rows(), "2025-02")
        self.assertEqual((data["summary"]["count"], data["income"]), (0, "41000.00"))
        self.assertEqual(data["received"]["payers"], [{"name": "Test Co", "total": "41000.00", "count": 1}])
        march = month_overview(rows(), "2025-03")["received"]
        self.assertEqual([p["total"] for p in march["payers"]], ["41000.00", "1000.50"])
        self.assertEqual([p["amount"] for p in march["largest"]], ["41000.00", "730.00", "270.50"])


if __name__ == "__main__":
    unittest.main()
