"""Replies must answer the whole question, or say what they leave out.

Covers the four problems found when the 28 evaluation replies were read by
hand: "why" answered with only "how much", parts dropped without saying so,
months without data treated as zero, and invalid numbers ignored. Expected
amounts are written out from the sample data, not computed by the code under
test.
"""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.runner import validate_argument_constraints
from personal_finance_agent.data import load_csv
from personal_finance_agent.llm.fake import FakeLLMClient
from personal_finance_agent.models import Direction, Transaction
from personal_finance_agent.normalization import normalize_records
from personal_finance_agent.runtime.agent import run
from personal_finance_agent.runtime.llm_loop import _collect_verified_figures, run_llm_loop
from personal_finance_agent.runtime.response import generate_response
from personal_finance_agent.runtime.state import Action, AgentState, Intent, ResponseStatus
from personal_finance_agent.runtime.understanding import understand
from personal_finance_agent.synthetic import SYNTHETIC_CSV_PATH
from personal_finance_agent.validation import validate_records


def _expense(number: int, day: date, amount: str, merchant=None, category=None) -> Transaction:
    return Transaction(
        transaction_id=f"X{number}", date=day, amount=Decimal(amount),
        direction=Direction.EXPENSE, currency="USD", description="purchase",
        merchant=merchant, category=category,
    )


