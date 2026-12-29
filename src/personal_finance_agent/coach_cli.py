"""Command line for the coach: the same looked-up figures the page and its AI use.

``coach`` runs one tool and prints JSON for an agent to read. ``goals`` keeps
the user's goals on their computer. ``moves`` settles whether equal amounts in
two files are the same money.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Sequence
from decimal import Decimal

from .cli import EXIT_INPUT_ERROR, EXIT_OK, CLIError, StatementOptions, load_transactions
from .coach import Goal, GoalError, build_story, load_goals, parse_goals, save_goals
from .coach_chat import COACH_TOOLS, ToolProblem, desk_for
from .models import Transaction
from .own_accounts import PayeeFileError
from .together import load_moves, save_move

__all__ = ["CLI_TOOLS", "register", "run_tool"]

# propose_goal only makes sense with a button; here the agent asks, then runs ``goals --set``.
CLI_TOOLS = ("story", *(d.name for d in COACH_TOOLS if d.name != "propose_goal"))
_NOTE = ("Figures are worked out from the records. Months ahead, savings plans and what-ifs are estimates. "
         "Quote them exactly; don't add or adjust them.")


def run_tool(name: str, transactions: Sequence[Transaction], arguments: dict[str, object], goals: Sequence[Goal]) -> dict[str, object]:
    """One tool's result. Raises ``ToolProblem`` with a message for the caller."""
    if name == "story":
        if arguments:
            raise ToolProblem("story takes no arguments; it is about the latest month")
        story = build_story(transactions)
        if story is None:
            raise ToolProblem("there is no spending to tell a story about")
        return story
    desk = desk_for(transactions, goals, strict=False)
    if name in ("month_overview", "goals"):
        arguments = {"month": desk.months[-1], **arguments}
    return desk.run(name, arguments)


def _cmd_coach(args: argparse.Namespace) -> int:
    from .cli import _notice

    report = load_transactions(args.csv, StatementOptions.from_args(args))
    _notice(report, args)
    given = {k: getattr(args, k) for k in ("month", "name", "target", "percent_less", "operation", "a", "b") if getattr(args, k) is not None}
    try:
        result = run_tool(args.tool, report.transactions, given, load_goals())
    except PayeeFileError as exc:
        raise CLIError(str(exc)) from exc
    except ToolProblem as exc:
        print(json.dumps({"tool": args.tool, "problem": str(exc)}, indent=2, ensure_ascii=False))
        return EXIT_INPUT_ERROR
    print(json.dumps({"tool": args.tool, "result": result, "note": _NOTE, "data": report.to_dict()}, indent=2, ensure_ascii=False))
    return EXIT_OK


def _goal(text: str, currency: str) -> Goal:
    """``all=30000``, ``save=5000``, ``group:Dining=2000`` or ``payee:Netflix=500``."""
    what, sign, amount = text.rpartition("=")
    kind, _, name = what.partition(":")
    if not sign:
        raise CLIError(f"--set {text!r}: write it as all=AMOUNT, save=AMOUNT, group:NAME=AMOUNT or payee:NAME=AMOUNT")
    try:
        return parse_goals([{"kind": kind.strip(), "name": name, "amount": amount.replace(",", "").strip(), "currency": currency}])[0]
    except GoalError as exc:
        raise CLIError(f"--set {text!r}: {exc}") from exc


