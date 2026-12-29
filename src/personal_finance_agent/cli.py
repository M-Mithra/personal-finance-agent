"""Command line interface: ask the agent about your own transaction CSV.

Usage::

    personal-finance-agent ask "How much did I spend in August?" --csv my.csv
    personal-finance-agent chat --csv my.csv
    personal-finance-agent check --csv my.csv
    personal-finance-agent checkup --csv my.csv       # savings, regular bills, price rises, double charges
    personal-finance-agent tax --profile me.json --csv bank.csv
    personal-finance-agent ask "Old or new regime?" --profile me.json --csv bank.csv
    personal-finance-agent mcp --csv my.csv           # MCP server for Claude Desktop, Cursor, ...

Without ``--provider`` the deterministic agent answers (no model, no network).
With ``--provider ollama|gemini`` the experimental LLM loop (DEC-023) answers;
every figure is still computed and verified by deterministic tools.
Tax questions go to the tax advisor (``tax/advisor.py``), which computes from a
taxpayer profile and versioned rule packs and verifies independently.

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
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from .config import AppConfig, ConfigError, load_config, load_env_file
from .data import REQUIRED_COLUMNS, DataError, load_csv
from .models import Direction, Transaction
from .normalization import normalize_records
from .observability import configure_logging
from .own_accounts import (OWN, SPENDING, PayeeFileError, Question, apply_answers, forget, load_answers,
                           payee_key, payee_name, questions, remember)
from .sorting import load_groups, sort_transactions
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
    statement: dict[str, object] | None = None  # reconciliation report for PDF/text statements
    own_transfers: int = 0                 # rows the user's saved answers turned into transfers
    questions: tuple[Question, ...] = ()   # large payments only the user can explain
    batches: tuple[int, ...] = ()          # rows from each file, when several are loaded together
    file_notes: tuple[str, ...] = ()       # what was done when files were put together
    moves: tuple[dict[str, object], ...] = ()  # equal amounts in two files: the same money?
    sorts: bool = False                    # the file has no categories, so the tool sorts it
    sorted_by_user: tuple[str, ...] = ()   # payees in this file whose group the user chose
    as_loaded: tuple[Transaction, ...] | None = None  # before saved answers, so one can be undone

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
            "statement_status": self.statement["status"] if self.statement else None,
            "own_transfers": self.own_transfers,
            "questions_for_user": [q.to_dict() for q in self.questions],
            **({"file_notes": list(self.file_notes), "same_money_questions": [m for m in self.moves if m["same"] is None]}
               if self.batches else {}),
        }


STATEMENT_SUFFIXES = {".pdf", ".txt"}


@dataclass(frozen=True, slots=True)
class StatementOptions:
    """Overrides for statement import (all optional; detected when omitted)."""

    currency: str | None = None
    date_order: str | None = None
    year: int | None = None
    account_type: str | None = None

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "StatementOptions":
        return cls(getattr(args, "currency", None), getattr(args, "date_order", None),
                   getattr(args, "year", None), getattr(args, "account_type", None))


def _import(path: Path, options: StatementOptions):
    from .statements import StatementError, import_statement

    try:
        return import_statement(path, currency=options.currency, date_order=options.date_order,
                                year=options.year, account_type=options.account_type)
    except StatementError as exc:
        raise CLIError(f"{path}: {exc}") from exc


def _first_failure(report: dict[str, object]) -> str:
    failed = [c["detail"] for c in report["checks"] if not c["passed"]]
    return (failed or report["issues"] or report["notes"] or ["no balances to check against"])[0]


def report_from_import(path: Path, result) -> DataReport:
    """Validate and normalize a reconciled import's rows like any CSV."""
    from .data import RawRecord

    raw = [RawRecord(index, row, f"{path.name}:{row['transaction_id']}")
           for index, row in enumerate(result.rows, 1)]
    validated = validate_records(raw)
    return with_answers(DataReport(path=path, is_sample=False,
                                    transactions=tuple(normalize_records(validated.accepted)),
                                    rejected=validated.rejected, statement=result.report()))