class _SampleData(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        loaded = load_csv(SYNTHETIC_CSV_PATH)
        cls.transactions = tuple(
            normalize_records(validate_records(loaded.raw_records).accepted)
        )

    def ask(self, request: str) -> str:
        return self.state(request).response

    def state(self, request: str) -> AgentState:
        return run(request, self.transactions)


class TestWhyIsExplained(_SampleData):
    def test_decrease_names_what_moved_and_what_offset_it(self) -> None:
        reply = self.ask("Why did my spending change from August to September 2025?")
        self.assertIn("decreased by USD 297.47", reply)
        self.assertIn("Travel down USD 807.40", reply)
        self.assertIn("Partly offset by Shopping up USD 648.83", reply)
        self.assertIn("2 smaller changes", reply)  # the rest is acknowledged

    def test_increase_reports_changes_not_totals(self) -> None:
        rows = [
            _expense(1, date(2025, 8, 1), "100", "Rent Co", "Housing"),
            _expense(2, date(2025, 9, 1), "100", "Rent Co", "Housing"),
            _expense(3, date(2025, 9, 2), "40", "Cafe", "Dining"),
        ]
        reply = run("Why did my spending increase in September?", rows).response
        self.assertIn("increased by USD 40.00", reply)
        self.assertIn("Dining up USD 40.00", reply)
        self.assertNotIn("Housing", reply)  # unchanged, so not a reason

    def test_comparison_that_asks_why_is_explained(self) -> None:
        state = self.state("Why did my September spending change compared with August?")
        self.assertIs(state.intent, Intent.PERIOD_COMPARISON)
        self.assertIn("Travel down USD 807.40", state.response)

    def test_why_a_total_names_its_largest_parts(self) -> None:
        reply = self.ask("Why was my August spending 3459.67 USD?")
        self.assertIn("Housing (USD 1450.00) and Travel (USD 807.40)", reply)
        self.assertIn("together 65% of the total", reply)

    def test_uncategorized_spending_is_part_of_the_change(self) -> None:
        rows = [
            _expense(1, date(2025, 8, 1), "10", "Cafe", "Dining"),
            _expense(2, date(2025, 9, 1), "10", "Cafe", "Dining"),
            _expense(3, date(2025, 9, 2), "25"),
        ]
        reply = run("Why did my spending increase in September?", rows).response
        self.assertIn("no category or merchant up USD 25.00", reply)


class TestNothingIsDroppedSilently(_SampleData):
    def test_combined_total_over_two_months(self) -> None:
        state = self.state("What was my spending in August 2025 and September 2025 combined?")
        self.assertIn("USD 6621.87 in 2025-08 and 2025-09 combined", state.response)
        self.assertIn("6621.87", _collect_verified_figures(state))

    def test_month_range_includes_the_months_between(self) -> None:
        labels = [p.label for p in understand("spending from June to September 2025, how much did i spend").periods]
        self.assertEqual(labels, ["2025-06", "2025-07", "2025-08", "2025-09"])
        labels = [p.label for p in understand("How much did I spend from November to January 2026?").periods]
        self.assertEqual(labels, ["2025-11", "2025-12", "2026-01"])

    def test_combined_total_says_which_month_has_no_data(self) -> None:
        reply = self.ask("How much did I spend from July to September 2025?")
        self.assertIn("USD 6621.87 in 2025-08 and 2025-09 combined", reply)
        self.assertIn("No spending was found for 2025-07", reply)

    def test_unverified_month_blocks_the_combined_total(self) -> None:
        state = self.state("What was my spending in August 2025 and September 2025 combined?")
        state.verification_records[1] = replace(state.verification_records[1], trust="failed")
        reply = generate_response(state)
        self.assertNotIn("combined", reply)
        self.assertNotIn("3162.20", reply)
        self.assertIn("couldn't verify 2025-09", reply)

    def test_absent_merchant_is_named(self) -> None:
        reply = self.ask("How much did I spend at Amazon in August 2025?")
        self.assertIn('no purchases recorded under "Amazon" in 2025-08', reply)
        self.assertNotIn("USD", reply)

    def test_present_merchant_is_answered_whatever_the_case(self) -> None:
        for request in ("How much did I spend at freshmart in August?",
                        "How much did I spend in August at FreshMart?",
                        "How much did I spend on FreshMart in August?"):
            with self.subTest(request):
                self.assertIn("USD 267.20 at FreshMart in 2025-08", self.ask(request))

    def test_two_merchants_one_absent(self) -> None:
        reply = self.ask("How much did I spend at Target and FreshMart in August?")
        self.assertIn("USD 267.20 at FreshMart", reply)
        self.assertIn('no purchases recorded under "Target"', reply)

    def test_absent_merchant_mentions_expenses_without_a_name(self) -> None:
        rows = [_expense(1, date(2025, 8, 1), "10", "Cafe"), _expense(2, date(2025, 8, 2), "5")]
        reply = run("How much did I spend at Amazon in August?", rows).response
        self.assertIn("1 expense(s) have no merchant name", reply)

    def test_words_that_are_not_names_are_not_looked_up(self) -> None:
        for request in ("What did I spend on in August?",
                        "Which merchants did I spend the most on in August?",
                        "How much did I spend on average in August?",
                        "What was my total spending on August 2025?"):
            with self.subTest(request):
                self.assertIsNone(understand(request).subject)

    def test_all_categories_are_listed(self) -> None:
        reply = self.ask("What categories did I spend on in August 2025?")
        self.assertIn("All 10 categories", reply)
        for name in ("Housing", "Travel", "Groceries", "Transport", "Utilities",
                     "Entertainment", "Shopping", "Dining", "Health", "Subscriptions"):
            self.assertIn(name, reply)

    def test_named_category_is_answered_directly(self) -> None:
        reply = self.ask("What did I spend on food in August?")
        self.assertIn("USD 98.48 on Dining", reply)
        self.assertIn('no "food" category', reply)

    def test_partial_lists_say_so(self) -> None:
        self.assertIn("Top 3 of 24 merchants", self.ask("Who were my top merchants in August?"))
        self.assertIn("Top 2 of 10 categories", self.ask("Show my top 2 categories in August"))

    def test_unapplied_filter_is_admitted(self) -> None:
        reply = self.ask("What were my largest dining expenses in August? Show the largest")
        self.assertIn("USD 98.48 on Dining", reply)
        reply = self.ask("What were my 2 largest expenses at FreshMart in August?")
        self.assertIn("covers all your spending, not only FreshMart", reply)

    def test_named_category_or_shop_is_compared(self) -> None:
        for request in ("Compare my dining spending in August and September",
                        "Did I spend less on dining in September than in August?",
                        "How much did dining drop from August to September?"):
            with self.subTest(request):
                self.assertIn("Dining decreased by USD 20.52", self.ask(request))
        self.assertIn("FreshMart increased by USD 27.28",
                      self.ask("Why did my spending at FreshMart change from August to September?"))

    def test_three_month_comparison_asks_which_two(self) -> None:
        state = self.state("Compare August, September and October")
        self.assertIs(state.response_status, ResponseStatus.AMBIGUOUS)
        self.assertIn("Which two", state.response)


class TestMissingMonthIsNotZero(_SampleData):
    def test_comparison_is_declined_and_asks_for_data(self) -> None:
        for request in ("Why did my August spending change compared with July 2025?",
                        "Compare July and August 2025",
                        "Why did my August spending increase?"):
            with self.subTest(request):
                reply = self.ask(request)
                self.assertIn("no spending is recorded for 2025-07", reply)
                self.assertIn("add a statement or transaction data for 2025-07", reply)
                self.assertNotIn("0.00", reply)
                self.assertNotIn("(increase)", reply)

    def test_empty_month_says_what_the_data_covers(self) -> None:
        self.assertIn("covers 2025-08 and 2025-09",
                      self.ask("What was my spending in October 2025?"))


class TestInvalidNumbers(_SampleData):
    def test_unusable_counts_are_questioned(self) -> None:
        for count in ("0", "zero", "-2", "2.5"):
            with self.subTest(count):
                state = self.state(f"Show me my {count} largest expenses for August 2025")
                self.assertIs(state.response_status, ResponseStatus.AMBIGUOUS)
                self.assertIn(f"can't show {count}:", state.response)
                self.assertEqual(state.completed_actions, [])

    def test_requested_count_is_used(self) -> None:
        for request, limit in (("What were my 3 largest expenses in August?", 3),
                               ("Show my top seven biggest expenses in August", 7),
                               ("What was my largest expense in August?", 1),
                               ("What were my largest expenses in August 2025?", None),
                               ("Show August 2025 largest expenses", None),
                               ("Show my largest 2025 expenses for August", None)):
            with self.subTest(request):
                self.assertEqual(understand(request).limit, limit)
        self.assertEqual(self.ask("What were my 3 largest expenses in August?").count("\n"), 3)

    def test_month_thirteen_is_named(self) -> None:
        for request in ("Show me my spending for 2025-13", "Compare 2025-08 and 2025-13"):
            with self.subTest(request):
                self.assertIn("2025-13 isn't a valid month", self.ask(request))

    def test_model_loop_asks_the_same_question(self) -> None:
        state = run_llm_loop("Show me my 0 largest expenses for August 2025",
                             self.transactions, FakeLLMClient([]))
        self.assertIn("can't show 0", state.response)
        self.assertEqual(state.llm_steps_used, 0)


class TestScoringOfRejectedArguments(unittest.TestCase):
    CASE = {"expected_intent": "noteworthy_transactions",
            "acceptable_argument_constraints": {"period": "August 2025",
                                                "limit": "0 (invalid - must be >= 1)"}}

    def test_rejecting_a_bad_argument_is_accepted(self) -> None:
        state = AgentState(request="x", response_status=ResponseStatus.AMBIGUOUS)
        self.assertTrue(validate_argument_constraints(self.CASE, state)[0])

    def test_using_a_bad_argument_still_fails(self) -> None:
        state = AgentState(request="x", plan=[Action("noteworthy_transactions", {"limit": 0})])
        self.assertFalse(validate_argument_constraints(self.CASE, state)[0])

    def test_stopping_on_a_valid_request_still_fails(self) -> None:
        case = {"expected_intent": "spending_summary",
                "acceptable_argument_constraints": {"period": "August 2025"}}
        state = AgentState(request="x", response_status=ResponseStatus.AMBIGUOUS)
        self.assertFalse(validate_argument_constraints(case, state)[0])


if __name__ == "__main__":
    unittest.main()
