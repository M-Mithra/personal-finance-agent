"""Local web UI server: a small JSON API plus the built React app.

Standard library only (``http.server``), single user, local by design:

* binds to 127.0.0.1 by default;
* rejects requests whose ``Host`` header isn't this server (DNS-rebinding
  protection) and POSTs whose ``Origin`` isn't this server (so a website you
  visit can't drive the API);
* keeps the loaded dataset in memory only; uploaded files are written to a
  private temporary file just long enough to parse, then deleted;
* caps uploads at 20 MB.

API (JSON):

    GET  /api/health                 version, available model providers
    GET  /api/dataset                what is loaded
    POST /api/dataset/sample         load the bundled sample data
    POST /api/dataset/upload         body = file bytes; X-Filename header;
                                     ?add=1 keeps the files already loaded;
                                     optional ?currency=&date_order=&year=&account_type=
    GET  /api/overview?month=YYYY-MM verified month overview
    POST /api/files/remove           {"key": 1}
    POST /api/plan                   {"month": "YYYY-MM", "goals": [...]}; nothing is stored
    POST /api/moves                  {"id": "...", "same": true|false|null}
    POST /api/categories             {"payee": "...", "group": "Dining"|null}
    POST /api/ask                    {"question": "...", "provider": null|"ollama"|"gemini",
                                      "previous": the question before it, for follow-ups}
                                     (tax questions use the last tax inputs)

Tax (see ``tax_api.py``):

    GET  /api/tax/packs              rule packs and their provenance
    GET  /api/tax/starter?jurisdiction=IN|US|UK   a blank profile to fill in
    GET  /api/tax/inputs             the tax inputs in use (or null)
    POST /api/tax/sample             load the synthetic India example (bank data,
                                     profile, AIS) and return its inputs
    POST /api/tax/report             {"profile": {...}, "reported_csv": "...", "today": null}
                                     -> {"report", "markdown", "inputs"}; the inputs
                                     are kept so the Ask panel can answer tax questions
"""

from __future__ import annotations

import json
import mimetypes
import os
import tempfile
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .. import __version__
from ..cli import (
    CLIError,
    DataReport,
    StatementOptions,
    STATEMENT_SUFFIXES,
    _import,
    answer_in_words,
    load_transactions,
    report_from_import,
    state_to_dict,
    with_answers,
)
from ..config import AppConfig
from ..coach_chat import converse
from ..coach import GoalError, build_plan, parse_goals
from ..models import Direction
from ..own_accounts import OWN, SPENDING, PayeeFileError, forget, payee_key, payee_name, remember
from ..runtime.state import ResponseStatus
from ..sorting import GROUPS, save_group
from ..tax.advisor import is_tax_question
from ..together import Combined, LoadedFile, combine
from ..runtime.llm_loop import summarise_observation_for_llm
from .overview import dataset_summary, month_overview
from .tax_api import (
    SAMPLE_TRANSACTIONS,
    TaxInputError,
    TaxInputs,
    inputs_from_json,
    packs_payload,
    report_payload,
    sample_inputs,
    starter_profile,
)

__all__ = ["AppState", "create_server", "STATIC_DIR"]

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
MAX_FILES = 24
MAX_TAX_JSON_BYTES = 1024 * 1024
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