def with_answers(report: DataReport) -> DataReport:
    """Apply what the user has said about payees, and note what is still unclear."""
    if report.is_sample:
        return report
    try:
        answers, groups = load_answers(), load_groups()
    except PayeeFileError as exc:
        raise CLIError(str(exc)) from exc
    original = report.transactions if report.as_loaded is None else report.as_loaded
    transactions, changed = apply_answers(original, answers)
    transactions, sorts = sort_transactions(transactions, groups, report.batches)
    return replace(report, transactions=transactions, as_loaded=original, own_transfers=changed, sorts=sorts,
                   sorted_by_user=tuple(sorted({payee_name(t) for t in transactions if payee_key(payee_name(t)) in groups}))
                   if sorts else (),
                   questions=questions(transactions, answers))


def load_statement(path: Path, options: StatementOptions | None = None) -> DataReport:
    """Import a statement and use it only if it reconciles against itself."""
    result = _import(path, options or StatementOptions())
    if not result.reconciliation.ok:
        report = result.report()
        raise CLIError(
            f"{path} does not reconcile ({report['status']}): {_first_failure(report)}\n"
            f"Run `personal-finance-agent import {path}` for the full report."
        )
    return report_from_import(path, result)


def load_transactions(path: str | Path | Sequence[str | Path] | None,
                      options: StatementOptions | None = None) -> DataReport:
    """Load, validate and normalize a CSV; reject the file only if unusable.

    Individual bad rows are skipped and reported rather than failing the whole
    file, so one malformed line in a bank export doesn't block analysis.
    Several paths are put together as one set (see ``together.py``).
    """
    if isinstance(path, (list, tuple)):
        if len(path) == 1:
            return load_transactions(path[0], options)
        from .together import load_moves, load_together

        try:
            return load_together([load_transactions(p, options) for p in path], load_moves())
        except PayeeFileError as exc:
            raise CLIError(str(exc)) from exc
    is_sample = path is None
    csv_path = Path(path) if path is not None else SYNTHETIC_CSV_PATH
    if not csv_path.is_file():
        if is_sample:
            raise CLIError("no --csv given and the bundled sample data was not found; pass --csv PATH")
        raise CLIError(f"file not found: {csv_path}")
    if csv_path.suffix.lower() in STATEMENT_SUFFIXES:
        return load_statement(csv_path, options)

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
    return with_answers(DataReport(
        path=csv_path,
        is_sample=is_sample,
        transactions=tuple(normalize_records(validated.accepted)),
        rejected=validated.rejected,
        load_warnings=row_warnings,
    ))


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
           config: AppConfig | None = None, tax=None) -> AgentState:
    """Answer one question with the tax advisor, the deterministic agent or the LLM loop.

    Tax questions always go to the deterministic tax advisor (``tax`` carries
    the profile, third-party statement and date); the spending agent itself
    still declines tax requests (DEC-037).
    """
    from .tax.advisor import answer_tax, is_tax_question

    if is_tax_question(question, getattr(tax, "profile", None) is not None):
        return answer_tax(question, transactions,
                          profile=getattr(tax, "profile", None), reported=getattr(tax, "reported", None),
                          today=getattr(tax, "today", None))
    from .outlook import answer_outlook

    ahead = answer_outlook(question, transactions)
    if ahead is not None:
        return ahead
    from .checkup import answer_checkup, checkup_topic

    topic = checkup_topic(question)
    if topic is not None:
        return answer_checkup(question, transactions, topic)
    from .left_out import explain_left_out, left_out_note

    explained = explain_left_out(question, transactions)
    if explained is not None:
        return explained
    from .money_in import answer_money_in

    received = answer_money_in(question, transactions)
    if received is not None:
        return received
    from .pace import answer_pace

    paced = answer_pace(question, transactions)
    if paced is not None:
        return paced
    from .by_amount import answer_by_amount

    listed = answer_by_amount(question, transactions)
    if listed is not None:
        return listed
    state = _spending_answer(question, transactions, client, config)
    note = left_out_note(state, transactions)
    if note:
        state.response += f"\n\n{note}"
    return state


