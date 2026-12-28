"""Web UI tax endpoints: packs, starters, the India sample, the report, and tax-aware Ask."""

from __future__ import annotations

import json
import unittest

from personal_finance_agent.tax.reported import load_reported, parse_reported
from personal_finance_agent.web.tax_api import (
    SAMPLE_REPORTED,
    TaxInputError,
    TaxInputs,
    inputs_from_json,
    read_inputs_files,
    sample_inputs,
)
from tests.test_web import REPO, ServerTestCase

JSON = {"Content-Type": "application/json"}


class TaxServerTestCase(ServerTestCase):
    def post(self, path: str, body: object):
        return self.request("POST", path, json.dumps(body).encode(), JSON)


class TestTaxReadEndpoints(TaxServerTestCase):
    def test_packs_carry_provenance(self) -> None:
        status, packs = self.request("GET", "/api/tax/packs")
        self.assertEqual(status, 200)
        ids = {p["id"] for p in packs}
        self.assertTrue({"IN-2025-26", "IN-2026-27", "US-2025", "US-2026", "UK-2025-26"} <= ids)
        india = next(p for p in packs if p["id"] == "IN-2025-26")
        self.assertEqual(india["currency"], "INR")
        self.assertTrue(india["sources"] and india["verified_on"])
        self.assertEqual(len(india["regimes"]), 2)

    def test_starter_profiles(self) -> None:
        status, starter = self.request("GET", "/api/tax/starter?jurisdiction=us")
        self.assertEqual(status, 200)
        self.assertEqual(starter["jurisdiction"], "US")
        status, body = self.request("GET", "/api/tax/starter?jurisdiction=FR")
        self.assertEqual(status, 400)
        self.assertIn("IN, US, UK", body["error"])

    def test_no_inputs_until_given(self) -> None:
        self.assertEqual(self.request("GET", "/api/tax/inputs"), (200, None))


class TestTaxSampleAndReport(TaxServerTestCase):
    def test_sample_loads_bank_data_and_inputs(self) -> None:
        status, body = self.post("/api/tax/sample", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["dataset"]["currency"], "INR")
        self.assertEqual(body["inputs"]["today"], "2026-12-28")
        self.assertIn("category,amount", body["inputs"]["reported_csv"])
        self.assertEqual(self.request("GET", "/api/tax/inputs")[1], body["inputs"])
        self.assertIsNotNone(self.app.tax)

    def test_report_matches_the_cli_figures(self) -> None:
        _, sample = self.post("/api/tax/sample", {})
        status, body = self.post("/api/tax/report", sample["inputs"])
        self.assertEqual(status, 200)
        report = body["report"]
        self.assertEqual(report["computation"]["regime"], "old")
        self.assertEqual(report["computation"]["total_tax"], "124710")
        self.assertEqual(report["computation"]["balance_due"], "-57690.00")
        self.assertEqual(report["verification"]["trust"], "verified")
        self.assertEqual(report["comparison"]["saving"], "32740")
        self.assertEqual(report["reported"]["credits_applied"], "2400")
        self.assertTrue(any(f["severity"] == "critical" for f in report["flags"]))
        self.assertTrue(body["markdown"].startswith("# Tax computation workpaper"))
        self.assertIn("Not legal or tax advice", body["markdown"])

    def test_report_without_bank_data_in_that_currency(self) -> None:
        # The loaded dataset is the USD spending sample; an India profile ignores it.
        status, body = self.post("/api/tax/report", {"profile": {
            "jurisdiction": "IN", "tax_year": "2025-26", "salary": {"gross": 1300000}}})
        self.assertEqual(status, 200)
        report = body["report"]
        self.assertEqual(report["comparison"]["recommended"], "new")
        self.assertEqual(report["comparison"]["positions"]["new"]["total_tax"], "26000")  # 87A marginal relief: 25,000 + 4% cess
        self.assertEqual(report["bank"]["transactions_in_period"], 0)

    def test_ask_uses_the_saved_tax_inputs(self) -> None:
        _, sample = self.post("/api/tax/sample", {})
        status, body = self.ask("Which ITR should I file?")
        self.assertEqual(status, 200)
        self.assertEqual(body["intent"], "tax_form")
        self.assertIn("ITR", body["response"])
        status, body = self.ask("When is the last date to file?")
        self.assertEqual(body["intent"], "tax_deadlines")

    def test_spending_questions_still_go_to_the_spending_agent(self) -> None:
        self.post("/api/tax/sample", {})
        status, body = self.ask("How much did I spend in March 2026?")
        self.assertEqual(status, 200)
        self.assertNotEqual(body["intent"].split("_")[0], "tax")

    def test_bad_inputs_are_clear_and_keep_the_previous_inputs(self) -> None:
        _, sample = self.post("/api/tax/sample", {})
        cases = [
            ({"profile": "IN"}, "JSON object"),
            ({"profile": {"jurisdiction": "IN", "bogus": 1}}, "bogus"),
            ({"profile": {"jurisdiction": "IN"}, "today": "28/12/2026"}, "YYYY-MM-DD"),
            ({"profile": {"jurisdiction": "IN"}, "reported_csv": "a,b\n1,2"}, "category,amount"),
            ({"profile": {"jurisdiction": "IN", "tax_year": "1999-00"}}, "1999"),
        ]
        for body, expected in cases:
            with self.subTest(expected=expected):
                status, error = self.post("/api/tax/report", body)
                self.assertEqual(status, 422)
                self.assertIn(expected, error["error"])
                self.assertNotIn("profile: profile", error["error"].lower())
        self.assertEqual(self.request("GET", "/api/tax/inputs")[1], sample["inputs"])

    def test_tax_posts_are_origin_checked(self) -> None:
        status, _ = self.request("POST", "/api/tax/report", b"{}",
                                 {**JSON, "Origin": "https://evil.example"})
        self.assertEqual(status, 403)


class TestTaxApiModule(unittest.TestCase):
    def test_parse_reported_matches_load_reported(self) -> None:
        self.assertEqual(parse_reported(SAMPLE_REPORTED.read_text(encoding="utf-8")),
                         load_reported(SAMPLE_REPORTED))
        self.assertEqual(len(parse_reported("﻿category,amount\nsalary,10\n")), 1)

    def test_inputs_from_json_validation(self) -> None:
        with self.assertRaises(TaxInputError):
            inputs_from_json({"profile": {}, "reported_csv": 5})
        with self.assertRaises(TaxInputError):
            inputs_from_json({"profile": {}, "reported_csv": "x" * 200_001})
        inputs = inputs_from_json({"profile": {"jurisdiction": "UK"}, "today": ""})
        self.assertIsNone(inputs.today)

    def test_serve_inputs_from_files(self) -> None:
        self.assertIsNone(read_inputs_files(None, None, None))
        inputs = read_inputs_files(REPO / "examples" / "tax" / "india_profile.json", SAMPLE_REPORTED, "2026-12-28")
        self.assertEqual(inputs, sample_inputs())
        self.assertIsInstance(inputs, TaxInputs)
        with self.assertRaises(TaxInputError):
            read_inputs_files(REPO / "missing.json", None, None)


if __name__ == "__main__":
    unittest.main()
