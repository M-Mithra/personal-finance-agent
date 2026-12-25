"""Milestone 7: execution ids, structured events, error categories, safe logs."""

from __future__ import annotations

import io
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from personal_finance_agent.llm import FakeLLMClient
from personal_finance_agent.observability import (
    EVENT_LOGGER_NAME,
    configure_logging,
    reset_logging,
)
from personal_finance_agent.runtime.agent import run
from personal_finance_agent.runtime.checks import TRUST_FAILED
from personal_finance_agent.runtime.llm_loop import run_llm_loop
from personal_finance_agent.runtime.state import ErrorCategory, ResponseStatus
from personal_finance_agent.runtime.tools import ToolError

from tests.support import standard_transactions

QUESTION = "How much did I spend in August 2025?"


def _events(cm) -> list[dict]:
    return [record.pfa_event | {"message": record.getMessage()} for record in cm.records]


class ObservabilityTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.transactions = standard_transactions()
        self.addCleanup(reset_logging)


class TestExecutionTracking(ObservabilityTestCase):
    def test_each_run_has_unique_id_and_timing(self) -> None:
        first = run(QUESTION, self.transactions)
        second = run(QUESTION, self.transactions)
        self.assertNotEqual(first.execution_id, second.execution_id)
        self.assertEqual(len(first.execution_id), 32)
        self.assertIsNotNone(first.started_at)
        self.assertGreaterEqual(first.duration_ms, 0)
        self.assertEqual(first.execution_mode, "deterministic")

    def test_events_cover_lifecycle_with_structured_fields(self) -> None:
        with self.assertLogs(EVENT_LOGGER_NAME, level="INFO") as cm:
            state = run(QUESTION, self.transactions)
        events = _events(cm)
        self.assertTrue(all(e["execution_id"] == state.execution_id for e in events))
        names = [e["event"] for e in events]
        self.assertEqual(names[0], "execution_started")
        self.assertEqual(names[-1], "execution_completed")
        for stage in ("received", "understand", "plan", "execute", "verify", "respond"):
            self.assertIn(stage, names)
        by_name = {e["event"]: e for e in events}
        self.assertEqual(by_name["understand"]["intent"], "spending_summary")
        self.assertEqual(by_name["understand"]["periods"], ["2025-08"])
        self.assertEqual(by_name["execute"]["params"], {"period": "2025-08"})
        self.assertEqual(by_name["verify"]["trust"], "verified")
        summary = by_name["execution_completed"]
        self.assertEqual(summary["status"], "verified")
        self.assertEqual(summary["verification"], {"verified": 1})
        self.assertEqual(summary["error_categories"], [])
        self.assertIsNotNone(summary["duration_ms"])

    def test_events_never_contain_transactions(self) -> None:
        with self.assertLogs(EVENT_LOGGER_NAME, level="INFO") as cm:
            run(QUESTION, self.transactions)
        dumped = json.dumps(_events(cm))
        for transaction in self.transactions:
            self.assertNotIn(transaction.description, dumped)

    def test_request_text_is_redacted_by_default(self) -> None:
        secret = "How much did I spend at Secret Clinic in August 2025?"
        with self.assertLogs(EVENT_LOGGER_NAME, level="INFO") as cm:
            run(secret, self.transactions)
        dumped = json.dumps(_events(cm))
        self.assertNotIn("Secret Clinic", dumped)
        self.assertIn("[request]", dumped)

    def test_request_text_can_be_included_explicitly(self) -> None:
        configure_logging("WARNING", include_request_text=True, stream=io.StringIO())
        with self.assertLogs(EVENT_LOGGER_NAME, level="INFO") as cm:
            run(QUESTION, self.transactions)
        self.assertIn(QUESTION, json.dumps(_events(cm)))

    def test_llm_loop_is_tracked(self) -> None:
        client = FakeLLMClient([
            FakeLLMClient.tool_call("spending_summary", {"period": "2025-08"}),
            FakeLLMClient.final_response("done"),
        ])
        with self.assertLogs(EVENT_LOGGER_NAME, level="INFO") as cm:
            state = run_llm_loop(QUESTION, self.transactions, client)
        events = _events(cm)
        self.assertEqual(state.execution_mode, "llm")
        self.assertEqual(events[0]["config"]["max_model_steps"], 6)
        self.assertEqual(events[-1]["event"], "execution_completed")
        self.assertEqual(events[-1]["mode"], "llm")


