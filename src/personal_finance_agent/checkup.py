"""Money check-up: the review a careful adviser does before any advice.

Four questions about the whole set of transactions, answered from fixed rules:

* **Cash flow**: income, spending, refunds and what was left, month by month.
* **Regular payments**: the same payee about once a month at a steady amount.
* **Price changes**: a regular payment whose amount moved, and what that costs
  over a year.
* **Possible double charges**: the same payee and amount within two days.

These are observations to check, never accusations or advice. Rules lean
towards missing a case over raising a false one, and two payments alone are
only called "possible". Transfers are left out of cash flow. Currencies are
never mixed: the review covers the most used currency and says what it skipped.

``verify_checkup`` recomputes the totals by a separate route and re-tests every
finding against its own transactions.
"""

from __future__ import annotations

import calendar
import datetime as _dt
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal

from .models import Direction, Transaction

__all__ = [
    "Checkup", "DoubleCharge", "MonthFlow", "RegularPayment", "answer_checkup",
    "build_checkup", "checkup_topic", "checkup_to_dict", "format_checkup", "verify_checkup",
]

_ZERO = Decimal("0")
DOUBLE_CHARGE_DAYS = 2
# A payee charging the same amount this often is a habit (bus fares), not an error.
HABIT_COUNT = 4
REFUND_DAYS = 60
MONTHLY_GAP = range(25, 37)  # days between payments that count as monthly
LATE_DAYS = 7


@dataclass(frozen=True, slots=True)
class MonthFlow:
    month: str
    income: Decimal
    spending: Decimal
    refunds: Decimal
    net: Decimal
    saved_percent: Decimal | None  # None without both income and spending
    partial: bool  # the data starts or stops inside this month


@dataclass(frozen=True, slots=True)
class RegularPayment:
    payee: str
    category: str | None
    amount: Decimal  # latest
    previous_amount: Decimal | None  # the amount before the latest change
    payments: int
    last_paid: _dt.date
    active: bool  # not overdue when the data ends
    confirmed: bool  # three payments or more
    transaction_ids: tuple[str, ...]

    @property
    def yearly(self) -> Decimal:
        return self.amount * 12

    @property
    def yearly_change(self) -> Decimal:
        return _ZERO if self.previous_amount is None else (self.amount - self.previous_amount) * 12


@dataclass(frozen=True, slots=True)
class DoubleCharge:
    payee: str
    amount: Decimal
    dates: tuple[_dt.date, ...]
    transaction_ids: tuple[str, ...]

    @property
    def excess(self) -> Decimal:
        return self.amount * (len(self.dates) - 1)


@dataclass(frozen=True, slots=True)
class Checkup:
    currency: str
    months: tuple[MonthFlow, ...]
    regular: tuple[RegularPayment, ...]
    double_charges: tuple[DoubleCharge, ...]
    skipped_currencies: tuple[str, ...]

    @property
    def active(self) -> tuple[RegularPayment, ...]:
        return tuple(item for item in self.regular if item.active)

    @property
    def monthly_commitment(self) -> Decimal:
        return sum((item.amount for item in self.active), _ZERO)

    @property
    def price_changes(self) -> tuple[RegularPayment, ...]:
        return tuple(item for item in self.active if item.yearly_change)


