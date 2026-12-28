"""Deterministic request understanding.

Maps a user request to one of the supported Intent values (see
docs/04_agent_design.md section 7). This is intentionally transparent and
rule-based: it recognizes the six supported intents plus explicit
UNSUPPORTED and AMBIGUOUS outcomes rather than guessing.

Period parsing is deterministic: a bare month name (e.g. "august") resolves
to that month in the configured default year; explicit "YYYY-MM" or
"month YYYY" forms are also accepted.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field

from .state import Intent, IntentStatus

__all__ = [
    "UnderstandResult",
    "apply_understanding",
    "default_year_for",
    "understand",
    "MONTH_NAMES",
    "DEFAULT_YEAR",
    "CATEGORY_SYNONYMS",
    "UNSUPPORTED_KEYWORDS",
]

DEFAULT_YEAR: int = 2025

MONTH_NAMES: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

CATEGORY_SYNONYMS: dict[str, str] = {
    "food": "dining",
}

UNSUPPORTED_KEYWORDS: tuple[str, ...] = (
    "tax",
    "investment",
    "credit",
    "loan",
)


@dataclass(frozen=True, slots=True)
class UnderstandResult:
    """Structured outcome of request understanding.

    ``subject`` is a merchant (or other thing) the user named, as typed.
    ``categories`` pairs each category word in the request with the category it
    stands for. ``limit`` is how many entries the user asked for. ``explain``
    is set when the user asks why. ``clarification`` is the question to ask
    back when the request is ambiguous for a specific reason.
    """

    intent: Intent = Intent.UNSUPPORTED
    intent_status: IntentStatus = IntentStatus.UNSUPPORTED
    periods: tuple[object, ...] = ()
    detail: str = ""
    warnings: tuple[str, ...] = ()
    subject: str | None = None
    categories: tuple[tuple[str, str], ...] = ()
    limit: int | None = None
    explain: bool = False
    clarification: str = ""


_INTENT_PATTERNS: tuple[tuple[Intent, tuple[str, ...]], ...] = (
    (
        Intent.PERIOD_COMPARISON,
        (
            "compare",
            "comparison",
            "versus",
            " vs ",
            "difference between",
            "month over month",
        ),
    ),
    (
        Intent.CATEGORY_ANALYSIS,
        (
            "categor",
            "breakdown by",
            "spending by category",
            "by category",
            "dining",
            "housing",
            "travel",
            "groceries",
            "transport",
            "utilities",
            "entertainment",
            "shopping",
            "health",
            "subscriptions",
        ),
    ),
    (
        Intent.MERCHANT_ANALYSIS,
        (
            "merchant",
            "contributor",
            "contribute",
            "vendor",
            "store",
            "shop",
            "who did i spend",
            "where did i spend",
            "spent at",
            "spend at",
        ),
    ),
    (
        Intent.NOTEWORTHY_TRANSACTIONS,
        (
            "largest",
            "biggest",
            "most expensive",
            "noteworthy",
            "notable",
            "top expense",
        ),
    ),
    (
        Intent.SPENDING_SUMMARY,
        (
            "spending summary",
            "how much did i spend",
            "total spent",
            "total spending",
            "spending in ",
            "spending for",
            "spend in ",
            "spend on",
            "summary",
            "why was",
        ),
    ),
    (
        Intent.SPENDING_CHANGE_EXPLANATION,
        (
            "why did",
            "what caused",
            "spending change",
            "spending increased",
            "spending decreased",
            "change in spending",
        ),
    ),
)


def _classify_intent(normalized: str) -> Intent:
    """Return the first matching intent, or UNSUPPORTED if none match."""
    for intent, keywords in _INTENT_PATTERNS:
        for keyword in keywords:
            if keyword in normalized:
                return intent
    return Intent.UNSUPPORTED


_MONTH_YEAR_RE = re.compile(r"(\d{4})-(\d{1,2})")
_MONTH_NAME_YEAR_RE = re.compile(
    r"(" + "|".join(MONTH_NAMES.keys()) + r")\s+(\d{4})", re.IGNORECASE
)

# One scanner for every month reference, matched in the order the user wrote
# them: ``YYYY-MM``, or a whole-word month name with an optional year.
_PERIOD_TOKEN_RE = re.compile(
    r"\b(?P<iso_year>\d{4})-(?P<iso_month>\d{1,2})\b"
    r"|\b(?P<name>" + "|".join(MONTH_NAMES.keys()) + r")\b(?:,?\s+(?P<name_year>\d{4})\b)?",
    re.IGNORECASE,
)

# Words that ask about a change between periods. When they appear in a request
# classified as a single-period intent (category, merchant, summary,
# noteworthy), the request mixes attribution with a change the plan would not
# measure, so the agent asks for clarification instead of answering a
# different question.
_CHANGE_WORDS_RE = re.compile(
    r"\b(increase[sd]?|decrease[sd]?|went up|went down|rise|rose|drop(?:ped)?|jump(?:ed)?)\b"
)
_CHANGE_INTENTS = (Intent.PERIOD_COMPARISON, Intent.SPENDING_CHANGE_EXPLANATION)
_LISTING_INTENTS = (
    Intent.NOTEWORTHY_TRANSACTIONS,
    Intent.CATEGORY_ANALYSIS,
    Intent.MERCHANT_ANALYSIS,
)


# --- Details beyond intent and month -----------------------------------------

_CATEGORY_WORDS = (
    "dining", "housing", "travel", "groceries", "transport", "utilities",
    "entertainment", "shopping", "health", "subscriptions",
)
_CATEGORY_ALIASES: dict[str, str] = {
    **CATEGORY_SYNONYMS,
    "restaurant": "dining",
    "restaurants": "dining",
}
_CATEGORY_WORD_RE = re.compile(
    r"\b(" + "|".join(sorted({*_CATEGORY_WORDS, *_CATEGORY_ALIASES}, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

_EXPLAIN_RE = re.compile(r"\b(why|what caused|what drove|reasons?)\b", re.IGNORECASE)

# "spend at Amazon in ...", "spent on coffee last ...". Months are replaced by
# "|" before matching, so a month can never be taken for a name.
_NOT_A_NAME = r"in|during|for|on|at|last|this|between|from|compared|vs|versus|over|since|until|than"
_SUBJECT_RE = re.compile(
    r"\b(?:spen[dt]|spending|paid|pay|purchases?|expenses?|shopping)\b[^?!]*?"
    r"\b(?P<prep>at|on)\s+"
    rf"(?!(?:{_NOT_A_NAME})\b)(?P<name>[^|?!\s][^|?!]*?)"
    rf"(?=\s+(?:{_NOT_A_NAME})\b|\s*[|?!]|[.,]?\s*$|[.,]\s)",
    re.IGNORECASE,
)
_ARTICLES_RE = re.compile(r"^(?:the|my|an?|any|all)\s+", re.IGNORECASE)
_GENERIC_SUBJECTS = frozenset(
    "all anything average each everything it least merchants most shops stores "
    "stuff things total what which".split()
)

_NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten".split()
    )
}
_NUMBER = r"-?\d+(?:\.\d+)?|" + "|".join(_NUMBER_WORDS)
_LIMIT_RE = re.compile(
    rf"(?<![\w.$])(?P<before>{_NUMBER})\s+(?:of\s+)?(?:my\s+)?(?:top|largest|biggest|highest|"
    r"most\s+expensive|noteworthy|notable|merchants|categories)\b"
    rf"|\b(?:top|largest|biggest|highest)\s+(?P<after>{_NUMBER})(?![\w.%])",
    re.IGNORECASE,
)
_SINGLE_LARGEST_RE = re.compile(
    r"\b(?:largest|biggest|most expensive)\s+(?:single\s+)?"
    r"(?:expense|purchase|transaction|payment)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")

_RANGE_WORDS = frozenset(("to", "through", "thru", "until", "till", "-", "\u2013"))
MAX_RANGE_MONTHS = 24


def _extract_subject(text: str) -> tuple[str, str] | None:
    """Return ``(preposition, name)`` for a merchant or thing named in the text."""
    match = _SUBJECT_RE.search(text)
    if match is None:
        return None
    name = _ARTICLES_RE.sub("", match.group("name").strip(" \"'"))
    if not name or name.split()[0].lower() in _GENERIC_SUBJECTS:
        return None
    return match.group("prep").lower(), name


def _extract_categories(text: str) -> tuple[tuple[str, str], ...]:
    """Pair each category word in the text with the category it stands for."""
    words = dict.fromkeys(match.lower() for match in _CATEGORY_WORD_RE.findall(text))
    return tuple((word, _CATEGORY_ALIASES.get(word, word)) for word in words)


def _extract_limit(text: str) -> tuple[int | None, str | None]:
    """Return ``(limit, invalid)``: the count asked for, or its text if unusable."""
    match = _LIMIT_RE.search(text)
    if match is None:
        return (1, None) if _SINGLE_LARGEST_RE.search(text) else (None, None)
    raw = (match.group("before") or match.group("after")).lower()
    if _YEAR_RE.fullmatch(raw):
        return None, None
    number = _NUMBER_WORDS.get(raw)
    if number is None and raw.isdigit():
        number = int(raw)
    if number is None or number < 1:
        return None, raw
    return number, None


def _invalid_month(normalized: str) -> str | None:
    """Return a ``YYYY-MM`` reference whose month does not exist, if any."""
    for match in _PERIOD_TOKEN_RE.finditer(normalized):
        if match.group("iso_year") and not 1 <= int(match.group("iso_month")) <= 12:
            return match.group(0)
    return None


def _expand_range(normalized: str, periods: tuple[object, ...]) -> tuple[object, ...]:
    """Fill in the months of "June to August"; other requests are unchanged."""
    from .tools import _period_for_month

    matches = list(_PERIOD_TOKEN_RE.finditer(normalized))
    if len(matches) != 2 or len(periods) != 2:
        return periods
    first, second = matches
    joiner = normalized[first.end() : second.start()].strip()
    between = joiner == "and" and normalized[: first.start()].rstrip().endswith("between")
    if joiner not in _RANGE_WORDS and not between:
        return periods
    start, end = periods[0].start, periods[1].start
    start_index = start.year * 12 + start.month - 1
    end_index = end.year * 12 + end.month - 1
    if start_index > end_index and not (first.group("iso_year") or first.group("name_year")):
        start_index -= 12  # "November to January 2026" starts in 2025
    if start_index > end_index:
        start_index, end_index = end_index, start_index
    return tuple(
        _period_for_month(index // 12, index % 12 + 1)
        for index in range(start_index, end_index + 1)
    )


def _resolve_period(token: str) -> object | None:
    """Resolve a month reference to a Period, or None if unresolvable."""
    from .tools import _period_for_month

    lowered = token.strip().lower()
    match = _MONTH_YEAR_RE.fullmatch(lowered)
    if match:
        return _period_for_month(int(match.group(1)), int(match.group(2)))
    match = _MONTH_NAME_YEAR_RE.fullmatch(lowered)
    if match:
        month_name = match.group(1).lower()
        return _period_for_month(int(match.group(2)), MONTH_NAMES[month_name])
    if lowered in MONTH_NAMES:
        return _period_for_month(DEFAULT_YEAR, MONTH_NAMES[lowered])
    return None


def _extract_periods(normalized: str, default_year: int = DEFAULT_YEAR) -> tuple[object, ...]:
    """Extract month references in the order they appear in the request.

    A bare month name takes the year of the nearest explicit year after it
    ("August and September 2025" -> both 2025), else the nearest one before
    it, else ``default_year``. A month the user names twice is kept twice, so
    "August 2025 versus August 2025" stays an explicit identical-period
    comparison instead of collapsing into a single period.
    """
    from .tools import _period_for_month

    # (month, explicit year or None) in textual order.
    tokens: list[tuple[int, int | None]] = []
    for match in _PERIOD_TOKEN_RE.finditer(normalized):
        if match.group("iso_year"):
            month = int(match.group("iso_month"))
            if not 1 <= month <= 12:
                continue
            tokens.append((month, int(match.group("iso_year"))))
        else:
            year = match.group("name_year")
            tokens.append((MONTH_NAMES[match.group("name").lower()], int(year) if year else None))

    periods: list[object] = []
    for index, (month, year) in enumerate(tokens):
        if year is None:
            following = [y for _, y in tokens[index + 1 :] if y is not None]
            preceding = [y for _, y in tokens[:index] if y is not None]
            year = following[0] if following else (preceding[-1] if preceding else default_year)
        periods.append(_period_for_month(year, month))
    return tuple(periods)


def default_year_for(transactions) -> int | None:
    """Return the year of the most recent transaction, or ``None`` if empty.

    Used as the year for bare month names, so "August" means the August in the
    user's own data rather than a hard-coded year.
    """
    latest = max((transaction.date for transaction in transactions), default=None)
    return latest.year if latest is not None else None


def apply_understanding(state, understanding: UnderstandResult, transactions) -> None:
    """Copy an understanding, and the months the data covers, into the state."""
    state.intent = understanding.intent
    state.intent_status = understanding.intent_status
    state.intent_detail = understanding.detail
    state.periods = list(understanding.periods)
    state.subject = understanding.subject
    state.categories = understanding.categories
    state.limit = understanding.limit
    state.explain = understanding.explain
    state.clarification = understanding.clarification
    state.data_months = tuple(
        sorted({f"{item.date.year:04d}-{item.date.month:02d}" for item in transactions})
    )
    state.assumptions.extend(understanding.warnings)


def _apply_category_synonyms(normalized: str) -> str:
    """Replace category synonyms with canonical category names."""
    for synonym, canonical in CATEGORY_SYNONYMS.items():
        normalized = normalized.replace(synonym, canonical)
    return normalized


def _check_unsupported(normalized: str) -> bool:
    """Return True if the request contains an unsupported keyword."""
    for keyword in UNSUPPORTED_KEYWORDS:
        if keyword in normalized:
            return True
    return False


def understand(request: str, default_year: int | None = None) -> UnderstandResult:
    """Determine the intent and relevant periods for a user request.

    ``default_year`` is the year assigned to a bare month name with no year
    nearby. Callers that have the transaction set should pass the year of its
    most recent transaction; it falls back to :data:`DEFAULT_YEAR`.
    """
    if default_year is None:
        default_year = DEFAULT_YEAR
    if not request or not request.strip():
        return UnderstandResult(
            intent=Intent.UNSUPPORTED,
            intent_status=IntentStatus.UNSUPPORTED,
            detail="empty request",
        )

    normalized = " " + request.strip().lower() + " "

    if _check_unsupported(normalized):
        return UnderstandResult(
            intent=Intent.UNSUPPORTED,
            intent_status=IntentStatus.UNSUPPORTED,
            detail="unsupported topic",
        )

    normalized = _apply_category_synonyms(normalized)
    intent = _classify_intent(normalized)
    periods = _extract_periods(normalized, default_year)

    # Details come from the text as typed (so names keep their case), with
    # months blanked out.
    text = _PERIOD_TOKEN_RE.sub(" | ", request.strip())
    categories = _extract_categories(text)
    explain = bool(_EXPLAIN_RE.search(text))
    named = _extract_subject(text)
    subject = None
    if named is not None:
        preposition, name = named
        if _CATEGORY_WORD_RE.fullmatch(name):
            if intent is Intent.MERCHANT_ANALYSIS:
                intent = Intent.CATEGORY_ANALYSIS  # "spend at restaurants"
        elif intent in (Intent.SPENDING_SUMMARY, Intent.MERCHANT_ANALYSIS):
            intent, subject = Intent.MERCHANT_ANALYSIS, name
        elif preposition == "at":
            subject = name
            if intent is Intent.CATEGORY_ANALYSIS and "categor" not in normalized:
                intent = Intent.MERCHANT_ANALYSIS  # "spend shopping at Amazon"
    if "categor" in normalized or "breakdown" in normalized:
        categories = ()  # the user wants the whole breakdown

    if intent is Intent.UNSUPPORTED:
        return UnderstandResult(
            intent=intent,
            intent_status=IntentStatus.UNSUPPORTED,
            detail="no supported intent recognized",
        )

    if intent not in _CHANGE_INTENTS and _CHANGE_WORDS_RE.search(normalized):
        return UnderstandResult(
            intent=intent,
            intent_status=IntentStatus.AMBIGUOUS,
            periods=periods,
            detail=(
                f"intent '{intent.value}' recognized, but the request also asks "
                "about a change that a single-period analysis cannot measure"
            ),
            warnings=(
                "request mixes a single-period question with a spending change; "
                "ask which periods to compare",
            ),
        )

    def ask(detail: str, clarification: str) -> UnderstandResult:
        return UnderstandResult(
            intent=intent,
            intent_status=IntentStatus.AMBIGUOUS,
            periods=periods,
            detail=detail,
            warnings=(detail,),
            clarification=clarification,
        )

    invalid_month = _invalid_month(normalized)
    if invalid_month is not None:
        return ask(
            "request names a month that does not exist",
            f"{invalid_month} isn't a valid month: months run from 01 to 12. "
            "Which month do you mean?",
        )

    needs_period = intent not in (Intent.UNSUPPORTED, Intent.AMBIGUOUS)
    if needs_period and not periods:
        return UnderstandResult(
            intent=intent,
            intent_status=IntentStatus.AMBIGUOUS,
            periods=periods,
            detail=f"intent '{intent.value}' recognized but no period found",
            warnings=("request mentions no recognizable month",),
        )

    limit = None
    if intent in _CHANGE_INTENTS:
        if len(set(periods)) > 2:
            return ask(
                "request compares more than two months",
                "I can compare two months at a time. Which two should I compare?",
            )
    else:
        periods = _expand_range(normalized, periods)
        if len(periods) > MAX_RANGE_MONTHS:
            return ask(
                "request covers too many months",
                f"That covers {len(periods)} months, and I can cover up to "
                f"{MAX_RANGE_MONTHS} at once. Which months should I look at?",
            )
    if intent in _LISTING_INTENTS:
        limit, invalid_limit = _extract_limit(text)
        if invalid_limit is not None:
            return ask(
                "request asks for an invalid number of entries",
                f"I can't show {invalid_limit}: the number has to be a whole number, "
                "1 or more. How many would you like to see?",
            )

    return UnderstandResult(
        intent=intent,
        intent_status=IntentStatus.RECOGNIZED,
        subject=subject,
        categories=categories,
        limit=limit,
        explain=explain,
        periods=periods,
        detail=f"recognized intent '{intent.value}' with {len(periods)} period(s)",
    )
