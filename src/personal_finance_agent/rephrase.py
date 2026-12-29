"""Everyday wordings of questions the agent already knows how to answer.

"Where did my money go in September?" is "Where did I spend the most in
September?" in other words. This is tried only after a question got no
answer, and only when *every* word in it is understood: one unknown word, such
as "not", "average" or a shop that isn't in the data, and the question is left
alone. The known question is shown to the user as "Taken as", so a wrong
reading can be seen. Fixed rules, no model.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence

from .models import Direction, Transaction
from .money_in import spell_months
from .runtime.understanding import MONTH_NAMES, merchants_in, months_in, periods_in
from .tax.advisor import is_tax_question

__all__ = ["correct_spelling", "find_subject", "month_words", "rephrase"]

_NOT_OURS_RE = re.compile(r"\b(?:can|could|may|might|shall) (?:i|we)\b|\bwho(?:'s| has| have)? (?:paid|pays)\b", re.I)


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_FILLER = _words(
    "a about actually all altogether am an and are at be been being bucks can cash could dear did do does during ever exactly "
    "for from get gets getting give given go goes going gone got had has have hello help here hey hi how i im in into is it its just "
    "kindly know let like look me money month months much my now of off on ok okay on out overall pls please really "
    "rupees see show so tell thanks that the there these this those to up us want was were what whats with "
    "you your dollars pounds")
_SPEND = _words(
    "spend spends spending spent blow blew blown burn burned burnt cost costs costing drop dropped expenditure expense expenses "
    "fork forked outgoing outgoings paid part parted pay paying payment payments shell shelled splash splashed splurge splurged "
    "total totals sum summary overview recap use used using")
_MOST = _words("most biggest largest highest top main mainly mostly major")
_WHERE = _words("where who whom which shop shops store stores place places merchant merchants company companies")
_GOES = _words("ate disappear disappeared disappearing disappears drain drained draining drains eat eating eats swallow swallowed "
               "swallows took take takes taking vanish vanished vanishes vanishing")
_THING = _words("bought buy item items purchase purchased purchases thing things transaction transactions single one ones")
_KIND = _words("areas breakdown break broken categories category down kind kinds split type types by")
_MORE = _words("more less higher lower than last previous compared compare comparison versus vs before")
_WHY_CHANGE = _words("why so high higher increase increased rise rose jump jumped more")
_ASKS_ALL = _SPEND | _MOST | _WHERE | _GOES | _THING | _KIND | _MORE | _WHY_CHANGE
# Other names for a group, used only if the data has that group.
_GROUPS = {"dining": ("eating out", "restaurants", "restaurant", "takeaways", "takeaway", "takeout", "dining out"),
           "groceries": ("supermarkets", "supermarket", "grocery shopping", "grocery"),
           "transport": ("transportation", "commuting", "getting around"),
           "health": ("medicines", "medicine", "medical", "doctors", "healthcare"),
           "utilities": ("utility bills", "utility"),
           "entertainment": ("fun", "going out"),
           "travel": ("trips", "travelling", "traveling", "holidays")}
_MONTHS = tuple(MONTH_NAMES)
_WHEN_RE = re.compile(rf"\b(?:20\d\d-\d{{1,2}}|(?:{'|'.join(_MONTHS)})(?:,?\s+20\d\d)?)\b", re.I)
_VAGUE_RE = re.compile(r"\b(?:last|this|past|previous|next|current) (?:month|year|week)\b|\b(?:today|yesterday|weeks?|years?|days?)\b", re.I)


def _find(names: Sequence[str], text: str) -> str | None:
    """The one name of the data that the text mentions."""
    found = [n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I)]
    found = [n for n in found if not any(n != other and n.lower() in other.lower() for other in found)]
    return found[0] if len(found) == 1 else None


def correct_spelling(text: str, transactions: Sequence[Transaction]) -> str:
    """Repair a misspelled month, shop or group when exactly one is close. Words found in the data stay."""
    names = {n for t in transactions if t.direction is Direction.EXPENSE for n in (t.merchant, t.category) if n}
    known = {*_MONTHS, *(n.lower() for n in names if len(n) >= 5 and " " not in n)}
    seen = {w for t in transactions for w in re.findall(r"[a-z]+", f"{t.merchant} {t.description} {t.category}".lower())}

    names_by_key = {n.lower(): n for n in sorted(names)}

    def fix(match: re.Match[str]) -> str:
        word = match[0].lower()
        if len(word) < 5 or word in known or word in seen or word in _FILLER or word in _ASKS_ALL:
            return match[0]
        close = difflib.get_close_matches(word, sorted(known), n=2, cutoff=0.84)
        return names_by_key.get(close[0], close[0].capitalize()) if len(close) == 1 and close[0][0] == word[0] else match[0]

    return re.sub(r"[A-Za-z]+", fix, text)


def month_words(text: str) -> str:
    """The text without the months it names."""
    return _WHEN_RE.sub(" ", text)


def find_subject(text: str, transactions: Sequence[Transaction]) -> tuple[tuple[str, str] | None, str | None]:
    """The shop or group named, as (field, name), and the other words; ``(None, None)`` when two are named."""
    shops = merchants_in(transactions)
    groups = sorted({t.category for t in transactions if t.category and t.direction is Direction.EXPENSE})
    for group in groups:
        for other in _GROUPS.get(group.lower(), ()):
            text, n = re.subn(rf"\b{re.escape(other)}\b", group, text, count=1, flags=re.I)
            if n:
                break
    shop, group = _find(shops, text), _find(groups, text)
    if shop and group and shop.lower() != group.lower():
        return None, None
    name = group or shop
    if not name:
        return None, text
    rest = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text, flags=re.I)
    return ("category" if group else "merchant", name), rest


def rephrase(question: str, transactions: Sequence[Transaction]) -> str | None:
    """The known question this one stands for, or ``None``."""
    if not transactions or is_tax_question(question) or _NOT_OURS_RE.search(question):
        return None
    text = correct_spelling(spell_months(question.replace("’", "'")), transactions)
    data_months = months_in(transactions)
    named = [p.label for p in periods_in(text, transactions)]
    rest = month_words(text)

    found, rest = find_subject(rest, transactions)
    if found is None and rest is None:
        return None  # two things named: which one is meant is not ours to guess
    subject = None if found is None else f"on {found[1].lower()}" if found[0] == "category" else f"at {found[1]}"

    used = set(re.findall(r"[a-z]+", re.sub(r"'s\b|'", "", rest.lower())))
    if re.search(r"\d", rest) or used - _FILLER - _ASKS_ALL:
        return None

    def long(label: str) -> str:
        return f"{_MONTHS[int(label[5:]) - 1].capitalize()} {label[:4]}"

    if not named and re.search(r"\blast month\b|\bmonth before\b|\bprevious month\b", rest, re.I) and used & {"more", "less", "higher", "lower", "compared", "compare"}:
        if subject or len(data_months) < 2:
            return None
        before, last = data_months[-2:]
        index = [int(m[:4]) * 12 + int(m[5:]) for m in (before, last)]
        return f"Compare {long(before)} and {long(last)}" if index[1] - index[0] == 1 else None
    if len(named) > 1 or used & {"than", "versus", "vs", "compared", "compare", "comparison", "last", "previous", "before", "less", "lower"}:
        return None
    if named:
        when = long(named[0]) if re.fullmatch(r"\d{4}-\d{2}", named[0]) else None
    else:
        when = long(data_months[0]) if len(data_months) == 1 and not _VAGUE_RE.search(rest) else None
    if when is None:
        return None

    if subject:
        plain = not used & (_MOST | _WHERE | _GOES | _THING | _KIND | _WHY_CHANGE)
        return f"How much did I spend {subject} in {when}?" if plain else None
    if "why" in used:
        return f"Why did my {when} spending change?" if used & (_SPEND | _WHY_CHANGE - {"why", "so"}) else None
    if used & (_WHY_CHANGE - {"so"}):
        return None
    if used & {"category", "categories", "breakdown", "split", "kind", "kinds", "type", "types", "areas"}:
        return f"Break down my {when} spending by category"
    if used & (_KIND - {"by"}):
        return None
    if used & _MOST and used & (_THING | {"expense", "expenses", "payment", "payments", "cost", "costs"}) and not used & _WHERE:
        return f"What were my biggest expenses in {when}?"
    if used & (_THING - {"one", "ones"}):
        return None
    if used & _GOES or (used & _WHERE and used & ({"money", "cash", "go", "goes", "gone", "going"} | _SPEND | _MOST)):
        return f"Where did I spend the most in {when}?"
    if used & _MOST or used & _WHERE:
        return None
    if used & _SPEND or not used or (used & {"show", "went", "gone", "goes"} and not used & {"get", "got", "have", "had", "in"}):
        return f"How much did I spend in {when}?"
    return None
