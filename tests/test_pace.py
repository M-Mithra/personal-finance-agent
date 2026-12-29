"""Averages and dates. All data is made up; the expected figures are worked out by hand."""

from __future__ import annotations

import unittest

from personal_finance_agent.cli import answer
from personal_finance_agent.follow_up import complete_question
from personal_finance_agent.pace import answer_pace
from tests.support import tx

ROWS = [
    tx("a", 1, "100.00", merchant="Rentals", category="Housing", description="Flat rent"),
    tx("b", 10, "20.00", merchant="FreshMart", category="Groceries"),
    tx("c", 20, "35.00", merchant="FreshMart", category="Groceries"),
    tx("d", 31, "31.00", merchant="Cafe", category="Dining"),
    tx("e", 1, "100.00", month=9, merchant="Rentals", category="Housing", description="Flat rent"),
    tx("f", 30, "50.00", month=9, merchant="FreshMart", category="Groceries"),
    tx("g", 5, "999.00", "transfer", merchant="Savings"),
    tx("h", 6, "888.00", "income", merchant="Employer"),
]


def said(question: str, rows=ROWS) -> str:
    return answer(question, rows).response


class TestAverages(unittest.TestCase):
    def test_day_week_payment_and_month(self) -> None:
        self.assertIn("USD 6.00 a day, counting 31 days, or USD 46.50 a payment, over 4 payments", said("average spend in August"))
        self.assertIn("USD 42.00 a week", said("average weekly spending in August"))
        self.assertIn("USD 5.00 a day", said("How much did I spend per day in September?"))
        self.assertIn("USD 168.00 a month. That is USD 336.00 over 2 whole months", said("What is my average monthly spending?"))
        self.assertIn("USD 52.50 a month on Groceries", said("how much do i spend a month on groceries"))
        self.assertIn("USD 27.50 a payment", said("average grocery bill in August"))

    def test_unfinished_months_do_not_lower_the_monthly_average(self) -> None:
        rows = [*ROWS, tx("z", 3, "9.00", month=10)]
        self.assertIn("over 2 whole months", said("average monthly spending", rows))

    def test_only_the_days_with_data_are_counted(self) -> None:
        self.assertIn("counting 10 days", said("average spend per day in August", ROWS[:2]))
        self.assertIn("at least two whole months", said("average monthly spending", ROWS[:4]))


class TestDates(unittest.TestCase):
    def test_the_day_or_month_with_most(self) -> None:
        self.assertIn("on 1 August 2025: USD 100.00", said("When did I spend the most in August?"))
        self.assertIn("1 August 2025 and 1 September 2025: USD 100.00 each time", said("what was my most expensive day"))
        self.assertIn("in 2025-08: USD 186.00", said("Which month did I spend the most?"))
        self.assertIn("on 20 August 2025: USD 35.00", said("which day did i spend the most on groceries in august"))

    def test_an_unfinished_month_is_pointed_out(self) -> None:
        self.assertIn("not complete", said("Which month did I spend the most?", [*ROWS, tx("z", 3, "9.00", month=10)]))

    def test_one_shop_or_payment(self) -> None:
        self.assertIn("USD 50.00, 30 September 2025", said("when did i last go to freshmart"))
        self.assertIn('2 payments with "rent"', said("when did I pay rent"))


class TestLimits(unittest.TestCase):
    def test_unknown_words_get_a_question_not_a_total(self) -> None:
        for question in ("average spend at Costa in August", "when did my wife spend the most in August", "average spend last month",
                         "when did I spend in August", "average at FreshMart and on dining in August", "average spend on 5 August"):
            with self.subTest(question):
                state = answer(question, ROWS)
                self.assertEqual(state.response_status.value, "ambiguous")
                self.assertNotIn("USD", state.response)

    def test_a_full_question_does_not_take_the_month_before_it(self) -> None:
        self.assertIsNone(complete_question("when did I pay rent", "average spend in August", ROWS))
        self.assertEqual(complete_question("and September?", "average spend in August", ROWS), "average spend in September 2025")

    def test_other_questions_are_left_alone(self) -> None:
        for question in ("How much did I spend in August?", "Compare August and September", "When did Employer pay me?", "average income",
                         "When is my next salary?", "What were my biggest expenses in August?", "Show my spending for each month",
                         "Did I spend more than average in August?", "Where did I spend the most in August?"):
            with self.subTest(question):
                self.assertIsNone(answer_pace(question, ROWS))


if __name__ == "__main__":
    unittest.main()
