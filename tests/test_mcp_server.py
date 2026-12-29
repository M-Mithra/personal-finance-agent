"""MCP server: protocol handling, file-access limits, and the spending and tax tools."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_finance_agent.cli import load_transactions
from personal_finance_agent.config import AppConfig
from personal_finance_agent.mcp_server import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSIONS,
    TOOLS,
    MCPServer,
    ServerState,
    serve,
)

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "data" / "sample"


def make_state(*roots: Path) -> ServerState:
    return ServerState(AppConfig(), load_transactions(None), "Sample data", roots or (REPO,), log=io.StringIO())


class MCPTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.state = make_state()
        self.server = MCPServer(self.state)
        self.next_id = 0

    def rpc(self, method: str, params: dict | None = None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        return self.server.handle(message)

    def call(self, name: str, /, **arguments):
        response = self.rpc("tools/call", {"name": name, "arguments": arguments})
        self.assertIn("result", response, response)
        return response["result"]

    def ok(self, name: str, /, **arguments):
        result = self.call(name, **arguments)
        self.assertFalse(result["isError"], result["content"][0]["text"])
        return result.get("structuredContent", result["content"][0]["text"])


class TestProtocol(MCPTestCase):
    def test_initialize_negotiates_version(self) -> None:
        for requested, expected in (("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"),
                                    ("1999-01-01", PROTOCOL_VERSIONS[0]), (None, PROTOCOL_VERSIONS[0])):
            with self.subTest(requested=requested):
                result = self.rpc("initialize", {"protocolVersion": requested, "capabilities": {},
                                                 "clientInfo": {"name": "test", "version": "1"}})["result"]
                self.assertEqual(result["protocolVersion"], expected)
                self.assertEqual(result["capabilities"], {"tools": {"listChanged": False}})
                self.assertEqual(result["serverInfo"]["name"], "personal-finance-agent")
                self.assertIn("Not legal or tax advice", result["instructions"])
                self.assertIn("leaves their computer", result["instructions"])

    def test_notifications_get_no_reply(self) -> None:
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertTrue(self.server.initialized)
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                              "params": {"requestId": 1}}))
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "tools/call"}))  # notification: no reply

    def test_ping_and_errors(self) -> None:
        self.assertEqual(self.rpc("ping")["result"], {})
        self.assertEqual(self.rpc("resources/list")["error"]["code"], METHOD_NOT_FOUND)
        self.assertEqual(self.server.handle({"id": 1, "method": "ping"})["error"]["code"], INVALID_REQUEST)
        self.assertEqual(self.server.handle("nonsense")["error"]["code"], INVALID_REQUEST)
        self.assertEqual(self.rpc("tools/call", {"name": "nope"})["error"]["code"], INVALID_PARAMS)
        self.assertEqual(self.rpc("tools/call", {"name": "ask", "arguments": [1]})["error"]["code"], INVALID_PARAMS)
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "id": 9, "result": {}}))  # stray response

    def test_batch(self) -> None:
        replies = self.server.handle([{"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                      {"jsonrpc": "2.0", "method": "notifications/initialized"},
                                      {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}])
        self.assertEqual([r["id"] for r in replies], [1, 2])
        self.assertEqual(self.server.handle([])["error"]["code"], INVALID_REQUEST)

    def test_tool_listing_is_well_formed(self) -> None:
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], [t.name for t in TOOLS])
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                schema = tool["inputSchema"]
                self.assertEqual(schema["type"], "object")
                self.assertFalse(schema["additionalProperties"])
                self.assertTrue(set(schema.get("required", [])) <= set(schema["properties"]))
                self.assertTrue(tool["annotations"]["readOnlyHint"])
                self.assertFalse(tool["annotations"]["openWorldHint"])
                self.assertGreater(len(tool["description"]), 40)

    def test_unexpected_exception_is_contained(self) -> None:
        with patch("personal_finance_agent.mcp_server.month_overview", side_effect=RuntimeError("boom")):
            response = self.rpc("tools/call", {"name": "month_overview", "arguments": {"month": "2025-09"}})
        self.assertEqual(response["error"]["code"], -32603)
        self.assertNotIn("boom", response["error"]["message"])
        self.assertIn("RuntimeError", self.state.log.getvalue())
        self.assertEqual(self.rpc("ping")["result"], {})

    def test_unknown_arguments_are_tool_errors(self) -> None:
        result = self.call("dataset_summary", surprise=1)
        self.assertTrue(result["isError"])
        self.assertIn("surprise", result["content"][0]["text"])


class TestStdio(unittest.TestCase):
    def test_serve_writes_only_protocol_lines(self) -> None:
        state = make_state()
        stdin = io.StringIO("\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            "",
            "{not json",
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "ask", "arguments": {"question": "How much did I spend in September 2025?"}}}),
        ]) + "\n")
        stdout = io.StringIO()
        self.assertEqual(serve(state, stdin, stdout), 0)
        lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([line.get("id") for line in lines], [1, None, 2])
        self.assertEqual(lines[1]["error"]["code"], PARSE_ERROR)
        answer = lines[2]["result"]["structuredContent"]
        self.assertEqual(answer["response_status"], "verified")
        self.assertIn("3162.20", answer["response"])
        self.assertIn("MCP server", state.log.getvalue())

    def test_cli_subprocess(self) -> None:
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        run = subprocess.run([sys.executable, "-m", "personal_finance_agent", "mcp"], cwd=REPO,
                             input="".join(json.dumps(m) + "\n" for m in messages),
                             capture_output=True, text=True, timeout=60,
                             env={**os.environ, "PYTHONPATH": str(REPO / "src")})
        self.assertEqual(run.returncode, 0, run.stderr)
        replies = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(len(replies[1]["result"]["tools"]), len(TOOLS))


class TestFileAccess(MCPTestCase):
    def test_paths_outside_the_roots_are_refused(self) -> None:
        for path in ("/etc/passwd", "../../outside.csv", str(Path.home() / ".ssh" / "id_rsa")):
            with self.subTest(path=path):
                result = self.call("load_data", path=path)
                self.assertTrue(result["isError"])
                self.assertIn("outside the allowed folders", result["content"][0]["text"])
        self.assertEqual(self.state.source_name, "Sample data")

    def test_symlink_out_of_a_root_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as inside, tempfile.TemporaryDirectory() as outside:
            secret = Path(outside) / "secret.csv"
            secret.write_text((SAMPLE / "transactions.csv").read_text())
            (Path(inside) / "link.csv").symlink_to(secret)
            server = MCPServer(make_state(Path(inside).resolve()))
            reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "load_data", "arguments": {"path": "link.csv"}}})
            self.assertTrue(reply["result"]["isError"])
            self.assertIn("outside the allowed folders", reply["result"]["content"][0]["text"])

    def test_relative_csv_and_statements(self) -> None:
        loaded = self.ok("load_data", path="data/sample/transactions.csv")
        self.assertEqual(loaded["source"], "transactions.csv")
        statement = self.ok("load_data", path="data/sample/statement.pdf")
        self.assertEqual(statement["kind"], "statement")
        broken = self.call("load_data", path="data/sample/statement_broken.pdf")
        self.assertTrue(broken["isError"])
        self.assertIn("does not reconcile", broken["content"][0]["text"])
        self.assertEqual(self.state.source_name, "statement.pdf")
        missing = self.call("load_data", path="data/sample/nope.csv")
        self.assertIn("no file at", missing["content"][0]["text"])
        both = self.call("load_data", path="x.csv", sample="spending")
        self.assertTrue(both["isError"])


class TestSpendingTools(MCPTestCase):
    def test_month_overview_is_verified(self) -> None:
        overview = self.ok("month_overview", month="2025-09")
        self.assertEqual(overview["summary"], {"total": "3162.20", "count": 29, "trust": "verified"})
        bad = self.call("month_overview", month="2030-01")
        self.assertTrue(bad["isError"])
        self.assertIn("2025-08, 2025-09", bad["content"][0]["text"])

    def test_ask_answers_and_declines(self) -> None:
        answer = self.ok("ask", question="Compare August and September 2025")
        self.assertEqual(answer["response_status"], "verified")
        self.assertTrue(answer["evidence"])
        declined = self.ok("ask", question="Should I invest in stocks?")
        self.assertEqual(declined["response_status"], "unsupported")
        self.assertTrue(self.call("ask", question="")["isError"])
        self.assertTrue(self.call("ask", question="x" * 501)["isError"])

    def test_dataset_summary(self) -> None:
        summary = self.ok("dataset_summary")
        self.assertEqual(summary["months"], ["2025-08", "2025-09"])
        self.assertFalse(summary["tax_inputs_loaded"])


class TestTaxTools(MCPTestCase):
    def test_india_sample_end_to_end(self) -> None:
        loaded = self.ok("load_data", sample="tax_india")
        self.assertTrue(loaded["tax_inputs_loaded"])
        summary = self.ok("tax_report")
        self.assertEqual(summary["trust"], "verified")
        self.assertEqual(summary["total_tax"], "124710")
        self.assertEqual(summary["balance_due"], "-57690.00")
        self.assertEqual(set(summary["positions"]), {"new", "old"})
        self.assertEqual(summary["form"], "ITR-1 (Sahaj)")
        self.assertTrue(any(f["severity"] == "critical" for f in summary["flags"]))
        self.assertIn("Not legal or tax advice", summary["disclaimer"])
        flags = self.ok("tax_report", section="reported")
        self.assertEqual(flags["reported"]["credits_applied"], "2400")
        everything = self.ok("tax_report", section="all")
        self.assertIn("plan", everything)
        markdown = self.ok("tax_report", section="flags", format="markdown")
        self.assertTrue(markdown.startswith("# Tax computation workpaper"))
        self.assertIn("## 6.", markdown)
        self.assertNotIn("## 2.", markdown)
        self.assertIn("Not legal or tax advice", markdown)
        form = self.ok("ask", question="Which ITR should I file?")
        self.assertEqual(form["intent"], "tax_form")

    def test_profile_object_and_paths(self) -> None:
        starter = self.ok("tax_starter_profile", jurisdiction="UK")["profile"]
        starter["salary"] = {"gross": 95000, "tax_withheld": 25000}
        uk = self.ok("tax_report", profile=starter, today="2026-12-28")
        self.assertEqual(uk["currency"], "GBP")
        self.assertEqual(uk["trust"], "verified")
        from_file = self.ok("tax_report", profile_path="examples/tax/india_profile.json",
                            reported_path="examples/tax/india_ais.csv", today="2026-12-28")
        self.assertEqual(from_file["pack"]["id"], "IN-2025-26")
        refused = self.call("tax_report", profile_path="/etc/hosts")
        self.assertIn("outside the allowed folders", refused["content"][0]["text"])

    def test_bad_tax_input(self) -> None:
        cases = [
            ({}, "give a profile"),
            ({"profile": {"jurisdiction": "IN", "bogus": 1}}, "bogus"),
            ({"profile": {"jurisdiction": "IN"}, "section": "taxes"}, "section must be"),
            ({"profile": {"jurisdiction": "IN"}, "format": "pdf"}, "format must be"),
            ({"profile": {"jurisdiction": "IN"}, "today": "28-12-2026"}, "YYYY-MM-DD"),
            ({"profile": {"jurisdiction": "ZZ"}}, "ZZ"),
            ({"profile": {}, "profile_path": "x.json"}, "not both"),
        ]
        for arguments, expected in cases:
            with self.subTest(expected=expected):
                result = self.call("tax_report", **arguments)
                self.assertTrue(result["isError"])
                self.assertIn(expected, result["content"][0]["text"])
        self.assertTrue(self.call("tax_starter_profile", jurisdiction="FR")["isError"])

    def test_packs(self) -> None:
        result = self.call("tax_packs")
        packs = json.loads(result["content"][0]["text"])
        self.assertNotIn("structuredContent", result)  # a list: text only
        self.assertTrue({"IN-2025-26", "US-2025", "UK-2025-26", "AU-2025-26"} <= {p["id"] for p in packs})


if __name__ == "__main__":
    unittest.main()
