"""MCP server: the verified spending and tax tools for any MCP client.

Speaks the Model Context Protocol (JSON-RPC 2.0, one message per line) over
stdin/stdout with the standard library only, so Claude Desktop, Claude Code,
Cursor, LangChain/LangGraph (through ``langchain-mcp-adapters``) and other MCP
clients can call the same deterministic, independently verified tools the CLI
and web UI use. Nothing here asks a model anything: the client's model chooses
the tools, and every figure it gets back was computed and rechecked in code.

    personal-finance-agent mcp [--csv FILE] [--root DIR ...] [--profile P.json]

Safety:

* files are read only from the allowed folders (the working directory and any
  ``--root``), and only to parse them; tools never write, file, pay or send;
* stdout carries protocol messages only; diagnostics go to stderr;
* tool results go to the client's model. With a cloud model that means your
  transaction summaries leave this computer: the server says so in its
  instructions, and docs/15_mcp_server.md repeats it.
"""

from __future__ import annotations

import json
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, TextIO

from . import __version__
from .checkup import build_checkup, checkup_to_dict, verify_checkup
from .cli import CLIError, DataReport, StatementOptions, answer_in_words, load_transactions, state_to_dict
from .coach import GoalError, parse_goals
from .coach_chat import ToolProblem
from .coach_cli import run_tool
from .config import AppConfig
from .runtime.llm_loop import summarise_observation_for_llm
from .own_accounts import PayeeFileError
from .tax import DISCLAIMER
from .tax.cli import STARTERS, _sections
from .together import load_moves, load_together
from .web.overview import dataset_summary, month_overview
from .web.tax_api import (
    SAMPLE_TRANSACTIONS,
    TaxInputError,
    TaxInputs,
    inputs_from_json,
    packs_payload,
    report_payload,
    sample_inputs,
)

__all__ = ["MCPServer", "ServerState", "TOOLS", "PROTOCOL_VERSIONS", "serve"]

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # newest first
SERVER_NAME = "personal-finance-agent"

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603

INSTRUCTIONS = f"""\
Personal Finance Agent: verified spending analysis and tax-return preparation.
Every figure these tools return is computed deterministically and independently
rechecked; quote figures exactly as returned, with their trust/status, and never
compute or adjust them yourself.

Spending: the bundled sample data is loaded at start. Call load_data with a CSV
or PDF statement path to analyse the user's own data, then month_overview,
money_checkup or ask. Several months or accounts go in one load_data call (paths).
If same_money_questions comes back, ask the user whether each pair is one transfer
between their own accounts, then load again with same_money or separate_money.

Money conversations ("how am I doing", "I want to save more"): start with
month_story, look up what you need with find_payments, whats_next, savings_plan,
what_if, check_goals and calculate, then answer in a few plain sentences with one
useful next step. Never do sums yourself. Goals are the user's to set: suggest one,
wait for a yes, then pass it to check_goals. This server does not save goals.

Tax: tax_starter_profile gives a blank profile (IN, US, UK; tax_packs lists every
country and year). Fill it from the user's Form 16 / W-2 / P60, then tax_report.
Bank data that is loaded is read for interest, deductions, tax paid and red flags;
an AIS / 26AS / 1099 / P60 CSV can be matched too. After tax_report, ask answers
tax questions from the same inputs.

Rules: these are estimates for review by a qualified professional; say so. Never
claim a return was filed or tax paid: nothing here files, pays or sends anything.
Results are sent to your model; if it runs in the cloud, the user's financial data
leaves their computer. {DISCLAIMER}"""

TAX_SECTIONS = ("summary", "all", "comparison", "computation", "verification", "bank", "reported",
                "forms", "advance_tax", "flags", "deadlines", "plan", "documents")
# JSON section -> workpaper heading number (tax/report.py to_markdown)
_MARKDOWN_HEADINGS = {"comparison": "1", "computation": "2", "verification": "3", "bank": "4", "reported": "5",
                      "flags": "6", "forms": "7", "deadlines": "8", "advance_tax": "9", "plan": "10",
                      "documents": "11"}


class ToolInputError(ValueError):
    """The tool can't run with these arguments; the message is shown to the model."""


