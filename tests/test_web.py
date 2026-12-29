"""Web UI server: API endpoints, local-only protections, uploads, static app."""

from __future__ import annotations

import http.client
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_finance_agent.cli import load_transactions
from personal_finance_agent.config import AppConfig
from personal_finance_agent.llm import FakeLLMClient
from personal_finance_agent.web import server as web_server
from personal_finance_agent.web.overview import month_overview
from personal_finance_agent.web.server import STATIC_DIR, AppState, create_server

REPO = Path(__file__).resolve().parents[1]
SAMPLE_DIR = REPO / "data" / "sample"


class ServerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.app = AppState(AppConfig(), load_transactions(None), "Sample data")
        self.server = create_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        content_type = response.getheader("Content-Type", "")
        payload = json.loads(data) if content_type.startswith("application/json") else data.decode()
        return response.status, payload

    def ask(self, question: str, provider=None):
        return self.request("POST", "/api/ask", json.dumps({"question": question, "provider": provider}).encode(),
                            {"Content-Type": "application/json"})

    def upload(self, path: Path, name: str | None = None, query: str = ""):
        return self.request("POST", f"/api/dataset/upload{query}", path.read_bytes(),
                            {"X-Filename": name or path.name})


class TestReadEndpoints(ServerTestCase):
    def test_health_lists_providers(self) -> None:
        with patch.object(web_server.urllib.request, "urlopen", side_effect=OSError("down")):
            status, body = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        providers = {p["id"]: p for p in body["providers"]}
        self.assertTrue(providers[None]["available"])
        self.assertFalse(providers["ollama"]["available"])
        self.assertIn("gemini", providers)

    def test_dataset_summary(self) -> None:
        status, body = self.request("GET", "/api/dataset")
        self.assertEqual(status, 200)
        self.assertEqual(body["kind"], "sample")
        self.assertEqual(body["months"], ["2025-08", "2025-09"])
        self.assertEqual(body["monthly_spending"][0], {"month": "2025-08", "total": "3459.67", "currency": "USD"})

    def test_overview_days_add_up_to_the_total(self) -> None:
        from decimal import Decimal

        _, body = self.request("GET", "/api/overview?month=2025-09")
        self.assertEqual([d["day"] for d in body["days"]], list(range(1, 31)))
        self.assertEqual(sum(Decimal(d["total"]) for d in body["days"]), Decimal(body["summary"]["total"]))
        self.assertEqual(sum(d["count"] for d in body["days"]), body["summary"]["count"])
        self.assertEqual(body["transfers"], {"count": 1, "total": "200.00"})

    def test_overview_lists_the_payments_of_each_day(self) -> None:
        from decimal import Decimal

        _, body = self.request("GET", "/api/overview?month=2025-09")
        for day in body["days"]:
            counted = [p for p in day["payments"] if not p["moved"]]
            self.assertEqual(sum((Decimal(p["amount"]) for p in counted), Decimal("0")), Decimal(day["total"]))
            self.assertEqual(len(counted), day["count"])
        first = body["days"][0]["payments"]
        self.assertEqual((first[0]["merchant"], first[0]["amount"]), ("Metro Apartments", "1450.00"))
        moved = [p for day in body["days"] for p in day["payments"] if p["moved"]]
        self.assertEqual([p["amount"] for p in moved], ["200.00"])  # listed, never counted

    def test_overview_is_verified_and_matches_tools(self) -> None:
        status, body = self.request("GET", "/api/overview?month=2025-09")
        self.assertEqual(status, 200)
        self.assertEqual(body["summary"], {"total": "3162.20", "count": 29, "trust": "verified"})
        self.assertEqual(body["comparison"]["previous_total"], "3459.67")
        self.assertEqual(body["comparison"]["direction"], "decrease")
        for block in ("categories", "merchants", "largest"):
            self.assertEqual(body[block]["trust"], "verified", block)
        self.assertEqual(body["categories"]["items"][0]["name"], "Housing")
        self.assertEqual(body["income"], "5200.00")

    def test_first_month_has_no_comparison(self) -> None:
        _, body = self.request("GET", "/api/overview?month=2025-08")
        self.assertIsNone(body["comparison"])

    def test_unknown_month_and_endpoint(self) -> None:
        status, body = self.request("GET", "/api/overview?month=2030-01")
        self.assertEqual(status, 404)
        self.assertEqual(body["months"], ["2025-08", "2025-09"])
        self.assertEqual(self.request("GET", "/api/nope")[0], 404)