def answer_in_words(question: str, transactions: Sequence[Transaction], previous: str | None = None,
                    config: AppConfig | None = None, tax=None) -> tuple[AgentState, str | None]:
    """Answer without a model, reading follow-ups, everyday wordings and small spelling mistakes.

    Also returns the question it was taken as, when that differs, to be shown.
    """
    from .follow_up import complete_question
    from .rephrase import correct_spelling, rephrase

    spelled = correct_spelling(question, transactions)
    full = complete_question(spelled, previous, transactions) or (spelled if spelled != question else None)
    why = rephrase(full or question, transactions)
    if why and why.startswith("Why did"):
        full = why if why.lower().rstrip("?") != (full or question).lower().rstrip("?") else full
    state = answer(full or question, transactions, None, config, tax)
    if state.response_status in {ResponseStatus.UNSUPPORTED, ResponseStatus.AMBIGUOUS}:
        other = rephrase(full or question, transactions)  # the same question in words the tools know
        if other and other != full:
            again = answer(other, transactions, None, config, tax)
            if again.response_status is ResponseStatus.VERIFIED:
                full, state = other, again
    if (previous and full is None and state.response_status is ResponseStatus.UNSUPPORTED
            and len(question.split()) <= 4):
        state.response = ("I'm not sure how that follows from your last question. Could you ask it in full? "
                          "For example: \"How much did I spend in August?\"")
    return state, full


def _spending_answer(question: str, transactions: Sequence[Transaction], client,
                     config: AppConfig | None) -> AgentState:
    if client is None:
        from .runtime.agent import run

        return run(question, transactions)
    from .runtime.llm_loop import run_llm_loop

    loop_config = (config or AppConfig()).llm_loop_config()
    state = run_llm_loop(question, transactions, client, loop_config)
    if state.termination_reason in ("model_error", "max_retries_invalid"):
        return _answer_without_model(state, transactions)
    return state


def _answer_without_model(failed: AgentState, transactions) -> AgentState:
    """Answer with the local calculator after the model failed, and say so.

    Done here and not in the loop, so evaluations never credit a model with an
    answer it did not give.
    """
    from .runtime.agent import run

    provider = (failed.model_identifier or "").partition(":")[0]
    name = provider.capitalize() if provider else "The model"
    state = run(failed.request, transactions)
    if state.response_status is not ResponseStatus.VERIFIED:
        return failed
    state.response += (f"\n\n{name} couldn't answer just now, so this was worked out on your "
                       "computer without it.")
    state.model_identifier = failed.model_identifier
    state.termination_reason = "model_fallback"
    for record in failed.error_records:
        state.add_error(record.category, record.message)
    return state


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


def _when(question: Question) -> str:
    if question.payments == 1:
        return f"on {question.date}"
    return f"in {question.payments} payments (latest {question.date})"


