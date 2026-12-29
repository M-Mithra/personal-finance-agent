"""Goals, what-if amounts and the story of the latest month.

Fixed rules over the verified records; no model. Goals are sent by the page
with each request and never stored here. A saving shown for "what if" is
arithmetic on what was usually spent, not a promise.
"""

from __future__ import annotations

import calendar
import datetime as _dt
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .checkup import Checkup, build_checkup, verify_checkup
from .models import Direction, Transaction
from .outlook import build_outlook
from .own_accounts import PayeeFileError, _file, payee_key, payee_name, write_private

__all__ = ["Goal", "GoalError", "build_plan", "build_story", "load_goals", "parse_goals", "save_goals"]

_ZERO = Decimal("0")
_CENT = Decimal("0.01")
MAX_GOALS = 20
CLOSE = Decimal("0.80")       # of a limit
USUAL_MONTHS = 3              # whole months the usual amount is taken from
LEVERS = 6
ONE_PAYMENT = Decimal("0.80")  # of a rise, to call it one payment
# Hard to change from one month to the next, so not offered as a "what if".
_FIXED = {"housing", "rent", "mortgage", "utilities", "health", "healthcare", "medical", "education", "insurance",
          "fees", "taxes", "tax", "loan", "loans", "savings", "transfer", "cash"}


class GoalError(ValueError):
    """The goals sent can't be used; the message says why."""


@dataclass(frozen=True, slots=True)
class Goal:
    kind: str          # "all" and "group" and "payee" are limits; "save" is money left over
    name: str          # of the group or payee
    amount: Decimal
    currency: str


def parse_goals(raw: object) -> list[Goal]:
    if not isinstance(raw, list) or len(raw) > MAX_GOALS:
        raise GoalError(f"goals must be a list of at most {MAX_GOALS}")
    goals = []
    for item in raw:
        if not isinstance(item, dict) or item.get("kind") not in ("all", "group", "payee", "save"):
            raise GoalError("each goal needs a kind: all, group, payee or save")
        name, currency = item.get("name") or "", item.get("currency")
        if not isinstance(name, str) or len(name) > 200 or (item["kind"] in ("group", "payee")) != bool(name.strip()):
            raise GoalError("a goal for a group or payee needs its name")
        if not isinstance(currency, str) or not (len(currency) == 3 and currency.isalpha()):
            raise GoalError("a goal needs a currency")
        try:
            amount = Decimal(str(item.get("amount")))
        except InvalidOperation:
            raise GoalError("a goal needs an amount") from None
        if not amount.is_finite() or not 0 < amount < Decimal("1e12"):
            raise GoalError("a goal's amount must be more than zero")
        goals.append(Goal(item["kind"], name.strip(), amount.quantize(_CENT), currency.upper()))
    return goals


def load_goals() -> list[Goal]:
    """Goals saved by the command line on this computer (the page keeps its own, in the browser)."""
    path = _file("goals.json")
    try:
        return parse_goals(json.loads(path.read_text(encoding="utf-8"))["goals"])
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PayeeFileError(f"the saved goals in {path} cannot be read; fix or delete that file") from exc


def save_goals(goals: Sequence[Goal]) -> None:
    if len(goals) > MAX_GOALS:
        raise GoalError(f"{MAX_GOALS} goals at most; remove one first")
    write_private(_file("goals.json"), {"version": 1, "goals": [
        {"kind": g.kind, "name": g.name, "amount": str(g.amount), "currency": g.currency} for g in goals]})


def _month(day: _dt.date) -> str:
    return f"{day:%Y-%m}"


def _label(month: str) -> str:
    return f"{_dt.date.fromisoformat(month + '-01'):%B %Y}"


def _of(t: Transaction) -> tuple[str, str]:
    """What a payment counts towards: its group, or its payee when it has none."""
    return ("group", t.category) if t.category else ("payee", payee_name(t))


def _matches(goal: Goal, t: Transaction) -> bool:
    if goal.kind == "group":
        return (t.category or "").casefold() == goal.name.casefold()
    if goal.kind == "payee":
        return payee_key(payee_name(t)) == payee_key(goal.name)
    return True


def _sum(rows: Sequence[Transaction], direction: Direction) -> Decimal:
    return sum((t.amount for t in rows if t.direction is direction), _ZERO)