class TestAsk(ServerTestCase):
    def test_deterministic_answer_with_evidence_and_trace(self) -> None:
        status, body = self.ask("Compare August and September")
        self.assertEqual(status, 200)
        self.assertEqual(body["response_status"], "verified")
        self.assertIn("USD 3459.67", body["response"])
        self.assertEqual(body["evidence"][0]["result_summary"]["type"], "period_comparison")
        self.assertTrue(body["trajectory"])
        self.assertEqual(len(body["execution_id"]), 32)

    def test_llm_provider_goes_through_the_loop(self) -> None:
        fake = FakeLLMClient([
            FakeLLMClient.tool_call("spending_summary", {"period": "2025-08"}),
            FakeLLMClient.final_response("You spent USD 3459.67 in August 2025."),
        ])
        with patch.object(AppState, "client_for", return_value=fake):
            status, body = self.ask("How much did I spend in August?", "ollama")
        self.assertEqual(status, 200)
        self.assertEqual(body["response"], "You spent USD 3459.67 in August 2025.")
        self.assertIsNotNone(body["model"])

    def test_unavailable_provider(self) -> None:
        with patch.object(AppState, "client_for", side_effect=ValueError("no key")):
            status, body = self.ask("How much did I spend in August?", "gemini")
        self.assertEqual(status, 503)
        self.assertIn("gemini is not available", body["error"])

    def test_bad_requests(self) -> None:
        self.assertEqual(self.ask("")[0], 400)
        self.assertEqual(self.ask("x" * 501)[0], 400)
        self.assertEqual(self.ask("hi", "openai")[0], 400)
        status, _ = self.request("POST", "/api/ask", b"not json", {"Content-Type": "application/json"})
        self.assertEqual(status, 400)
        status, _ = self.request("POST", "/api/ask", b"[1]", {"Content-Type": "application/json"})
        self.assertEqual(status, 400)


class TestUploads(ServerTestCase):
    def test_csv_upload_replaces_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mine.csv"
            path.write_text("transaction_id,date,description,merchant,amount,direction,category,currency\n"
                            "R1,2026-03-02,Coffee,Bean Bar,4.50,expense,Dining,EUR\n", encoding="utf-8")
            status, body = self.upload(path)
        self.assertEqual(status, 200)
        self.assertEqual((body["source"], body["kind"], body["currency"]), ("mine.csv", "csv", "EUR"))
        self.assertEqual(self.request("GET", "/api/dataset")[1]["source"], "mine.csv")

    def test_reconciled_statement_upload(self) -> None:
        status, body = self.upload(SAMPLE_DIR / "statement.pdf")
        self.assertEqual(status, 200)
        self.assertEqual(body["kind"], "statement")
        self.assertEqual(body["statement"]["status"], "reconciled")
        self.assertEqual(body["statement"]["source"], "statement.pdf")

    def test_broken_statement_is_refused_and_dataset_kept(self) -> None:
        status, body = self.upload(SAMPLE_DIR / "statement_broken.pdf")
        self.assertEqual(status, 422)
        self.assertEqual(body["statement"]["status"], "failed")
        self.assertTrue(any("41.20" in c["detail"] for c in body["statement"]["checks"] if not c["passed"]))
        self.assertEqual(self.request("GET", "/api/dataset")[1]["kind"], "sample")

    def test_statement_options_are_passed_through(self) -> None:
        status, body = self.upload(SAMPLE_DIR / "card_statement.pdf", query="?account_type=card&currency=usd")
        self.assertEqual(status, 200)
        self.assertEqual(body["statement"]["account_type"], "card")
        self.assertEqual(self.upload(SAMPLE_DIR / "statement.pdf", query="?year=abc")[0], 400)

    def test_rejects_bad_type_empty_and_oversize(self) -> None:
        self.assertEqual(self.request("POST", "/api/dataset/upload", b"x", {"X-Filename": "a.exe"})[0], 415)
        self.assertEqual(self.request("POST", "/api/dataset/upload", b"", {"X-Filename": "a.csv"})[0], 400)
        with patch.object(web_server, "MAX_UPLOAD_BYTES", 10):
            self.assertEqual(self.request("POST", "/api/dataset/upload", b"x" * 100, {"X-Filename": "a.csv"})[0], 413)

    def test_unusable_csv_gives_clean_error_without_temp_path(self) -> None:
        status, body = self.request("POST", "/api/dataset/upload", b"a,b\n1,2\n", {"X-Filename": "bad.csv"})
        self.assertEqual(status, 422)
        self.assertIn("bad.csv", body["error"])
        self.assertNotIn("pfa-upload-", body["error"])

    def test_uploaded_file_is_deleted(self) -> None:
        created: list[str] = []
        real = tempfile.mkstemp

        def spy(*args, **kwargs):
            handle, name = real(*args, **kwargs)
            created.append(name)
            return handle, name

        with patch.object(web_server.tempfile, "mkstemp", side_effect=spy):
            self.upload(SAMPLE_DIR / "statement.pdf")
            self.upload(SAMPLE_DIR / "statement_broken.pdf")
        self.assertEqual(len(created), 2)
        self.assertFalse(any(Path(name).exists() for name in created))

    def test_sample_reset(self) -> None:
        self.upload(SAMPLE_DIR / "statement.pdf")
        status, body = self.request("POST", "/api/dataset/sample")
        self.assertEqual((status, body["kind"]), (200, "sample"))


