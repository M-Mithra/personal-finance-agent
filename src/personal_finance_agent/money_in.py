"""Money that came in: "how much came in during November?", "who paid me?"

Answered from the income records, worded here and never by a model. Refunds
and moves between the user's own accounts are not income and are not counted.
A question that also asks about spending, or for advice, is not this one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal

from .by_amount import _whole
from .left_out import _day, _money
from .models import Direction, Period, Transaction
from .own_accounts import payee_key, payee_name
from .runtime.checks import TRUST_VERIFIED
from .runtime.state import (
    AgentState, Intent, IntentStatus, ResponseStatus, TrajectoryStage, VerificationRecord,
)
from .runtime.understanding import MONTH_NAMES, months_in, periods_in

__all__ = ["answer_money_in", "payers", "spell_months"]

_SHOWN = 8
_WHEN = r"(?=\s*(?:[?.!]|$|\b(?:in|during|for|from|this|last|between|on|over)\b))"
_IN_RE = re.compile(
    r"\b(?:(?:came|come|comes|coming|went|paid|brought) in(?:to my (?:bank )?account)?|"
    rf"money in{_WHEN}|incoming|deposit(?:s|ed)?|credited|credits|receiv\w+|receipts|income|earn(?:ed|ings)?|"
    r"(?:paid|pays?|sent|sends?|gave|transferred(?: to)?) me|(?:my|total) (?:salary|wages|pension|stipend)|"
    r"(?:did|have) i (?:get|got|gotten)\b(?=.*\bfrom\b)|"
    r"(?:money|cash|payments?) (?:did i|have i|i) (?:get|got|gotten)|"
    r"where (?:did|does) my money come from)\b", re.I)
_OTHER_RE = re.compile(
    r"\b(?:sp[ae]n[dt]\w*|expens\w+|purchas\w+|bought|paid for|pay for|cost|should|can i|could i|would|will|if|"
    r"afford|invest\w*|loans?|tax\w*|budget\w*|sav(?:e|ed|es|ing|ings)|refund\w*|cashback|why|than|compar\w+|vs|versus|"
    r"average|percent\w*|proportion|share|next|predict\w*|forecast\w*|expected|credit card|score|balance|charged|"
    r"change[ds]?|left|net|over|above|below|under|at least|at most|exceed\w*|"
    r"yesterday|today|week|weekend|days?|\d{1,2}(?:st|nd|rd|th))\b|%", re.I)
_WHO_RE = re.compile(r"\b(?:who|whom|where|list|show|each|people|everyone who)\b", re.I)
_LARGEST_RE = re.compile(r"\b(?:largest|biggest|highest|top|most)\b", re.I)
# "from Asha", "did Asha send me", "Asha paid me": one payer is meant.
_NAMED_RES = (
    re.compile(r"\bfrom\s+(?P<name>.+?)(?=\s+(?:in|during|for|between|since)\b|[?.!,]|$)", re.I),
    re.compile(r"\b(?:did|has|have|does)\s+(?P<name>.+?)\s+(?:pay|paid|sen[dt]|give|gave|transfer\w*)\b", re.I),
    re.compile(r"^(?P<name>[\w .&'-]+?)\s+(?:paid|sent|gave)\s+me\b", re.I),
)
_KIND_RE = re.compile(r"\b(?:salary|wages|interest|dividends?|pension|bonus|rent|cash|cheques?|stipend|scholarship)\b", re.I)
_FULL_MONTH = {name[:3]: name for name in MONTH_NAMES}
_SHORT_MONTH_RE = re.compile(r"\b(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b", re.I)
_TIME_RE = re.compile(r"\b(?:last|this|past|previous|current|recent(?:ly)?|months?|years?|quarter|20\d\d|\d{4}-\d+|now|so far|since)\b", re.I)
_NOT_A_NAME = {*MONTH_NAMES, *(m[:3] for m in MONTH_NAMES), "sept", "i", "my", "me", "who", "whom", "where", "what",
               "how", "much", "many", "money", "anyone", "anybody", "someone", "everyone", "all", "each", "people",
               "person", "which", "the", "a", "this", "last", "month", "year", "to", "and", "till", "until", "of", "it",
               "start", "beginning", "end", "account", "bank", "others", "other", "come", "came", "does", "did", "has",
               "in", "during", "for", "back"}


def _named(question: str) -> str:
    for pattern in _NAMED_RES:
        for match in pattern.finditer(question):
            words = [w for w in re.findall(r"[\w&'-]+", match["name"])
                     if w.lower() not in _NOT_A_NAME and not re.fullmatch(r"[\d-]+", w)]
            if words:
                joined = re.search(r"\w(?:\s+(?:and|or)\s+|\s*,\s*)\w", match["name"], re.I)
                return " and ".join(words) if joined else " ".join(words)
    return ""


def _is_from(transaction: Transaction, name: str) -> bool:
    text = " ".join(filter(None, (transaction.merchant, transaction.description, transaction.category)))
    return all(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.I) for word in name.split())


def spell_months(text: str) -> str:
    """"Nov" as "November"."""
    return _SHORT_MONTH_RE.sub(lambda m: _FULL_MONTH[m[0].lower()[:3]].capitalize(), text)


def payers(received: Sequence[Transaction]) -> list[tuple[str, Decimal, int]]:
    """Who paid, how much in all, and how many times; the largest first."""
    groups: dict[str, list[Transaction]] = {}
    for t in received:
        groups.setdefault(payee_key(payee_name(t)), []).append(t)
    rows = [(payee_name(group[0]), sum((t.amount for t in group), Decimal("0")), len(group))
            for group in groups.values()]
    return sorted(rows, key=lambda row: (-row[1], row[0]))


def _times(count: int) -> str:
    return "1 payment" if count == 1 else f"{count} payments"


def answer_money_in(question: str, transactions: Sequence[Transaction]) -> AgentState | None:
    """Answer a question about money received, or ``None`` when it is not one."""
    if not transactions or not _IN_RE.search(question) or _OTHER_RE.search(question):
        return None
    spelled = spell_months(question)
    periods = list(periods_in(spelled, transactions))
    name, kind = _named(question), _KIND_RE.search(question)
    label = kind[0].lower() if kind and not name else ""
    state = AgentState(request=question, intent=Intent.SPENDING_SUMMARY, intent_status=IntentStatus.RECOGNIZED,
                       periods=periods, data_months=months_in(transactions))
    state.record(TrajectoryStage.UNDERSTAND, "money that came in")
    if not periods and _TIME_RE.search(spelled):  # a time was meant, so all the data is not the answer
        state.intent_status, state.response_status = IntentStatus.AMBIGUOUS, ResponseStatus.AMBIGUOUS
        first, last = state.data_months[0], state.data_months[-1]
        state.response = "Which month do you mean? Your data covers " + (
            f"{first}." if first == last else f"{first} to {last}.")
        state.termination_reason = "money_in"
        return state
    if " and " in name:
        state.intent_status, state.response_status = IntentStatus.AMBIGUOUS, ResponseStatus.AMBIGUOUS
        state.response = "I can look up one payer at a time. Whose payments should I look up first?"
        state.termination_reason = "money_in"
        return state
    periods = state.periods = periods or [_whole(transactions)]
    parts: list[str] = []
    grand: dict[str, Decimal] = {}
    for period in periods:
        scope = [t for t in transactions if period.contains(t.date)]
        received = [t for t in scope if t.direction is Direction.INCOME and _is_from(t, name or label)]
        for currency in sorted({t.currency for t in received}):
            rows = [t for t in received if t.currency == currency]
            total = sum((t.amount for t in rows), Decimal("0"))
            listed = payers(rows)
            if sum((amount for _, amount, _ in listed), Decimal("0")) != total:  # the list must add up to the total
                state.response_status = ResponseStatus.FAILED_VERIFICATION
                state.response = "I couldn't confirm the money that came in, so I'm not showing it."
                return state
            grand[currency] = grand.get(currency, Decimal("0")) + total
            parts.append(_describe(question, rows, listed, total, currency, period, name, label))
        if not received:
            parts.append(_nothing(scope, period, name, label))
        if not name and not label:
            refunds: dict[str, Decimal] = {}
            for t in scope:
                if t.direction is Direction.REFUND:
                    refunds[t.currency] = refunds.get(t.currency, Decimal("0")) + t.amount
            if refunds:
                parts.append("Not counted: " + " and ".join(_money(a, c) for c, a in sorted(refunds.items()))
                             + " in refunds.")
    if len(periods) > 1 and grand:
        parts.append("Together: " + " and ".join(_money(a, c) for c, a in sorted(grand.items())) + ".")
    state.verification_records.append(VerificationRecord("money_in", "passed", TRUST_VERIFIED, None))
    state.response = "\n\n".join(parts)
    state.response_status = ResponseStatus.VERIFIED
    state.termination_reason = "money_in"
    state.record(TrajectoryStage.RESPOND, "respond: money that came in")
    return state


def _during(period: Period) -> str:
    return "across all your data" if period.label == "all your data" else f"during {period.label}"


def _nothing(scope: Sequence[Transaction], period: Period, name: str, label: str) -> str:
    if not scope:
        return f"Your data has nothing for {period.label}, so I can't tell what came in."
    if label:
        return f"No money marked as {label} came in {_during(period)}."
    return f"No money{f' from {name}' if name else ''} is recorded as coming in {_during(period)}."


def _describe(question: str, rows: Sequence[Transaction], listed, total: Decimal, currency: str,
              period: Period, name: str, label: str) -> str:
    where = _during(period)
    source = f" from {name}" if name else f" as {label}" if label else ""
    text = f"{_money(total, currency)} came in{source} {where}, in {_times(len(rows))}."
    if _LARGEST_RE.search(question) and not re.search(r"\bwho\b", question, re.I):
        largest = sorted(rows, key=lambda t: (-t.amount, t.date, t.transaction_id))[:5]
        text = f"The largest amount that came in{source} {where} was {_money(largest[0].amount, currency)} " \
               f"from {payee_name(largest[0])}, {_day(largest[0])}."
        if len(largest) > 1:
            text += " The next ones:" + "".join(
                f"\n  {n}. {_money(t.amount, currency)} from {payee_name(t)}, {_day(t)}"
                for n, t in enumerate(largest[1:], 2))
        return text
    if name or label:
        if len(rows) > 1:
            text += "".join(f"\n  {n}. {_money(t.amount, currency)}, {_day(t)}" for n, t in
                            enumerate(sorted(rows, key=lambda t: t.date)[:_SHOWN], 1))
            if len(rows) > _SHOWN:
                text += f"\nThese are the first {_SHOWN}."
        return text
    if _WHO_RE.search(question):
        text += "".join(f"\n  {n}. {_money(amount, currency)} from {who}, {_times(count)}"
                        for n, (who, amount, count) in enumerate(listed[:_SHOWN], 1))
        if len(listed) > _SHOWN:
            text += f"\nThese are the {_SHOWN} largest of {len(listed)}."
    elif len(listed) > 1:
        text += f" The most came from {listed[0][0]}: {_money(listed[0][1], currency)}."
    else:
        text += f" All of it came from {listed[0][0]}."
    return text
