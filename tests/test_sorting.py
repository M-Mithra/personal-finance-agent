"""Sorting payments into groups. All data is made up."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from personal_finance_agent.own_accounts import PayeeFileError
from personal_finance_agent.sorting import GROUPS, group_for, load_groups, save_group, sort_transactions
from personal_finance_agent.web.browser import BrowserApp

from tests.support import tx


def paid(name: str, description: str = "Purchase", **kw):
    return tx(kw.pop("id", "a"), 3, "10.00", merchant=name, category=None, description=description, **kw)


CSV = (b"transaction_id,date,description,merchant,amount,direction,category,currency\n"
       b"A1,2025-03-01,Pay,Test Co,3000.00,income,,INR\n"
       b"A2,2025-03-04,Food,SWIGGY,41.25,expense,,INR\n"
       b"A3,2025-03-09,UPI,ASHA EXAMPLE,18.75,expense,,INR\n"
       b"A4,2025-03-11,UPI,Asha Example,20.00,expense,,INR\n")


class HomeCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        patcher = mock.patch.dict(os.environ, {"PERSONAL_FINANCE_AGENT_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)


class TestRules(unittest.TestCase):
    def test_known_shops_and_plain_words(self) -> None:
        for name, group in (("SWIGGY", "Dining"), ("Swiggy Instamart", "Groceries"), ("Amazon Prime", "Subscriptions"),
                            ("AMAZON PAY INDIA", "Shopping"), ("Domino's", "Dining"), ("Corner Pharmacy", "Health"),
                            ("House rent", "Housing"), ("BIGBASKE", "Groceries"), ("IRCTC", "Travel")):
            with self.subTest(name):
                self.assertEqual(group_for(paid(name)), group)

    def test_fees_and_cash_come_from_the_bank_wording(self) -> None:
        self.assertEqual(group_for(paid("Bank", "SMS CHARGES QTR")), "Fees")
        self.assertEqual(group_for(paid("Bank", "ATM CHARGES")), "Fees")
        self.assertEqual(group_for(paid("Main Street", "ATM WDL 0001 MAIN STREET")), "Cash")

    def test_people_and_unclear_names_are_not_guessed(self) -> None:
        for name in ("ASHA EXAMPLE", "Ola Nordmann", "Hotel Example", "Cinema Cafe", "Amazonia Rao", "Brent Trent", "BIGBASKX"):
            with self.subTest(name):
                self.assertIsNone(group_for(paid(name)))

    def test_every_group_in_the_rules_is_known(self) -> None:
        from personal_finance_agent import sorting
        self.assertLessEqual({*sorting._SHOPS, *sorting._WORDS}, set(GROUPS))

    def test_only_spending_in_files_without_categories(self) -> None:
        rows, sorts = sort_transactions([paid("SWIGGY"), tx("b", 4, "5.00", "income", merchant="SWIGGY", category=None)], {})
        self.assertEqual(([t.category for t in rows], sorts), (["Dining", None], True))
        own = [paid("SWIGGY"), tx("c", 5, "5.00", category="Eating out")]
        self.assertEqual(sort_transactions(own, {}), (tuple(own), False))


class TestAnswers(HomeCase):
    def test_saved_privately_and_undone(self) -> None:
        save_group("Asha  Example", "Education")
        self.assertEqual(load_groups(), {"ashaexample": {"name": "Asha Example", "group": "Education"}})
        self.assertEqual((self.home / "categories.json").stat().st_mode & 0o777, 0o600)
        save_group("SWIGGY", "Other")
        self.assertEqual(sort_transactions([paid("Swiggy")], load_groups())[0][0].category, "Other")
        save_group("swiggy", None)
        self.assertEqual(sort_transactions([paid("Swiggy")], load_groups())[0][0].category, "Dining")
        with self.assertRaises(ValueError):
            save_group("SWIGGY", "Nonsense")

    def test_a_broken_file_is_reported(self) -> None:
        self.home.mkdir()
        (self.home / "categories.json").write_text('{"payees": {"a": {"name": "A", "group": "Nope"}}}')
        with self.assertRaises(PayeeFileError):
            load_groups()

    def test_the_page_sorts_and_answers(self) -> None:
        app = BrowserApp()

        def call(method, path, body=b"", **headers):
            status, text = app.handle(method, path, headers, body)
            return status, json.loads(text)

        def sort(payee, group):
            return call("POST", "/api/categories", json.dumps({"payee": payee, "group": group}).encode())

        self.assertEqual(sort("Metro Apartments", "Dining")[0], 404, "the sample has its own categories")
        _, data = call("POST", "/api/dataset/upload", CSV, **{"X-Filename": "bank.csv"})
        self.assertEqual(data["groups"], list(GROUPS))
        month = call("GET", "/api/overview?month=2025-03")[1]
        self.assertEqual([c["name"] for c in month["categories"]["items"]], ["Dining"])
        self.assertEqual([(u["name"], u["total"], u["count"]) for u in month["unsorted"]], [("ASHA EXAMPLE", "38.75", 2)])
        self.assertEqual(sort("ASHA EXAMPLE", "Education")[0], 200)
        self.assertEqual(call("GET", "/api/dataset")[1]["sorted_by_user"], ["ASHA EXAMPLE", "Asha Example"])
        month = call("GET", "/api/overview?month=2025-03")[1]
        self.assertEqual((month["unsorted"], month["categories"]["trust"]), ([], "verified"))
        answer = call("POST", "/api/ask", json.dumps({"question": "How much did I spend on education in March?"}).encode())[1]
        self.assertIn("38.75", answer["response"])
        self.assertEqual([sort("ASHA EXAMPLE", "Nope")[0], sort("NOBODY", "Dining")[0], sort(None, "Dining")[0]], [400, 404, 400])
        sort("ASHA EXAMPLE", None)
        self.assertEqual(len(call("GET", "/api/overview?month=2025-03")[1]["unsorted"]), 1)


if __name__ == "__main__":
    unittest.main()
