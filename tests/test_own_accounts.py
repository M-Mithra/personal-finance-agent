"""Own-account transfers: the tool asks, remembers, and never guesses (made-up data)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from personal_finance_agent.cli import load_transactions, main
from personal_finance_agent.models import Direction

HEADER = "transaction_id,date,description,merchant,amount,direction,category,currency\n"


def _csv(path: Path, large: str = "18400.00", payee: str = "ASHA EXAMPLE", small: int = 12) -> Path:
    rows = [f"S{i},2025-11-{i + 1:02d},Groceries,CORNER SHOP {i},500.00,expense,,INR" for i in range(small)]
    rows += [f"BIG,2025-11-16,UPI/DR/1/{payee},{payee},{large},expense,,INR",
             f"BACK,2025-11-23,UPI/CR/2/{payee},{payee},3000.00,income,,INR",
             "PAY,2025-11-01,Salary,ACME,35000.00,income,,INR"]
    path.write_text(HEADER + "\n".join(rows) + "\n", encoding="utf-8")
    return path


class TestOwnAccounts(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.csv = _csv(Path(folder.name) / "bank.csv")
        patcher = mock.patch.dict(os.environ, {"PERSONAL_FINANCE_AGENT_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def _spent(self) -> Decimal:
        return sum((t.amount for t in load_transactions(self.csv).transactions
                    if t.direction is Direction.EXPENSE), Decimal("0"))

    def test_large_payment_is_asked_about_but_still_counted(self) -> None:
        report = load_transactions(self.csv)
        self.assertEqual([(q.payee, q.amount) for q in report.questions], [("ASHA EXAMPLE", Decimal("18400.00"))])
        self.assertEqual(self._spent(), Decimal("24400.00"))
        code, out, err = self._run("ask", "How much did I spend in November 2025?", "--csv", str(self.csv), "--json")
        self.assertEqual(code, 0)
        self.assertIn("question: INR 18400.00", err)
        self.assertEqual(json.loads(out)["data"]["questions_for_user"][0]["percent_of_spending"], "75")
        self.assertFalse(self.home.exists(), "asking must not save anything")

    def test_own_account_is_neither_spending_nor_income_and_is_remembered(self) -> None:
        self.assertEqual(self._run("payees", "--csv", str(self.csv), "--own", "asha  example")[0], 0)
        report = load_transactions(self.csv)
        self.assertEqual((report.own_transfers, report.questions), (2, ()))
        self.assertEqual(self._spent(), Decimal("6000.00"))
        _code, out, err = self._run("ask", "How much did I spend in November 2025?", "--csv", str(self.csv), "--json")
        self.assertIn("6000.00", json.loads(out)["response"])
        self.assertIn("2 payment(s) to or from accounts you marked as your own", err)

    def test_confirmed_spending_is_counted_and_not_asked_again(self) -> None:
        self._run("payees", "--spending", "ASHA EXAMPLE")
        report = load_transactions(self.csv)
        self.assertEqual((report.own_transfers, report.questions), (0, ()))
        self.assertEqual(self._spent(), Decimal("24400.00"))

    def test_answer_can_be_changed_and_forgotten(self) -> None:
        self._run("payees", "--spending", "ASHA EXAMPLE")
        self._run("payees", "--own", "ASHA EXAMPLE")
        self.assertEqual(load_transactions(self.csv).own_transfers, 2)
        self.assertEqual(self._run("payees", "--forget", "ASHA EXAMPLE")[0], 0)
        self.assertEqual(len(load_transactions(self.csv).questions), 1)
        self.assertEqual(self._run("payees", "--forget", "ASHA EXAMPLE")[0], 1)

    def test_similar_names_are_not_matched(self) -> None:
        self._run("payees", "--own", "ASHA")
        self.assertEqual(load_transactions(self.csv).own_transfers, 0)

    def test_unknown_or_repeated_names_are_refused(self) -> None:
        self.assertEqual(self._run("payees", "--csv", str(self.csv), "--own", "ASHA EXAMPEL")[0], 1)
        self.assertEqual(self._run("payees", "--own", "A B", "--spending", "a-b")[0], 1)
        self.assertEqual(self._run("payees", "--own", " ")[0], 1)
        self.assertFalse(self.home.exists())

    def test_ordinary_and_very_short_files_raise_no_question(self) -> None:
        _csv(self.csv, large="1000.00")
        self.assertEqual(load_transactions(self.csv).questions, ())
        _csv(self.csv, small=5)
        self.assertEqual(load_transactions(self.csv).questions, ())

    def test_saved_file_is_private_and_damage_is_reported(self) -> None:
        self._run("payees", "--own", "ASHA EXAMPLE")
        saved = self.home / "payees.json"
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
        self.assertNotIn("18400", saved.read_text())
        saved.write_text("{broken")
        code, _out, err = self._run("check", "--csv", str(self.csv))
        self.assertEqual(code, 1)
        self.assertIn("cannot be read", err)

    def test_several_large_payments_to_one_payee_are_one_question(self) -> None:
        with self.csv.open("a", encoding="utf-8") as file:
            file.write("BIG2,2025-11-19,UPI/DR/3/ASHA EXAMPLE,Asha Example,17600.00,expense,,INR\n")
        [question] = load_transactions(self.csv).questions
        self.assertEqual((question.payments, question.amount, question.date),
                         (2, Decimal("36000.00"), "2025-11-19"))
        self.assertIn("in 2 payments (latest 2025-11-19)", self._run("payees", "--csv", str(self.csv))[1])

    def test_sample_data_is_never_changed(self) -> None:
        self._run("payees", "--own", "Metro Apartments")
        self.assertEqual(load_transactions(None).own_transfers, 0)


if __name__ == "__main__":
    unittest.main()