def _month(day: _dt.date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _saved_percent(income: Decimal, spending: Decimal, net: Decimal) -> Decimal | None:
    if not income or not spending:
        return None  # one side is missing from the data, not zero
    return (net / income * 100).quantize(Decimal("0.1"))


def build_checkup(transactions: Sequence[Transaction]) -> Checkup:
    counts = Counter(item.currency.upper() for item in transactions)
    if not counts:
        return Checkup("", (), (), (), ())
    currency = min(counts, key=lambda code: (-counts[code], code))
    rows = sorted((item for item in transactions if item.currency.upper() == currency),
                  key=lambda item: (item.date, item.transaction_id))
    expenses = [item for item in rows if item.direction is Direction.EXPENSE and item.merchant]
    return Checkup(
        currency=currency,
        months=_cash_flow(rows),
        regular=_regular_payments(expenses, rows[-1].date),
        double_charges=_double_charges(expenses, rows),
        skipped_currencies=tuple(sorted(set(counts) - {currency})),
    )


def _cash_flow(rows: list[Transaction]) -> tuple[MonthFlow, ...]:
    totals: dict[str, dict[Direction, Decimal]] = defaultdict(lambda: defaultdict(lambda: _ZERO))
    for item in rows:
        totals[_month(item.date)][item.direction] += item.amount
    first, last = rows[0].date, rows[-1].date
    flows = []
    for month, by in sorted(totals.items()):
        net = by[Direction.INCOME] + by[Direction.REFUND] - by[Direction.EXPENSE]
        month_end = calendar.monthrange(last.year, last.month)[1]
        partial = (month == _month(first) and first.day > 5) or (
            month == _month(last) and last.day < month_end - 4)
        flows.append(MonthFlow(month, by[Direction.INCOME], by[Direction.EXPENSE], by[Direction.REFUND],
                               net, _saved_percent(by[Direction.INCOME], by[Direction.EXPENSE], net), partial))
    return tuple(flows)


def _regular_payments(expenses: list[Transaction], data_end: _dt.date) -> tuple[RegularPayment, ...]:
    by_payee: dict[str, list[Transaction]] = defaultdict(list)
    for item in expenses:
        by_payee[item.merchant.casefold()].append(item)
    found = []
    for items in by_payee.values():
        if _is_regular(items):
            found.append(_regular(items, data_end))
            continue
        # A payee can mix one-off purchases with a fixed monthly charge.
        by_amount: dict[Decimal, list[Transaction]] = defaultdict(list)
        for item in items:
            by_amount[item.amount].append(item)
        found.extend(_regular(same, data_end) for same in by_amount.values()
                     if len(same) >= 3 and _is_regular(same))
    return tuple(sorted(found, key=lambda item: (-item.amount, item.payee)))


def _is_regular(items: list[Transaction]) -> bool:
    """Monthly rhythm, and an amount that mostly stays put."""
    if len(items) < 2:
        return False
    pairs = list(zip(items, items[1:]))
    if any((b.date - a.date).days not in MONTHLY_GAP for a, b in pairs):
        return False
    same = sum(a.amount == b.amount for a, b in pairs)
    return same * 2 >= len(pairs) and same > 0


def _regular(items: list[Transaction], data_end: _dt.date) -> RegularPayment:
    latest = items[-1]
    previous = next((item.amount for item in reversed(items) if item.amount != latest.amount), None)
    return RegularPayment(
        payee=latest.merchant, category=latest.category, amount=latest.amount, previous_amount=previous,
        payments=len(items), last_paid=latest.date,
        active=(data_end - latest.date).days < MONTHLY_GAP.stop + LATE_DAYS,
        confirmed=len(items) >= 3, transaction_ids=tuple(item.transaction_id for item in items),
    )


def _double_charges(expenses: list[Transaction], rows: list[Transaction]) -> tuple[DoubleCharge, ...]:
    groups: dict[tuple[str, Decimal], list[Transaction]] = defaultdict(list)
    for item in expenses:
        groups[(item.merchant.casefold(), item.amount)].append(item)
    refunds = [item for item in rows if item.direction is Direction.REFUND and item.merchant]
    found = []
    for (payee, amount), items in groups.items():
        if not 2 <= len(items) < HABIT_COUNT:
            continue
        run = [items[0]]
        for item in [*items[1:], None]:
            if item is not None and (item.date - run[-1].date).days <= DOUBLE_CHARGE_DAYS:
                run.append(item)
                continue
            if len(run) > 1 and not any(
                refund.merchant.casefold() == payee and refund.amount == amount
                and 0 <= (refund.date - run[0].date).days <= REFUND_DAYS for refund in refunds
            ):
                found.append(DoubleCharge(run[0].merchant, amount, tuple(i.date for i in run),
                                          tuple(i.transaction_id for i in run)))
            run = [item]
    return tuple(sorted(found, key=lambda item: (-item.excess, item.dates, item.payee)))


# --- verification ---------------------------------------------------------------

def verify_checkup(checkup: Checkup, transactions: Sequence[Transaction]) -> list[str]:
    """Return every problem found; an empty list means verified."""
    problems: list[str] = []
    mine = [item for item in transactions if item.currency.upper() == checkup.currency]
    if {_month(item.date) for item in mine} != {flow.month for flow in checkup.months}:
        problems.append("cash flow does not cover the months in the data")
    for flow in checkup.months:
        def total(direction: Direction) -> Decimal:
            return sum((i.amount for i in mine if i.direction is direction
                        and i.date.isoformat().startswith(flow.month)), _ZERO)

        income, spending, refunds = (total(d) for d in (Direction.INCOME, Direction.EXPENSE, Direction.REFUND))
        if (flow.income, flow.spending, flow.refunds) != (income, spending, refunds):
            problems.append(f"{flow.month}: totals differ from the transactions")
        if flow.net != income - (spending - refunds) or flow.saved_percent != _saved_percent(income, spending, flow.net):
            problems.append(f"{flow.month}: net or savings rate is wrong")

    by_id = {item.transaction_id: item for item in mine if item.direction is Direction.EXPENSE}
    for payment in checkup.regular:
        items = [by_id.get(key) for key in payment.transaction_ids]
        if None in items or len(set(payment.transaction_ids)) != payment.payments or payment.payments < 2:
            problems.append(f"{payment.payee}: regular payment without matching transactions")
            continue
        months = [item.date.year * 12 + item.date.month for item in items]
        amounts = [item.amount for item in items]
        earlier = [amount for amount in amounts if amount != amounts[-1]]
        if ({item.merchant.casefold() for item in items} != {payment.payee.casefold()}
                or any(not 0 <= b - a <= 2 for a, b in zip(months, months[1:]))
                or payment.amount != amounts[-1] or payment.last_paid != max(i.date for i in items)
                or payment.previous_amount != (earlier[-1] if earlier else None)
                or payment.confirmed != (len(items) > 2)):
            problems.append(f"{payment.payee}: regular payment does not match its transactions")
    for charge in checkup.double_charges:
        items = [by_id.get(key) for key in charge.transaction_ids]
        if (None in items or len(set(charge.transaction_ids)) < 2
                or {(i.merchant.casefold(), i.amount) for i in items} != {(charge.payee.casefold(), charge.amount)}
                or tuple(i.date for i in items) != charge.dates
                or any((b - a).days > DOUBLE_CHARGE_DAYS for a, b in zip(charge.dates, charge.dates[1:]))):
            problems.append(f"{charge.payee}: double charge does not match its transactions")
    return problems


# --- wording --------------------------------------------------------------------

def _money(checkup: Checkup, amount: Decimal) -> str:
    return f"{checkup.currency} {amount:.2f}"


def _flow_lines(checkup: Checkup, months: Sequence[str] = ()) -> list[str]:
    lines = []
    for flow in checkup.months:
        if months and flow.month not in months:
            continue
        refunds = f", {_money(checkup, flow.refunds)} refunded" if flow.refunds else ""
        line = (f"{flow.month}: {_money(checkup, flow.income)} in, "
                f"{_money(checkup, flow.spending)} spent{refunds}. ")
        if flow.income <= 0:
            line += "No income is recorded, so I can't work out what you saved."
        elif not flow.spending:
            line += "No spending is recorded, so I can't work out what you saved."
        elif flow.net >= 0:
            line += f"{_money(checkup, flow.net)} left over ({flow.saved_percent}% of income)."
        else:
            line += f"You spent {_money(checkup, -flow.net)} more than came in."
        lines.append(line + (" The data covers only part of this month." if flow.partial else ""))
    missing = [month for month in months if month not in {flow.month for flow in checkup.months}]
    if missing:
        lines.append(f"There is no data for {', '.join(missing)}.")
    return lines


def _regular_lines(checkup: Checkup) -> list[str]:
    if not checkup.regular:
        return ["I found no regular monthly payments. I need at least two monthly payments of the same "
                "amount to the same payee."]
    lines = []
    if checkup.active:
        lines.append(f"{len(checkup.active)} payment(s) look regular, {_money(checkup, checkup.monthly_commitment)} "
                     f"a month ({_money(checkup, checkup.monthly_commitment * 12)} a year at today's amounts):")
        lines += [f"  {item.payee}: {_money(checkup, item.amount)} a month"
                  + ("" if item.confirmed else " (possible: only 2 payments seen)") for item in checkup.active]
    lines += [f"  {item.payee}: seems to have stopped, last paid {item.last_paid}"
              for item in checkup.regular if not item.active]
    return lines


def _price_lines(checkup: Checkup) -> list[str]:
    if not checkup.price_changes:
        return ["No regular payment has changed its amount."]
    return [f"{item.payee} went {'up' if item.yearly_change > 0 else 'down'} from "
            f"{_money(checkup, item.previous_amount)} to {_money(checkup, item.amount)} a month, "
            f"{_money(checkup, abs(item.yearly_change))} {'more' if item.yearly_change > 0 else 'less'} a year."
            for item in checkup.price_changes]


def _double_lines(checkup: Checkup) -> list[str]:
    if not checkup.double_charges:
        return ["I found no possible double charges (same payee and amount within 2 days)."]
    return [f"{item.payee} charged {_money(checkup, item.amount)} {len(item.dates)} times on "
            f"{' and '.join(sorted({day.isoformat() for day in item.dates}))}. Worth checking: if it is a "
            f"mistake, {_money(checkup, item.excess)} is owed back to you." for item in checkup.double_charges]


_SECTIONS = {"cash_flow": ("Cash flow", _flow_lines), "regular": ("Regular payments", _regular_lines),
             "price_changes": ("Price changes", _price_lines), "double_charges": ("Possible double charges", _double_lines)}


def format_checkup(checkup: Checkup, topic: str = "all", months: Sequence[str] = ()) -> str:
    """The review as text: every section, or one topic."""
    if not checkup.months:
        return "There are no transactions to review."
    if topic == "all":
        lines = []
        for title, write in _SECTIONS.values():
            lines += [title, *(f"  {line}" for line in write(checkup)), ""]
        lines.pop()
    elif topic == "cash_flow":
        lines = _flow_lines(checkup, months)
    else:
        lines = _SECTIONS[topic][1](checkup)
    if checkup.skipped_currencies:
        lines.append(f"This covers {checkup.currency} only; {', '.join(checkup.skipped_currencies)} is left out.")
    return "\n".join(lines)


def checkup_to_dict(checkup: Checkup, problems: Sequence[str]) -> dict[str, object]:
    """JSON-safe form, with money as strings."""
    def plain(value):
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, _dt.date):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: plain(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(item) for item in value]
        return value

    return plain({
        "trust": "failed" if problems else "verified", "problems": list(problems), "currency": checkup.currency,
        "skipped_currencies": checkup.skipped_currencies,
        "months": [asdict(item) for item in checkup.months],
        "monthly_commitment": checkup.monthly_commitment,
        "regular_payments": [{**asdict(item), "yearly": item.yearly, "yearly_change": item.yearly_change}
                             for item in checkup.regular],
        "double_charges": [{**asdict(item), "excess": item.excess} for item in checkup.double_charges],
        "note": "Observations from fixed rules, to be checked by the account holder. Not financial advice.",
    })


