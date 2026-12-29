"""What to expect next: regular payments, regular income and a month-end estimate.

Everything is counted from the last day in the data, never from today, because
that is all the records can support. What is expected is only what has already
repeated monthly. The month-end figure is an estimate and is always called one:
spent so far, plus regular payments still expected, plus everyday spending at
the same daily pace. Large one-off payments are not assumed to happen again.
"""

from __future__ import annotations

import calendar
import datetime as _dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from .checkup import Checkup, RegularPayment, build_checkup, verify_checkup
from .models import Direction, Transaction
from .own_accounts import payee_name
from .runtime.checks import TRUST_VERIFIED
from .runtime.state import (
    AgentState, Intent, IntentStatus, ResponseStatus, TrajectoryStage, VerificationRecord,
)
from .runtime.understanding import months_in

__all__ = ["Estimate", "Expected", "Outlook", "answer_outlook", "build_outlook", "outlook_to_dict", "outlook_topic"]

_ZERO = Decimal("0")
MIN_DAYS = 10                    # days of the month needed before estimating the rest
MIN_PAYMENTS = 5                 # everyday payments needed for a daily pace
ONE_OFF_SHARE = Decimal("0.20")  # a payment above this share of the month's other spending is a one-off


@dataclass(frozen=True, slots=True)
class Expected:
    payee: str
    amount: Decimal
    date: _dt.date
    confirmed: bool  # seen three times or more
    late: bool       # the date has passed in the data and no payment is there


@dataclass(frozen=True, slots=True)
class Estimate:
    month: _dt.date              # its last day
    spent: Decimal
    regular: Decimal
    everyday: Decimal
    daily: Decimal
    days_left: int
    one_offs: Decimal            # spent, but not assumed to repeat

    @property
    def total(self) -> Decimal:
        return self.spent + self.regular + self.everyday


@dataclass(frozen=True, slots=True)
class Outlook:
    currency: str
    data_end: _dt.date
    bills: tuple[Expected, ...]
    income: tuple[Expected, ...]
    estimate: Estimate | None
    skipped_currencies: tuple[str, ...]


def _date(day: _dt.date) -> str:
    return f"{day.day} {day:%B %Y}"


def _month_later(day: _dt.date) -> _dt.date:
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return _dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _expected(payments: Sequence[RegularPayment], data_end: _dt.date) -> tuple[Expected, ...]:
    found = [Expected(p.payee, p.amount, _month_later(p.last_paid), p.confirmed, _month_later(p.last_paid) <= data_end)
             for p in payments]
    return tuple(sorted(found, key=lambda e: (e.date, -e.amount, e.payee)))


def build_outlook(transactions: Sequence[Transaction]) -> Outlook | None:
    """What the records suggest comes next, or ``None`` when they can't be confirmed."""
    checkup = build_checkup(transactions)
    if not checkup.months or verify_checkup(checkup, transactions):
        return None
    rows = [t for t in transactions if t.currency.upper() == checkup.currency]
    data_end = max(t.date for t in rows)
    # The same monthly rhythm, looked for in the money that came in.
    arrived = [replace(t, direction=Direction.EXPENSE, merchant=payee_name(t)) for t in rows if t.direction is Direction.INCOME]
    pay = build_checkup(arrived)
    income = [p for p in pay.regular if (data_end - p.last_paid).days < 44] if not verify_checkup(pay, arrived) else []
    return Outlook(checkup.currency, data_end, _expected(checkup.active, data_end), _expected(income, data_end),
                   _estimate(rows, checkup, data_end), checkup.skipped_currencies)


