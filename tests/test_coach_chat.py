"""The AI coach, driven by a scripted stand-in for a model. All data is made up."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from personal_finance_agent.coach import Goal, parse_goals
from personal_finance_agent.coach_chat import COACH_TOOLS, MAX_STEPS, converse
from personal_finance_agent.llm import FakeLLMClient
from personal_finance_agent.llm.errors import ModelUnavailableError
from personal_finance_agent.web.server import AppState
from tests.support import tx
from tests.test_coach import ROWS, RUNNING
from tests.test_web import ServerTestCase

call, say = FakeLLMClient.tool_call, FakeLLMClient.final_response


def talk(question: str, *script, rows=ROWS, **kw):
    client = FakeLLMClient(script)
    return converse(question, rows, client, **kw), client


def last_result(client) -> dict:
    return client.requests[-1].observations[-1]


class TestConversation(unittest.TestCase):
    def test_looks_things_up_and_answers(self) -> None:
        reply, client = talk("How did September go?", call("month_overview", {"month": "2025-09"}),
                             say("You spent **USD 1240.00** and had $760 left over. Housing was 73% of it."))
        self.assertEqual(reply.state.response, "You spent USD 1240.00 and had $760 left over. Housing was 73% of it.")
        self.assertEqual((reply.state.response_status.value, reply.steps), ("verified", ["Looked at 2025-09"]))
        self.assertEqual(client.requests[0].state_summary["months_in_data"], ["2025-08", "2025-09"])

    def test_saving_plan_is_worked_out_here(self) -> None:
        _, client = talk("I want to save 900 a month", call("savings_plan", {"target": "900"}), say("Here is a start."))
        plan = last_result(client)["result"]
        # left over: 800 and 760, so 780 a month; 120 more from 190 + 130 of flexible spending
        self.assertEqual((plan["usually_left_over"], plan["gap"], plan["cut_percent"], plan["reachable_with_these_cuts"]), ("780.00", "120.00", "38", True))
        self.assertEqual(plan["cuts"][1], {"name": "Dining", "now": "130.00", "new_limit": "80.60", "keeps": "49.40"})
        _, client = talk("save 5000", call("savings_plan", {"target": 5000}), say("Not from these alone."))
        self.assertFalse(last_result(client)["result"]["reachable_with_these_cuts"])

    def test_goals_what_if_and_payments(self) -> None:
        goals = parse_goals([{"kind": "group", "name": "Dining", "amount": "100", "currency": "USD"}])
        _, client = talk("Am I on track?", call("goals", {"month": "2025-10"}), say("Close to it."), rows=RUNNING, goals=goals)
        self.assertEqual(last_result(client)["result"]["goals"][0]["status"], "close to the limit")
        _, client = talk("30% less dining?", call("what_if", {"name": "dining", "percent_less": 30}), say("USD 39.00 a month."))
        self.assertEqual(last_result(client)["result"]["keeps_a_year"], "468.00")
        _, client = talk("cafe?", call("find_payments", {"name": "cafe"}), say("USD 220.00 in all."))
        self.assertEqual(last_result(client)["result"]["total"], "220.00")

    def test_a_change_shows_what_rose_and_what_fell(self) -> None:
        rows = [*ROWS, tx("n1", 5, "30.00", merchant="Unsorted", category=None), tx("t1", 6, "75.00", month=9, merchant="Bus", category="Transport")]
        _, client = talk("Why?", call("month_overview", {"month": "2025-09"}), say("Transport rose."), rows=rows)
        change = last_result(client)["result"]["compared_with_month_before"]
        self.assertEqual([(g["name"], g["before"], g["now"], g["by"]) for g in change["groups_up"]],
                         [("Transport", "0.00", "75.00", "75.00"), ("Dining", "100.00", "160.00", "60.00")])
        self.assertEqual([(g["name"], g["by"]) for g in change["groups_down"]], [("without a group", "30.00"), ("Groceries", "20.00")])
        self.assertEqual((change["groups_up_total"], change["groups_down_total"], change["difference"]), ("135.00", "50.00", "85.00"))

    def test_a_goal_is_only_offered(self) -> None:
        reply, _ = talk("limit dining to 100", call("propose_goal", {"kind": "group", "name": "dining", "amount": "100"}), say("Press the button if you like it."))
        self.assertEqual(reply.proposal, {"kind": "group", "name": "Dining", "amount": "100.00", "currency": "USD"})

    def test_earlier_answers_can_be_referred_to(self) -> None:
        reply, client = talk("and in a year?", call("calculate", {"operation": "multiply", "a": "49.40", "b": "12"}), say("About USD 592.80."),
                             history=[("save on dining?", "You could keep USD 49.40 a month.")])
        self.assertEqual(reply.state.response, "About USD 592.80.")
        self.assertEqual([t.role for t in client.requests[0].conversation], ["user", "assistant"])


class TestChecks(unittest.TestCase):
    def test_a_made_up_amount_is_sent_back_then_dropped(self) -> None:
        reply, client = talk("How much?", say("You spent USD 999.99."), call("month_overview", {"month": "2025-09"}), say("You spent USD 1240.00."))
        self.assertEqual(reply.state.response, "You spent USD 1240.00.")
        self.assertIn("USD 999.99", client.requests[1].system_instruction)
        reply, _ = talk("How much?", say("You spent USD 999.99."), say("Then USD 888.88."))
        self.assertEqual(reply.state.response_status.value, "failed_verification")
        self.assertNotIn("888", reply.state.response)

    def test_what_counts_as_made_up(self) -> None:
        look = call("month_overview", {"month": "2025-09"})
        for text, fine in (("USD 1,240 in 2 parts", True), ("1240 dollars", True), ("On 12 September", True), ("1. First\n2. Then", True), ("29 days", True),
                           ("USD 29.00", False), ("$12", False), ("41% of it", False), ("1.2k USD", True), ("1.3k USD", False), ("about 5000", False), ("4 lakh", False)):
            with self.subTest(text):
                reply, _ = talk("How was it?", look, say(text), say(text))
                self.assertEqual(reply.state.response_status.value == "verified", fine)

    def test_sums_need_figures_with_a_source(self) -> None:
        _, client = talk("sum", call("calculate", {"operation": "add", "a": "123456", "b": "5"}), say("I can't."))
        self.assertIn("must be a figure", last_result(client)["problem"])

    def test_wrong_calls_are_explained_to_the_model(self) -> None:
        for name, arguments, part in (("delete_everything", {}, "no tool called"), ("month_overview", {"month": "2031-01"}, "no data for"),
                                      ("month_overview", {}, "missing month"), ("month_overview", {"month": "2025-09", "x": 1}, "takes month"),
                                      ("what_if", {"name": "Housing", "percent_less": 10}, "can work this out for"),
                                      ("propose_goal", {"kind": "payee", "name": "Nobody", "amount": 5}, "no payee called"),
                                      ("savings_plan", {"target": "lots"}, "must be a number")):
            with self.subTest(name=name, arguments=arguments):
                reply, client = talk("save 5", call(name, arguments), say("I can't do that."))
                self.assertIn(part, last_result(client)["problem"])
                self.assertEqual(reply.steps, [])

    def test_it_stops(self) -> None:
        reply, client = talk("loop", *[call("month_overview", {"month": "2025-09"})] * 20)
        self.assertEqual((reply.state.response_status.value, len(client.requests)), ("incomplete", MAX_STEPS))
        self.assertEqual(client.requests[-1].tool_definitions, ())
        ticks = iter([0, 0, 500])
        reply, _ = talk("slow", *[call("goals", {"month": "2025-09"})] * 5, clock=lambda: next(ticks))
        self.assertEqual(reply.state.termination_reason, "coach_timeout")

    def test_the_model_never_gets_bank_descriptions(self) -> None:
        rows = [*ROWS, tx("s", 9, "70.00", month=9, merchant=None, category=None, description="UPI/123456789/secret@bank"),
                tx("s2", 11, "70.00", month=9, merchant=None, category=None, description="UPI/123456789/secret@bank")]
        script = [call("month_overview", {"month": "2025-09"}), call("find_payments", {"name": "secret"}), call("regular_and_upcoming"),
                  call("savings_plan", {"target": 900}), call("goals", {"month": "2025-09"}), say("Done.")]
        reply, client = talk("save 900", *script, rows=rows, goals=[Goal("all", "", ROWS[0].amount, "USD")])
        self.assertEqual(len(reply.state.completed_actions), 5)
        sent = json.dumps([[r.observations, r.state_summary] for r in client.requests], default=str).replace('"searched_for": "secret"', "").replace('"name": "secret"', "")
        self.assertNotIn("secret", sent)
        self.assertNotIn("123456789", sent)

    def test_tools_only_take_simple_arguments(self) -> None:
        self.assertEqual({a.type for d in COACH_TOOLS for a in d.arguments}, {"string", "number"})


class TestPage(ServerTestCase):
    def post(self, body: dict, *script):
        with patch.object(AppState, "client_for", return_value=FakeLLMClient(script)):
            return self.request("POST", "/api/ask", json.dumps({"provider": "ollama", **body}).encode(), {"Content-Type": "application/json"})

    def test_reply_with_steps_and_a_goal(self) -> None:
        status, body = self.post({"question": "Keep dining under 80"}, call("propose_goal", {"kind": "group", "name": "Dining", "amount": 80}), say("Shall we?"))
        self.assertEqual((status, body["response"], body["proposal"]["amount"], body["steps"]), (200, "Shall we?", "80.00", ["Prepared a goal for you"]))

    def test_the_rules_answer_when_the_model_fails(self) -> None:
        _, body = self.post({"question": "How much did I spend in August?"}, ModelUnavailableError("down"))
        self.assertEqual((body["response_status"], body["termination_reason"], body["proposal"]), ("verified", "model_fallback", None))
        self.assertIn("3459.67", body["response"])
        _, body = self.post({"question": "Tell me a story"}, ModelUnavailableError("down"))
        self.assertIn("can stand behind", body["response"])

    def test_tax_questions_never_reach_the_model(self) -> None:
        client = FakeLLMClient([])
        with patch.object(AppState, "client_for", return_value=client):
            self.request("POST", "/api/ask", json.dumps({"question": "How much income tax do I owe?", "provider": "ollama"}).encode(),
                         {"Content-Type": "application/json"})
        self.assertEqual(client.requests, [])

    def test_bad_history_and_goals(self) -> None:
        self.assertEqual(self.post({"question": "hi", "history": [{"question": 1}]})[0], 400)
        self.assertEqual(self.post({"question": "hi", "goals": [{"kind": "x"}]})[0], 400)


if __name__ == "__main__":
    unittest.main()