@dataclass
class ServerState:
    config: AppConfig
    report: DataReport
    source_name: str
    roots: tuple[Path, ...]
    tax_inputs: TaxInputs | None = None
    tax: Any = None  # TaxContext for the advisor
    log: TextIO = field(default=sys.stderr, repr=False)

    def resolve(self, raw: str, what: str) -> Path:
        """A readable file inside an allowed folder, or a clear refusal."""
        if not isinstance(raw, str) or not raw.strip():
            raise ToolInputError(f"{what}: give a file path")
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.roots[0] / path
        path = path.resolve()
        if not any(path.is_relative_to(root) for root in self.roots):
            allowed = ", ".join(str(r) for r in self.roots)
            raise ToolInputError(f"{what}: {path} is outside the allowed folders ({allowed}). "
                                 "Start the server with --root to allow another folder.")
        if not path.is_file():
            raise ToolInputError(f"{what}: no file at {path}")
        return path

    def set_tax(self, inputs: TaxInputs | None) -> None:
        self.tax = inputs.context() if inputs is not None else None
        self.tax_inputs = inputs


# --- tools -----------------------------------------------------------------------

@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ServerState, dict[str, Any]], Any]

    def listing(self) -> dict[str, Any]:
        return {"name": self.name, "title": self.title, "description": self.description,
                "inputSchema": self.input_schema,
                "annotations": {"title": self.title, "readOnlyHint": True, "destructiveHint": False,
                                "idempotentHint": True, "openWorldHint": False}}