def _notice(report: DataReport, args: argparse.Namespace) -> None:
    """Context the user should see, on stderr so --json stdout stays clean."""
    if report.is_sample:
        print(f"Using the bundled sample data ({report.path}). Pass --csv to analyze your own file.",
              file=sys.stderr)
    if report.own_transfers:
        print(f"note: {report.own_transfers} payment(s) to or from accounts you marked as your own are "
              "not counted as spending or income.", file=sys.stderr)
    for text in report.file_notes:
        print(f"note: {text}", file=sys.stderr)
    for m in report.moves:
        if m["same"] is None:
            print(f"question: {m['currency']} {m['amount']} left {m['out_file']} on {m['out_date']} and the same amount reached "
                  f"{m['in_file']} on {m['in_date']}. Is it the same money? Counted as spending and income until answered with: "
                  f"moves --same {m['id']} (or --separate {m['id']})", file=sys.stderr)
    for q in report.questions:
        print(f"question: {q.currency} {q.amount:.2f} to {q.payee!r} {_when(q)} is "
              f"{q.to_dict()['percent_of_spending']}% of the spending in this file. Is it real spending, or money "
              f"moved to the user's own account? It is counted as spending until answered with: "
              f"payees --own NAME (or --spending NAME)", file=sys.stderr)
    from .statements.importer import INSTALMENT_NOTE

    for note in (report.statement or {}).get("notes", []):
        if note.startswith(INSTALMENT_NOTE):  # changes what "spending" means
            print(f"note: {note}", file=sys.stderr)
    skipped = len(report.rejected) + len(report.load_warnings)
    if skipped:
        print(f"Skipped {skipped} unusable row(s); run `check --csv {report.path}` for details.",
              file=sys.stderr)
    if getattr(args, "provider", None) == "gemini":
        print("Note: with --provider gemini, your question, totals, categories and the names of shops "
              "or people you paid are sent to Google's Gemini API. Bank descriptions are not.", file=sys.stderr)


def _tax_context(args: argparse.Namespace):
    from .tax.cli import TaxCLIError, tax_context_from_args

    try:
        return tax_context_from_args(args)
    except TaxCLIError as exc:
        raise CLIError(str(exc)) from exc


def _cmd_ask(args: argparse.Namespace) -> int:
    report = load_transactions(args.csv, StatementOptions.from_args(args))
    client = _create_client(args)
    tax = _tax_context(args)
    _notice(report, args)
    if client is None:
        state, understood = answer_in_words(args.question, report.transactions, args.previous, args.config, tax)
    else:
        state, understood = answer(args.question, report.transactions, client, args.config, tax), None
    if args.json:
        payload = state_to_dict(state, include_trace=args.trace)
        payload["understood_as"] = understood
        payload["data"] = report.to_dict()
        print(json.dumps(payload, indent=2, default=str))
    else:
        if understood:
            print(f"Taken as: {understood}")
        print(format_state(state, show_trace=args.trace))
    return _exit_code(state)


def _cmd_chat(args: argparse.Namespace) -> int:
    report = load_transactions(args.csv, StatementOptions.from_args(args))
    client = _create_client(args)
    tax = _tax_context(args)
    _notice(report, args)
    first, last = report.date_range or ("?", "?")
    print(f"Loaded {len(report.transactions)} transactions ({first} to {last}). "
          "Ask a question, or type 'quit' to exit.")
    previous = None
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
        if client is None:
            state, understood = answer_in_words(question, report.transactions, previous, args.config, tax)
            if understood:
                print(f"Taken as: {understood}")
        else:
            state = answer(question, report.transactions, client, args.config, tax)
        previous = state.request
        print(format_state(state, show_trace=args.trace))


def _cmd_check(args: argparse.Namespace) -> int:
    report = load_transactions(args.csv, StatementOptions.from_args(args))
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