def _cmd_goals(args: argparse.Namespace) -> int:
    from .own_accounts import payee_key
    from .web.overview import primary_currency

    try:
        goals = load_goals()
        report = load_transactions(args.csv, StatementOptions.from_args(args)) if args.csv else None
        currency = (args.currency or (primary_currency(report.transactions) if report else None) or "").upper()
        if args.set and not currency:
            raise CLIError("pass --csv FILE (or --currency CODE) with --set, so the goal has a currency")

        def key(kind: str, name: str) -> tuple[str, str]:
            return kind, payee_key(name)

        for text in args.set:
            goal = _goal(text, currency)
            goals = [g for g in goals if key(g.kind, g.name) != key(goal.kind, goal.name)] + [goal]
        for text in args.remove:
            kind, _, name = text.partition(":")
            left = [g for g in goals if key(g.kind, g.name) != key(kind.strip(), name)]
            if len(left) == len(goals):
                raise CLIError(f"no goal {text!r}")
            goals = left
        if args.set or args.remove:
            try:
                save_goals(goals)
            except GoalError as exc:
                raise CLIError(str(exc)) from exc
    except (PayeeFileError, OSError) as exc:
        raise CLIError(str(exc)) from exc
    result: dict[str, object] = {"goals": [{"kind": g.kind, "name": g.name, "amount": f"{g.amount:.2f}", "currency": g.currency} for g in goals]}
    if report and goals:
        month = args.month or max(f"{t.date:%Y-%m}" for t in report.transactions)
        try:
            result["progress"] = desk_for(report.transactions, goals, strict=False).run("goals", {"month": month})
        except ToolProblem as exc:
            raise CLIError(str(exc)) from exc
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return EXIT_OK


def _cmd_moves(args: argparse.Namespace) -> int:
    if not isinstance(args.csv, list):
        raise CLIError("pass --csv once for each file, at least two")
    options = StatementOptions.from_args(args)
    report = load_transactions(args.csv, options)
    known = {m["id"] for m in report.moves}
    try:
        for ids, same in ((args.same, True), (args.separate, False), (args.forget, None)):
            for move in ids:
                if move not in known and not (same is None and move in load_moves()):
                    raise CLIError(f"no pair with id {move!r}; use an id shown by `moves`")
                save_move(move, same)
    except (PayeeFileError, OSError) as exc:
        raise CLIError(str(exc)) from exc
    report = load_transactions(args.csv, options)
    print(json.dumps({"files": [str(p) for p in args.csv], "transactions": len(report.transactions), "notes": list(report.file_notes),
                      "moves": list(report.moves)}, indent=2, ensure_ascii=False))
    return EXIT_OK


def register(sub, add_data_args: Callable[[argparse.ArgumentParser], None]) -> None:
    coach = sub.add_parser("coach", help="look up one thing for a money conversation (JSON)")
    coach.add_argument("tool", choices=CLI_TOOLS, help="; ".join(["story: the latest month in short, with one thing to do",
                       *(f"{d.name}: {d.description}" for d in COACH_TOOLS if d.name in CLI_TOOLS)]).replace("%", "%%"))
    add_data_args(coach)
    coach.add_argument("--month", help="YYYY-MM (default: the latest month, or all months for find_payments)")
    coach.add_argument("--name", help="a shop, person or group")
    coach.add_argument("--target", type=Decimal, help="amount to have left over each month")
    coach.add_argument("--percent-less", type=Decimal, help="1 to 100")
    coach.add_argument("--operation", choices=("add", "subtract", "multiply", "divide", "percent"))
    coach.add_argument("--a", type=Decimal)
    coach.add_argument("--b", type=Decimal)
    coach.set_defaults(handler=_cmd_coach)

    goals = sub.add_parser("goals", help="keep monthly goals on this computer and compare a month with them")
    add_data_args(goals)
    goals.add_argument("--set", action="append", default=[], metavar="GOAL",
                       help="all=30000, save=5000, group:Dining=2000 or payee:NAME=500 (repeatable)")
    goals.add_argument("--remove", action="append", default=[], metavar="GOAL", help="all, save, group:NAME or payee:NAME (repeatable)")
    goals.add_argument("--month", help="YYYY-MM (default: the latest month in the data)")
    goals.set_defaults(handler=_cmd_goals)

    moves = sub.add_parser("moves", help="with several files: is an equal amount in two of them the same money?")
    add_data_args(moves)
    moves.add_argument("--same", action="append", default=[], metavar="ID", help="the user moved it between their own accounts")
    moves.add_argument("--separate", action="append", default=[], metavar="ID", help="two unrelated payments")
    moves.add_argument("--forget", action="append", default=[], metavar="ID", help="delete a saved answer")
    moves.set_defaults(handler=_cmd_moves)
