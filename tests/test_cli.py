"""Tests for the user-facing command line interface (no network, no model)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_finance_agent.observability import reset_logging
from personal_finance_agent.cli import (
    EXIT_INPUT_ERROR,
    EXIT_OK,
    CLIError,
    load_transactions,
    main,
)

HEADER = "transaction_id,date,description,merchant,amount,direction,category,currency\n"
GOOD_ROWS = (
    "T1,2026-03-02,Groceries,Fresh Mart,52.10,expense,Groceries,EUR\n"
    "T2,2026-03-15,Dinner,Luigi's,40.00,expense,Dining,EUR\n"
    "T3,2026-04-03,Groceries,Fresh Mart,61.25,expense,Groceries,EUR\n"
    "T4,2026-04-20,Salary,Employer,3000.00,income,Salary,EUR\n"
)


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CLITestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(reset_logging)

    def write_csv(self, content: str, name: str = "tx.csv") -> str:
        path = Path(self._dir.name) / name
        path.write_text(content, encoding="utf-8")
        return str(path)


class TestLoadTransactions(CLITestCase):
    def test_bad_rows_are_skipped_and_reported(self) -> None:
        path = self.write_csv(HEADER + GOOD_ROWS + "T5,not-a-date,Oops,X,10.00,expense,Misc,EUR\n")
        report = load_transactions(path)
        self.assertEqual(len(report.transactions), 4)
        self.assertEqual(len(report.rejected), 1)
        self.assertEqual(report.date_range, ("2026-03-02", "2026-04-20"))

    def test_missing_column_is_a_clear_error(self) -> None:
        path = self.write_csv("transaction_id,date,amount\nT1,2026-03-02,5.00\n")
        with self.assertRaises(CLIError) as ctx:
            load_transactions(path)
        self.assertIn("Required columns", str(ctx.exception))

    def test_missing_file(self) -> None:
        with self.assertRaises(CLIError):
            load_transactions(Path(self._dir.name) / "nope.csv")

    def test_no_usable_rows(self) -> None:
        path = self.write_csv(HEADER + "T1,bad,Oops,X,abc,expense,Misc,EUR\n")
        with self.assertRaises(CLIError) as ctx:
            load_transactions(path)
        self.assertIn("no usable transactions", str(ctx.exception))

    def test_default_is_sample_data(self) -> None:
        report = load_transactions(None)
        self.assertTrue(report.is_sample)
        self.assertEqual(len(report.transactions), 64)


class TestAskCommand(CLITestCase):
    def test_ask_answers_from_users_csv_with_year_from_data(self) -> None:
        # Bare "March" must resolve to 2026, the year in this file.
        path = self.write_csv(HEADER + GOOD_ROWS)
        code, out, err = _run(["ask", "How much did I spend in March?", "--csv", path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("EUR 92.10", out)
        self.assertIn("status  verified", out)
        self.assertNotIn("sample data", err)

    def test_ask_json_output(self) -> None:
        path = self.write_csv(HEADER + GOOD_ROWS)
        code, out, _ = _run(["ask", "Compare March and April", "--csv", path, "--json"])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertEqual(payload["response_status"], "verified")
        self.assertEqual(payload["periods"], ["2026-03", "2026-04"])
        self.assertEqual(payload["tools"], ["period_comparison"])
        self.assertEqual(payload["verification"][0]["trust"], "verified")
        self.assertEqual(payload["data"]["transactions"], 4)

    def test_ask_unsupported_is_still_exit_ok(self) -> None:
        code, out, _ = _run(["ask", "Should I take out a loan?"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("unsupported", out)

    def test_ask_with_bad_file_exits_with_input_error(self) -> None:
        code, _, err = _run(["ask", "How much?", "--csv", str(Path(self._dir.name) / "nope.csv")])
        self.assertEqual(code, EXIT_INPUT_ERROR)
        self.assertIn("file not found", err)

    def test_gemini_without_key_is_a_clear_error(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
        with patch.dict(os.environ, env, clear=True):
            code, _, err = _run(["ask", "How much did I spend in August?", "--provider", "gemini"])
        self.assertEqual(code, EXIT_INPUT_ERROR)
        self.assertIn("could not set up provider 'gemini'", err)

    def test_trace_lists_lifecycle(self) -> None:
        code, out, _ = _run(["ask", "How much did I spend in August?", "--trace"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("verify", out)
        self.assertIn("respond", out)


class TestCheckCommand(CLITestCase):
    def test_check_reports_months_and_problems(self) -> None:
        path = self.write_csv(HEADER + GOOD_ROWS + "T5,2026-04-21,Oops,X,-5,expense,Misc,EUR\n")
        code, out, _ = _run(["check", "--csv", path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("4 usable, 1 rejected", out)
        self.assertIn("2026-03  EUR 92.10", out)
        self.assertIn("2026-04  EUR 61.25", out)
        self.assertIn("row 6", out)

    def test_check_json(self) -> None:
        path = self.write_csv(HEADER + GOOD_ROWS)
        code, out, _ = _run(["check", "--csv", path, "--json"])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertEqual(payload["monthly_spending"]["2026-03"], {"EUR": "92.10"})
        self.assertEqual(payload["currencies"], ["EUR"])


class TestChatCommand(CLITestCase):
    def test_chat_answers_until_quit(self) -> None:
        with patch("builtins.input", side_effect=["How much did I spend in August?", "quit"]):
            code, out, _ = _run(["chat"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("Loaded 64 transactions", out)
        self.assertIn("USD 3459.67", out)

    def test_chat_exits_on_eof(self) -> None:
        with patch("builtins.input", side_effect=EOFError):
            code, _, _ = _run(["chat"])
        self.assertEqual(code, EXIT_OK)


class TestAskWithProvider(CLITestCase):
    def _fake(self, final_text: str):
        from personal_finance_agent.llm import FakeLLMClient

        return FakeLLMClient([
            FakeLLMClient.tool_call("spending_summary", {"period": "2025-08"}),
            FakeLLMClient.final_response(final_text),
        ])

    def test_llm_answer_with_verified_figure_is_used(self) -> None:
        fake = self._fake("You spent USD 3459.67 in August 2025.")
        with patch("personal_finance_agent.llm.factory.create_llm_client", return_value=fake):
            code, out, _ = _run(["ask", "How much did I spend in August?",
                                 "--provider", "ollama", "--json"])
        payload = json.loads(out)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(payload["response"], "You spent USD 3459.67 in August 2025.")
        self.assertEqual(payload["tools"], ["spending_summary"])
        self.assertIsNotNone(payload["model"])

    def test_llm_invented_figure_is_replaced_by_deterministic_answer(self) -> None:
        fake = self._fake("You spent USD 9999.99 in August 2025.")
        with patch("personal_finance_agent.llm.factory.create_llm_client", return_value=fake):
            _, out, _ = _run(["ask", "How much did I spend in August?",
                              "--provider", "ollama", "--json"])
        payload = json.loads(out)
        self.assertNotIn("9999.99", payload["response"])
        self.assertIn("3459.67", payload["response"])


class TestModelFailure(unittest.TestCase):
    """When the model fails, the local calculator answers and says so."""

    def test_local_answer_replaces_a_model_error(self) -> None:
        from personal_finance_agent.cli import answer, state_to_dict
        from personal_finance_agent.llm import FakeLLMClient, ModelResponse, ModelTimeoutError, ModelUnavailableError
        from tests.support import standard_transactions

        question = "How much did I spend in August?"
        rows = standard_transactions()
        local = answer(question, rows).response
        tool = ModelResponse.tool_call_request(name="spending_summary", arguments={"period": "2025-08"})
        bad = ModelResponse.tool_call_request(name="no_such_tool", arguments={})
        scripts = {
            "overloaded": [ModelUnavailableError("503 high demand")],
            "timeout after one step": [tool, ModelTimeoutError("timed out")],
            "invalid twice": [bad, bad],
        }
        for label, script in scripts.items():
            with self.subTest(label):
                state = answer(question, rows, FakeLLMClient(script))
                payload = state_to_dict(state)
                self.assertTrue(state.response.startswith(local))
                self.assertIn("without it", state.response)
                self.assertNotIn("503", state.response)
                self.assertEqual(payload["response_status"], "verified")
                self.assertEqual(payload["termination_reason"], "model_fallback")
                self.assertTrue(payload["errors"])  # the cause stays in the details

    def test_working_model_is_not_replaced(self) -> None:
        from personal_finance_agent.cli import answer
        from personal_finance_agent.llm import FakeLLMClient, ModelResponse
        from tests.support import standard_transactions

        fake = FakeLLMClient([
            ModelResponse.tool_call_request(name="spending_summary", arguments={"period": "2025-08"}),
            ModelResponse.final_response(content="You spent USD 400.00."),
        ])
        state = answer("How much did I spend in August?", standard_transactions(), fake)
        self.assertEqual(state.response, "You spent USD 400.00.")


class TestObservabilityFlags(CLITestCase):
    def test_verbose_logs_events_to_stderr_only(self) -> None:
        code, out, err = _run(["ask", "How much did I spend in August?", "-v"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("execution_completed: execution completed: verified", err)
        self.assertNotIn("execution_completed", out)
        self.assertNotIn("How much did I spend", err)  # request text redacted

    def test_quiet_by_default(self) -> None:
        _, _, err = _run(["ask", "How much did I spend in August?"])
        self.assertNotIn("execution_", err)

    def test_log_file_and_json_share_execution_id(self) -> None:
        log = Path(self._dir.name) / "events.jsonl"
        code, out, _ = _run(["ask", "How much did I spend in August?", "--json",
                             "--log-file", str(log)])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        events = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual({e["execution_id"] for e in events}, {payload["execution_id"]})
        self.assertIsNotNone(payload["duration_ms"])
        self.assertEqual(payload["error_categories"], [])

    def test_environment_supplies_csv(self) -> None:
        path = self.write_csv(HEADER + GOOD_ROWS)
        with patch.dict(os.environ, {"PFA_CSV": path}):
            code, out, err = _run(["ask", "How much did I spend in March?"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("EUR 92.10", out)
        self.assertNotIn("sample data", err)

    def test_flag_beats_environment(self) -> None:
        path = self.write_csv(HEADER + GOOD_ROWS)
        with patch.dict(os.environ, {"PFA_CSV": "/nonexistent.csv"}):
            code, _, _ = _run(["ask", "How much did I spend in March?", "--csv", path])
        self.assertEqual(code, EXIT_OK)

    def test_invalid_environment_is_a_clear_error(self) -> None:
        with patch.dict(os.environ, {"PFA_PROVIDER": "openai"}):
            code, _, err = _run(["ask", "How much did I spend in August?"])
        self.assertEqual(code, EXIT_INPUT_ERROR)
        self.assertIn("configuration: provider must be one of", err)

    def test_error_category_shown(self) -> None:
        from personal_finance_agent.runtime.tools import ToolError

        with patch("personal_finance_agent.runtime.agent.execute_tool",
                   side_effect=ToolError("bad period")):
            _, out, _ = _run(["ask", "How much did I spend in August?"])
        self.assertIn("error   [tool] spending_summary: bad period", out)


class TestLLMFactory(unittest.TestCase):
    def test_defaults_and_unknown_provider(self) -> None:
        from personal_finance_agent.llm.factory import create_llm_client

        client = create_llm_client("ollama")
        self.assertIn("qwen3:1.7b", client.model_identifier)
        with self.assertRaises(ValueError):
            create_llm_client("nope")


if __name__ == "__main__":
    unittest.main()
