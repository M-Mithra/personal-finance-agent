"""Web page: asks about large payments and applies the answer (made-up data)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from unittest import mock

from tests.test_own_accounts import _csv
from tests.test_web import ServerTestCase

PAYEE = "ASHA EXAMPLE"


class TestPayeeAnswers(ServerTestCase):
    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        patcher = mock.patch.dict(os.environ, {"PERSONAL_FINANCE_AGENT_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.csv = _csv(Path(folder.name) / "bank.csv")

    def answer(self, payee: object, kind: object, headers: dict | None = None):
        return self.request("POST", "/api/payees", json.dumps({"payee": payee, "kind": kind}).encode(),
                            {"Content-Type": "application/json", **(headers or {})})

    def spent(self) -> str:
        return self.request("GET", "/api/overview?month=2025-11")[1]["summary"]["total"]

    def test_own_account_then_undo(self) -> None:
        _, body = self.upload(self.csv)
        self.assertEqual([(q["payee"], q["payments"]) for q in body["questions_for_user"]], [(PAYEE, "1")])
        self.assertEqual((body["own_payees"], self.spent()), ([], "24400.00"))

        status, body = self.answer(PAYEE, "own")
        self.assertEqual((status, body["questions_for_user"], body["own_payees"]), (200, [], [PAYEE]))
        self.assertEqual(self.spent(), "6000.00")
        self.assertIn("6000.00", self.ask("How much did I spend in November 2025?")[1]["response"])

        _, body = self.answer(PAYEE, "forget")
        self.assertEqual((len(body["questions_for_user"]), body["own_payees"]), (1, []))
        self.assertEqual(self.spent(), "24400.00")

    def test_real_spending_is_kept_and_not_asked_again(self) -> None:
        self.upload(self.csv)
        _, body = self.answer(PAYEE, "spending")
        self.assertEqual((body["questions_for_user"], body["own_payees"], self.spent()), ([], [], "24400.00"))
        self.assertEqual(self.upload(self.csv)[1]["questions_for_user"], [])

    def test_bad_answers_save_nothing(self) -> None:
        self.assertEqual(self.answer("Metro Apartments", "own")[0], 404, "sample data")
        self.upload(self.csv)
        self.assertEqual(self.answer("SOMEONE ELSE", "own")[0], 404)
        self.assertEqual(self.answer(PAYEE, "maybe")[0], 400)
        self.assertEqual(self.answer(None, "own")[0], 400)
        self.assertEqual(self.answer(PAYEE, ["own"])[0], 400)
        self.assertEqual(self.answer(PAYEE, "own", {"Origin": "https://example.com"})[0], 403)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.spent(), "24400.00")