def _schema(properties: dict[str, Any] | None = None, required: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties or {}, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


def _str(args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ToolInputError(f"{key} must be a string")
    return value


def _strings(args: dict[str, Any], key: str) -> list[str]:
    value = args.get(key) or []
    if not isinstance(value, list) or len(value) > 20 or not all(isinstance(v, str) and v for v in value):
        raise ToolInputError(f"{key} must be a list of up to 20 strings")
    return value


def _load_data(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
    sample = _str(args, "sample")
    path = _str(args, "path")
    paths = _strings(args, "paths")
    if path and paths:
        raise ToolInputError("give either path or paths, not both")
    answers = {**dict.fromkeys(_strings(args, "same_money"), True), **dict.fromkeys(_strings(args, "separate_money"), False)}
    if answers and len(paths) < 2:
        raise ToolInputError("same_money and separate_money need the same paths as before")
    if sample and (path or paths):
        raise ToolInputError("give either path or sample, not both")
    year = args.get("year")
    if year is not None and (not isinstance(year, int) or isinstance(year, bool)):
        raise ToolInputError("year must be a whole number")
    options = StatementOptions(_str(args, "currency"), _str(args, "date_order"), year, _str(args, "account_type"))
    try:
        if len(paths) > 1:
            reports = [load_transactions(state.resolve(p, "paths"), options) for p in paths]
            report, name = load_together(reports, {**load_moves(), **answers}), f"{len(paths)} files"
            unknown = set(answers) - {m["id"] for m in report.moves}
            if unknown:
                raise ToolInputError(f"no pair with id {', '.join(sorted(unknown))}; use the ids from same_money_questions")
        elif path or paths:
            target = state.resolve(path or paths[0], "path")
            report, name = load_transactions(target, options), target.name
        elif sample == "tax_india":
            report, name = load_transactions(SAMPLE_TRANSACTIONS), "Tax sample (India, FY 2025-26)"
            state.set_tax(sample_inputs())
        else:
            report, name = load_transactions(None), "Sample data"
    except (CLIError, TaxInputError, PayeeFileError) as exc:
        raise ToolInputError(str(exc)) from exc
    state.report, state.source_name = report, name
    summary = dataset_summary(report, name)
    if report.batches:
        summary["file_notes"] = list(report.file_notes)
        summary["same_money_questions"] = [m for m in report.moves if m["same"] is None]
    if sample == "tax_india":
        summary["tax_inputs_loaded"] = True
        summary["next"] = "Call tax_report with no arguments to review the example return."
    return summary


def _dataset(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
    summary = dataset_summary(state.report, state.source_name)
    summary["tax_inputs_loaded"] = state.tax_inputs is not None
    return summary


def _month_overview(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
    month = _str(args, "month")
    months = sorted({t.date.strftime("%Y-%m") for t in state.report.transactions})
    if month not in months:
        raise ToolInputError(f"no transactions in month {month!r}; months in the data: {', '.join(months) or 'none'}")
    return month_overview(state.report.transactions, month)


def _money_checkup(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
    checkup = build_checkup(state.report.transactions)
    return checkup_to_dict(checkup, verify_checkup(checkup, state.report.transactions))


def _ask(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
    question = (_str(args, "question") or "").strip()
    if not question:
        raise ToolInputError("question is required")
    if len(question) > 500:
        raise ToolInputError("question is too long (500 characters max)")
    previous = _str(args, "previous")
    if previous and len(previous) > 500:
        raise ToolInputError("previous is too long (500 characters max)")
    agent_state, understood = answer_in_words(question, state.report.transactions, previous, state.config, state.tax)
    payload = state_to_dict(agent_state)
    payload["understood_as"] = understood
    payload["evidence"] = [summarise_observation_for_llm(o) for o in agent_state.observations]
    return payload


def _coach_tool(tool: str) -> Callable[[ServerState, dict[str, Any]], dict[str, Any]]:
    def handler(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
        given = {k: v for k, v in args.items() if k != "goals" and v is not None}
        try:
            goals = parse_goals(args.get("goals") or [])
            return run_tool(tool, state.report.transactions, given, goals)
        except (ToolProblem, GoalError) as exc:
            raise ToolInputError(str(exc)) from exc
    return handler


def _tax_packs(state: ServerState, args: dict[str, Any]) -> list[dict[str, Any]]:
    return packs_payload()


def _tax_starter(state: ServerState, args: dict[str, Any]) -> dict[str, Any]:
    jurisdiction = (_str(args, "jurisdiction") or "").upper()
    if jurisdiction not in STARTERS:
        raise ToolInputError(f"no starter profile for {jurisdiction!r}; choose {', '.join(STARTERS)} "
                             "(other countries: {\"jurisdiction\": CODE, \"salary\": {\"gross\": N}})")
    return {"profile": STARTERS[jurisdiction],
            "how_to_fill": "Replace the zeros with the taxpayer's figures (Form 16 / W-2 / P60). Leave out "
                           "fields the bank data can supply. Field reference: docs/14_tax_assistant.md section 4."}


def _summary(report: dict[str, Any]) -> dict[str, Any]:
    c = report["computation"]
    return {
        "headline": report["headline"],
        "trust": report["verification"]["trust"],
        "pack": {k: report["pack"][k] for k in ("id", "label", "law", "verified_on", "status")},
        "position": c["regime_label"],
        "total_tax": c["total_tax"], "taxes_paid": c["taxes_paid"],
        "balance_due": c["balance_due"], "balance_note": "negative = refund due",
        "taxable_income": c["taxable_income"], "effective_rate": c["effective_rate"],
        "marginal_rate": c["marginal_rate"], "currency": c["currency"],
        "positions": {k: {"label": v["regime_label"], "total_tax": v["total_tax"]}
                      for k, v in report["comparison"]["positions"].items()},
        "form": report["forms"]["title"], "must_file": report["forms"]["must_file"],
        "form_caveats": report["forms"]["caveats"],
        "flags": [{"severity": f["severity"], "title": f["title"], "rule": f["rule"]} for f in report["flags"]],
        "upcoming_deadlines": [{"date": d["date"], "label": d["label"], "days_left": d["days_left"]}
                               for d in report["deadlines"] if d["status"] != "passed"][:4],
        "savings": [{"title": s["title"], "saving": s["saving"], "deadline": s["deadline"]}
                    for s in report["plan"]["suggestions"]],
        "more": "Ask for a section (computation, flags, reported, plan, ...) or section=all for everything.",
        "disclaimer": report["disclaimer"],
    }


def _tax_report(state: ServerState, args: dict[str, Any]) -> Any:
    section = _str(args, "section") or "summary"
    if section not in TAX_SECTIONS:
        raise ToolInputError(f"section must be one of {', '.join(TAX_SECTIONS)}")
    form = _str(args, "format") or "json"
    if form not in ("json", "markdown"):
        raise ToolInputError("format must be json or markdown")
    profile = args.get("profile")
    profile_path = _str(args, "profile_path")
    if profile is not None and profile_path:
        raise ToolInputError("give either profile or profile_path, not both")
    reported_csv = _str(args, "reported_csv") or ""
    reported_path = _str(args, "reported_path")
    if reported_csv and reported_path:
        raise ToolInputError("give either reported_csv or reported_path, not both")
    try:
        if profile_path:
            try:
                profile = json.loads(state.resolve(profile_path, "profile_path").read_text(encoding="utf-8-sig"))
            except json.JSONDecodeError as exc:
                raise ToolInputError(f"profile_path: not valid JSON ({exc})") from exc
        if reported_path:
            reported_csv = state.resolve(reported_path, "reported_path").read_text(encoding="utf-8-sig")
        if profile is None:
            if state.tax_inputs is None:
                raise ToolInputError("give a profile (start from tax_starter_profile) or profile_path")
            inputs = state.tax_inputs
            if reported_csv or "today" in args:
                inputs = TaxInputs(inputs.profile, reported_csv or inputs.reported_csv,
                                   _str(args, "today") if "today" in args else inputs.today)
        else:
            inputs = inputs_from_json({"profile": profile, "reported_csv": reported_csv, "today": _str(args, "today")})
        context, payload = report_payload(inputs, state.report.transactions)
    except TaxInputError as exc:
        raise ToolInputError(str(exc)) from exc
    state.tax_inputs, state.tax = inputs, context
    report = payload["report"]
    if form == "markdown":
        if section in ("summary", "all"):
            return payload["markdown"]
        header, sections = _sections(payload["markdown"])
        return f"{header.rstrip()}\n\n{sections.get(_MARKDOWN_HEADINGS[section], '')}\n\n_{DISCLAIMER}_\n"
    if section == "summary":
        return _summary(report)
    if section == "all":
        return report
    return {"headline": report["headline"], "trust": report["verification"]["trust"], section: report[section],
            "disclaimer": report["disclaimer"]}


_PROFILE_SCHEMA = {"type": "object", "description": "Taxpayer profile, as from tax_starter_profile "
                   "(docs/14_tax_assistant.md section 4). Unknown fields are rejected.",
                   "additionalProperties": True}

_MONTH_SCHEMA = {"type": "string", "pattern": r"^\d{4}-\d{2}$", "description": "YYYY-MM; leave out for the latest month (find_payments: all months)"}

TOOLS: tuple[Tool, ...] = (
    Tool("load_data", "Load transactions",
         "Load the user's transactions: a CSV export or a PDF/text bank statement (used only if it reconciles "
         "against its own opening and closing balances). Without a path, loads the bundled sample; "
         "sample='tax_india' loads the synthetic Indian taxpayer (bank data, profile and AIS) for tax_report. "
         "Paths must be inside the folders the server allows.",
         _schema({
             "path": {"type": "string", "description": "CSV, PDF or TXT file"},
             "paths": {"type": "array", "items": {"type": "string"}, "maxItems": 20,
                       "description": "several files put together: more months, or other accounts of the same person"},
             "same_money": {"type": "array", "items": {"type": "string"},
                            "description": "ids from same_money_questions the user says are one transfer between their own accounts"},
             "separate_money": {"type": "array", "items": {"type": "string"},
                                "description": "ids the user says are two unrelated payments"},
             "sample": {"type": "string", "enum": ["spending", "tax_india"]},
             "currency": {"type": "string", "description": "statement currency, e.g. USD, INR (statements only)"},
             "date_order": {"type": "string", "enum": ["dmy", "mdy"], "description": "statements only"},
             "year": {"type": "integer", "description": "statement year when dates omit it"},
             "account_type": {"type": "string", "enum": ["bank", "card"], "description": "statements only"},
         }), _load_data),
    Tool("dataset_summary", "What is loaded",
         "Describe the loaded data: source, transaction count, date range, months, currency, monthly spending, "
         "rejected rows, statement reconciliation, and whether tax inputs are loaded.", _schema(), _dataset),
    Tool("month_overview", "Month overview",
         "Verified overview of one month: total spending with the change from the previous month, categories, "
         "top merchants, largest expenses and income. Each block carries its verification trust.",
         _schema({"month": {"type": "string", "pattern": r"^\d{4}-\d{2}$", "description": "YYYY-MM"}},
                 ("month",)), _month_overview),
    Tool("money_checkup", "Money check-up",
         "Review all loaded transactions: income, spending and savings rate per month, regular monthly payments "
         "and their yearly cost, price changes, and possible double charges. Findings come from fixed rules and "
         "are for the user to check; don't call a charge fraudulent or advise cancelling anything.",
         _schema(), _money_checkup),
    Tool("ask", "Ask the agent",
         "Ask the deterministic agent a question in plain language: spending totals, comparisons, categories, "
         "merchants, largest expenses, or tax questions (after tax_report) such as which form to file, regime "
         "choice, deadlines, red flags, savings. Returns the answer, its status (verified, ambiguous, "
         "unsupported, incomplete, ...), the verification of each figure and the evidence. Out-of-scope requests "
         "(investment, credit, loan advice) are declined; pass that on rather than answering yourself. Everyday "
         "wording and small spelling mistakes are fine; understood_as says how the question was read, so tell the user.",
         _schema({"question": {"type": "string", "maxLength": 500},
                  "previous": {"type": "string", "maxLength": 500,
                               "description": "the question before it, for a follow-up such as 'and October?'"}},
                 ("question",)), _ask),
    Tool("month_story", "The month in short",
         "The latest month in a few sentences: what was spent, what changed and why, and one thing to do about it.",
         _schema(), _coach_tool("story")),
    Tool("find_payments", "Find payments",
         "Payments to one shop, person or group: how many, the total, the total per month and the latest ones.",
         _schema({"name": {"type": "string", "description": "part of the payee's name, or a group such as Dining"},
                  "month": _MONTH_SCHEMA}, ("name",)), _coach_tool("find_payments")),
    Tool("whats_next", "What comes next",
         "Monthly bills and income, what is expected next, a month-end estimate, price changes and possible double "
         "charges. Dates and month-end figures are estimates from past months; say so.",
         _schema(), _coach_tool("regular_and_upcoming")),
    Tool("savings_plan", "Savings plan",
         "What it would take to have a certain amount left over each month: the usual amount left, the gap, and equal "
         "cuts in flexible spending that would close it. An estimate from recent months.",
         _schema({"target": {"type": "number", "description": "amount to have left over each month"}}, ("target",)),
         _coach_tool("savings_plan")),
    Tool("what_if", "What if I spent less",
         "What spending less on one group or payee would keep, per month and per year. An estimate from recent months.",
         _schema({"name": {"type": "string", "description": "the group or payee"},
                  "percent_less": {"type": "number", "minimum": 1, "maximum": 100}}, ("name", "percent_less")),
         _coach_tool("what_if")),
    Tool("check_goals", "Check goals",
         "Compare a month with the user's own goals: what is used, what is left, and what is left per day in a month "
         "under way. Pass only goals the user agreed to; nothing is saved.",
         _schema({"goals": {"type": "array", "maxItems": 12, "items": {
             "type": "object", "additionalProperties": False, "required": ["kind", "amount", "currency"], "properties": {
                 "kind": {"type": "string", "enum": ["all", "group", "payee", "save"],
                          "description": "all = limit on all spending; save = amount to have left over"},
                 "name": {"type": "string", "description": "the group or payee; empty for all and save"},
                 "amount": {"type": "string", "description": "amount a month, such as 250.00"},
                 "currency": {"type": "string"}}}}, "month": _MONTH_SCHEMA}, ("goals",)), _coach_tool("goals")),
    Tool("calculate", "One exact sum",
         "One sum with two numbers from earlier results or from the user, so you never do arithmetic yourself.",
         _schema({"operation": {"type": "string", "enum": ["add", "subtract", "multiply", "divide", "percent"],
                                "description": "percent = a as a percentage of b"},
                  "a": {"type": "string"}, "b": {"type": "string"}}, ("operation", "a", "b")), _coach_tool("calculate")),
    Tool("tax_packs", "Tax rule packs",
         "List the tax rule packs: country, tax year, currency, law, the date the figures were checked, status "
         "and official sources. Add a country with a JSON pack (docs/14_tax_assistant.md section 3).",
         _schema(), _tax_packs),
    Tool("tax_starter_profile", "Blank tax profile",
         "A blank taxpayer profile for India (IN), the United States (US) or the United Kingdom (UK) to fill in "
         "and pass to tax_report.",
         _schema({"jurisdiction": {"type": "string", "enum": sorted(STARTERS)}}, ("jurisdiction",)), _tax_starter),
    Tool("tax_report", "Prepare a tax return",
         "Compute and verify a tax return, the way a CA / CPA prepares one: tax under every filing position "
         "(e.g. India old vs new regime) with the cheaper one recommended, a sourced computation sheet, "
         "independent checks, figures read from the loaded bank data, a match against an AIS / 26AS / 1099 / P60 "
         "CSV, the return form, deadlines and late fees, advance-tax interest, red flags, lawful savings and a "
         "document checklist. Give profile (object) or profile_path; with neither, the last inputs are reused. "
         "section=summary (default) is compact; ask for one section or all; format=markdown returns the "
         "workpaper text. The inputs are kept so ask can answer tax questions.",
         _schema({
             "profile": _PROFILE_SCHEMA,
             "profile_path": {"type": "string", "description": "profile JSON file in an allowed folder"},
             "reported_csv": {"type": "string", "description": "AIS / 26AS / 1099 / P60 figures as CSV text: "
                              "category,amount,tax_deducted,source,reference,date"},
             "reported_path": {"type": "string", "description": "the same CSV as a file in an allowed folder"},
             "today": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$",
                       "description": "work out deadlines, late fees and missed savings as of this date"},
             "section": {"type": "string", "enum": list(TAX_SECTIONS)},
             "format": {"type": "string", "enum": ["json", "markdown"]},
         }), _tax_report),
)
_BY_NAME = {tool.name: tool for tool in TOOLS}


# --- protocol --------------------------------------------------------------------

class MCPServer:
    def __init__(self, state: ServerState) -> None:
        self.state = state
        self.initialized = False

    def handle(self, message: Any) -> Any:
        """Handle one decoded JSON-RPC message (or batch); return the response or None."""
        if isinstance(message, list):
            if not message:
                return _error(None, INVALID_REQUEST, "empty batch")
            responses = [r for r in (self.handle(m) for m in message) if r is not None]
            return responses or None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST,
                          "expected a JSON-RPC 2.0 object")
        method = message.get("method")
        msg_id = message.get("id")
        if method is None:
            return None  # a response to something we never send; ignore
        is_notification = "id" not in message
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return None if is_notification else _error(msg_id, INVALID_PARAMS, "params must be an object")
        try:
            result = self._dispatch(method, params)
        except _RPCError as exc:
            return None if is_notification else _error(msg_id, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001 - never let one request kill the server
            traceback.print_exc(file=self.state.log)
            return None if is_notification else _error(msg_id, INTERNAL_ERROR, f"internal error: {type(exc).__name__}")
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: str, params: dict[str, Any]) -> Any:
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return {"protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "title": "Personal Finance Agent", "version": __version__},
                    "instructions": INSTRUCTIONS}
        if method == "notifications/initialized":
            self.initialized = True
            return None
        if method.startswith("notifications/"):
            return None
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [tool.listing() for tool in TOOLS]}
        if method == "tools/call":
            return self._call(params)
        raise _RPCError(METHOD_NOT_FOUND, f"method not found: {method}")

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        tool = _BY_NAME.get(name) if isinstance(name, str) else None
        if tool is None:
            raise _RPCError(INVALID_PARAMS, f"unknown tool: {name!r}")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            raise _RPCError(INVALID_PARAMS, "arguments must be an object")
        unknown = set(args) - set(tool.input_schema["properties"])
        try:
            if unknown:
                raise ToolInputError(f"unknown argument(s): {', '.join(sorted(unknown))}")
            value = tool.handler(self.state, args)
        except ToolInputError as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        if isinstance(value, str):
            return {"content": [{"type": "text", "text": value}], "isError": False}
        text = json.dumps(value, indent=2, default=str)
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": False}
        if isinstance(value, dict):
            result["structuredContent"] = json.loads(text)
        return result


class _RPCError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def serve(state: ServerState, stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """Read newline-delimited JSON-RPC from stdin until EOF, answering on stdout."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    server = MCPServer(state)
    print(f"personal-finance-agent MCP server {__version__}: {state.source_name}, "
          f"files allowed under {', '.join(str(r) for r in state.roots)}", file=state.log)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response: Any = _error(None, PARSE_ERROR, "parse error")
        else:
            response = server.handle(message)
        if response is not None:
            stdout.write(json.dumps(response, separators=(",", ":"), default=str) + "\n")
            stdout.flush()
    return 0
