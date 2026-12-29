"""Several files loaded together. All data is made up."""

from __future__ import annotations

import json
from unittest import mock

from personal_finance_agent.models import Direction
from personal_finance_agent.together import LoadedFile, combine
from personal_finance_agent.cli import DataReport
from pathlib import Path

from personal_finance_agent.web.browser import BrowserApp
from tests.support import tx
from tests.test_sorting import HomeCase

HEAD = "transaction_id,date,description,merchant,amount,direction,category,currency\n"


def rows_of(*lines: str) -> bytes:
    return (HEAD + "\n".join(lines) + "\n").encode()


def loaded(key: int, *rows, kind: str | None = None) -> LoadedFile:
    return LoadedFile(key, f"file{key}", DataReport(
        path=Path("x"), is_sample=False, transactions=tuple(rows), rejected=(),
        statement={"account_type": kind} if kind else None))


def spent(result) -> list[str]:
    return [str(t.amount) for t in result.report.transactions if t.direction is Direction.EXPENSE]


class TestCombine(HomeCase):
    def test_overlapping_files_of_one_account_count_once(self) -> None:
        shared = [tx(f"s{i}", i, f"{i}1.00", merchant="Shop") for i in range(5, 10)]
        first = loaded(1, tx("a", 2, "7.00"), *shared)
        second = loaded(2, *shared, tx("b", 20, "8.00"))
        result = combine([first, second], {})
        self.assertEqual(len(result.report.transactions), 7)
        self.assertIn("5 payments are in both", result.notes[0])
        self.assertEqual(len({t.transaction_id for t in result.report.transactions}), 7)

    def test_two_equal_payments_in_a_file_stay_two(self) -> None:
        twice = [tx("p", 5, "9.00"), tx("q", 5, "9.00"), tx("r", 6, "4.00")]
        self.assertEqual(len(combine([loaded(1, *twice), loaded(2, *twice)], {}).report.transactions), 3)

    def test_different_accounts_keep_payments_that_look_alike(self) -> None:
        a = [tx(f"a{i}", i, "10.00") for i in range(2, 12)]
        b = [tx(f"b{i}", i, "10.00" if i < 6 else "13.00") for i in range(2, 12)]
        result = combine([loaded(1, *a), loaded(2, *b)], {})
        self.assertEqual(len(result.report.transactions), 20)
        self.assertIn("both are counted", result.notes[0])

    def test_one_shared_payment_needs_the_same_wording(self) -> None:
        a, b = loaded(1, tx("a", 31, "9.00", description="Bus")), loaded(2, tx("b", 31, "9.00", description="Tea"))
        self.assertEqual(len(combine([a, b], {}).report.transactions), 2)
        self.assertEqual(len(combine([a, loaded(2, tx("b", 31, "9.00", description="Bus"))], {}).report.transactions), 1)

    def test_card_bill_is_matched_and_not_spending(self) -> None:
        bank = loaded(1, tx("bill", 10, "120.00", merchant="Card Co"), tx("tea", 11, "3.00"), kind="bank")
        card = loaded(2, tx("got", 12, "120.00", Direction.TRANSFER), tx("shoes", 4, "120.00"), kind="card")
        result = combine([bank, card], {})
        self.assertEqual(sorted(spent(result)), ["120.00", "3.00"])
        self.assertTrue(any("1 card bill payment was matched" in n for n in result.notes))

    def test_unclear_card_bill_is_left_alone(self) -> None:
        bank = loaded(1, tx("x", 10, "120.00"), tx("y", 11, "120.00"), kind="bank")
        card = loaded(2, tx("got", 12, "120.00", Direction.TRANSFER), kind="card")
        self.assertEqual(len(spent(combine([bank, card], {}))), 2)

    def test_money_between_accounts_is_asked(self) -> None:
        a = loaded(1, tx("out", 10, "500.00", merchant="Asha"))
        b = loaded(2, tx("in", 11, "500.00", Direction.INCOME, merchant="Asha"))
        result = combine([a, b], {})
        self.assertEqual(spent(result), ["500.00"])
        (move,) = result.moves
        self.assertIsNone(move.same)
        settled = combine([a, b], {move.id: True})
        self.assertEqual([t.direction for t in settled.report.transactions], [Direction.TRANSFER])  # shown once
        self.assertEqual(spent(combine([a, b], {move.id: False})), ["500.00"])

    def test_two_possible_matches_are_not_asked(self) -> None:
        a = loaded(1, tx("o1", 10, "500.00"), tx("o2", 10, "500.00"))
        b = loaded(2, tx("in", 11, "500.00", Direction.INCOME))
        self.assertEqual(combine([a, b], {}).moves, ())

    def test_months_with_only_one_kind_are_mentioned(self) -> None:
        bank = loaded(1, tx("a", 10, "5.00"), kind="bank")
        card = loaded(2, tx("b", 12, "6.00"), tx("c", 3, "6.00", month=2), kind="card")
        self.assertTrue(any("Only card payments are loaded for February 2025" in n for n in combine([bank, card], {}).notes))