def _usual(rows: Sequence[Transaction], checkup: Checkup) -> tuple[list[Transaction], Decimal, str]:
    """The expenses a usual month is taken from, how many months they make, and that in words."""
    spent = [t for t in rows if t.direction is Direction.EXPENSE]
    whole = [f.month for f in checkup.months if not f.partial][-USUAL_MONTHS:]
    if whole:
        words = f"Average of {' and '.join(map(_label, whole))}" if len(whole) == 2 else (
            f"Average of the last {len(whole)} whole months" if len(whole) > 2 else f"Based on {_label(whole[0])}")
        return [t for t in spent if _month(t.date) in whole], Decimal(len(whole)), words
    first, last = min(t.date for t in rows), max(t.date for t in rows)
    days = (last - first).days + 1
    if days < 25:
        return [], Decimal(1), "Add at least a month of payments to see what small changes would do."
    return spent, Decimal(days) / 30, f"Based on {days} days of payments, counted as a 30-day month"


def _levers(rows: Sequence[Transaction], checkup: Checkup) -> tuple[list[dict[str, str]], str]:
    spent, months, words = _usual(rows, checkup)
    totals: dict[tuple[str, str], list] = {}
    for t in spent:
        kind, name = _of(t)
        key = (kind, name.casefold() if kind == "group" else payee_key(name))
        entry = totals.setdefault(key, [name, _ZERO, 0])
        entry[1] += t.amount
        entry[2] += 1
    found = [(kind, name, total) for (kind, key), (name, total, count) in totals.items()
             if not (kind == "group" and key in _FIXED) and not (kind == "payee" and count < 2)]
    found.sort(key=lambda item: (-item[2], item[1]))
    return [{"kind": kind, "name": name, "monthly": f"{(total / months).quantize(_CENT):.2f}"}
            for kind, name, total in found[:LEVERS]], words


def build_plan(transactions: Sequence[Transaction], month: str, goals: Sequence[Goal]) -> dict[str, object] | None:
    """Progress on each goal in ``month``, and the amounts "what if" starts from."""
    checkup = build_checkup(transactions)
    if not checkup.months or verify_checkup(checkup, transactions):
        return None
    rows = [t for t in transactions if t.currency.upper() == checkup.currency]
    flow = next((f for f in checkup.months if f.month == month), None)
    in_month = [t for t in rows if _month(t.date) == month]
    last = max(t.date for t in rows)
    running = flow is not None and flow.partial and month == _month(last)
    days_left = calendar.monthrange(last.year, last.month)[1] - last.day if running else 0
    levers, basis = _levers(rows, checkup)
    return {
        "month": month, "currency": checkup.currency, "partial": bool(flow and flow.partial), "days_left": days_left,
        "goals": [_progress(g, in_month, checkup.currency, days_left) for g in goals],
        "levers": levers, "basis": basis,
        "groups": sorted({t.category for t in rows if t.category and t.direction is Direction.EXPENSE}),
        "spent": f"{_sum(in_month, Direction.EXPENSE):.2f}",
        "left_over": f"{flow.net:.2f}" if flow and flow.income else None,
    }


def _progress(goal: Goal, in_month: Sequence[Transaction], currency: str, days_left: int) -> dict[str, object]:
    base = {"kind": goal.kind, "name": goal.name, "amount": f"{goal.amount:.2f}", "currency": goal.currency}
    if goal.currency != currency:
        return {**base, "status": "other_currency", "so_far": None, "left": None, "daily": None, "percent": 0}
    if goal.kind == "save":
        income = _sum(in_month, Direction.INCOME)
        if not income:
            return {**base, "status": "no_income", "so_far": None, "left": None, "daily": None, "percent": 0}
        so_far = income + _sum(in_month, Direction.REFUND) - _sum(in_month, Direction.EXPENSE)
        status = "running" if days_left else "met" if so_far >= goal.amount else "missed"
        left = goal.amount - so_far
    else:
        so_far = _sum([t for t in in_month if _matches(goal, t)], Direction.EXPENSE)
        left = goal.amount - so_far
        status = "over" if left < 0 else "close" if days_left and so_far >= CLOSE * goal.amount else "running" if days_left else "met"
    daily = (left / days_left).quantize(_CENT) if goal.kind != "save" and days_left and left > 0 else None
    percent = int(max(_ZERO, min(so_far / goal.amount, Decimal(1))) * 100)
    return {**base, "status": status, "so_far": f"{so_far:.2f}", "left": f"{left:.2f}",
            "daily": f"{daily:.2f}" if daily is not None else None, "percent": percent}


# --- the month's story -----------------------------------------------------------

