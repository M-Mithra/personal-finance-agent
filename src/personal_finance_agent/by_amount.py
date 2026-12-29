"""Payments above or below an amount: "any payment bigger than 5000 in November?"

Answered from the verified list of expenses, worded here and never by a model.
A question about a total ("did I spend more than 5000?") is not this one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal

from .left_out import _day, _money
from .models import Direction, Period, ResultStatus, Transaction
from .own_accounts import payee_name
from .runtime.agent import run
from .runtime.checks import TRUST_VERIFIED, verify_for
from .runtime.state import (
    AgentState, Intent, IntentStatus, Observation, ResponseStatus, TrajectoryStage, VerificationRecord,
)
from .runtime.tools import execute_tool
from .runtime.understanding import default_year_for, merchants_in, months_in, understand

__all__ = ["answer_by_amount"]

_SHOWN = 10
_NOUN = r"(?:payments?|expenses?|transactions?|purchases?|bills?|debits?)"
_LIMIT_RE = re.compile(
    r"\b(?P<word>(?:bigger|larger|greater|higher|more|less|smaller|lower) than|over|above|exceeding|at least|"
    r"under|below|at most)\s+(?:rs\.?|inr|usd|eur|gbp|₹|\$|€|£)?\s*(?P<number>\d[\d,]*(?:\.\d{1,2})?)\s*"
    r"(?P<scale>k|lakhs?|lacs?)?\b(?:\s*(?:rupees|rs|inr|usd|dollars|eur|gbp))?", re.I)
_ONE_PAYMENT_RE = re.compile(rf"\b(?:{_NOUN}|(?:any|some)thing)\b", re.I)
# The total is meant, or advice, or a number of payments.
_TOTAL_RE = re.compile(
    rf"\b(?:my|total|all)\s+(?:monthly\s+)?(?:expenses|payments|bills)\s+(?:(?:is|was|were|go|goes|went|come|came|add|"
    rf"added|exceed\w*|cross\w*|been|total\w*|together|in \w+(?: \d+)? (?:was|were|went))\b)|"
    rf"\b(?:should|can i|could i|invest\w*|loan|budget|afford|why)\b", re.I)
# Money that came in: an answer about spending would be the wrong one.
_RECEIVED_RE = re.compile(r"\b(?:receiv\w+|came in|deposit\w*|credited|incoming|(?:paid|sent) me)\b", re.I)
_SCALE = {"": 1, "k": 1000, "l": 100_000}


def _whole(transactions: Sequence[Transaction]) -> Period:
    days = [t.date for t in transactions]
    return Period(min(days), max(days), "all your data")


def answer_by_amount(question: str, transactions: Sequence[Transaction]) -> AgentState | None:
    """Answer a question about single payments above or below an amount, or ``None``."""
    found = _LIMIT_RE.search(question)
    if (not found or not transactions or _RECEIVED_RE.search(question) or _TOTAL_RE.search(question) or not _ONE_PAYMENT_RE.search(question)
            or re.match(rf"\s*{_NOUN}\b", question[found.end():], re.I)):
        return None
    word = found["word"].lower()
    limit = Decimal(found["number"].replace(",", "")) * _SCALE[(found["scale"] or "")[:1].lower()]
    above = word.split()[0] not in {"less", "smaller", "lower", "under", "below"} and word != "at most"
    inclusive = word in {"at least", "at most"}

    # The rest of the question, as one the usual understanding knows, gives months and names.
    rest = f"What were my largest expenses {question[:found.start()]} {question[found.end():]}"
    asked = understand(rest, default_year_for(transactions), merchants_in(transactions), months_in(transactions))
    if asked.clarification:
        state = run(rest, transactions)
        state.request = question
        return state
    periods = list(asked.periods) or [_whole(transactions)]
    if asked.subject or asked.categories:
        return None  # only part of the spending is meant; do not answer for all of it

    state = AgentState(request=question, intent=Intent.NOTEWORTHY_TRANSACTIONS, intent_status=IntentStatus.RECOGNIZED,
                       periods=periods, data_months=months_in(transactions))
    state.record(TrajectoryStage.UNDERSTAND, f"payments {word} {limit}")
    parts, empty = [], []
    for period in periods:
        scope = [t for t in transactions if period.contains(t.date)]
        currencies = sorted({t.currency for t in scope if t.direction is Direction.EXPENSE})
        if not currencies:
            empty.append(period.label)
        for currency in currencies:
            result = execute_tool("noteworthy_transactions", {
                "transactions": transactions, "period": period, "limit": len(scope), "currency": currency})
            trust, detail = verify_for("noteworthy_transactions", result, transactions)
            state.record(TrajectoryStage.EXECUTE, "execute tool 'noteworthy_transactions'")
            state.observations.append(Observation("noteworthy_transactions", True, result))
            state.completed_actions.append("noteworthy_transactions")
            state.verification_records.append(
                VerificationRecord("noteworthy_transactions", detail.status if detail else "unverified", trust, detail))
            if trust != TRUST_VERIFIED or result.status is not ResultStatus.SUCCESS:
                state.response_status = ResponseStatus.FAILED_VERIFICATION
                state.response = "I couldn't confirm the list of payments, so I'm not showing it."
                return state
            parts.append(_describe(result.largest, scope, period.label, currency, word, limit, above, inclusive))
    if empty:
        parts.append(f"No spending is recorded for {' or '.join(empty)} in your data.")
    state.response = "\n\n".join(parts)
    state.response_status = ResponseStatus.VERIFIED
    state.termination_reason = "by_amount"
    state.record(TrajectoryStage.RESPOND, "respond: payments by amount")
    return state


def _describe(entries, scope, label, currency, word, limit, above, inclusive) -> str:
    def fits(amount: Decimal) -> bool:
        return (amount > limit if above else amount < limit) or (inclusive and amount == limit)

    by_id = {t.transaction_id: t for t in scope}
    hits = [e for e in entries if fits(e.amount)]
    phrase = f"{word} {_money(limit, currency)}"
    where = f"in {label}"
    if not hits:
        nearest = entries[0] if above else entries[-1]
        text = (f"No, there is no payment {phrase} {where}. The {'largest' if above else 'smallest'} was "
                f"{_money(nearest.amount, currency)} at {nearest.merchant or 'an unnamed payee'}.")
    else:
        total = _money(sum((e.amount for e in hits), Decimal("0")), currency)
        noun = "payment is" if len(hits) == 1 else "payments are"
        text = f"{len(hits)} {noun} {phrase} {where}" + (f", {total} in total:" if len(hits) > 1 else ":")
        for n, e in enumerate(hits[:_SHOWN], 1):
            text += f"\n  {n}. {_money(e.amount, currency)} at {e.merchant or 'an unnamed payee'}, {_day(by_id[e.transaction_id])}"
        if len(hits) > _SHOWN:
            text += f"\nThese are the {_SHOWN} largest of them."
    moved = [t for t in scope if t.direction is Direction.TRANSFER and t.currency == currency and fits(t.amount)]
    if above and len(moved) == 1:
        text += (f"\n\nNot counted: {_money(moved[0].amount, currency)} ({payee_name(moved[0])}, {_day(moved[0])}), "
                 "a transfer between your own accounts.")
    elif above and moved:
        total = _money(sum((t.amount for t in moved), Decimal("0")), currency)
        text += f"\n\nNot counted: {len(moved)} transfers between your own accounts, {total} in total."
    return text