def _cmd_payees(args: argparse.Namespace) -> int:
    """Save, remove or list the user's answers about payees."""
    given = [(name, kind) for kind, names in ((OWN, args.own), (SPENDING, args.spending)) for name in names]
    if any(not payee_key(name) for name in [n for n, _ in given] + args.forget):
        raise CLIError("a payee name is empty")
    keys = [payee_key(name) for name, _ in given]
    if len(set(keys)) != len(keys):
        raise CLIError("the same payee is given twice")
    report = load_transactions(args.csv, StatementOptions.from_args(args)) if args.csv else None
    if report:
        known = {payee_key(payee_name(t)) for t in report.transactions}
        for name, _ in given:
            if payee_key(name) not in known:
                raise CLIError(f"no payee named {name!r} in {report.path}; use the name exactly as the tool shows it")
    try:
        for name, kind in given:
            remember(name, kind)
        for name in args.forget:
            if not forget(name):
                raise CLIError(f"no saved answer for {name!r}")
        answers = load_answers()
    except (PayeeFileError, OSError) as exc:
        raise CLIError(str(exc)) from exc
    if report:
        report = load_transactions(args.csv, StatementOptions.from_args(args))  # with the new answers
    open_questions = report.questions if report else ()
    if args.json:
        print(json.dumps({"saved": list(answers.values()),
                          "questions_for_user": [q.to_dict() for q in open_questions]}, indent=2))
        return EXIT_OK
    for kind, title in ((OWN, "Your own accounts (not spending or income)"), (SPENDING, "Confirmed spending")):
        names = sorted(entry["name"] for entry in answers.values() if entry["kind"] == kind)
        print(f"{title}: {', '.join(names) or 'none saved'}")
    if report:
        print("Payments to explain:" if open_questions else "Payments to explain: none")
        for q in open_questions:
            print(f"  {q.currency} {q.amount:.2f}  {q.payee}, {_when(q)}  "
                  f"({q.to_dict()['percent_of_spending']}% of spending)")
    return EXIT_OK


def _cmd_checkup(args: argparse.Namespace) -> int:
    from .checkup import build_checkup, checkup_to_dict, format_checkup, verify_checkup

    report = load_transactions(args.csv, StatementOptions.from_args(args))
    _notice(report, args)
    checkup = build_checkup(report.transactions)
    problems = verify_checkup(checkup, report.transactions)
    if args.json:
        print(json.dumps(checkup_to_dict(checkup, problems), indent=2))
    elif problems:
        print("The check-up could not be verified: " + "; ".join(problems), file=sys.stderr)
    else:
        print(format_checkup(checkup))
    return EXIT_UNVERIFIED if problems else EXIT_OK


def _format_import_report(report: dict[str, object]) -> str:
    status = report["status"]
    marker = {"reconciled": "RECONCILED", "partial": "PARTIAL", "failed": "FAILED",
              "unverified": "UNVERIFIED"}[status]
    lines = [
        f"{marker}  {report['source']}",
        f"  account       {report['account_type']} ({report['currency']})",
        f"  transactions  {report['transactions']}",
        f"  opening       {report['opening_balance']}",
        f"  closing       {report['closing_balance']} printed, {report['computed_closing_balance']} computed",
        f"  money out     {report['total_out']}",
        f"  money in      {report['total_in']}",
    ]
    checks = report["checks"]
    passed = sum(1 for c in checks if c["passed"])
    lines.append(f"  checks        {passed}/{len(checks)} passed")
    for check in checks:
        if not check["passed"]:
            lines.append(f"    FAIL  {check['detail']}")
    for issue in report["issues"]:
        lines.append(f"    ISSUE {issue}")
    for note in report["notes"]:
        lines.append(f"    note  {note}")
    return "\n".join(lines)


def _cmd_import(args: argparse.Namespace) -> int:
    path = Path(args.statement)
    if not path.is_file():
        raise CLIError(f"file not found: {path}")
    result = _import(path, StatementOptions.from_args(args))
    report = result.report()
    written = None
    if args.output and (result.reconciliation.ok or args.allow_unreconciled):
        target = Path(args.output)
        if target.exists() and not args.force:
            raise CLIError(f"{target} exists; pass --force to overwrite")
        written = str(result.write_csv(target))
    report["written"] = written
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_import_report(report))
        if written:
            print(f"\nWrote {len(result.rows)} transactions to {written}")
        elif args.output:
            print("\nNot written: the statement does not reconcile (use --allow-unreconciled to write anyway).")
        else:
            print("\nPass -o FILE to save the transactions as CSV.")
    return EXIT_OK if result.reconciliation.ok else EXIT_UNVERIFIED


