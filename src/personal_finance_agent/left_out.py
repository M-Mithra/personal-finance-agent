"""Say when money was left out of spending, and why.

Spending counts expenses only. That is right, but a user who remembers a large
payment and cannot find it in the answer needs to be told where it went, so:

* :func:`explain_left_out` answers questions such as "why isn't my 20000
  counted?" from the records themselves, without a model;
* :func:`left_out_note` adds one line to an answer when a transfer is big
  enough that its absence would look like a mistake.

Both are worded here, so a model can neither get them wrong nor see them.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal

from .models import Direction, Period, ResultStatus, Transaction
from .own_accounts import LARGE_SHARE, payee_name
from .runtime.state import AgentState, Intent, IntentStatus, ResponseStatus
from .runtime.understanding import default_year_for, merchants_in, months_in, understand

__all__ = ["explain_left_out", "left_out_note"]

_AMOUNT_RE = re.compile(r"(?<![\w.,-])(?:rs\.?|inr|usd|₹|\$|€|£)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|lakhs?|lacs?)?(?![\w-]|[.,]\d)", re.I)
_SCALE = {"k": 1000, "l": 100_000}
# The question is about one payment being counted, missing or explained.
_ABOUT_ONE_RE = re.compile(
    r"\b(why|where|count\w*|consider\w*|includ\w*|exclud\w*|missing|miss|ignor\w*|skip\w*|left out|show\w*|"
    r"what (?:is|was|about|happened)|transfer\w*)\b", re.I)
# A threshold, or advice: the amount is not a payment the user made.
_NOT_A_PAYMENT_RE = re.compile(
    r"\b(above|over|under|below|more than|less than|greater than|at least|at most|top|should|can i|could i|"
    r"invest\w*|loan|borrow|save|budget|afford)\b", re.I)
_REASONS = {
    Direction.TRANSFER: "is a transfer between your own accounts, so it isn't counted as spending",
    Direction.INCOME: "is money you received, so it isn't counted as spending",
    Direction.REFUND: "is a refund, so it isn't counted as spending",
}
_NOTED_INTENTS = {Intent.SPENDING_SUMMARY, Intent.NOTEWORTHY_TRANSACTIONS,
                  Intent.PERIOD_COMPARISON, Intent.SPENDING_CHANGE_EXPLANATION}


def _money(amount: Decimal, currency: str) -> str:
    return f"{currency} {amount:.2f}"


def _day(transaction: Transaction) -> str:
    return f"{transaction.date.day} {transaction.date:%B %Y}"


def _amounts_in(question: str) -> set[Decimal]:
    found = set()
    for digits, scale in _AMOUNT_RE.findall(question):
        value = Decimal(digits.replace(",", "")) * _SCALE.get(scale[:1].lower(), 1)
        if value >= 100 and not (1990 <= value <= 2100 and not scale and "." not in digits):  # not a day or a year
            found.add(value)
    return found


def _periods(question: str, transactions: Sequence[Transaction]) -> list[Period]:
    asked = understand(question, default_year_for(transactions), merchants_in(transactions), months_in(transactions))
    return list(asked.periods)


def _within(transactions: Sequence[Transaction], periods: Sequence[object]) -> list[Transaction]:
    return [t for t in transactions if any(p.contains(t.date) for p in periods)]


def explain_left_out(question: str, transactions: Sequence[Transaction]) -> AgentState | None:
    """Answer a question about one payment that is not spending, or ``None``."""
    if not _ABOUT_ONE_RE.search(question) or _NOT_A_PAYMENT_RE.search(question):
        return None
    amounts = _amounts_in(question)
    if not amounts:
        return None
    periods = _periods(question, transactions)
    scope = _within(transactions, periods) if periods else list(transactions)
    matches = [t for t in scope if t.amount in amounts]
    left_out = [t for t in matches if t.direction in _REASONS]
    if not left_out or len(left_out) != len(matches):  # an expense matches too: let the usual answer handle it
        return None

    lines = [f"{_money(t.amount, t.currency)} ({payee_name(t)}, {_day(t)}) {_REASONS[t.direction]}."
             for t in left_out[:3]]
    if len(left_out) > 3:
        lines.append(f"{len(left_out) - 3} more like it are left out for the same reason.")

    from .runtime.agent import run

    first = left_out[0]
    month = Period.for_month(first.date.year, first.date.month).label
    state = run(f"What was my largest expense in {month}?", transactions)
    result = next((o.result for o in state.observations if o.success and o.action_name == "noteworthy_transactions"), None)
    if (state.response_status is ResponseStatus.VERIFIED and result is not None
            and result.status is ResultStatus.SUCCESS and result.largest and result.currency == first.currency):
        top = result.largest[0]
        lines.append(f"Your largest expense in {month} was {_money(top.amount, result.currency)}"
                     f" at {top.merchant or 'an unnamed payee'}.")
    state.request = question
    state.intent_status = IntentStatus.RECOGNIZED
    state.response_status = ResponseStatus.VERIFIED
    state.response = " ".join(lines)
    state.termination_reason = "left_out_explained"
    if any(t.direction is Direction.TRANSFER for t in left_out):
        state.assumptions.append("If that payment was real spending, undo it under \"Your own accounts\".")
    return state


def left_out_note(state: AgentState, transactions: Sequence[Transaction]) -> str:
    """One line about large transfers in the period asked about, or ""."""
    if (state.response_status is not ResponseStatus.VERIFIED or state.intent not in _NOTED_INTENTS
            or state.subject or state.categories):
        return ""
    found = []
    for period in dict.fromkeys(state.periods):
        scope = _within(transactions, [period])
        for currency in sorted({t.currency for t in scope}):
            spent = [t.amount for t in scope if t.direction is Direction.EXPENSE and t.currency == currency]
            limit = max(spent, default=Decimal("0"))
            if state.intent is not Intent.NOTEWORTHY_TRANSACTIONS:
                limit = LARGE_SHARE * sum(spent, Decimal("0"))
            found += [t for t in scope
                      if t.direction is Direction.TRANSFER and t.currency == currency and t.amount > limit]
    if not found:
        return ""
    if len(found) == 1:
        t = found[0]
        return (f"Not counted: {_money(t.amount, t.currency)} ({payee_name(t)}, {_day(t)}), "
                "a transfer between your own accounts.")
    totals: dict[str, Decimal] = {}
    for t in found:
        totals[t.currency] = totals.get(t.currency, Decimal("0")) + t.amount
    listed = " and ".join(_money(total, currency) for currency, total in totals.items())
    return f"Not counted: {len(found)} transfers between your own accounts, {listed} in total."
