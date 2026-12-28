"""The blind evaluation itself, and the wording faults it uncovered."""

from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.blind import Question, build_questions, build_world, grade, run_blind, summarise
from personal_finance_agent.runtime.state import Intent, IntentStatus
from personal_finance_agent.runtime.understanding import understand


class TestGrader(unittest.TestCase):
    """A grader that passes bad answers is worse than none."""

    TOTAL = Question("t", "?", amounts=(Decimal("10.00"),), names=("Ikea",))

    def test_missing_figure_or_name_is_wrong(self) -> None:
        self.assertEqual(grade(self.TOTAL, "USD 10.00 at Ikea", "verified")[0], "correct")
        self.assertEqual(grade(self.TOTAL, "USD 110.00 at Ikea", "verified")[0], "wrong")
        self.assertEqual(grade(self.TOTAL, "USD 10.00", "verified")[0], "wrong")

    def test_declining_is_not_the_same_as_being_wrong(self) -> None:
        self.assertEqual(grade(self.TOTAL, "I can't help", "unsupported")[0], "no_answer")

    def test_forbidden_claim_is_wrong(self) -> None:
        question = Question("t", "?", forbidden=(r"\b0\.00\b",))
        self.assertEqual(grade(question, "You spent USD 0.00", "verified")[0], "wrong")

    def test_answering_what_should_be_questioned_or_declined_is_wrong(self) -> None:
        for expect in ("ask", "decline"):
            self.assertEqual(grade(Question("t", "?", expect=expect), "USD 5.00", "verified")[0], "wrong")

    def test_a_seed_always_gives_the_same_questions(self) -> None:
        self.assertEqual(build_questions(build_world(7)), build_questions(build_world(7)))
        self.assertNotEqual(build_questions(build_world(7)), build_questions(build_world(8)))


class TestAgentOnGeneratedData(unittest.TestCase):
    def test_no_wrong_answers_on_known_wordings(self) -> None:
        for wordings in ("first", "second", "third"):
            with self.subTest(wordings):
                outcomes = run_blind(range(5000, 5012), wordings)
                self.assertEqual([o.question.text for o in outcomes if o.outcome == "wrong"], [])
                summary = summarise(outcomes)
                self.assertGreater(summary["correct"] / summary["questions"], 0.8)


class TestWordings(unittest.TestCase):
    def test_unplaced_word_is_questioned_not_ignored(self) -> None:
        result = understand("How much did I spend with Etsy vouchers in August?")
        self.assertIs(result.intent_status, IntentStatus.AMBIGUOUS)
        self.assertIn("Etsy vouchers", result.clarification)

    def test_known_merchant_is_found_in_any_wording(self) -> None:
        for request in ("Nike in July, how much did it cost?", "Tell me my Nike bill for July",
                        "How much went to nike in July?"):
            with self.subTest(request):
                result = understand(request, 2025, ("Nike",))
                self.assertIs(result.intent, Intent.MERCHANT_ANALYSIS)
                self.assertEqual(result.subject, "Nike")

    def test_merchant_name_does_not_decide_the_question(self) -> None:
        result = understand("How much did I spend at Travel Store in July?", 2025, ("Travel Store",))
        self.assertIs(result.intent, Intent.MERCHANT_ANALYSIS)

    def test_whole_foods_is_not_food(self) -> None:
        result = understand("How much did I spend at Whole Foods in July?")
        self.assertEqual((result.intent, result.subject), (Intent.MERCHANT_ANALYSIS, "Whole Foods"))

    def test_my_is_not_a_shop(self) -> None:
        self.assertIsNone(understand("My spending for March please").subject)

    def test_advice_and_payments_are_declined_even_with_a_known_shop(self) -> None:
        for request in ("Should I buy Delta shares in July?", "Pay my Nike bill for July",
                        "How much did I earn in July?"):
            with self.subTest(request):
                self.assertIs(understand(request, 2025, ("Delta", "Nike")).intent, Intent.UNSUPPORTED)


if __name__ == "__main__":
    unittest.main()