# --- questions ------------------------------------------------------------------

_TOPICS = (
    ("double_charges", r"\bduplicate|\bdouble[- ]?(?:charged?|billed|payments?)|\b(?:charged|billed|paid)\b.*\btwice\b"),
    ("price_changes", r"\bprice (?:rises?|increases?|hikes?|changes?)\b|"
                      r"\b(?:subscriptions|bills|regular payments)\b.*\b(?:gone up|went up|go up|risen|increased)\b"),
    ("regular", r"\b(?:what|which|list|show|find|any)\b.*\b(?:subscriptions|recurring|regular payments|direct debits)\b"),
    ("cash_flow", r"\bcash ?flow\b|\bsavings? rate\b|\bhow much (?:did|do|have|am) i (?:sav\w+|earn\w*)\b|"
                  r"\b(?:did|do) i save\b|\bwhat was my income\b|\bliving within my means\b|"
                  r"\bspend(?:ing)? more than i (?:earn|make)"),
    ("all", r"\bcheck-?up\b|\bhealth check\b|\breview my (?:money|finances|accounts?)\b"),
)
_NOT_CHECKUP = re.compile(r"\bshould (?:i|we)\b|\bcancel\b|\binvest", re.IGNORECASE)


def checkup_topic(question: str) -> str | None:
    """Which part of the check-up a question asks for, or ``None``.

    "How much did I spend on subscriptions in August?" is an ordinary category
    question and is left to the spending agent.
    """
    if _NOT_CHECKUP.search(question):
        return None
    for topic, pattern in _TOPICS:
        if re.search(pattern, question, re.IGNORECASE):
            if topic == "regular" and re.search(r"\bspen[dt]\b", question, re.IGNORECASE):
                return None
            return topic
    return None


