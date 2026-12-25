"""Command line interface: ask the agent about your own transaction CSV.

Usage::

    personal-finance-agent ask "How much did I spend in August?" --csv my.csv
    personal-finance-agent chat --csv my.csv
    personal-finance-agent check --csv my.csv

Without ``--provider`` the deterministic agent answers (no model, no network).
With ``--provider ollama|gemini`` the experimental LLM loop (DEC-023) answers;
every figure is still computed and verified by deterministic tools.

Exit codes: 0 answered (or asked a clarifying question), 1 the input data or
configuration could not be used, 3 the agent could not produce a verified
answer.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .config import AppConfig, ConfigError, load_config
from .data import REQUIRED_COLUMNS, DataError, load_csv
from .models import Direction, Transaction
from .normalization import normalize_records
from .observability import configure_logging
from .runtime.state import AgentState, ResponseStatus
from .synthetic import SYNTHETIC_CSV_PATH
from .validation import RejectedRecord, validate_records

__all__ = ["CLIError", "DataReport", "load_transactions", "main", "state_to_dict"]

EXIT_OK = 0
EXIT_INPUT_ERROR = 1
EXIT_UNVERIFIED = 3

# Outcomes that are a legitimate answer to the user (including "I need more
# information" and "that's out of scope").
_ANSWERED = {ResponseStatus.VERIFIED, ResponseStatus.AMBIGUOUS, ResponseStatus.UNSUPPORTED}
_MAX_REJECTED_SHOWN = 20


class CLIError(Exception):
    """A problem the user must fix (bad file, missing key, ...)."""


@dataclass(frozen=True, slots=True)
class DataReport:
    """What was loaded from the CSV, for display and JSON output."""

    path: Path
    is_sample: bool
    transactions: tuple[Transaction, ...]
    rejected: tuple[RejectedRecord, ...] = ()
    load_warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def date_range(self) -> tuple[str, str] | None:
        if not self.transactions:
            return None
        dates = [t.date for t in self.transactions]
        return min(dates).isoformat(), max(dates).isoformat()

    def monthly_spending(self) -> dict[str, dict[str, Decimal]]:
        """Expense totals per month and currency, e.g. {"2025-08": {"USD": ...}}."""
        totals: dict[str, dict[str, Decimal]] = {}
        for t in sorted(self.transactions, key=lambda t: t.date):
            if t.direction is not Direction.EXPENSE:
                continue
            month = totals.setdefault(t.date.strftime("%Y-%m"), {})
            month[t.currency] = month.get(t.currency, Decimal("0")) + t.amount
        return totals

    def to_dict(self) -> dict[str, object]:
        date_range = self.date_range
        return {
            "path": str(self.path),
            "is_sample": self.is_sample,
            "transactions": len(self.transactions),
            "rejected_rows": len(self.rejected),
            "date_range": list(date_range) if date_range else None,
        }


def load_transactions(path: str | Path | None) -> DataReport:
    """Load, validate and normalize a CSV; reject the file only if unusable.

    Individual bad rows are skipped and reported rather than failing the whole
    file, so one malformed line in a bank export doesn't block analysis.
    """
    is_sample = path is None
    csv_path = Path(path) if path is not None else SYNTHETIC_CSV_PATH
    if not csv_path.is_file():
        if is_sample:
            raise CLIError("no --csv given and the bundled sample data was not found; pass --csv PATH")
        raise CLIError(f"file not found: {csv_path}")

    try:
        loaded = load_csv(csv_path)
    except DataError as exc:
        raise CLIError(f"could not read {csv_path}: {exc}") from exc

    # Empty file / no header (row_number None) or bad header: nothing loads.
    file_level = [i for i in loaded.issues if i.row_number is None or i.field == "header"]
    if file_level:
        details = "; ".join(issue.message for issue in file_level)
        raise CLIError(
            f"{csv_path} cannot be used: {details}\n"
            f"Required columns: {', '.join(REQUIRED_COLUMNS)}"
        )
    row_warnings = tuple(
        f"row {issue.row_number}: {issue.field}: {issue.message}" for issue in loaded.issues
    )

    validated = validate_records(loaded.raw_records)
    if not validated.accepted:
        raise CLIError(
            f"{csv_path} has no usable transactions "
            f"({len(validated.rejected)} row(s) rejected; run `check` for details)"
        )
    return DataReport(
        path=csv_path,
        is_sample=is_sample,
        transactions=tuple(normalize_records(validated.accepted)),
        rejected=validated.rejected,
        load_warnings=row_warnings,
    )


def _create_client(args: argparse.Namespace):
    if args.provider is None:
        return None
    from .llm.factory import create_llm_client

    try:
        return create_llm_client(
            args.provider, model=args.model, base_url=args.base_url, timeout=args.timeout
        )
    except Exception as exc:  # adapter config errors: missing key, bad model name
        raise CLIError(f"could not set up provider {args.provider!r}: {exc}") from exc


def answer(question: str, transactions: Sequence[Transaction], client=None,
           config: AppConfig | None = None) -> AgentState:
    """Answer one question with the deterministic agent or the LLM loop."""
    if client is None:
        from .runtime.agent import run

        return run(question, transactions)
    from .runtime.llm_loop import run_llm_loop

    loop_config = (config or AppConfig()).llm_loop_config()
    return run_llm_loop(question, transactions, client, loop_config)


def _period_label(period: object) -> str:
    return str(getattr(period, "label", period))


def state_to_dict(state: AgentState, *, include_trace: bool = False) -> dict[str, object]:
    """JSON-safe summary of a finished run."""
    result: dict[str, object] = {
        "request": state.request,
        "response": state.response,
        "response_status": state.response_status.value,
        "intent": state.intent.value,
        "intent_status": state.intent_status.value,
        "periods": [_period_label(p) for p in state.periods],
        "tools": list(state.completed_actions),
        "verification": [
            {"tool": record.action_name, "trust": record.trust, "status": record.status}
            for record in state.verification_records
        ],
        "errors": list(state.errors),
        "notes": list(state.assumptions),
        "model": state.model_identifier,
        "llm_steps": state.llm_steps_used,
        "termination_reason": state.termination_reason,
        "execution_id": state.execution_id,
        "duration_ms": state.duration_ms,
        "error_categories": sorted({r.category.value for r in state.error_records}),
    }
    if include_trace:
        result["trajectory"] = [
            {"stage": entry.stage.value, "description": entry.description}
            for entry in state.trajectory
        ]
    return result


def format_state(state: AgentState, *, show_trace: bool = False) -> str:
    """Human-readable answer followed by how it was produced."""
    lines = [state.response, ""]
    lines.append(f"  status  {state.response_status.value}")
    if state.verification_records:
        checks = ", ".join(f"{r.action_name}: {r.trust}" for r in state.verification_records)
        lines.append(f"  checks  {checks}")
    if state.model_identifier:
        lines.append(f"  model   {state.model_identifier} ({state.llm_steps_used} model step(s))")
    for record in state.error_records:
        lines.append(f"  error   [{record.category.value}] {record.message}")
    if show_trace:
        lines.append(f"  run     {state.execution_id} ({state.duration_ms} ms)")
        for note in state.assumptions:
            lines.append(f"  note    {note}")
        lines.append("  trace")
        for entry in state.trajectory:
            lines.append(f"    {entry.stage.value:<13} {entry.description}")
    return "\n".join(lines)


def _exit_code(state: AgentState) -> int:
    return EXIT_OK if state.response_status in _ANSWERED else EXIT_UNVERIFIED


def _notice(report: DataReport, args: argparse.Namespace) -> None:
    """Context the user should see, on stderr so --json stdout stays clean."""
    if report.is_sample:
        print(f"Using the bundled sample data ({report.path}). Pass --csv to analyze your own file.",
              file=sys.stderr)
    skipped = len(report.rejected) + len(report.load_warnings)
    if skipped:
        print(f"Skipped {skipped} unusable row(s); run `check --csv {report.path}` for details.",
              file=sys.stderr)
    if getattr(args, "provider", None) == "gemini":
        print("Note: with --provider gemini, summaries of your transactions (totals, categories, "
              "merchants) are sent to Google's Gemini API.", file=sys.stderr)


def _cmd_ask(args: argparse.Namespace) -> int:
    report = load_transactions(args.csv)
    client = _create_client(args)
    _notice(report, args)
    state = answer(args.question, report.transactions, client, args.config)
    if args.json:
        payload = state_to_dict(state, include_trace=args.trace)
        payload["data"] = report.to_dict()
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(format_state(state, show_trace=args.trace))
    return _exit_code(state)


def _cmd_chat(args: argparse.Namespace) -> int:
    report = load_transactions(args.csv)
    client = _create_client(args)
    _notice(report, args)
    first, last = report.date_range or ("?", "?")
    print(f"Loaded {len(report.transactions)} transactions ({first} to {last}). "
          "Ask a question, or type 'quit' to exit.")
    while True:
        try:
            question = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return EXIT_OK
        if question.lower() in {"quit", "exit", "q"}:
            return EXIT_OK
        if not question:
            continue
        print()
        state = answer(question, report.transactions, client, args.config)
        print(format_state(state, show_trace=args.trace))


def _cmd_check(args: argparse.Namespace) -> int:
    report = load_transactions(args.csv)
    first, last = report.date_range or ("?", "?")
    directions = Counter(t.direction.value for t in report.transactions)
    currencies = sorted({t.currency for t in report.transactions})
    monthly = report.monthly_spending()
    if args.json:
        print(json.dumps({
            **report.to_dict(),
            "directions": dict(directions),
            "currencies": currencies,
            "monthly_spending": {m: {c: str(v) for c, v in totals.items()} for m, totals in monthly.items()},
            "rejected": [
                {"row": r.row_number, "issues": [f"{i.field}: {i.message}" for i in r.issues]}
                for r in report.rejected
            ],
            "row_warnings": list(report.load_warnings),
        }, indent=2))
        return EXIT_OK

    print(f"File          {report.path}{'  (sample data)' if report.is_sample else ''}")
    print(f"Transactions  {len(report.transactions)} usable, {len(report.rejected)} rejected")
    print(f"Date range    {first} to {last}")
    print(f"Directions    {', '.join(f'{k} {v}' for k, v in sorted(directions.items()))}")
    print(f"Currencies    {', '.join(currencies)}")
    if len(currencies) > 1:
        print("              (mixed currencies: totals are never added across currencies)")
    print("Spending by month (months you can ask about):")
    for month, totals in monthly.items():
        print(f"  {month}  " + ", ".join(f"{c} {v:.2f}" for c, v in totals.items()))
    problems = [
        f"row {r.row_number}: " + "; ".join(f"{i.field}: {i.message}" for i in r.issues)
        for r in report.rejected
    ] + list(report.load_warnings)
    if problems:
        print(f"Problems ({len(problems)}):")
        for line in problems[:_MAX_REJECTED_SHOWN]:
            print(f"  {line}")
        if len(problems) > _MAX_REJECTED_SHOWN:
            print(f"  ... and {len(problems) - _MAX_REJECTED_SHOWN} more (use --json for all)")
    return EXIT_OK


def _build_parser() -> argparse.ArgumentParser:
    from .llm.factory import DEFAULT_MODELS, PROVIDERS

    parser = argparse.ArgumentParser(
        prog="personal-finance-agent",
        description="Ask grounded, verified questions about your transaction data.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_data_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--csv", default=None,
                       help=f"transaction CSV with columns: {', '.join(REQUIRED_COLUMNS)} "
                            "(default: bundled sample data)")
        p.add_argument("--json", action="store_true", help="print machine-readable JSON")
        p.add_argument("-v", "--verbose", action="store_true",
                       help="log execution events to stderr (request text is redacted)")
        p.add_argument("--log-file", default=None,
                       help="also write execution events as JSON lines to this file")

    def add_agent_args(p: argparse.ArgumentParser) -> None:
        defaults = ", ".join(f"{k}: {v}" for k, v in DEFAULT_MODELS.items())
        p.add_argument("--provider", choices=PROVIDERS, default=None,
                       help="use the experimental LLM loop with this provider "
                            "(default: deterministic agent, no model)")
        p.add_argument("--model", default=None, help=f"model name (defaults: {defaults})")
        p.add_argument("--base-url", default=None, help="Ollama server URL")
        p.add_argument("--timeout", type=float, default=None, help="per model call, in seconds (default: 120)")
        p.add_argument("--trace", action="store_true", help="show every lifecycle step")

    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    add_data_args(ask)
    add_agent_args(ask)
    ask.set_defaults(handler=_cmd_ask)

    chat = sub.add_parser("chat", help="ask questions interactively")
    add_data_args(chat)
    add_agent_args(chat)
    chat.set_defaults(handler=_cmd_chat)

    check = sub.add_parser("check", help="validate a CSV and show which months it covers")
    add_data_args(check)
    check.set_defaults(handler=_cmd_check)
    return parser


def _apply_config(args: argparse.Namespace) -> None:
    """Merge flags over PFA_* environment settings and set up logging."""
    try:
        config = load_config(
            csv_path=args.csv,
            provider=getattr(args, "provider", None),
            model=getattr(args, "model", None),
            ollama_base_url=getattr(args, "base_url", None),
            timeout=getattr(args, "timeout", None),
            log_level="INFO" if args.verbose else None,
            log_file=args.log_file,
        )
        configure_logging(config.log_level, log_format=config.log_format,
                          log_file=config.log_file,
                          include_request_text=config.log_request_text)
    except (ConfigError, OSError) as exc:
        raise CLIError(f"configuration: {exc}") from exc
    args.config = config
    args.csv = config.csv_path
    if hasattr(args, "provider"):
        args.provider, args.model = config.provider, config.model
        args.base_url, args.timeout = config.ollama_base_url, config.timeout


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        _apply_config(args)
        return args.handler(args)
    except CLIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
