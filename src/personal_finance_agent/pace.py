"""Averages and dates: "average spend in August?", "which day did I spend the most?", "when did I last pay the gym?"

Worked out from the expense records and worded here, never by a model. The
number divided by is always stated. A word that isn't understood gets a
question back, not the month's total, which would answer something else.
"""

from __future__ import annotations

import calendar
import datetime as _dt
import re
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from .checkup import build_checkup
from .left_out import _day, _money
from .models import Direction, Period, Transaction
from .own_accounts import payee_name
from .rephrase import correct_spelling, find_subject, month_words
from .money_in import spell_months
from .runtime.checks import TRUST_VERIFIED
from .runtime.state import (
    AgentState, Intent, IntentStatus, ResponseStatus, TrajectoryStage, VerificationRecord,
)
from .runtime.understanding import months_in, periods_in

__all__ = ["answer_pace"]

_ZERO = Decimal("0")
_SHOWN = 8
_AVERAGE_RE = re.compile(
    r"\b(?:average|avg|averaged|averages|typical(?:ly)?|usual(?:ly)?)\b|"
    r"\bhow much (?:do|did|have|am) i (?:spend|spent|spending)\b.*\b(?:per|a) (?:day|week|month)\b|"
    r"\b(?:daily|weekly) (?:spend\w*|expenses)\b", re.I)
_WHEN_RE = re.compile(
    r"^\W*(?:and |so |on )?(?:when did|when was|when were|when have|(?:which|what) (?:day|date|month)\b(?! (?:is it|is today)))|"
    r"\b(?:busiest|costliest|priciest|most expensive|biggest(?: spending)?|highest(?: spending)?) (?:day|month)\b", re.I)
_NOT_OURS_RE = re.compile(
    r"\b(?:compar\w+|versus|vs|than|above|below|over|under|should|will|would|can i|could|if|why|sav(?:e|ed|ing|ings)|"
    r"receiv\w+|income|salary|earn\w*|deposit\w*|credited|came|(?:paid|pay|sent|send) me)\b", re.I)
_VAGUE_RE = re.compile(r"\b(?:last|this|past|previous|current) (?:month|year|week)\b|\b(?:today|yesterday)\b", re.I)
_KNOWN = frozenset((
    "a about all altogether am an and any at average averaged averages avg been biggest bill bills busiest buy bought cost costliest "
    "costs daily data date day days did do does each ever every expense expenses expensive first for from give go gone had has have highest "
    "how i in into is it last latest many me mean money month monthly months most much my of on one order orders overall paid pay "
    "payment payments per please priciest purchase purchases recently s shop shopped show single size spend spending spent tell the time times "
    "to total transaction transactions typical typically usual usually visit visited visits was week weekly went were what when which "
    "with amount").split())
_MOST_RE = re.compile(r"\b(?:most|biggest|highest|busiest|costliest|priciest)\b", re.I)
_PAYMENT_WORDS = re.compile(r"\b(?:payments?|transactions?|purchases?|bills?|orders?|visits?|time)\b", re.I)


def _covered(period: Period, first: _dt.date, last: _dt.date) -> int:
    """Days of the period the data speaks for; a few quiet days at either end still count."""
    start = first if (first - period.start).days > 4 else period.start
    end = last if (period.end - last).days > 4 else period.end
    return (end - start).days + 1


def _done(question: str, transactions, text: str, status=ResponseStatus.VERIFIED, periods=()) -> AgentState:
    state = AgentState(request=question, intent=Intent.SPENDING_SUMMARY, periods=list(periods), data_months=months_in(transactions),
                       intent_status=IntentStatus.AMBIGUOUS if status is ResponseStatus.AMBIGUOUS else IntentStatus.RECOGNIZED)
    state.record(TrajectoryStage.UNDERSTAND, "averages and dates")
    if status is ResponseStatus.VERIFIED:
        state.verification_records.append(VerificationRecord("pace", "passed", TRUST_VERIFIED, None))
    state.response, state.response_status, state.termination_reason = text, status, "pace"
    state.record(TrajectoryStage.RESPOND, "respond: averages and dates")
    return state


def answer_pace(question: str, transactions: Sequence[Transaction]) -> AgentState | None:
    """Answer a question about an average or a date, or ``None`` when it is not one."""
    average, when = _AVERAGE_RE.search(question), _WHEN_RE.search(question)
    if not transactions or not (average or when) or _NOT_OURS_RE.search(question):
        return None
    spent = [t for t in transactions if t.direction is Direction.EXPENSE]
    text = correct_spelling(spell_months(question), transactions)
    periods = list(periods_in(text, transactions))
    subject, rest = find_subject(text, transactions)
    if rest is None:
        return _done(question, transactions, "You named more than one shop or category. Which one should I look at first?",
                     ResponseStatus.AMBIGUOUS)
    rest = month_words(rest)
    vague = _VAGUE_RE.search(rest) if not periods else None
    unknown = [w for w in re.findall(r"[^\W\d_]+|\d+", rest.lower().replace("'s", "")) if w not in _KNOWN]
    label = ""
    if subject:
        kind, name = subject
        spent = [t for t in spent if (getattr(t, kind) or "").casefold() == name.casefold()]
        label = f" at {name}" if kind == "merchant" else f" on {name}"
    elif when and len(unknown) == 1 and len(unknown[0]) > 2:  # "rent", as the bank or shop wrote it
        found = [t for t in spent if re.search(rf"(?<!\w){re.escape(unknown[0])}(?!\w)", f"{t.merchant} {t.description}", re.I)]
        if found:
            spent, label, unknown = found, f' with "{unknown[0]}" in the name', []
    months = months_in(transactions)
    if unknown or vague:
        reason = ("Which month do you mean?" if vague and not unknown else
                  f"I'm not sure what \"{unknown[0]}\" means here, so I don't want to guess.")
        covers = months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}"
        return _done(question, transactions, f"{reason} Your data covers {covers}. You could ask \"What was my average spend "
                     "in August?\" or \"When did I spend the most in August?\"", ResponseStatus.AMBIGUOUS)
    if when and not average and not label and not _MOST_RE.search(text):
        return _done(question, transactions, "Which shop or payment do you mean? For example: \"When did I last pay for groceries?\"",
                     ResponseStatus.AMBIGUOUS)
    days = [t.date for t in transactions]
    scopes = periods or [Period(min(days), max(days), "all your data")]
    parts = []
    for period in scopes:
        rows = [t for t in spent if period.contains(t.date)]
        if not rows:
            parts.append(f"No spending{label} is recorded in {period.label}.")
        for currency in sorted({t.currency for t in rows}):
            mine = [t for t in rows if t.currency == currency]
            parts.append(_average(text, mine, transactions, period, currency, label, bool(periods)) if average
                         else _when(text, mine, transactions, period, currency, label))
    return _done(question, transactions, "\n\n".join(parts), periods=scopes)


