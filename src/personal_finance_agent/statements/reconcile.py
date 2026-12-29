"""Turn parsed statement rows into transactions and prove them against the statement.

Direction of each row ("money out" or "money in") comes from, in order of
trust:

1. an explicit sign marker on the amount (``-``, ``( )``, ``CR``, ``DR``);
2. which column the amount sits under (Money out / Money in headers);
3. the running balance: the change between two printed balances must equal
   the signed sum of the rows between them. When rows between two balances
   have unknown directions, every sign combination is tried and only a
   unique solution is accepted.

Every printed balance is then a checkpoint the rows must reach exactly
(Decimal arithmetic, no tolerance): the opening balance plus all rows must
equal each running balance, every "brought/carried forward" line, and the
closing balance; printed totals must equal the sum of their rows. A failure
names the page and line where the chain first breaks and the most likely
cause (missing row, flipped sign, duplicated row).

Credit-card statements are handled with the opposite balance convention
(charges raise the balance owed).
"""

from __future__ import annotations

import datetime as _dt
import itertools
import sys
import re
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from ..models import Direction
from .parse import BalanceMark, DateToken, Money, ParsedStatement, RawRow, StatementError

__all__ = [
    "Check",
    "Reconciliation",
    "ReconciliationStatus",
    "StatementRow",
    "reconcile",
    "resolve_dates",
]

_ZERO = Decimal("0")
_MAX_UNKNOWN_IN_SEGMENT = 14  # 2**14 sign combinations at most

_TRANSFER = re.compile(
    r"\b(transfer|xfer|trf|to savings|from savings|to checking|from checking|"
    r"own account)\b"
    # Paying a card's bill. "Debit card payment" and "card payment to SHOP" are purchases.
    r"|\b(credit ?card|cc) (bill ?)?(payment|pymt|pmt|autopay|bill)\b(?! (fees?|charges?)\b)"
    r"|\b(payment|bill ?pay(ment)?) (to|for|of) (\w+ )?credit ?card\b"
    r"|(?<!debit )\bcard (bill )?(payment|autopay)\b(?! (to|at|fees?|charges?)\b)",
    re.IGNORECASE,
)
_REFUND = re.compile(r"\b(refund\w*|reversal|returned|chargeback|reimburse\w*)\b", re.IGNORECASE)
_CARD_PAYMENT = re.compile(r"\b(payment|thank you|autopay|direct debit)\b", re.IGNORECASE)


class ReconciliationStatus(StrEnum):
    RECONCILED = "reconciled"    # printed opening + rows == printed closing, all checks pass
    PARTIAL = "partial"          # running balances check out, but no printed opening/closing pair
    FAILED = "failed"            # a check failed or some rows could not be resolved
    UNVERIFIED = "unverified"    # the statement prints no balances to check against


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    passed: bool
    detail: str
    page: int | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class StatementRow:
    page: int
    line: int
    date: _dt.date
    description: str
    amount: Decimal
    flow: str                    # "out" or "in"
    direction: Direction
    flow_source: str             # "marker", "column", "balance", "convention"
    printed_balance: Decimal | None


