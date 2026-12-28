"""Tax advisor (agent answers), the full report/workpaper, and the `tax` CLI."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from personal_finance_agent.cli import load_transactions, main
from personal_finance_agent.runtime.state import Intent, ResponseStatus, TrajectoryStage
from personal_finance_agent.tax.advisor import answer_tax, classify_tax_intent, is_tax_question
from personal_finance_agent.tax.profile import load_profile, profile_from_dict
from personal_finance_agent.tax.report import build_tax_report, choose_pack, format_money
from personal_finance_agent.tax.reported import load_reported

ROOT = Path(__file__).resolve().parents[1]
INDIA_CSV = str(ROOT / "data" / "sample" / "tax_india_transactions.csv")
INDIA_PROFILE = str(ROOT / "examples" / "tax" / "india_profile.json")
INDIA_AIS = str(ROOT / "examples" / "tax" / "india_ais.csv")
TODAY = dt.date(2026, 12, 28)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class RoutingTests(unittest.TestCase):
    def test_tax_questions_detected(self):
        for question in ("How much tax do I owe?", "Old or new regime?", "Which ITR should I file?",
                         "Can I claim 80C?", "Is my Form 16 right?", "What about my 1099s?"):
            self.assertTrue(is_tax_question(question), question)

    def test_spending_questions_not_detected(self):
        for question in ("How much did I spend in August?", "Show my refunds", "Largest expenses last month",
                         "Compare September with August"):
            self.assertFalse(is_tax_question(question), question)
            self.assertFalse(is_tax_question(question, has_profile=True), question)

    def test_profile_context_widens_routing(self):
        self.assertFalse(is_tax_question("When is the last date to file?"))
        self.assertTrue(is_tax_question("When is the last date to file?", has_profile=True))
        self.assertTrue(is_tax_question("Any red flags?", has_profile=True))

    def test_intents(self):
        cases = {
            "Should I choose the old or new regime?": Intent.TAX_REGIME,
            "Which ITR form applies to me?": Intent.TAX_FORM,
            "Do I owe advance tax interest under 234C?": Intent.TAX_ADVANCE,
            "What is the last date for a belated return?": Intent.TAX_DEADLINES,
            "Does my AIS match my return?": Intent.TAX_RECONCILE,
            "Will I get a tax notice for cash deposits?": Intent.TAX_COMPLIANCE,
            "How can I save tax?": Intent.TAX_SAVING,
            "What documents do I need for my tax return?": Intent.TAX_DOCUMENTS,
            "What deductions am I claiming?": Intent.TAX_DEDUCTIONS,
            "How much tax do I owe?": Intent.TAX_LIABILITY,
        }
        for question, intent in cases.items():
            self.assertEqual(classify_tax_intent(question), intent, question)


class AdvisorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.transactions = load_transactions(INDIA_CSV).transactions
        cls.profile = load_profile(INDIA_PROFILE)
        cls.reported = load_reported(INDIA_AIS)

    def ask(self, question, **kwargs):
        kwargs.setdefault("profile", self.profile)
        return answer_tax(question, self.transactions, reported=self.reported, today=TODAY, **kwargs)

    def test_liability_answer_is_verified_and_grounded(self):
        state = self.ask("How much tax do I owe?")
        self.assertEqual(state.response_status, ResponseStatus.VERIFIED)
        self.assertEqual(state.intent, Intent.TAX_LIABILITY)
        self.assertIn("Rs 1,24,710", state.response)
        self.assertIn("refund of Rs 57,690", state.response)
        self.assertIn("Due in 3 day(s)", state.response)
        self.assertEqual(state.verification_records[0].trust, "verified")
        self.assertEqual(state.execution_mode, "tax")
        stages = [entry.stage for entry in state.trajectory]
        for stage in (TrajectoryStage.UNDERSTAND, TrajectoryStage.PLAN, TrajectoryStage.EXECUTE,
                      TrajectoryStage.VERIFY, TrajectoryStage.RESPOND):
            self.assertIn(stage, stages)
        self.assertIsNotNone(state.duration_ms)

    def test_regime_answer(self):
        state = self.ask("Old or new regime?")
        self.assertIn("cheaper by Rs 32,740", state.response)

    def test_without_profile_is_incomplete_and_makes_no_refund_claim(self):
        state = answer_tax("How much tax do I owe?", self.transactions, today=TODAY)
        self.assertEqual(state.response_status, ResponseStatus.INCOMPLETE)
        self.assertNotIn("refund of", state.response)
        self.assertIn("salary is missing", state.response)

    def test_profile_without_salary_is_complete(self):
        pensioner = profile_from_dict({"jurisdiction": "IN", "tax_year": "2025-26", "age": 70,
                                       "pension_income": 900000})
        state = answer_tax("How much tax do I owe?", (), profile=pensioner, today=TODAY)
        self.assertEqual(state.response_status, ResponseStatus.VERIFIED)

    def test_unknown_jurisdiction_asks(self):
        from personal_finance_agent.models import Direction, Transaction
        euro = [Transaction("e1", dt.date(2025, 5, 1), Decimal(10), Direction.EXPENSE, "EUR", "x")]
        state = answer_tax("How much tax do I owe?", euro, today=TODAY)
        self.assertEqual(state.response_status, ResponseStatus.AMBIGUOUS)

    def test_bad_tax_year_is_an_input_error(self):
        profile = self.profile.with_updates(tax_year="1999-00")
        state = answer_tax("How much tax?", (), profile=profile, today=TODAY)
        self.assertEqual(state.response_status, ResponseStatus.ERROR)
        self.assertEqual(state.error_records[0].category.value, "input")


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        transactions = load_transactions(INDIA_CSV).transactions
        cls.report = build_tax_report(load_profile(INDIA_PROFILE), transactions, load_reported(INDIA_AIS), TODAY)

    def test_markdown_workpaper_sections(self):
        text = self.report.to_markdown()
        for heading in ("## 1. Filing position", "## 2. Computation", "## 3. Verification",
                        "## 4. From the bank statement", "## 5. Match with AIS / Form 26AS",
                        "## 6. Points to resolve", "## 7. Return to file", "## 8. Dates",
                        "## 9. Advance", "## 10. Tax planning", "## 11. Documents", "## Sources"):
            self.assertIn(heading, text)
        self.assertIn("Not legal or tax advice", text)
        self.assertIn("late fee of Rs 5,000", text)

    def test_json_round_trip(self):
        data = json.loads(json.dumps(self.report.to_dict()))
        self.assertEqual(data["verification"]["trust"], "verified")
        self.assertEqual(data["computation"]["total_tax"], "124710")
        self.assertEqual(data["pack"]["id"], "IN-2025-26")

    def test_choose_pack_is_the_year_being_filed(self):
        self.assertEqual(choose_pack(profile_from_dict({"jurisdiction": "IN"}), TODAY).id, "IN-2025-26")
        self.assertEqual(choose_pack(profile_from_dict({"jurisdiction": "US"}), TODAY).id, "US-2025")
        self.assertEqual(choose_pack(profile_from_dict({"jurisdiction": "UK"}), TODAY).id, "UK-2025-26")
        self.assertEqual(choose_pack(profile_from_dict({"jurisdiction": "IN", "tax_year": "2026-27"}), TODAY).id,
                         "IN-2026-27")

    def test_money_formatting(self):
        self.assertEqual(format_money(Decimal("12345678"), "INR"), "Rs 1,23,45,678")
        self.assertEqual(format_money(Decimal("-999"), "INR"), "-Rs 999")
        self.assertEqual(format_money(Decimal("1234.5"), "USD"), "$1,234.50")
        self.assertEqual(format_money(Decimal("10"), "XYZ"), "XYZ 10.00")


class TaxCLITests(unittest.TestCase):
    def test_full_report(self):
        code, out, _ = run_cli("tax", "--profile", INDIA_PROFILE, "--csv", INDIA_CSV, "--reported", INDIA_AIS,
                               "--today", "2026-12-28")
        self.assertEqual(code, 0)
        self.assertIn("# Tax computation workpaper", out)
        self.assertIn("Rs 1,24,710", out)

    def test_section_and_json(self):
        code, out, _ = run_cli("tax", "compare", "--profile", INDIA_PROFILE, "--today", "2026-12-28")
        self.assertEqual(code, 0)
        self.assertIn("## 1. Filing position", out)
        self.assertNotIn("## 2. Computation", out)
        code, out, _ = run_cli("tax", "forms", "--profile", INDIA_PROFILE, "--json", "--today", "2026-12-28")
        data = json.loads(out)
        self.assertEqual(data["forms"]["form"], "ITR-1")

    def test_regime_and_year_overrides(self):
        code, out, _ = run_cli("tax", "compute", "--profile", INDIA_PROFILE, "--regime", "new",
                               "--tax-year", "2026-27", "--json", "--today", "2026-12-28")
        data = json.loads(out)
        self.assertEqual(data["computation"]["regime"], "new")
        self.assertEqual(data["pack"]["id"], "IN-2026-27")

    def test_workpaper_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "wp.md")
            code, out, err = run_cli("tax", "--profile", INDIA_PROFILE, "-o", str(target), "--today", "2026-12-28")
            self.assertEqual(code, 0)
            self.assertIn("Tax computation workpaper", target.read_text())
            code, _, err = run_cli("tax", "--profile", INDIA_PROFILE, "-o", str(target))
            self.assertEqual(code, 1)
            self.assertIn("exists", err)

    def test_packs_init_classify(self):
        code, out, _ = run_cli("tax", "packs")
        self.assertIn("IN-2026-27", out)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "me.json")
            code, _, _ = run_cli("tax", "init", "--jurisdiction", "US", "-o", str(target))
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(target.read_text())["jurisdiction"], "US")
            load_profile(target)  # the starter profile is valid
        code, out, _ = run_cli("tax", "classify", "--csv", INDIA_CSV, "--jurisdiction", "IN")
        self.assertIn("tax_payment", out)

    def test_errors(self):
        code, _, err = run_cli("tax")
        self.assertEqual(code, 1)
        self.assertIn("--profile", err)
        code, _, err = run_cli("tax", "--profile", "missing.json")
        self.assertEqual(code, 1)
        code, _, err = run_cli("tax", "--profile", INDIA_PROFILE, "--today", "28/12/2026")
        self.assertIn("YYYY-MM-DD", err)

    def test_ask_routes_tax_and_spending(self):
        code, out, _ = run_cli("ask", "Which ITR form should I file?", "--profile", INDIA_PROFILE,
                               "--csv", INDIA_CSV, "--today", "2026-12-28")
        self.assertEqual(code, 0)
        self.assertIn("ITR-1", out)
        code, out, _ = run_cli("ask", "How much did I spend in August 2025?", "--profile", INDIA_PROFILE,
                               "--csv", INDIA_CSV, "--json")
        self.assertEqual(json.loads(out)["intent"], "spending_summary")
        code, out, _ = run_cli("ask", "How much tax will I owe on my income?", "--json")
        self.assertIn(json.loads(out)["intent"], ("tax_liability",))


class SpendingAgentBoundaryTests(unittest.TestCase):
    def test_spending_agent_still_declines_tax(self):
        # DEC-037: the spending agent's own boundary is unchanged; only the advisor answers tax.
        from personal_finance_agent.runtime.agent import run
        state = run("How much tax will I owe on my income?", load_transactions(None).transactions)
        self.assertEqual(state.response_status, ResponseStatus.UNSUPPORTED)


if __name__ == "__main__":
    unittest.main()