def _average(text: str, rows, transactions, period: Period, currency: str, label: str, named: bool) -> str:
    total = sum((t.amount for t in rows), _ZERO)

    def money(value: Decimal) -> str:
        return _money(value.quantize(Decimal("0.01")), currency)

    monthly = re.search(r"\b(?:monthly|(?:per|a|each|every) month)\b", text, re.I)
    daily = re.search(r"\b(?:daily|(?:per|a|each|every) day)\b", text, re.I)
    weekly = re.search(r"\b(?:weekly|(?:per|a|each|every) week)\b", text, re.I)
    if monthly or not (named or daily or weekly or _PAYMENT_WORDS.search(text)):
        same = [t for t in transactions if t.currency == currency]
        whole = [f.month for f in build_checkup(same).months if not f.partial
                 and period.start <= _dt.date.fromisoformat(f.month + "-01") <= period.end]
        if len(whole) >= 2:
            counted = sum((t.amount for t in rows if f"{t.date:%Y-%m}" in whole), _ZERO)
            return (f"On average you spent {money(counted / len(whole))} a month{label}. That is {_money(counted, currency)} over "
                    f"{len(whole)} whole months: {', '.join(whole)}.")
        if monthly:
            return (f"I need at least two whole months for a monthly average. In {period.label} you spent "
                    f"{_money(total, currency)}{label}.")
    dates = [t.date for t in transactions]
    length = _covered(period, min(dates), max(dates))
    per_payment = f"{money(total / len(rows))} a payment, over {len(rows)} payment{'s' if len(rows) > 1 else ''}"
    basis = f"That is from {_money(total, currency)} spent{label} in {period.label}."
    if daily or weekly:
        unit, value = ("day", total / length) if daily else ("week", total / length * 7)
        return f"On average you spent {money(value)} a {unit}{label}, counting {length} days. {basis}"
    if _PAYMENT_WORDS.search(text):
        return f"On average you spent {per_payment}{label}. {basis}"
    return f"On average you spent {money(total / length)} a day{label}, counting {length} days, or {per_payment}. {basis}"


def _when(text: str, rows, transactions, period: Period, currency: str, label: str) -> str:
    if _MOST_RE.search(text):
        by_month = re.search(r"\b(?:which|what|busiest|costliest|priciest|expensive|biggest|highest)(?: spending)? month\b", text, re.I)
        sums: dict[object, Decimal] = defaultdict(lambda: _ZERO)
        for t in rows:
            sums[f"{t.date:%Y-%m}" if by_month else t.date] += t.amount
        top = max(sums.values())
        best = sorted(k for k, v in sums.items() if v == top)

        def say(key) -> str:
            return key if by_month else f"{key.day} {key:%B %Y}"

        if len(best) > 1:
            return f"You spent the most{label} on {' and '.join(map(say, best[:4]))}: {_money(top, currency)} each time."
        answer = f"You spent the most{label} {'in' if by_month else 'on'} {say(best[0])}: {_money(top, currency)}."
        if by_month:
            last = max(t.date for t in transactions)
            if f"{last:%Y-%m}" in sums and calendar.monthrange(last.year, last.month)[1] - last.day > 4:
                answer += f" Your data stops on {last.day} {last:%B %Y}, so that month is not complete."
            return answer
        big = max((t for t in rows if t.date == best[0]), key=lambda t: t.amount)
        return answer + (f" The biggest payment that day was {_money(big.amount, currency)} to {payee_name(big)}."
                         if big.amount != top else f" It was one payment, to {payee_name(big)}.")
    listed = sorted(rows, key=lambda t: (t.date, t.transaction_id), reverse=True)
    if re.search(r"\bfirst\b", text, re.I):
        return f"The first payment{label} in {period.label} was {_money(listed[-1].amount, currency)}, {_day(listed[-1])}."
    if len(listed) == 1 or re.search(r"\b(?:last|latest|recently)\b", text, re.I):
        return f"The {'only' if len(listed) == 1 else 'latest'} payment{label} in {period.label} was {_money(listed[0].amount, currency)}, {_day(listed[0])}."
    answer = f"There were {len(listed)} payments{label} in {period.label}, the latest first:" + "".join(
        f"\n  {n}. {_money(t.amount, currency)}, {_day(t)}" for n, t in enumerate(listed[:_SHOWN], 1))
    return answer + (f"\nThese are the latest {_SHOWN}." if len(listed) > _SHOWN else "")