def build_story(transactions: Sequence[Transaction]) -> dict[str, object] | None:
    """The latest month in a few sentences, with one thing worth doing."""
    checkup = build_checkup(transactions)
    if not checkup.months or verify_checkup(checkup, transactions):
        return None
    rows = [t for t in transactions if t.currency.upper() == checkup.currency]
    now = checkup.months[-1]
    if not now.spending:
        return None
    before = checkup.months[-2] if len(checkup.months) > 1 else None
    last = max(t.date for t in rows)

    def money(amount: Decimal) -> str:
        return f"{checkup.currency} {amount:.2f}"

    lines, risen = [], None
    if now.partial:
        lines.append(f"{_label(now.month)} isn't complete in your data. {money(now.spending)} was spent, up to {last.day} {last:%B}.")
        outlook = build_outlook(transactions)
        if outlook and outlook.estimate:
            lines.append(f"At this pace it would end at about {money(outlook.estimate.total)}. That is an estimate.")
    elif before and not before.partial and before.spending and _next(before.month) == now.month:
        change = now.spending - before.spending
        name = _label(before.month).split()[0]
        lines.append(f"You spent {money(now.spending)} in {_label(now.month)}, " + (
            f"{money(abs(change))} {'more' if change > 0 else 'less'} than in {name}." if change else f"the same as in {name}."))
        up, down = _movers(rows, before.month, now.month)
        said = [f"{move[1]} went {way} by {money(abs(move[2]))}" for move, way in ((up, "up"), (down, "down")) if move]
        if said:
            lines.append(" and ".join(said) + ".")
        risen = up
        biggest = max((t for t in rows if up and t.direction is Direction.EXPENSE and _month(t.date) == now.month
                       and _of(t) == up[:2]), key=lambda t: t.amount, default=None)
        known = {payee_key(payee_name(t)) for t in rows if _month(t.date) == before.month}
        if biggest and payee_key(payee_name(biggest)) not in known and biggest.amount >= ONE_PAYMENT * up[2]:
            lines.append(f"Most of the rise in {up[1]} is one payment: {money(biggest.amount)} to {payee_name(biggest)}.")
            risen = None  # a one-off is no reason for a monthly limit
    else:
        lines.append(f"You spent {money(now.spending)} in {_label(now.month)}.")
    if now.income and not now.partial:
        lines.append(f"{money(now.net)} was left over from what came in." if now.net >= 0 else
                     f"That is {money(-now.net)} more than came in.")
    return {"month": now.month, "lines": lines, "todo": _todo(checkup, now.month, before, risen, money)}


def _next(month: str) -> str:
    year, number = int(month[:4]), int(month[5:])
    return f"{year + number // 12:04d}-{number % 12 + 1:02d}"


def _movers(rows: Sequence[Transaction], before: str, now: str):
    """The group or payee that rose most and the one that fell most, as (kind, name, change)."""
    change: dict[tuple[str, str], Decimal] = defaultdict(lambda: _ZERO)
    for t in rows:
        if t.direction is Direction.EXPENSE and _month(t.date) in (before, now):
            change[_of(t)] += t.amount if _month(t.date) == now else -t.amount
    ordered = sorted(((k, n, c) for (k, n), c in change.items()), key=lambda m: (m[2], m[1]))
    return (ordered[-1] if ordered[-1][2] > 0 else None), (ordered[0] if ordered[0][2] < 0 else None)


def _todo(checkup: Checkup, month: str, before, risen, money) -> dict[str, object] | None:
    """One thing, the most useful first. Something to check or try, never financial advice."""
    double = [c for c in checkup.double_charges if _month(c.dates[-1]) == month]
    if double:
        c = double[0]
        return {"text": f"Check the {len(c.dates)} payments of {money(c.amount)} to {c.payee}. If one is a mistake, "
                        f"{money(c.excess)} is owed back to you.", "goal": None}
    rises = [p for p in checkup.price_changes if p.yearly_change > 0 and _month(p.last_paid) == month]
    if rises:
        p = max(rises, key=lambda item: item.yearly_change)
        return {"text": f"Decide if {p.payee} is still worth {money(p.amount)} a month. It used to be {money(p.previous_amount)}.",
                "goal": None}
    if risen and before and not (risen[0] == "group" and risen[1].casefold() in _FIXED):
        kind, name, amount = risen
        return {"text": f"Try a monthly limit for {name}. Going back to {_label(before.month).split()[0]}'s level "
                        f"would keep {money(amount)} a month.", "goal": {"kind": kind, "name": name}}
    return {"text": "Set a goal for the month, and I'll keep track of it.", "goal": {"kind": "all", "name": ""}}
