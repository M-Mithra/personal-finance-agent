"""Goals, what-if amounts and the month's story. All data is made up; figures are worked out by hand."""

from __future__ import annotations

import json
import unittest

from personal_finance_agent.coach import GoalError, build_plan, build_story, parse_goals
from personal_finance_agent.web.browser import BrowserApp
from tests.support import tx


def goal(kind: str, amount: str, name: str = "", currency: str = "USD") -> dict:
    return {"kind": kind, "name": name, "amount": amount, "currency": currency}


# Dining is two payments a month, so its rise is not one single payment.
ROWS = [
    tx("p1", 1, "2000.00", "income", merchant="Employer"), tx("r1", 2, "900.00", merchant="Flat", category="Housing"),
    tx("d1", 12, "100.00", merchant="Cafe", category="Dining"), tx("g1", 30, "200.00", merchant="Shop", category="Groceries"),
    tx("p2", 1, "2000.00", "income", month=9, merchant="Employer"), tx("r2", 2, "900.00", month=9, merchant="Flat", category="Housing"),
    tx("d2", 12, "120.00", month=9, merchant="Cafe", category="Dining"),
    tx("d5", 20, "40.00", month=9, merchant="Tea Room", category="Dining"), tx("g2", 29, "180.00", month=9, merchant="Shop", category="Groceries"),
]
RUNNING = [*ROWS, tx("p3", 1, "2000.00", "income", month=10, merchant="Employer"), tx("d3", 11, "90.00", month=10, merchant="Cafe", category="Dining")]


def progress(rows, month: str, *goals: dict) -> list[tuple]:
    return [(g["status"], g["so_far"], g["left"], g["daily"]) for g in build_plan(rows, month, parse_goals(list(goals)))["goals"]]


class TestGoals(unittest.TestCase):
    def test_a_finished_month(self) -> None:
        self.assertEqual(progress(ROWS, "2025-09", goal("all", "1300"), goal("group", "150", "dining"), goal("save", "700"), goal("save", "800")), [
            ("met", "1240.00", "60.00", None), ("over", "160.00", "-10.00", None),
            ("met", "760.00", "-60.00", None), ("missed", "760.00", "40.00", None)])

    def test_a_month_under_way(self) -> None:
        self.assertEqual(progress(RUNNING, "2025-10", goal("group", "100", "Dining"), goal("group", "190", "Dining"), goal("save", "500")), [
            ("close", "90.00", "10.00", "0.50"), ("running", "90.00", "100.00", "5.00"), ("running", "1910.00", "-1410.00", None)])

    def test_a_saving_goal_needs_income_and_the_same_currency(self) -> None:
        self.assertEqual(progress(ROWS[1:4], "2025-08", goal("save", "5"), goal("all", "5", currency="INR")),
                         [("no_income", None, None, None), ("other_currency", None, None, None)])

    def test_moves_are_not_spending(self) -> None:
        rows = [*ROWS, tx("m", 9, "500.00", "transfer", month=9, category="Dining")]
        self.assertEqual(progress(rows, "2025-09", goal("group", "200", "Dining"))[0][1], "160.00")

    def test_bad_goals(self) -> None:
        for bad in ("x", [1], [goal("nope", "5")], [goal("all", "0")], [goal("all", "NaN")], [goal("all", "abc")],
                    [goal("group", "5")], [goal("all", "5", "Dining")], [goal("all", "5", currency="")], [goal("all", "5")] * 21):
            with self.subTest(bad), self.assertRaises(GoalError):
                parse_goals(bad)


class TestWhatIf(unittest.TestCase):
    def test_usual_amounts_come_from_whole_months_and_skip_fixed_costs(self) -> None:
        plan = build_plan(RUNNING, "2025-10", [])
        self.assertEqual([(x["name"], x["monthly"]) for x in plan["levers"]], [("Groceries", "190.00"), ("Dining", "130.00")])
        self.assertEqual(plan["basis"], "Average of August 2025 and September 2025")

    def test_a_statement_across_two_months(self) -> None:
        rows = [tx("a", 12, "10.00", category="Dining"), tx("b", 10, "50.00", month=9, category="Dining")]
        plan = build_plan(rows, "2025-09", [])
        self.assertEqual(plan["levers"][0]["monthly"], "60.00")  # 60 over 30 days
        self.assertIn("30 days", plan["basis"])
        self.assertEqual(build_plan(rows[:1], "2025-08", [])["levers"], [])


class TestStory(unittest.TestCase):
    def test_what_changed_and_one_thing_to_try(self) -> None:
        story = build_story(ROWS)
        self.assertEqual(story["lines"], [
            "You spent USD 1240.00 in September 2025, USD 40.00 more than in August.",
            "Dining went up by USD 60.00 and Groceries went down by USD 20.00.",
            "USD 760.00 was left over from what came in."])
        self.assertEqual(story["todo"]["goal"], {"kind": "group", "name": "Dining"})
        self.assertIn("USD 60.00 a month", story["todo"]["text"])

    def test_a_single_big_payment_is_not_a_habit(self) -> None:
        story = build_story([*ROWS, tx("sofa", 9, "700.00", month=9, merchant="Sofas", category="Shopping")])
        self.assertIn("Most of the rise in Shopping is one payment: USD 700.00 to Sofas.", story["lines"])
        self.assertEqual(story["todo"]["goal"], {"kind": "all", "name": ""})

    def test_a_double_charge_comes_first(self) -> None:
        story = build_story([*ROWS, tx("d4", 13, "120.00", month=9, merchant="Cafe", category="Dining")])
        self.assertIn("USD 120.00 is owed back", story["todo"]["text"])

    def test_an_unfinished_month_is_not_compared(self) -> None:
        lines = build_story(RUNNING)["lines"]
        self.assertIn("isn't complete", lines[0])
        self.assertNotIn("less than", " ".join(lines))

    def test_nothing_spent(self) -> None:
        self.assertIsNone(build_story(ROWS[:1]))
        self.assertIsNone(build_story([]))


class TestEndpoint(unittest.TestCase):
    def test_plan(self) -> None:
        def call(body: object) -> tuple[int, dict]:
            status, text = BrowserApp().handle("POST", "/api/plan", {"Content-Type": "application/json"}, json.dumps(body).encode())
            return status, json.loads(text)
        status, plan = call({"month": "2025-09", "goals": [goal("all", "3000")]})
        self.assertEqual((status, plan["goals"][0]["status"], plan["goals"][0]["so_far"]), (200, "over", "3162.20"))
        self.assertEqual(call({"month": "2031-01", "goals": []})[0], 404)
        self.assertEqual(call({"month": "2025-09", "goals": [goal("all", "-1")]})[0], 400)


if __name__ == "__main__":
    unittest.main()
