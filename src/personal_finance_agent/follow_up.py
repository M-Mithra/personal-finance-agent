"""Follow-up questions: "and October?", "why?", "on what?", "and at FreshMart?"

A follow-up is rewritten as a full question from the one before it, and then
answered like any other. The rewritten question is shown to the user, so a
wrong reading can be seen and corrected. Fixed rules, no model; when a
follow-up could mean several things it is left as typed, never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .checkup import checkup_topic
from .left_out import explain_left_out
from .models import Direction, Transaction
from .money_in import answer_money_in, spell_months
from .pace import answer_pace
from .runtime.state import IntentStatus, ResponseStatus
from .runtime.understanding import (
    MONTH_NAMES, default_year_for, merchants_in, months_in, periods_in, understand,
)
from .tax.advisor import is_tax_question

__all__ = ["complete_question"]

_LEAD_RE = re.compile(
    r"^\s*(?:(?:ok(?:ay)?|and|also|but|so|then|now|what about|how about|what of|(?:the )?same (?:for|in)|"
    r"(?:can you )?show me|tell me)\b[\s,]*)+", re.I)
_MONTH_WORDS = "|".join(MONTH_NAMES)
_ONE_MONTH = rf"(?:\d{{4}}-\d{{1,2}}|(?:{_MONTH_WORDS})(?:,?\s+\d{{4}})?)"
_MONTH_ONLY_RE = re.compile(rf"(?:(?:in|for|during|of)\s+)?{_ONE_MONTH}(?:\s+(?:and|to)\s+{_ONE_MONTH})?", re.I)
_PERIOD_RE = re.compile(rf"\b{_ONE_MONTH}\b", re.I)
_BEFORE_RE = re.compile(r"(?:(?:in|for|during)\s+)?(?:the\s+)?(?:(?:previous|last|earlier|prior) month|month before(?: that)?|"
                        r"one before(?: that)?)", re.I)
_AFTER_RE = re.compile(r"(?:(?:in|for|during)\s+)?(?:the\s+)?(?:(?:next|following) month|month after(?: that)?|"
                       r"one after(?: that)?)", re.I)
_VAGUE_TIME_RE = re.compile(r"\b(?:in |for |during )?(?:the )?(?:last|this|previous|past|current|next) (?:month|year)\b", re.I)
_TIME_RE = re.compile(r"\b(?:20\d\d|\d{4}-\d+|today|yesterday|weeks?|weekend|months?|years?|quarter|days?|"
                      r"\d{1,2}(?:st|nd|rd|th)|all my data|all the data|ever|so far|in total|overall|altogether|since)\b", re.I)
_WHY_RE = re.compile(r"(?:but )?why(?: (?:is|was) (?:that|it|this)| (?:did|has) (?:it|that) \w+(?: \w+)?)?"
                     r"(?: so (?:high|much|low|little))?|what (?:changed|happened)|how come", re.I)
_COMPARE_RE = re.compile(r"(?:compare(?: (?:it|that|this))?|how does (?:it|that) compare)(?: (?:to|with|against) )?(?P<rest>.*)|"
                         r"(?:vs\.?|versus|than|(?:compared )?(?:to|with)) (?P<other>.+)", re.I)
# What the user wants to see for the same month.
_VIEWS = (
    (r"(?:by|per) (?:category|categories)|(?:the )?break ?down(?: (?:it|that|by category))?|break (?:it|that) down"
     r"(?: by category)?|on what|what on|(?:the )?categories", "categories"),
    (r"where|where (?:did|does) (?:it|that|the money|my money) (?:all )?go|(?:at |in )?(?:which|what) (?:shops?|stores?|places?)|"
     r"at whom|who (?:did i pay|got it)|to whom|(?:by|per) (?:shop|merchant)", "merchants"),
    (r"who from|from (?:who|whom|where)|who (?:paid(?: me)?|sent (?:it|that|me money)|was (?:it|that) from)|(?:by|per) payer", "payers"),
    (r"(?:(?:what|which) (?:was|were|is|are) )?(?:the |my )?(?:biggest|largest|highest|top)(?: (?:ones?|payments?|expenses?|deposits?))?",
     "largest"),
    (r"(?:the )?(?:income|money in|deposits?|money (?:that )?came in)|how much came in|what came in", "in"),
    (r"(?:the |my )?(?:spending|expenses|money out|total|total spending)|how much (?:in total|did i spend)|in total", "out"),
)


def _long(label: str) -> str:
    year, month = label.split("-")
    return f"{list(MONTH_NAMES)[int(month) - 1].capitalize()} {year}"


def _shift(label: str, by: int) -> str:
    year, month = (int(part) for part in label.split("-"))
    index = year * 12 + month - 1 + by
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _months_named(text: str, transactions: Sequence[Transaction], near: str | None) -> list[str]:
    """Months in a follow-up; one without a year is the one in the data closest to the month being discussed."""
    labels = []
    for match in _PERIOD_RE.finditer(text):
        found = [p.label for p in periods_in(match[0], transactions)]
        if not found:
            return []
        label = found[0]
        if not re.search(r"\d{4}", match[0]):
            same = [m for m in months_in(transactions) if m[5:] == label[5:]]
            if same and near:
                index = lambda m: int(m[:4]) * 12 + int(m[5:])  # noqa: E731
                label = min(same, key=lambda m: (abs(index(m) - index(near)), m))
            elif same:
                label = same[-1]
        labels.append(label)
    return labels


def _put_months(previous: str, months: Sequence[str]) -> str | None:
    """The previous question, about other months; ``None`` if it named more than one."""
    when = " and ".join(_long(m) for m in months)
    named = list(_PERIOD_RE.finditer(previous))
    if len(named) > 1:
        return None
    if named:
        return previous[:named[0].start()] + when + previous[named[0].end():]
    bare = _VAGUE_TIME_RE.sub(" ", previous).strip(" ?.!")
    if _TIME_RE.search(bare):
        return None
    return " ".join(f"{bare} in {when}?".split())


def _known(names, text: str) -> str | None:
    """The single name that is the text, or has all its words."""
    words = re.findall(r"[\w&'-]+", text.lower())
    if not words:
        return None
    exact = [n for n in names if n.lower() == text.lower()]
    found = exact or [n for n in names if set(words) <= set(re.findall(r"[\w&'-]+", n.lower()))]
    return found[0] if len(found) == 1 else None


def complete_question(question: str, previous: str | None, transactions: Sequence[Transaction]) -> str | None:
    """The full question a follow-up stands for, or ``None`` when it needs no completing."""
    if not previous or not transactions or is_tax_question(question) or is_tax_question(previous):
        return None
    paced = answer_pace(question, transactions)
    if paced is not None and paced.response_status is ResponseStatus.VERIFIED:
        return None  # "when did I pay rent?" is complete: the month before it is not meant
    previous = spell_months(previous)
    text = spell_months(question).strip()
    body = _LEAD_RE.sub("", text).strip(" ?.!,")
    data_months = months_in(transactions)
    before = [p.label for p in periods_in(previous, transactions)]
    one = before[0] if len(before) == 1 else None
    was_in = answer_money_in(previous, transactions) is not None
    asked = understand(previous, default_year_for(transactions), merchants_in(transactions), data_months)
    narrowed = bool(asked.subject or asked.categories)

    if _MONTH_ONLY_RE.fullmatch(body):
        months = _months_named(body, transactions, one)
        return _put_months(previous, months) if months and " to " not in body.lower() else None
    if one and (_BEFORE_RE.fullmatch(body) or _AFTER_RE.fullmatch(body)):
        return _put_months(previous, [_shift(one, -1 if _BEFORE_RE.fullmatch(body) else 1)])

    if _WHY_RE.fullmatch(body):
        later = one or (before[1] if len(before) == 2 and before[1] == _shift(before[0], 1) else None)
        return f"Why did my {_long(later)} spending change?" if later and not was_in and not narrowed else None

    compared = _COMPARE_RE.fullmatch(body)
    if compared and one and not was_in and not narrowed:
        other = (compared["rest"] or compared["other"] or "").strip()
        months = ([_shift(one, -1)] if not other or _BEFORE_RE.fullmatch(other)
                  else _months_named(other, transactions, one) if _MONTH_ONLY_RE.fullmatch(other) else [])
        return f"Compare {_long(months[0])} and {_long(one)}" if len(months) == 1 and months[0] != one else None

    for pattern, view in _VIEWS:
        if re.fullmatch(pattern, body, re.I) and one:
            when = _long(one)
            if view == "categories" and not any(t.category for t in transactions if t.direction is Direction.EXPENSE):
                view = "merchants"
            if was_in and view in {"categories", "merchants"}:
                return None
            if narrowed and view in {"categories", "merchants", "largest"}:
                return None  # of that shop only, or of the whole month? not ours to guess
            return {"categories": f"Break down my {when} spending by category",
                    "merchants": f"Where did I spend the most in {when}?",
                    "payers": f"Who paid me in {when}?",
                    "largest": f"What was my biggest deposit in {when}?" if was_in
                    else f"What were my biggest expenses in {when}?",
                    "in": f"How much money came in during {when}?",
                    "out": f"How much did I spend in {when}?"}[view]

    # "and at FreshMart?", "on groceries?", "from Asha?", with or without a month of its own.
    months = _months_named(body, transactions, one) or ([one] if one else [])
    name = re.sub(r"^(?:at|on|for|from|with)\s+", "", _PERIOD_RE.sub("", body).strip(), flags=re.I)
    name = re.sub(r"\s+(?:in|for|during)$", "", name.strip(), flags=re.I).strip()
    if len(months) == 1 and name and len(name.split()) <= 5:
        when = _long(months[0])
        if was_in or re.match(r"from\b", body, re.I):
            payer = _known(sorted({t.merchant for t in transactions if t.merchant and t.direction is Direction.INCOME}), name)
            if payer:
                return f"How much did I receive from {payer} in {when}?"
        else:
            category = _known(sorted({t.category for t in transactions if t.category and t.direction is Direction.EXPENSE}), name)
            shop = _known(merchants_in(transactions), name)
            if category and not (shop and re.match(r"at\b", body, re.I)):
                return f"How much did I spend on {category.lower()} in {when}?"
            if shop:
                return f"How much did I spend at {shop} in {when}?"

    # A full question that only lacks its month: "What were my biggest expenses?"
    if one and not periods_in(text, transactions) and not _TIME_RE.search(text) and checkup_topic(text) is None \
            and explain_left_out(text, transactions) is None:
        with_month = f"{text.rstrip(' ?.!')} in {_long(one)}?"
        if answer_money_in(text, transactions) is not None:
            return with_month
        if not re.search(r"\bwhy\b|\bcompare\b|\bchange", text, re.I):
            alone = understand(text, default_year_for(transactions), merchants_in(transactions), data_months)
            full = understand(with_month, default_year_for(transactions), merchants_in(transactions), data_months)
            if alone.intent_status is IntentStatus.AMBIGUOUS and full.intent_status is IntentStatus.RECOGNIZED:
                return with_month
    return None