def answer_checkup(question: str, transactions: Sequence[Transaction], topic: str):
    """Answer a check-up question as a normal, inspectable agent run."""
    from .observability import track_execution
    from .runtime.state import (
        AgentState, ErrorCategory, Intent, IntentStatus, Observation, ResponseStatus, TrajectoryStage,
        VerificationRecord,
    )
    from .runtime.understanding import default_year_for, months_in, understand

    state = AgentState(request=question)
    with track_execution(state, "checkup"):
        state.record(TrajectoryStage.RECEIVED, f"received request: {question!r}")
        state.intent, state.intent_status = Intent.MONEY_CHECKUP, IntentStatus.RECOGNIZED
        state.intent_detail = f"money check-up: {topic}"
        periods = understand("spending in " + question, default_year_for(transactions),
                             data_months=months_in(transactions)).periods
        state.periods = list(dict.fromkeys(periods))
        state.record(TrajectoryStage.UNDERSTAND, "understand check-up request", topic=topic)
        state.record(TrajectoryStage.EXECUTE, "execute tool 'money_checkup'", tool="money_checkup")
        checkup = build_checkup(transactions)
        state.completed_actions.append("money_checkup")
        state.observations.append(Observation("money_checkup", True, checkup))
        problems = verify_checkup(checkup, transactions)
        trust = "failed" if problems else "verified"
        state.verification_records.append(
            VerificationRecord("money_checkup", "failed" if problems else "passed", trust, problems))
        state.record(TrajectoryStage.VERIFY, "verify check-up", tool="money_checkup", trust=trust)
        if problems:
            state.response_status = ResponseStatus.FAILED_VERIFICATION
            state.add_error(ErrorCategory.VERIFICATION, "; ".join(problems), "money_checkup")
            state.response = "The check-up could not be verified, so I won't show its figures."
        else:
            state.response_status = ResponseStatus.VERIFIED
            state.response = format_checkup(checkup, topic, [period.label for period in state.periods])
            if state.periods and topic != "cash_flow":
                state.response += "\nThis looks at all your data, not only the month you named."
        state.record(TrajectoryStage.RESPOND, "generate response", status=state.response_status.value)
    return state
