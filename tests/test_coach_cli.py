"""Everything the page can do, from the command line and MCP. All data is made up."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_finance_agent.cli import main
from personal_finance_agent.coach_chat import _clean
from tests.test_mcp_server import MCPTestCase

HEAD = "transaction_id,date,description,merchant,amount,direction,category,currency\n"
BANK = HEAD + """a1,2025-08-01,Salary,Acme,3000.00,income,,USD
a2,2025-08-03,Rent,Flat,900.00,expense,Housing,USD
a3,2025-08-09,Cafe,Corner Cafe,120.00,expense,Dining,USD
a4,2025-08-20,To savings,Pocket,415.00,expense,,USD
a5,2025-09-01,Salary,Acme,3000.00,income,,USD
a6,2025-09-03,Rent,Flat,900.00,expense,Housing,USD
a7,2025-09-11,Cafe,Corner Cafe,180.00,expense,Dining,USD
a8,2025-09-30,Bus,City Bus,20.00,expense,Transport,USD
"""
SECOND = HEAD + "b1,2025-08-21,From bank,Me,415.00,income,,USD\nb2,2025-09-05,Shoes,Shoe Shop,75.00,expense,Shopping,USD\n"


class Files(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.bank, self.second = self.dir / "bank.csv", self.dir / "second.csv"
        self.bank.write_text(BANK)
        self.second.write_text(SECOND)
        env = patch.dict(os.environ, {"PERSONAL_FINANCE_AGENT_HOME": str(self.dir / "home")})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *args: object, code: int = 0) -> dict:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = main([str(a) for a in args])
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        self.err = err.getvalue()
        return json.loads(out.getvalue()) if out.getvalue().startswith("{") else {}


class TestCommandLine(Files):
    def test_several_files_and_the_same_money(self) -> None:
        both = ("--csv", self.bank, "--csv", self.second)
        first = self.run_cli("moves", *both)
        self.assertEqual((first["transactions"], len(first["moves"]), first["moves"][0]["same"]), (10, 1, None))
        move = first["moves"][0]["id"]
        question = ("ask", "How much did I spend in August 2025?", "--json")
        self.assertIn("1435.00", self.run_cli(*question, *both)["response"])
        self.assertIn(move, self.err)
        self.run_cli("moves", *both, "--same", move)
        self.assertIn("1020.00", self.run_cli(*question, *both)["response"])
        self.assertIn("1020.00", self.run_cli(*question, "--csv", self.second, "--csv", self.bank)["response"])  # any order
        self.run_cli("moves", *both, "--forget", move)
        self.assertIn("1435.00", self.run_cli(*question, *both)["response"])
        self.run_cli("moves", *both, "--same", "nothing", code=1)
        self.run_cli("moves", "--csv", self.bank, code=1)

    def test_follow_up_and_spelling(self) -> None:
        reply = self.run_cli("ask", "and in August?", "--previous", "How much did I spend in September 2025?", "--csv", self.bank, "--json")
        self.assertIn("1435.00", reply["response"])
        self.assertIn("August", reply["understood_as"])
        reply = self.run_cli("ask", "how much did i spend on dinning in september 2025", "--csv", self.bank, "--json")
        self.assertIn("180.00", reply["response"])

    def test_every_lookup(self) -> None:
        for tool, extra in {"story": (), "month_overview": (), "find_payments": ("--name", "cafe"), "regular_and_upcoming": (),
                            "goals": (), "savings_plan": ("--target", "2000"), "what_if": ("--name", "Dining", "--percent-less", "50"),
                            "calculate": ("--operation", "add", "--a", "415", "--b", "20.50")}.items():
            with self.subTest(tool):
                reply = self.run_cli("coach", tool, "--csv", self.bank, *extra)
                self.assertEqual(reply["tool"], tool)
                self.assertTrue(reply["result"])
                if tool == "find_payments":
                    self.assertEqual(reply["result"]["total"], "300.00")
                if tool == "calculate":
                    self.assertEqual(reply["result"]["result"], "435.50")
        self.assertIn("no data for", self.run_cli("coach", "month_overview", "--month", "2020-01", "--csv", self.bank, code=1)["problem"])
        self.assertIn("missing", self.run_cli("coach", "what_if", "--csv", self.bank, code=1)["problem"])

    def test_goals_are_kept_until_removed(self) -> None:
        self.run_cli("goals", "--csv", self.bank, "--set", "group:Dining=150", "--set", "save=1,000")
        self.run_cli("goals", "--csv", self.bank, "--set", "group:dining=160")
        reply = self.run_cli("coach", "goals", "--csv", self.bank)["result"]["goals"]
        self.assertEqual({g["kind"]: (g["goal"], g["status"]) for g in reply}, {"group": ("160.00", "over the limit"), "save": ("1000.00", "kept")})
        self.assertEqual((self.dir / "home" / "goals.json").stat().st_mode & 0o077, 0)
        self.assertEqual(len(self.run_cli("goals", "--remove", "save")["goals"]), 1)
        self.run_cli("goals", "--remove", "save", code=1)
        self.run_cli("goals", "--csv", self.bank, "--set", "Dining", code=1)
        (self.dir / "home" / "goals.json").write_text("not json")
        self.run_cli("goals", code=1)


class TestOverMCP(Files, MCPTestCase):
    def setUp(self) -> None:
        Files.setUp(self)
        MCPTestCase.setUp(self)
        self.state.roots = (self.dir,)

    def test_files_goals_and_lookups(self) -> None:
        paths = [str(self.bank), str(self.second)]
        loaded = self.ok("load_data", paths=paths)
        move = loaded["same_money_questions"][0]["id"]
        self.assertEqual(self.ok("load_data", paths=paths, same_money=[move])["same_money_questions"], [])
        self.assertFalse((self.dir / "home").exists())  # the server saves nothing
        self.assertIn("1020.00", self.ok("ask", question="and August?", previous="How much did I spend in September 2025?")["response"])
        goals = [{"kind": "group", "name": "Dining", "amount": "150", "currency": "USD"}]
        self.assertEqual(self.ok("check_goals", goals=goals)["goals"][0]["status"], "over the limit")
        self.assertEqual(self.ok("find_payments", name="cafe")["total"], "300.00")
        for name, arguments in (("month_story", {}), ("whats_next", {}), ("savings_plan", {"target": 2000}),
                                ("what_if", {"name": "Dining", "percent_less": 30}), ("calculate", {"operation": "add", "a": "1", "b": "2"})):
            with self.subTest(name):
                self.assertTrue(self.ok(name, **arguments))
        for name, arguments in (("load_data", {"paths": paths, "same_money": ["x"]}), ("load_data", {"paths": [*paths, "/etc/hosts"]}),
                                ("load_data", {"paths": "x"}), ("check_goals", {"goals": [{"kind": "x"}]}), ("what_if", {"name": "Rent"})):
            with self.subTest(name, arguments=arguments):
                self.assertTrue(self.call(name, **arguments)["isError"])


class TestCleaning(unittest.TestCase):
    def test_a_written_out_tool_call_is_not_shown(self) -> None:
        self.assertEqual(_clean("Here is a button.\n\npropose_goal(kind='group', name='Dining', amount='80.00')"), "Here is a button.")