def _estimate(rows: Sequence[Transaction], checkup: Checkup, data_end: _dt.date) -> Estimate | None:
    month_end = data_end.replace(day=calendar.monthrange(data_end.year, data_end.month)[1])
    flow = checkup.months[-1]
    starts_late = min(t.date for t in rows) > data_end.replace(day=5)
    if not flow.partial or data_end.day < MIN_DAYS or starts_late:
        return None
    regular_ids = {key for p in checkup.regular for key in p.transaction_ids}
    other = [t.amount for t in rows if t.direction is Direction.EXPENSE and t.date >= data_end.replace(day=1)
             and t.transaction_id not in regular_ids]
    limit = ONE_OFF_SHARE * sum(other, _ZERO)
    everyday = [amount for amount in other if amount <= limit]
    if len(everyday) < MIN_PAYMENTS:
        return None
    daily = sum(everyday, _ZERO) / data_end.day
    days_left = (month_end - data_end).days
    regular = sum((e.amount for e in _expected(checkup.active, data_end) if e.date <= month_end), _ZERO)
    return Estimate(month_end, flow.spending, regular, (daily * days_left).quantize(Decimal("0.01")),
                    daily.quantize(Decimal("0.01")), days_left, sum(other, _ZERO) - sum(everyday, _ZERO))


def outlook_to_dict(outlook: Outlook | None) -> dict[str, object] | None:
    """For the web page; ``None`` when there is nothing to say."""
    if outlook is None or not (outlook.bills or outlook.income or outlook.estimate):
        return None

    def rows(items: Sequence[Expected]) -> list[dict[str, object]]:
        return [{"payee": e.payee, "amount": f"{e.amount:.2f}", "date": e.date.isoformat(),
                 "confirmed": e.confirmed, "late": e.late} for e in items]

    e = outlook.estimate
    return {
        "currency": outlook.currency, "data_end": outlook.data_end.isoformat(),
        "bills": rows(outlook.bills), "bills_total": f"{sum((b.amount for b in outlook.bills), _ZERO):.2f}",
        "income": rows(outlook.income),
        "estimate": e and {"month": f"{e.month:%Y-%m}", "total": f"{e.total:.2f}", "spent": f"{e.spent:.2f}",
                           "regular": f"{e.regular:.2f}", "everyday": f"{e.everyday:.2f}", "days_left": e.days_left},
    }


# --- questions ------------------------------------------------------------------

_NOT_OURS = re.compile(r"\b(?:should|if|afford|invest\w*|stocks?|shares?|crypto|market|price of|loans?|tax\w*|sav(?:e|ing|ings)|"
                       r"balance|weather|refund\w*|did|was|were|last|previous|(?:next|this|coming) (?:year|week))\b", re.I)
_BILLS = re.compile(
    r"\b(?:bills?|payments?|subscriptions?|direct debits?|charges?|emis?|what|anything)\b.*\b(?:coming up|upcoming|due|expected|"
    r"next month|to come)\b|\b(?:upcoming|next|expected|future)\b.*\b(?:bills?|payments?|subscriptions?|direct debits?|charges?|emis?)\b|"
    r"\bwhat (?:do i|will i|do i have to) (?:have to )?(?:pay|owe) next\b", re.I)
_INCOME = re.compile(
    r"\bwhen (?:will i|do i|am i|is my|does my)\b.*\b(?:paid|salary|wages?|pay ?(?:day|check|cheque)|income|pension|stipend)\b|"
    r"\b(?:next|upcoming|expected) (?:salary|wages?|pay ?(?:day|check|cheque)|income|pension|stipend)\b", re.I)
_ESTIMATE = re.compile(
    r"\bhow much (?:will|am i going to|might|would) (?:i|my spending) (?:spend|be|come to|have spent)\b|"
    r"\b(?:estimate|forecast|predict|project)\b.*\b(?:spend\w*|expens\w+|month)\b|"
    r"\b(?:spending|expenses|month[- ]?end)\b.*\b(?:estimate|forecast|prediction|projection)\b|"
    r"\bwhat will (?:my|i)\b.*\b(?:spend\w*|expenses|total)\b", re.I)


def outlook_topic(question: str) -> str | None:
    """``bills``, ``income`` or ``estimate``; ``None`` when the question is not about what comes next."""
    if _NOT_OURS.search(question):
        return None
    for topic, pattern in (("estimate", _ESTIMATE), ("income", _INCOME), ("bills", _BILLS)):
        if pattern.search(question):
            return topic
    return None