@dataclass(slots=True)
class Reconciliation:
    status: ReconciliationStatus
    rows: list[StatementRow]
    checks: list[Check]
    issues: list[str]
    notes: list[str]
    account_type: str
    currency: str | None
    date_order: str | None
    opening: Decimal | None
    closing: Decimal | None
    computed_closing: Decimal | None
    total_out: Decimal = _ZERO
    total_in: Decimal = _ZERO
    unresolved_rows: list[tuple[int, int]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status is ReconciliationStatus.RECONCILED


# --- dates -------------------------------------------------------------------


def _valid(day: int, month: int, year: int) -> bool:
    try:
        _dt.date(year, month, day)
    except ValueError:
        return False
    return True


def resolve_dates(rows: list[RawRow], *, date_order: str | None = None,
                  year_hint: int | None = None) -> tuple[list[_dt.date], str | None]:
    """Resolve every row's date; numeric day/month order is decided globally.

    For numeric dates (``03/04/2025``) the order is ``date_order`` if given;
    otherwise the only order under which every date is valid, or, if both
    are valid, the only one under which the statement runs chronologically.
    Otherwise the statement is ambiguous and the caller must say.
    """
    numeric = [row.date for row in rows if row.date.kind == "numeric"]
    order = date_order
    if numeric and order is None:
        feasible = []
        for candidate in ("dmy", "mdy"):
            pairs = [(t.a, t.b) if candidate == "dmy" else (t.b, t.a) for t in numeric]
            if all(_valid(day, month, t.year) for (day, month), t in zip(pairs, numeric)):
                dates = [_dt.date(t.year, month, day) for (day, month), t in zip(pairs, numeric)]
                feasible.append((candidate, dates == sorted(dates)))
        if not feasible:
            raise StatementError("dates are not valid in either day/month order")
        if len(feasible) == 1:
            order = feasible[0][0]
        else:
            chronological = [c for c, ordered in feasible if ordered]
            if len(chronological) != 1:
                raise StatementError(
                    "day/month order is ambiguous (e.g. 03/04 could be 3 April or March 4); "
                    "pass date_order='dmy' or 'mdy' (CLI: --date-order)"
                )
            order = chronological[0]

    resolved: list[_dt.date] = []
    year = year_hint
    previous_month: int | None = None
    for row in rows:
        token: DateToken = row.date
        if token.kind == "numeric":
            day, month = (token.a, token.b) if order == "dmy" else (token.b, token.a)
        else:
            day, month = token.a, token.b
        token_year = token.year
        if token_year is None:
            if year is None:
                raise StatementError(
                    f"page {row.page} line {row.line}: date {token.text!r} has no year and the "
                    "statement shows none; pass year= (CLI: --year)"
                )
            if previous_month is not None and month < previous_month - 6:
                year += 1  # statement crossed a year end (Dec -> Jan)
            token_year = year
        else:
            year = token_year
        previous_month = month
        if not _valid(day, month, token_year):
            raise StatementError(f"page {row.page} line {row.line}: invalid date {token.text!r}")
        resolved.append(_dt.date(token_year, month, day))
    return resolved, order


# --- direction ---------------------------------------------------------------


def _signed_balance(money: Money, account_type: str) -> Decimal:
    negative = money.marker == "minus" or money.marker == ("dr" if account_type == "bank" else "cr")
    return -money.value if negative else money.value


def _marker_flow(money: Money, account_type: str) -> str | None:
    if money.marker is None:
        return None
    if account_type == "bank":
        return "out" if money.marker in {"minus", "dr"} else "in"
    return "in" if money.marker in {"minus", "cr"} else "out"


def _column_flow(money: Money, columns: dict[str, int]) -> str | None:
    if "out" not in columns or "in" not in columns:
        return None
    distance_out = abs(money.end - columns["out"])
    distance_in = abs(money.end - columns["in"])
    if distance_out == distance_in:
        return None
    return "out" if distance_out < distance_in else "in"


def _delta(flow: str, amount: Decimal, account_type: str) -> Decimal:
    """Effect of a row on the printed balance."""
    money_in = flow == "in"
    if account_type == "card":
        return -amount if money_in else amount
    return amount if money_in else -amount


def _direction(flow: str, description: str, account_type: str) -> Direction:
    if account_type == "card":
        if flow == "out":
            return Direction.EXPENSE
        return Direction.TRANSFER if _CARD_PAYMENT.search(description) else Direction.REFUND
    if _TRANSFER.search(description):
        return Direction.TRANSFER
    if flow == "in":
        return Direction.REFUND if _REFUND.search(description) else Direction.INCOME
    return Direction.EXPENSE


# --- reconciliation ----------------------------------------------------------


@dataclass(slots=True)
class _Work:
    raw: RawRow
    date: _dt.date
    amount: Decimal
    money: Money
    flow: str | None
    source: str | None


def reconcile(statement: ParsedStatement, *, date_order: str | None = None,
              year: int | None = None, account_type: str | None = None) -> Reconciliation:
    """Resolve directions and verify the rows against every printed balance."""
    kind = account_type or statement.account_type
    issues: list[str] = []
    notes: list[str] = []
    checks: list[Check] = []

    dates, order = resolve_dates(statement.rows, date_order=date_order,
                                 year_hint=year or statement.year_hint)

    # The statement's own sign convention: if some amounts are marked as
    # money out ("-", "DR"), unmarked amounts are money in, and vice versa
    # for "CR"-marked credits. Card statements conventionally leave charges
    # unmarked. Convention-based directions stay "soft": a balance may
    # overrule them (recorded as a note).
    markers = {m.marker for raw in statement.rows for m in raw.amounts if m.marker}
    if kind == "card":
        convention = "out"
    elif markers & {"minus", "dr"}:
        convention = "in"
    elif "cr" in markers:
        convention = "out"
    else:
        convention = None

    work: list[_Work] = []
    balance_only: list[BalanceMark] = []
    for raw, date in zip(statement.rows, dates):
        amounts = [m for m in raw.amounts if m.value != _ZERO] or raw.amounts[:1]
        if not amounts:
            # A dated balance-only line (e.g. a daily balance): a checkpoint.
            if raw.balance is not None:
                balance_only.append(BalanceMark("checkpoint", raw.balance, raw.page, raw.line))
            continue
        if len(amounts) > 1:
            flows = {_column_flow(m, raw.columns or statement.columns) for m in amounts}
            if len(amounts) == 2 and flows == {"out", "in"}:
                issues.append(f"page {raw.page} line {raw.line}: amounts in both the money-out "
                              "and money-in columns")
            else:
                issues.append(f"page {raw.page} line {raw.line}: {len(amounts)} amounts on one row; "
                              "cannot tell which is the transaction")
            continue
        money = amounts[0]
        marker, column = _marker_flow(money, kind), _column_flow(money, raw.columns or statement.columns)
        if marker and column and marker != column:
            issues.append(f"page {raw.page} line {raw.line}: sign marker says money {marker} "
                          f"but the amount sits in the money-{column} column")
        if marker:
            flow, source = marker, "marker"
        elif column:
            flow, source = column, "column"
        elif convention:
            flow, source = convention, "convention"
        else:
            flow, source = None, None
        work.append(_Work(raw, date, money.value, money, flow, source))

    # Merge rows and balance marks in printed order.
    events: list[tuple[tuple[int, int], str, object]] = [
        ((w.raw.page, w.raw.line), "row", w) for w in work
    ]
    places = {"start": (0, 0), "end": (sys.maxsize, 0)}  # summary balances apply at the ends
    events += [(places.get(m.applies, (m.page, m.line)), "mark", m)
               for m in statement.balances + balance_only]
    events.sort(key=lambda event: (event[0], 0 if event[1] == "row" else 1))

    marks = [m for m in statement.balances if m.kind in {"opening", "closing"}]
    opening_mark = next((m for m in marks if m.kind == "opening"), None)
    closing_mark = next((m for m in reversed(marks) if m.kind == "closing"), None)
    opening = _signed_balance(opening_mark.money, kind) if opening_mark else None
    closing = _signed_balance(closing_mark.money, kind) if closing_mark else None

    current: Decimal | None = None
    previous_anchor: tuple[int, int] | None = None
    segment: list[_Work] = []
    anchors_checked = 0
    unresolved: set[tuple[int, int]] = set()

    def solve(rows: list[_Work], need: Decimal) -> list[tuple[int, ...]]:
        if not rows or len(rows) > _MAX_UNKNOWN_IN_SEGMENT:
            return []
        return [signs for signs in itertools.product((-1, 1), repeat=len(rows))
                if sum((sign * w.amount for sign, w in zip(signs, rows)), _ZERO) == need]

    def assign(rows: list[_Work], signs: tuple[int, ...]) -> list[_Work]:
        overruled = []
        for sign, w in zip(signs, rows):
            increases = sign > 0
            flow = ("in" if increases else "out") if kind == "bank" else ("out" if increases else "in")
            if w.source == "convention" and flow != w.flow:
                overruled.append(w)
            w.flow, w.source = flow, "balance"
        return overruled

    def anchor(target: Decimal, page: int, line: int, label: str, applies: str | None = None) -> None:
        nonlocal current, previous_anchor, segment, anchors_checked
        here = None if applies == "start" else (page, line)
        until = "the end of the statement" if applies == "end" else f"page {page} line {line}"
        name = f"balance@p{page}l{line}"
        hard = [w for w in segment if w.flow is None]
        soft = [w for w in segment if w.source == "convention"]
        if current is None:
            for w in hard:
                unresolved.add((w.raw.page, w.raw.line))
            if hard:
                notes.append(f"rows before the first printed balance (page {page} line {line}) "
                             "could not be checked")
            current, previous_anchor, segment = target, here, []
            return
        anchors_checked += 1
        fixed_sum = sum((_delta(w.flow, w.amount, kind) for w in segment
                         if w.flow and w.source != "convention"), _ZERO)
        soft_sum = sum((_delta(w.flow, w.amount, kind) for w in soft), _ZERO)
        need = target - current - fixed_sum - soft_sum   # what the unknown rows must add
        where = (f"page {previous_anchor[0]} line {previous_anchor[1]}"
                 if previous_anchor else "the start of the statement")

        if not hard and need == _ZERO:
            checks.append(Check(name, True, f"{label} {target} matches", page, line))
        else:
            solutions = solve(hard, need) if hard else []
            if len(solutions) == 1:
                assign(hard, solutions[0])
                checks.append(Check(name, True, f"{label} {target} matches; directions of "
                                    f"{len(hard)} row(s) derived from the balance", page, line))
            else:
                # Let convention-signed rows move too: a lost "-" is recoverable.
                pool = hard + soft
                relaxed = solve(pool, target - current - fixed_sum) if soft else []
                if len(relaxed) == 1:
                    for w in assign(pool, relaxed[0]):
                        notes.append(f"page {w.raw.page} line {w.raw.line}: direction taken from the "
                                     "running balance, against the statement's sign convention")
                    checks.append(Check(name, True, f"{label} {target} matches; directions "
                                        "derived from the balance", page, line))
                elif hard:
                    for w in hard:
                        unresolved.add((w.raw.page, w.raw.line))
                    reason = (f"{max(len(solutions), len(relaxed))} combinations of directions reach it"
                              if solutions or relaxed else
                              "no combination of directions reaches it (a row may be missing)")
                    checks.append(Check(name, False, f"{label} {target}: {reason}", page, line))
                else:
                    checks.append(Check(
                        name, False,
                        f"{label} printed {target}, rows give {target - need} (off by {abs(need)}): "
                        + _diagnose(segment, need, where, until), page, line))
        current, previous_anchor, segment = target, here, []

    for _, kind_of_event, item in events:
        if kind_of_event == "row":
            segment.append(item)
            if item.raw.balance is not None:
                anchor(_signed_balance(item.raw.balance, kind), item.raw.page, item.raw.line,
                       "running balance")
        else:
            mark: BalanceMark = item
            label = {"opening": "opening balance", "closing": "closing balance"}.get(mark.kind, "balance forward")
            anchor(_signed_balance(mark.money, kind), mark.page, mark.line, label, mark.applies)

    if segment:
        for w in segment:
            if w.flow is None:
                unresolved.add((w.raw.page, w.raw.line))
        notes.append("rows after the last printed balance are not checked against a balance")

    if any(w.source == "convention" for w in work):
        notes.append("unmarked amounts were read using the statement's sign convention "
                     f"(money {convention})" + (", the usual convention for cards" if kind == "card" else ""))

    rows: list[StatementRow] = []
    for w in work:
        if w.flow is None:
            unresolved.add((w.raw.page, w.raw.line))
            continue
        direction = _direction(w.flow, w.raw.description, kind)
        rows.append(StatementRow(w.raw.page, w.raw.line, w.date, w.raw.description, w.amount,
                                 w.flow, direction, w.source,
                                 _signed_balance(w.raw.balance, kind) if w.raw.balance else None))
        if direction in {Direction.TRANSFER, Direction.REFUND}:
            notes.append(f"page {w.raw.page} line {w.raw.line}: {w.raw.description!r} marked "
                         f"{direction.value} from its wording; check it")

    total_out = sum((r.amount for r in rows if r.flow == "out"), _ZERO)
    total_in = sum((r.amount for r in rows if r.flow == "in"), _ZERO)
    computed_closing = None
    if opening is not None:
        computed_closing = opening + sum((_delta(r.flow, r.amount, kind) for r in rows), _ZERO)
    if opening is not None and closing is not None and not unresolved:
        passed = computed_closing == closing
        checks.append(Check("statement_total", passed,
                            f"opening {opening} + rows = {computed_closing}; printed closing {closing}"
                            + ("" if passed else f" (off by {abs(closing - computed_closing)})")))
    for total in statement.totals:
        actual = total_out if total.kind == "out" else total_in
        passed = actual == total.money.value
        checks.append(Check(f"printed_total_{total.kind}", passed,
                            f"printed total money {total.kind} {total.money.value}; rows sum to {actual}",
                            total.page, total.line))

    for page, line in sorted(unresolved):
        issues.append(f"page {page} line {line}: could not tell whether money went in or out")

    if issues or any(not check.passed for check in checks):
        status = ReconciliationStatus.FAILED
    elif opening is not None and closing is not None:
        status = ReconciliationStatus.RECONCILED
    elif anchors_checked:
        status = ReconciliationStatus.PARTIAL
        notes.append("the statement has no printed opening and closing balance pair, "
                     "so the total could not be proven")
    else:
        status = ReconciliationStatus.UNVERIFIED

    return Reconciliation(status, rows, checks, issues, notes, kind, statement.currency, order,
                          opening, closing, computed_closing, total_out, total_in, sorted(unresolved))


def _diagnose(segment: list[_Work], need: Decimal, where: str, until: str) -> str:
    """Most likely cause of a balance mismatch of ``need`` within ``segment``."""
    gap = abs(need)
    for w in segment:
        if w.amount * 2 == gap:
            return (f"the direction of page {w.raw.page} line {w.raw.line} "
                    f"({w.raw.description!r}, {w.amount}) is probably flipped")
    for w in segment:
        if w.amount == gap:
            return (f"page {w.raw.page} line {w.raw.line} ({w.raw.description!r}, {w.amount}) "
                    "may be duplicated or not belong here")
    return (f"a transaction of {gap} is probably missing or misread between {where} "
            f"and {until}")
