"""Everyday wordings. The sample data covers August and September 2025."""

from __future__ import annotations

import json
import unittest

from personal_finance_agent.cli import load_transactions
from personal_finance_agent.rephrase import correct_spelling, rephrase
from personal_finance_agent.web.browser import BrowserApp

SAMPLE = load_transactions(None).transactions
AUGUST = [t for t in SAMPLE if t.date.month == 8]


class TestRephrase(unittest.TestCase):
    def test_known_questions_in_other_words(self) -> None:
        for said, meant in (
            ("where did my money go in september", "Where did I spend the most in September 2025?"),
            ("what eats up my money in Aug", "Where did I spend the most in August 2025?"),
            ("Which shop took most of my money in August?", "Where did I spend the most in August 2025?"),
            ("how much did i shell out in august", "How much did I spend in August 2025?"),
            ("September total?", "How much did I spend in September 2025?"),
            ("show me august", "How much did I spend in August 2025?"),
            ("what kinds of things did i spend on in august", "Break down my August 2025 spending by category"),
            ("top purchases in september", "What were my biggest expenses in September 2025?"),
            ("why was september so high", "Why did my September 2025 spending change?"),
            ("am i spending more than last month", "Compare August 2025 and September 2025"),
            ("how much at freshmrt in august", "How much did I spend at FreshMart in August 2025?"),
            ("what did eating out cost me in september", "How much did I spend on dining in September 2025?"),
        ):
            with self.subTest(said):
                self.assertEqual(rephrase(said, SAMPLE), meant)

    def test_left_alone_when_any_word_is_not_understood(self) -> None:
        for said in ("what not to spend on in august", "how much at costa in august", "average spend in august",
                     "how much did my wife spend in august", "how much did i get in august", "how much money do i have in august",
                     "how many payments in august", "can i spend more in september", "who paid in august", "did i spend a lot in september",
                     "how much over 50 in august", "how much tax in august", "what did i spend at freshmart and on dining in august",
                     "why did freshmart cost more in september", "august or september total", "how much went in in august"):
            with self.subTest(said):
                self.assertIsNone(rephrase(said, SAMPLE))

    def test_the_month_is_taken_only_when_there_is_one(self) -> None:
        self.assertIsNone(rephrase("where does my money go", SAMPLE))
        self.assertEqual(rephrase("where does my money go", AUGUST), "Where did I spend the most in August 2025?")
        self.assertIsNone(rephrase("where did my money go last month", AUGUST))

    def test_spelling(self) -> None:
        self.assertEqual(correct_spelling("spend on grocries in septmber", SAMPLE), "spend on Groceries in September")
        for fine in ("How much did I spend at Costa in August?", "How much at FreshMart?", "what did asha pay"):
            self.assertEqual(correct_spelling(fine, SAMPLE), fine)


class TestAsk(unittest.TestCase):
    def ask(self, question: str, previous: str | None = None) -> dict:
        body = json.dumps({"question": question, "previous": previous}).encode()
        status, text = BrowserApp().handle("POST", "/api/ask", {"Content-Type": "application/json"}, body)
        self.assertEqual(status, 200)
        return json.loads(text)

    def test_the_reading_is_shown(self) -> None:
        said = self.ask("where did my money go in september")
        self.assertEqual((said["response_status"], said["understood_as"]), ("verified", "Where did I spend the most in September 2025?"))
        self.assertIn("294.48", self.ask("how much at freshmrt in september")["response"])
        self.assertNotIn("no purchases", self.ask("how much did i spend on grocries in september")["response"])

    def test_a_question_that_works_is_not_touched(self) -> None:
        for question in ("How much did I spend in August?", "Why did my September spending change?", "What were my biggest expenses in August?"):
            self.assertIsNone(self.ask(question)["understood_as"], question)

    def test_unclear_questions_still_ask(self) -> None:
        self.assertEqual(self.ask("how much on groceries")["response_status"], "ambiguous")
        self.assertEqual(self.ask("september", "where did my money go in august")["understood_as"], "Where did I spend the most in September 2025?")


if __name__ == "__main__":
    unittest.main()