def answer_outlook(question: str, transactions: Sequence[Transaction]) -> AgentState | None:
    """Answer a question about what comes next, or ``None`` when it is not one."""
    topic = outlook_topic(question)
    if topic is None or not transactions:
        return None
    state = AgentState(request=question, intent=Intent.MONEY_CHECKUP, intent_status=IntentStatus.RECOGNIZED,
                       data_months=months_in(transactions))
    state.record(TrajectoryStage.UNDERSTAND, f"what to expect next: {topic}")
    outlook = build_outlook(transactions)
    if outlook is None:
        state.response_status = ResponseStatus.FAILED_VERIFICATION
        state.response = "I couldn't confirm your regular payments, so I'm not saying what comes next."
        return state
    if topic == "estimate":
        text = _say_estimate(outlook, bool(re.search(r"\bnext month\b", question, re.I)), question)
    elif topic == "income":
        text = _say_expected(outlook, outlook.income, "income")
    else:
        text = _say_expected(outlook, outlook.bills, "bills")
    if outlook.skipped_currencies:
        text += f"\n\nThis covers {outlook.currency} only; {', '.join(outlook.skipped_currencies)} is left out."
    state.verification_records.append(VerificationRecord("outlook", "passed", TRUST_VERIFIED, None))
    state.response, state.response_status = text, ResponseStatus.VERIFIED
    state.termination_reason = "outlook"
    state.record(TrajectoryStage.RESPOND, "respond: what to expect next")
    return state


def _say_expected(outlook: Outlook, items: Sequence[Expected], kind: str) -> str:
    end = _date(outlook.data_end)
    if not items:
        return (f"I can't see any {'monthly income' if kind == 'income' else 'monthly payments'} to expect. "
                "I need the same amount at least twice, about a month apart.")
    ahead, late = [e for e in items if not e.late], [e for e in items if e.late]
    parts = []

    def line(n: int, e: Expected) -> str:
        return (f"\n  {n}. {outlook.currency} {e.amount:.2f} {'from' if kind == 'income' else 'to'} {e.payee}, around {_date(e.date)}"
                + ("" if e.confirmed else " (seen only twice so far)"))

    if ahead:
        total = sum((e.amount for e in ahead), _ZERO)
        what = "monthly income" if kind == "income" else "regular payments"
        parts.append(f"After your data ends on {end}, I expect {outlook.currency} {total:.2f} in {what}, "
                     "going by what repeated so far:" + "".join(line(n, e) for n, e in enumerate(ahead, 1)))
    if late:
        parts.append(f"Expected before {end}, but not in your data:" + "".join(line(n, e) for n, e in enumerate(late, 1)))
    return "\n\n".join(parts)


def _say_estimate(outlook: Outlook, next_month: bool, question: str) -> str:
    e, end = outlook.estimate, _date(outlook.data_end)

    def money(amount: Decimal) -> str:
        return f"{outlook.currency} {amount:.2f}"

    named = re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b", question, re.I)
    other_month = named and named[0].lower() != f"{outlook.data_end:%B}".lower()
    if next_month or other_month or e is None:
        why = ("I only estimate the month your data ends in." if next_month or other_month else
               "I can't estimate a month-end total from this data. It needs a month that is under way, "
               f"with at least {MIN_DAYS} days and a few everyday payments in it.")
        text = f"{why} Your data ends on {end}."
        ahead = [b for b in outlook.bills if not b.late]
        if ahead:
            text += (f" What I can say is that {money(sum((b.amount for b in ahead), _ZERO))} in regular payments "
                     "is expected in the month after that.")
        return text
    one_offs = f", {money(e.one_offs)} of it in large one-off payments I don't expect again" if e.one_offs else ""
    text = (f"My estimate is about {money(e.total)} by {_date(e.month)}. It is an estimate, not a record:"
            f"\n  1. {money(e.spent)} was spent by {end}{one_offs}"
            f"\n  2. {money(e.regular)} in regular payments is still expected"
            f"\n  3. {money(e.everyday)} is for everyday spending over the {e.days_left} days left, at {money(e.daily)} a day")
    return text