class TestLocalOnlyProtections(ServerTestCase):
    def test_foreign_host_header_refused(self) -> None:
        self.assertEqual(self.request("GET", "/api/dataset", headers={"Host": "evil.example:80"})[0], 403)
        self.assertEqual(self.request("GET", "/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("GET", "/api/dataset", headers={"Host": f"localhost:{self.port}"})[0], 200)

    def test_cross_origin_post_refused(self) -> None:
        evil = {"Origin": "https://evil.example", "Content-Type": "application/json"}
        self.assertEqual(self.request("POST", "/api/dataset/sample", headers=evil)[0], 403)
        same = {"Origin": f"http://localhost:{self.port}"}
        self.assertEqual(self.request("POST", "/api/dataset/sample", headers=same)[0], 200)


class TestStaticApp(ServerTestCase):
    def test_built_app_is_committed_and_complete(self) -> None:
        index = (STATIC_DIR / "index.html").read_text()
        assets = re.findall(r'(?:src|href)="/(assets/[^"]+)"', index)
        self.assertTrue(assets, "index.html references no built assets; run scripts/build_web.sh")
        for asset in assets:
            self.assertTrue((STATIC_DIR / asset).is_file(), asset)

    def test_serves_app_and_spa_fallback(self) -> None:
        status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn('<div id="root">', body)
        self.assertIn('<div id="root">', self.request("GET", "/some/client/route")[1])

    def test_path_traversal_serves_index_not_files(self) -> None:
        status, body = self.request("GET", "/../../pyproject.toml")
        self.assertEqual(status, 200)
        self.assertNotIn("[project]", body)
        self.assertNotIn("[project]", self.request("GET", "/%2e%2e/%2e%2e/pyproject.toml")[1])

    def test_unbuilt_app_shows_instructions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(web_server, "STATIC_DIR", Path(tmp)):
            status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("build_web.sh", body)


class TestOverviewModule(unittest.TestCase):
    def test_categories_reconcile_to_total(self) -> None:
        from decimal import Decimal

        data = month_overview(load_transactions(None).transactions, "2025-08")
        total = sum(Decimal(c["total"]) for c in data["categories"]["items"]) + Decimal(data["categories"]["uncategorized"])
        self.assertEqual(total, Decimal(data["summary"]["total"]))


if __name__ == "__main__":
    unittest.main()
