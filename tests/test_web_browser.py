"""The online version's request handling (no server, no sockets)."""

import json
import unittest
from unittest import mock

from personal_finance_agent.web.browser import BrowserApp

CSV = (b"transaction_id,date,description,merchant,amount,direction,category,currency\n"
       b"A1,2025-03-01,Salary,Test Co,3000.00,income,Income,USD\n"
       b"A2,2025-03-04,Food,Corner Shop,41.25,expense,Groceries,USD\n"
       b"A3,2025-03-09,Food,Corner Shop,18.75,expense,Groceries,USD\n")


class BrowserAppTests(unittest.TestCase):
    def setUp(self):
        self.app = BrowserApp()

    def call(self, method, path, body=b"", headers=None):
        status, text = self.app.handle(method, path, headers or {}, body)
        return status, json.loads(text)

    def ask(self, question, provider=None):
        return self.call("POST", "/api/ask", json.dumps({"question": question, "provider": provider}).encode())

    def test_starts_with_the_sample_and_answers(self):
        self.assertEqual(self.call("GET", "/api/dataset")[1]["kind"], "sample")
        status, answer = self.ask("How much did I spend in September 2025?")
        self.assertEqual((status, answer["response_status"]), (200, "verified"))
        self.assertIn("3162.20", json.dumps(answer).replace(",", ""))

    def test_only_the_built_in_answers_and_no_network(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used")):
            providers = self.call("GET", "/api/health")[1]["providers"]
        self.assertEqual([p["id"] for p in providers], [None])
        self.assertEqual(self.ask("How much did I spend?", "gemini")[0], 400)

    def test_upload_replaces_the_data_for_this_visitor_only(self):
        status, data = self.call("POST", "/api/dataset/upload", CSV, {"X-Filename": "my%20bank.csv"})
        self.assertEqual((status, data["source"], data["transactions"]), (200, "my bank.csv", 3))
        self.assertEqual(self.call("GET", "/api/overview?month=2025-03")[0], 200)
        other, _ = BrowserApp().handle("GET", "/api/overview?month=2025-03", {}, b"")
        self.assertEqual(other, 404)

    def test_errors_keep_their_status_and_message(self):
        status, data = self.call("POST", "/api/dataset/upload", b"x", {"X-Filename": "photo.png"})
        self.assertEqual(status, 415)
        self.assertIn("upload a", data["error"])

    def test_refuses_header_line_breaks(self):
        with self.assertRaises(ValueError):
            self.app.handle("GET", "/api/dataset", {"X-Filename": "a\r\nHost: b"}, b"")


if __name__ == "__main__":
    unittest.main()