def _cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import ServerState, serve
    from .web.tax_api import TaxInputError, read_inputs_files

    report = load_transactions(args.csv, StatementOptions.from_args(args))
    name = "Sample data" if report.is_sample else report.path.name if not isinstance(args.csv, list) else f"{len(args.csv)} files"
    roots = []
    for raw in [".", *(args.root or [])]:
        root = Path(raw).expanduser().resolve()
        if not root.is_dir():
            raise CLIError(f"--root {raw}: not a folder")
        roots.append(root)
    state = ServerState(args.config, report, name, tuple(dict.fromkeys(roots)))
    try:
        state.set_tax(read_inputs_files(args.profile, args.reported, args.today))
    except TaxInputError as exc:
        raise CLIError(str(exc)) from exc
    try:
        return serve(state)
    except KeyboardInterrupt:
        return EXIT_OK


def _cmd_serve(args: argparse.Namespace) -> int:
    from .web.server import STATIC_DIR, AppState, create_server

    report = load_transactions(args.csv, StatementOptions.from_args(args))
    name = "Sample data" if report.is_sample else report.path.name if not isinstance(args.csv, list) else f"{len(args.csv)} files"
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        print(f"Warning: binding to {args.host} exposes your financial data to other machines "
              "on the network. There is no authentication.", file=sys.stderr)
    from .web.tax_api import TaxInputError, read_inputs_files

    app = AppState(args.config, report, name)
    try:
        app.set_tax_inputs(read_inputs_files(args.profile, args.reported, args.today))
    except TaxInputError as exc:
        raise CLIError(str(exc)) from exc
    try:
        server = create_server(app, args.host, args.port)
    except OSError as exc:
        raise CLIError(f"could not listen on {args.host}:{args.port}: {exc}") from exc
    url = f"http://{'localhost' if args.host in {'127.0.0.1', '::1'} else args.host}:{server.server_address[1]}/"
    print(f"Personal Finance Agent UI: {url}  (Ctrl+C to stop)")
    if not (STATIC_DIR / "index.html").is_file():
        print("The UI is not built yet: run `bash scripts/build_web.sh`. The API is running.", file=sys.stderr)
    if args.open:
        import webbrowser

        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return EXIT_OK


def _cmd_tax(args: argparse.Namespace) -> int:
    from .tax.cli import TaxCLIError, run_tax

    try:
        return run_tax(args, load_transactions, StatementOptions.from_args(args))
    except TaxCLIError as exc:
        raise CLIError(str(exc)) from exc


class _OneOrMore(argparse.Action):
    """One value stays as it is; a repeated option becomes a list."""

    def __call__(self, parser, namespace, value, option_string=None) -> None:
        before = getattr(namespace, self.dest)
        setattr(namespace, self.dest, value if before is None else [*(before if isinstance(before, list) else [before]), value])