class TestErrorCategories(ObservabilityTestCase):
    def test_unexpected_exception_is_contained(self) -> None:
        with patch("personal_finance_agent.runtime.agent.execute_tool",
                   side_effect=RuntimeError("boom")), \
             self.assertLogs("personal_finance_agent", level="ERROR"):
            state = run(QUESTION, self.transactions)
        self.assertEqual(state.response_status, ResponseStatus.ERROR)
        self.assertEqual([r.category for r in state.error_records], [ErrorCategory.UNEXPECTED])
        self.assertIn(state.execution_id, state.response)
        self.assertNotIn("boom", state.response)  # details go to logs, not the user
        self.assertIsNotNone(state.duration_ms)

    def test_unexpected_exception_in_llm_loop_is_contained(self) -> None:
        client = MagicMock()
        client.model_identifier = "mock"
        client.complete.side_effect = RuntimeError("provider bug")
        with self.assertLogs("personal_finance_agent", level="ERROR"):
            state = run_llm_loop(QUESTION, self.transactions, client)
        self.assertEqual(state.response_status, ResponseStatus.ERROR)
        self.assertEqual(state.error_records[-1].category, ErrorCategory.UNEXPECTED)

    def test_tool_error_category(self) -> None:
        with patch("personal_finance_agent.runtime.agent.execute_tool",
                   side_effect=ToolError("bad period")):
            state = run(QUESTION, self.transactions)
        record = state.error_records[0]
        self.assertEqual(record.category, ErrorCategory.TOOL)
        self.assertEqual(record.action, "spending_summary")

    def test_verification_failure_category(self) -> None:
        with patch("personal_finance_agent.runtime.agent.verify_for",
                   return_value=(TRUST_FAILED, None)):
            state = run(QUESTION, self.transactions)
        self.assertEqual(state.response_status, ResponseStatus.FAILED_VERIFICATION)
        self.assertIn(ErrorCategory.VERIFICATION, [r.category for r in state.error_records])

    def test_model_error_category(self) -> None:
        state = run_llm_loop(QUESTION, self.transactions, FakeLLMClient([]))
        self.assertIn(ErrorCategory.MODEL, [r.category for r in state.error_records])

    def test_grounding_failure_is_verification_category(self) -> None:
        client = FakeLLMClient([
            FakeLLMClient.tool_call("spending_summary", {"period": "2025-08"}),
            FakeLLMClient.final_response("You spent USD 99999.99."),
        ])
        state = run_llm_loop(QUESTION, self.transactions, client)
        self.assertIn(ErrorCategory.VERIFICATION, [r.category for r in state.error_records])

    def test_errors_text_list_stays_in_sync(self) -> None:
        with patch("personal_finance_agent.runtime.agent.execute_tool",
                   side_effect=ToolError("bad period")):
            state = run(QUESTION, self.transactions)
        self.assertEqual(state.errors, [r.message for r in state.error_records])


class TestConfigureLogging(ObservabilityTestCase):
    def test_json_lines_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            configure_logging("WARNING", log_file=path, stream=io.StringIO())
            state = run(QUESTION, self.transactions)
            reset_logging()
            lines = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertTrue(lines)
        self.assertTrue(all(line["execution_id"] == state.execution_id for line in lines))
        self.assertEqual(lines[-1]["event"], "execution_completed")

    def test_console_quiet_at_warning(self) -> None:
        stream = io.StringIO()
        configure_logging("WARNING", stream=stream)
        run(QUESTION, self.transactions)
        self.assertEqual(stream.getvalue(), "")

    def test_console_text_at_info(self) -> None:
        stream = io.StringIO()
        configure_logging("INFO", stream=stream)
        state = run(QUESTION, self.transactions)
        self.assertIn(f"[{state.execution_id[:8]}] execution_completed", stream.getvalue())

    def test_reconfiguring_replaces_handlers(self) -> None:
        first, second = io.StringIO(), io.StringIO()
        configure_logging("INFO", stream=first)
        configure_logging("INFO", stream=second)
        run(QUESTION, self.transactions)
        self.assertEqual(first.getvalue(), "")
        self.assertNotEqual(second.getvalue(), "")
        package = logging.getLogger("personal_finance_agent")
        self.assertEqual(len([h for h in package.handlers if getattr(h, "_pfa_handler", False)]), 1)

    def test_invalid_settings(self) -> None:
        with self.assertRaises(ValueError):
            configure_logging("LOUD")
        with self.assertRaises(ValueError):
            configure_logging("INFO", log_format="xml")


if __name__ == "__main__":
    unittest.main()