class TestPage(HomeCase):
    def setUp(self) -> None:
        super().setUp()
        self.app = BrowserApp()

    def call(self, method: str, path: str, body: bytes | dict = b"", name: str = "") -> tuple[int, dict]:
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        headers = {"X-Filename": name} if name else {"Content-Type": "application/json"}
        status, payload = self.app.handle(method, path, headers, data)
        return status, json.loads(payload)

    def add(self, name: str, *lines: str) -> dict:
        status, body = self.call("POST", "/api/dataset/upload?add=1", rows_of(*lines), name)
        self.assertEqual(status, 200, body)
        return body

    def test_add_answer_and_remove(self) -> None:
        one = self.add("one.csv", "A1,2025-03-04,Food,SWIGGY,41.25,expense,,INR", "A2,2025-03-10,Send,ASHA,500.00,expense,,INR")
        self.assertEqual((one["source"], len(one["files"])), ("one.csv", 1))
        two = self.add("two.csv", "A1,2025-03-11,Got,ASHA,500.00,income,,INR", "A2,2025-04-02,Book,Shop,12.00,expense,Fun,INR")
        self.assertEqual((two["source"], two["transactions"], two["months"]), ("2 files", 4, ["2025-03", "2025-04"]))
        status, after = self.call("POST", "/api/moves", {"id": two["moves"][0]["id"], "same": True})
        self.assertEqual((status, after["monthly_spending"][0]["total"]), (200, "41.25"))
        status, after = self.call("POST", "/api/files/remove", {"key": two["files"][1]["key"]})
        self.assertEqual((after["source"], after["monthly_spending"][0]["total"]), ("one.csv", "541.25"))
        status, after = self.call("POST", "/api/files/remove", {"key": after["files"][0]["key"]})
        self.assertEqual((after["kind"], after["files"]), ("sample", []))

    def test_each_file_is_sorted_by_itself(self) -> None:
        self.add("plain.csv", "A1,2025-03-04,Food,SWIGGY,41.25,expense,,INR")
        self.add("sorted.csv", "A1,2025-03-05,Book,SWIGGY,12.00,expense,Fun,INR")
        _, month = self.call("GET", "/api/overview?month=2025-03")
        self.assertEqual({c["name"] for c in month["categories"]["items"]}, {"Dining", "Fun"})

    def test_an_answer_survives_adding_and_removing(self) -> None:
        self.add("one.csv", "A1,2025-03-04,UPI,ASHA,41.25,expense,,INR")
        self.call("POST", "/api/categories", {"payee": "ASHA", "group": "Groceries"})
        two = self.add("two.csv", "A1,2025-04-04,UPI,ASHA,10.00,expense,,INR")
        self.assertEqual(two["sorted_by_user"], ["ASHA"])
        _, left = self.call("POST", "/api/files/remove", {"key": two["files"][1]["key"]})
        self.assertEqual(left["sorted_by_user"], ["ASHA"])

    def test_without_add_the_file_replaces(self) -> None:
        self.add("one.csv", "A1,2025-03-04,UPI,ASHA,41.25,expense,,INR")
        _, body = self.call("POST", "/api/dataset/upload", rows_of("A1,2025-04-04,UPI,ASHA,10.00,expense,,INR"), "two.csv")
        self.assertEqual([f["name"] for f in body["files"]], ["two.csv"])

    def test_bad_requests(self) -> None:
        self.assertEqual(self.call("POST", "/api/files/remove", {"key": 99})[0], 404)
        self.assertEqual(self.call("POST", "/api/moves", {"id": "x", "same": True})[0], 404)
        self.assertEqual(self.call("POST", "/api/moves", {"id": "x", "same": 1})[0], 400)
        self.add("one.csv", "A1,2025-03-04,UPI,ASHA,41.25,expense,,INR")
        with mock.patch("personal_finance_agent.web.server.MAX_FILES", 1):
            self.assertEqual(self.call("POST", "/api/dataset/upload?add=1", rows_of("A1,2025-03-04,U,B,1.00,expense,,INR"), "b.csv")[0], 400)