def _build_parser() -> argparse.ArgumentParser:
    from .llm.factory import DEFAULT_MODELS, PROVIDERS
    from .tax.cli import add_tax_context_args, register as register_tax

    parser = argparse.ArgumentParser(
        prog="personal-finance-agent",
        description="Ask grounded, verified questions about your transaction data.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_statement_args(p: argparse.ArgumentParser) -> None:
        group = p.add_argument_group("statement options (PDF/text statements only)")
        group.add_argument("--currency", default=None, help="ISO currency code if the statement doesn't state it")
        group.add_argument("--date-order", choices=("dmy", "mdy"), default=None,
                           help="day/month order for numeric dates like 03/04/2025")
        group.add_argument("--year", type=int, default=None, help="year for dates printed without one")
        group.add_argument("--account-type", choices=("bank", "card"), default=None,
                           help="override detection (card: charges raise the balance owed)")

    def add_data_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--csv", default=None, action=_OneOrMore,
                       help=f"transaction CSV with columns: {', '.join(REQUIRED_COLUMNS)}, "
                            "or a PDF/text bank statement (used only if it reconciles) "
                            "(default: bundled sample data). Repeat it to use several months or accounts together")
        p.add_argument("--json", action="store_true", help="print machine-readable JSON")
        add_statement_args(p)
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
    ask.add_argument("--previous", default=None, metavar="QUESTION", help="the question before it, for a follow-up such as \"and October?\"")
    add_data_args(ask)
    add_agent_args(ask)
    add_tax_context_args(ask)
    ask.set_defaults(handler=_cmd_ask)

    chat = sub.add_parser("chat", help="ask questions interactively")
    add_data_args(chat)
    add_agent_args(chat)
    add_tax_context_args(chat)
    chat.set_defaults(handler=_cmd_chat)

    check = sub.add_parser("check", help="validate a CSV and show which months it covers")
    add_data_args(check)
    check.set_defaults(handler=_cmd_check)

    checkup = sub.add_parser("checkup", help="review savings, regular bills, price rises and double charges")
    add_data_args(checkup)
    checkup.set_defaults(handler=_cmd_checkup)

    payees = sub.add_parser("payees", help="say which payees are your own accounts, so transfers aren't spending")
    add_data_args(payees)
    payees.add_argument("--own", action="append", default=[], metavar="NAME",
                        help="money to or from NAME is a transfer between your own accounts (repeatable)")
    payees.add_argument("--spending", action="append", default=[], metavar="NAME",
                        help="payments to NAME are real spending; don't ask again (repeatable)")
    payees.add_argument("--forget", action="append", default=[], metavar="NAME", help="delete a saved answer")
    payees.set_defaults(handler=_cmd_payees)

    imp = sub.add_parser("import", help="convert a PDF/text statement to CSV, proven against its balances")
    imp.add_argument("statement", help="statement file (.pdf or .txt)")
    imp.add_argument("-o", "--output", default=None, help="write the transactions CSV here")
    imp.add_argument("--allow-unreconciled", action="store_true",
                     help="write the CSV even if the statement does not reconcile")
    imp.add_argument("--force", action="store_true", help="overwrite an existing output file")
    imp.add_argument("--json", action="store_true", help="print the report as JSON")
    imp.add_argument("-v", "--verbose", action="store_true", help="log events to stderr")
    imp.add_argument("--log-file", default=None, help="also write events as JSON lines here")
    add_statement_args(imp)
    imp.set_defaults(handler=_cmd_import, csv=None)

    serve = sub.add_parser("serve", help="open the web UI (local only)")
    serve.add_argument("--host", default="127.0.0.1", help="interface to bind (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8765, help="port (default: 8765; 0 = any free port)")
    serve.add_argument("--open", action="store_true", help="open the UI in your browser")
    add_data_args(serve)
    add_agent_args(serve)
    add_tax_context_args(serve)
    serve.set_defaults(handler=_cmd_serve)

    mcp = sub.add_parser("mcp", help="run an MCP server on stdin/stdout (Claude Desktop, Cursor, ...)")
    mcp.add_argument("--root", action="append", default=None, metavar="DIR",
                     help="also allow load_data / tax_report to read files in DIR (repeatable; "
                          "the working directory is always allowed)")
    add_data_args(mcp)
    add_tax_context_args(mcp)
    mcp.set_defaults(handler=_cmd_mcp)

    from .coach_cli import register as register_coach

    register_coach(sub, add_data_args)
    register_tax(sub, add_statement_args, _cmd_tax)
    return parser


def _apply_config(args: argparse.Namespace) -> None:
    """Merge flags over PFA_* environment settings and set up logging."""
    try:
        config = load_config(
            csv_path=None if isinstance(args.csv, list) else args.csv,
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
    if not isinstance(args.csv, list):
        args.csv = config.csv_path
    if hasattr(args, "provider"):
        args.provider, args.model = config.provider, config.model
        args.base_url, args.timeout = config.ollama_base_url, config.timeout


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if argv is None:  # started as a command, not called from code or a test
            try:
                load_env_file()
            except ConfigError as exc:
                raise CLIError(f"configuration: {exc}") from exc
        _apply_config(args)
        return args.handler(args)
    except CLIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