@dataclass
class AppState:
    """The one dataset this server is working with, plus cached model clients."""

    config: AppConfig
    report: DataReport
    source_name: str
    lock: threading.Lock = field(default_factory=threading.Lock)
    clients: dict[str, Any] = field(default_factory=dict)
    tax_inputs: TaxInputs | None = None
    tax: Any = None  # TaxContext validated from tax_inputs; passed to the advisor
    models: bool = True  # False in the online version, which has no model providers

    files: list[LoadedFile] = field(default_factory=list)  # the user's files, oldest first; empty for a sample
    combined: Combined | None = None
    moves: dict[str, bool] = field(default_factory=dict)  # answers to "is this the same money?"
    next_key: int = 1

    def __post_init__(self) -> None:
        if not self.report.is_sample:
            self.use_files([LoadedFile(0, self.source_name, self.report)])

    def use_sample(self, report: DataReport, name: str) -> None:
        self.files, self.combined, self.moves = [], None, {}
        self.report, self.source_name = report, name

    def use_files(self, files: list[LoadedFile]) -> None:
        """Work with these files together (raises CLIError and changes nothing if they can't be)."""
        combined = combine(files, self.moves)
        self.files, self.combined, self.report = files, combined, combined.report
        names = [file.name for file in files]
        self.source_name = names[0] if len(names) == 1 else f"{len(names)} files"

    def add_file(self, name: str, report: DataReport, keep: bool) -> None:
        self.use_files([*(self.files if keep else []), LoadedFile(self.next_key, name, report)])
        self.next_key += 1

    def summary(self) -> dict[str, object]:
        """The dataset as the page shows it, with the files behind it."""
        now = {t.transaction_id: t.direction for t in self.report.transactions}
        moves = [m for m in (self.combined.moves if self.combined else ())
                 if m.same or {now.get(m.out.transaction_id), now.get(m.into.transaction_id)} == {Direction.EXPENSE, Direction.INCOME}]
        return {
            **dataset_summary(self.report, self.source_name),
            "files": [{"key": f.key, "name": f.name, "transactions": len(f.report.transactions),
                       "date_range": list(f.report.date_range) if f.report.date_range else None,
                       "statement": f.report.statement} for f in self.files],
            "file_notes": list(self.combined.notes) if self.combined else [],
            "moves": [m.to_dict() for m in moves],
        }

    def set_tax_inputs(self, inputs: TaxInputs | None) -> None:
        """Validate and adopt tax inputs (raises TaxInputError)."""
        self.tax = inputs.context() if inputs is not None else None
        self.tax_inputs = inputs

    def client_for(self, provider: str | None):
        if provider is None:
            return None
        if provider not in self.clients:
            from ..llm.factory import create_llm_client

            self.clients[provider] = create_llm_client(
                provider,
                model=self.config.model if provider == self.config.provider else None,
                base_url=self.config.ollama_base_url, timeout=self.config.timeout,
            )
        return self.clients[provider]


_DETERMINISTIC = {"id": None, "label": "Deterministic", "available": True,
                  "note": "no model; answers computed and verified locally"}


def _providers(config: AppConfig) -> list[dict[str, object]]:
    """Which model providers can be used right now (cheap checks, no model calls)."""
    from ..llm.factory import DEFAULT_MODELS

    ollama_url = (config.ollama_base_url or "http://localhost:11434").rstrip("/")
    try:
        with urllib.request.urlopen(ollama_url + "/", timeout=0.5):
            ollama_ok, ollama_note = True, "local Ollama server reachable"
    except Exception:  # noqa: BLE001 - any failure means "not available"
        ollama_ok, ollama_note = False, f"no Ollama server at {ollama_url}"
    try:
        import google.genai  # noqa: F401
        genai_installed = True
    except ImportError:
        genai_installed = False
    gemini_ok = genai_installed and bool(os.environ.get("GEMINI_API_KEY"))
    gemini_note = ("sends your question, totals, categories and payee names to Google" if gemini_ok else
                   "needs GEMINI_API_KEY" if genai_installed else "needs the 'gemini' extra")
    return [
        _DETERMINISTIC,
        {"id": "ollama", "label": f"Ollama · {config.model if config.provider == 'ollama' and config.model else DEFAULT_MODELS['ollama']}",
         "available": ollama_ok, "note": ollama_note},
        {"id": "gemini", "label": f"Gemini · {config.model if config.provider == 'gemini' and config.model else DEFAULT_MODELS['gemini']}",
         "available": gemini_ok, "note": gemini_note},
    ]


def _ask_payload(state, question: str) -> dict[str, object]:
    payload = state_to_dict(state, include_trace=True)
    payload["evidence"] = [summarise_observation_for_llm(o) for o in state.observations]
    return payload


class _Handler(BaseHTTPRequestHandler):
    server_version = "PersonalFinanceAgent"
    app: AppState  # set on the subclass by create_server
    allowed_hosts: set[str]

    # --- plumbing ------------------------------------------------------------

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        pass  # quiet; execution events go through the observability logger

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str, **extra: object) -> None:
        self._send_json(status, {"error": message, **extra})

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").lower() in self.allowed_hosts

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True  # same-origin fetches and non-browser clients
        return urllib.parse.urlsplit(origin).netloc.lower() in self.allowed_hosts

    def _read_body(self, limit: int) -> bytes | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > limit:
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"request body over {limit // (1024 * 1024) or 1} MB")
            return None
        return self.rfile.read(length) if length else b""

    def _read_json(self, limit: int = MAX_JSON_BYTES) -> dict[str, Any] | None:
        body = self._read_body(limit)
        if body is None:
            return None
        try:
            data = json.loads(body or b"{}")
        except json.JSONDecodeError:
            self._error(HTTPStatus.BAD_REQUEST, "body must be JSON")
            return None
        if not isinstance(data, dict):
            self._error(HTTPStatus.BAD_REQUEST, "body must be a JSON object")
            return None
        return data

    # --- routing -------------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "unexpected Host header")
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/api/health":
            providers = _providers(self.app.config) if self.app.models else [_DETERMINISTIC]
            return self._send_json(HTTPStatus.OK, {"version": __version__, "providers": providers})
        if url.path == "/api/dataset":
            with self.app.lock:
                return self._send_json(HTTPStatus.OK, self.app.summary())
        if url.path == "/api/overview":
            month = urllib.parse.parse_qs(url.query).get("month", [""])[0]
            with self.app.lock:
                transactions = self.app.report.transactions
                months = {t.date.strftime("%Y-%m") for t in transactions}
                if month not in months:
                    return self._error(HTTPStatus.NOT_FOUND, f"no transactions in month {month!r}",
                                       months=sorted(months))
                return self._send_json(HTTPStatus.OK, month_overview(transactions, month))
        if url.path == "/api/tax/packs":
            return self._send_json(HTTPStatus.OK, packs_payload())
        if url.path == "/api/tax/starter":
            jurisdiction = urllib.parse.parse_qs(url.query).get("jurisdiction", [""])[0]
            try:
                return self._send_json(HTTPStatus.OK, starter_profile(jurisdiction))
            except TaxInputError as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        if url.path == "/api/tax/inputs":
            with self.app.lock:
                inputs = self.app.tax_inputs
            return self._send_json(HTTPStatus.OK, inputs.to_dict() if inputs else None)
        if url.path.startswith("/api/"):
            return self._error(HTTPStatus.NOT_FOUND, "unknown endpoint")
        return self._serve_static(url.path)

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "unexpected Host header")
        if not self._origin_ok():
            return self._error(HTTPStatus.FORBIDDEN, "cross-origin request refused")
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/api/dataset/sample":
            report = load_transactions(None)
            with self.app.lock:
                self.app.use_sample(report, "Sample data")
                return self._send_json(HTTPStatus.OK, self.app.summary())
        if url.path == "/api/dataset/upload":
            return self._upload(url)
        if url.path == "/api/files/remove":
            return self._remove_file()
        if url.path == "/api/moves":
            return self._moves()
        if url.path == "/api/plan":
            return self._plan()
        if url.path == "/api/payees":
            return self._payees()
        if url.path == "/api/categories":
            return self._categories()
        if url.path == "/api/ask":
            return self._ask()
        if url.path == "/api/tax/sample":
            return self._tax_sample()
        if url.path == "/api/tax/report":
            return self._tax_report()
        return self._error(HTTPStatus.NOT_FOUND, "unknown endpoint")

    # --- endpoints -----------------------------------------------------------

    def _upload(self, url: urllib.parse.SplitResult) -> None:
        name = Path(urllib.parse.unquote(self.headers.get("X-Filename") or "upload.csv")).name
        suffix = Path(name).suffix.lower()
        if suffix not in STATEMENT_SUFFIXES | {".csv"}:
            return self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "upload a .csv, .pdf or .txt file")
        body = self._read_body(MAX_UPLOAD_BYTES)
        if body is None:
            return None
        if not body:
            return self._error(HTTPStatus.BAD_REQUEST, "the file is empty")
        query = urllib.parse.parse_qs(url.query)

        def option(key: str) -> str | None:
            return (query.get(key) or [None])[0] or None

        try:
            year = int(option("year")) if option("year") else None
        except ValueError:
            return self._error(HTTPStatus.BAD_REQUEST, "year must be a number")
        options = StatementOptions(option("currency"), option("date_order"), year, option("account_type"))

        handle, temp_name = tempfile.mkstemp(suffix=suffix, prefix="pfa-upload-")
        temp = Path(temp_name)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(body)
            if suffix in STATEMENT_SUFFIXES:
                result = _import(temp, options)
                if not result.reconciliation.ok:
                    report = result.report()
                    report["source"] = name
                    return self._error(HTTPStatus.UNPROCESSABLE_ENTITY,
                                       "The statement does not reconcile, so it was not loaded.",
                                       statement=report)
                report = report_from_import(temp, result)
                report.statement["source"] = name
            else:
                report = load_transactions(temp)
        except CLIError as exc:
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc).replace(str(temp), name))
        finally:
            temp.unlink(missing_ok=True)
        with self.app.lock:
            keep = option("add") == "1"
            if keep and len(self.app.files) >= MAX_FILES:
                return self._error(HTTPStatus.BAD_REQUEST, f"{MAX_FILES} files at most; remove one first")
            try:
                self.app.add_file(name, report, keep)
            except CLIError as exc:
                return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
            return self._send_json(HTTPStatus.OK, self.app.summary())

    def _remove_file(self) -> None:
        """Take one file out; without any, the sample is shown."""
        data = self._read_json()
        if data is None:
            return None
        with self.app.lock:
            left = [f for f in self.app.files if f.key != data.get("key")]
            if len(left) == len(self.app.files):
                return self._error(HTTPStatus.NOT_FOUND, "no such file")
            if left:
                self.app.use_files(left)
            else:
                self.app.use_sample(load_transactions(None), "Sample data")
            return self._send_json(HTTPStatus.OK, self.app.summary())

    def _plan(self) -> None:
        """Progress on the goals the page keeps, and amounts for "what if". Nothing is stored."""
        data = self._read_json()
        if data is None:
            return None
        try:
            goals = parse_goals(data.get("goals"))
        except GoalError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        with self.app.lock:
            transactions = self.app.report.transactions
        month = data.get("month")
        if month not in {f"{t.date:%Y-%m}" for t in transactions}:
            return self._error(HTTPStatus.NOT_FOUND, "no data for that month")
        plan = build_plan(transactions, month, goals)
        if plan is None:
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "the figures could not be confirmed")
        return self._send_json(HTTPStatus.OK, plan)

    def _moves(self) -> None:
        """The user's answer to "is this the same money?"; ``null`` takes it back."""
        data = self._read_json()
        if data is None:
            return None
        move, same = data.get("id"), data.get("same")
        if same not in (True, False, None) or isinstance(same, int) and not isinstance(same, bool):
            return self._error(HTTPStatus.BAD_REQUEST, "same must be true, false or null")
        with self.app.lock:
            if not self.app.combined or move not in {m.id for m in self.app.combined.moves}:
                return self._error(HTTPStatus.NOT_FOUND, "no such payment pair")
            self.app.moves.pop(move, None)
            if same is not None:
                self.app.moves[move] = same
            self.app.use_files(self.app.files)
            return self._send_json(HTTPStatus.OK, self.app.summary())

    def _payees(self) -> None:
        """Save (or undo) what the user says a payee in the loaded file is."""
        data = self._read_json()
        if data is None:
            return None
        name, kind = data.get("payee"), data.get("kind")
        if not isinstance(name, str) or kind not in (OWN, SPENDING, "forget"):
            return self._error(HTTPStatus.BAD_REQUEST, "give a payee, and a kind of own, spending or forget")
        with self.app.lock:
            report = self.app.report
            if report.is_sample or payee_key(name) not in {payee_key(payee_name(t)) for t in report.transactions}:
                return self._error(HTTPStatus.NOT_FOUND, "no such payee in the loaded file")
            try:
                if kind == "forget":
                    forget(name)
                else:
                    remember(name, kind)
                self.app.report = with_answers(report)
            except (CLIError, ValueError, OSError) as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"could not save the answer: {exc}")
            return self._send_json(HTTPStatus.OK, self.app.summary())

    def _categories(self) -> None:
        """Save which group a payee belongs to, or go back to the rules with ``null``."""
        data = self._read_json()
        if data is None:
            return None
        name, group = data.get("payee"), data.get("group")
        if not isinstance(name, str) or not (group is None or (isinstance(group, str) and group in GROUPS)):
            return self._error(HTTPStatus.BAD_REQUEST, "give a payee and one of the known groups")
        with self.app.lock:
            report = self.app.report
            if not report.sorts or payee_key(name) not in {payee_key(payee_name(t)) for t in report.transactions}:
                return self._error(HTTPStatus.NOT_FOUND, "no such payee to sort in the loaded file")
            try:
                save_group(name, group)
                self.app.report = with_answers(report)
            except (CLIError, PayeeFileError, ValueError, OSError) as exc:
                return self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"could not save the answer: {exc}")
            return self._send_json(HTTPStatus.OK, self.app.summary())

    def _ask(self) -> None:
        data = self._read_json()
        if data is None:
            return None
        question = str(data.get("question") or "").strip()
        provider = data.get("provider")
        if not question:
            return self._error(HTTPStatus.BAD_REQUEST, "question is required")
        if len(question) > 500:
            return self._error(HTTPStatus.BAD_REQUEST, "question is too long (500 characters max)")
        previous = data.get("previous")
        if previous is not None and (not isinstance(previous, str) or len(previous) > 500):
            return self._error(HTTPStatus.BAD_REQUEST, "previous must be a question (500 characters max)")
        if provider not in ({None, "ollama", "gemini"} if self.app.models else {None}):
            return self._error(HTTPStatus.BAD_REQUEST, "unknown provider")
        try:
            client = self.app.client_for(provider)
        except Exception as exc:  # noqa: BLE001 - adapter configuration errors
            return self._error(HTTPStatus.SERVICE_UNAVAILABLE, f"{provider} is not available: {exc}")
        with self.app.lock:
            transactions = self.app.report.transactions
            tax = self.app.tax
        if client is not None and not is_tax_question(question, getattr(tax, "profile", None) is not None):
            return self._coach(question, data, transactions, client, tax)
        state, full = answer_in_words(question, transactions, previous, self.app.config, tax)
        return self._send_json(HTTPStatus.OK, {**_ask_payload(state, question), "understood_as": full})

    def _coach(self, question: str, data: dict[str, Any], transactions, client, tax) -> None:
        """The model leads the conversation; without a checked answer, the rules answer if they can."""
        try:
            goals = parse_goals(data.get("goals") or [])
        except GoalError as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))
        history = data.get("history") or []
        if not isinstance(history, list) or len(history) > 20 or not all(
                isinstance(h, dict) and isinstance(h.get("question"), str) and isinstance(h.get("answer"), str)
                and len(h["question"]) <= 500 and len(h["answer"]) <= 6000 for h in history):
            return self._error(HTTPStatus.BAD_REQUEST, "history must be a list of questions and answers")
        reply = converse(question, transactions, client, goals=goals, history=[(h["question"], h["answer"]) for h in history])
        state, understood_as = reply.state, None
        if state.response_status is not ResponseStatus.VERIFIED:
            plain, understood = answer_in_words(question, transactions, history[-1]["question"] if history else None, self.app.config, tax)
            if plain.response_status is ResponseStatus.VERIFIED:
                plain.model_identifier, plain.termination_reason = state.model_identifier, "model_fallback"
                plain.response += "\n\nThe AI couldn't give a checked answer, so this was worked out on your computer without it."
                for record in state.error_records:
                    plain.add_error(record.category, record.message)
                state, reply.steps, understood_as = plain, [], understood
        payload = {**_ask_payload(state, question), "understood_as": understood_as, "steps": reply.steps, "proposal": reply.proposal}
        return self._send_json(HTTPStatus.OK, payload)

    def _tax_sample(self) -> None:
        try:
            inputs = sample_inputs()
            report = load_transactions(SAMPLE_TRANSACTIONS)
        except (TaxInputError, CLIError) as exc:
            return self._error(HTTPStatus.NOT_FOUND, str(exc))
        with self.app.lock:
            self.app.use_sample(report, "Tax sample (India, FY 2025-26)")
            self.app.set_tax_inputs(inputs)
            return self._send_json(HTTPStatus.OK, {
                "dataset": self.app.summary(), "inputs": inputs.to_dict()})

    def _tax_report(self) -> None:
        data = self._read_json(MAX_TAX_JSON_BYTES)
        if data is None:
            return None
        with self.app.lock:
            transactions = self.app.report.transactions
        try:
            inputs = inputs_from_json(data)
            context, payload = report_payload(inputs, transactions)
        except TaxInputError as exc:
            return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, str(exc))
        with self.app.lock:
            self.app.tax_inputs, self.app.tax = inputs, context
        return self._send_json(HTTPStatus.OK, payload)

    # --- static files ----------------------------------------------------------

    def _serve_static(self, path: str) -> None:
        root = STATIC_DIR
        index = root / "index.html"
        if not index.is_file():
            body = (b"<!doctype html><meta charset=utf-8><title>Personal Finance Agent</title>"
                    b"<body style='font-family:system-ui;padding:3rem;max-width:40rem'>"
                    b"<h1>The web UI has not been built</h1><p>Run <code>bash scripts/build_web.sh</code> "
                    b"(needs Node.js), then reload. The JSON API under <code>/api/</code> is running.</p>")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        relative = urllib.parse.unquote(path).lstrip("/")
        target = (root / relative).resolve() if relative else index
        if not target.is_relative_to(root) or not target.is_file():
            target = index  # single-page app: unknown paths render the app
        body = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript"}:
            content_type += "; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache" if target == index else "public, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(body)


def create_server(app: AppState, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Build (but don't start) the server; ``port=0`` picks a free port."""
    handler = type("Handler", (_Handler,), {"app": app, "allowed_hosts": set()})
    server = ThreadingHTTPServer((host, port), handler)
    bound_port = server.server_address[1]
    names = _LOCAL_HOSTS | {host}
    handler.allowed_hosts = {f"{name}:{bound_port}".lower() for name in names}
    return server
