"""Parse statement text lines into rows, balances, and printed totals.

Works on plain text lines (one per printed line, with page numbers), so it is
independent of how the text was extracted. Parsing is deliberately literal:
it records what is printed and leaves every interpretation (which way money
moved, which date order applies) to :mod:`.reconcile`, where it can be
checked against the statement's own balances.

Recognized layout, per line:

* **Transaction row:** starts with a date, ends with one to three amounts
  (amount, optional second amount column, optional running balance).
* **Balance line:** "Opening/Previous/Beginning balance", "Balance brought
  forward", "Closing/Ending/New balance", followed by an amount.
* **Printed total:** "Total debits/withdrawals/money out/charges" or
  "Total credits/deposits/money in/payments", followed by an amount.
* **Column header:** a line naming Date, a description column, and amount
  columns; used to tell a "money out" amount from a "money in" amount.
* **Continuation:** an amount-less line directly under a row extends its
  description.

* **Stacked summary:** a line of labels ("Opening Balance  Debits  Credits
  Closing Bal") with the matching values on the next line.

Amounts must have two decimal places (``1,234.56``, ``1,23,456.78``, ``-12.00``, ``12.00-``,
``(12.00)``, ``12.00 CR``). Comma-decimal formats (``1.234,56``) are not
supported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal

__all__ = [
    "BalanceMark",
    "DateToken",
    "Line",
    "Money",
    "ParsedStatement",
    "PrintedTotal",
    "RawRow",
    "StatementError",
    "parse_lines",
]

MONTHS = {name[:3]: number for number, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"), 1)}


class StatementError(ValueError):
    """The statement cannot be read reliably; the message says why."""


@dataclass(frozen=True, slots=True)
class Line:
    page: int
    number: int  # 1-based line number within the page
    text: str


@dataclass(frozen=True, slots=True)
class Money:
    """A printed amount: magnitude plus any sign marker it carried."""

    value: Decimal              # absolute value
    marker: str | None          # "minus" (-, trailing -, parentheses), "cr", "dr", or None
    start: int                  # character span in the line (for column matching)
    end: int


@dataclass(frozen=True, slots=True)
class DateToken:
    """A printed date before the day/month order and year are settled."""

    kind: str                   # "iso", "numeric", "text_dmy", "text_mdy", "text_dm", "text_md"
    a: int                      # numeric: first number; text: day
    b: int                      # numeric: second number; text: month
    year: int | None
    text: str


@dataclass(slots=True)
class RawRow:
    page: int
    line: int
    date: DateToken
    description: str
    amounts: list[Money]        # amount column(s), balance excluded
    balance: Money | None
    columns: dict[str, int] = field(default_factory=dict)  # header above this row


@dataclass(frozen=True, slots=True)
class BalanceMark:
    kind: str                   # "opening", "checkpoint" (brought forward), "closing"
    money: Money
    page: int
    line: int
    applies: str | None = None  # "start"/"end" when printed in a summary away from its place


@dataclass(frozen=True, slots=True)
class PrintedTotal:
    kind: str                   # "out" or "in"
    money: Money
    page: int
    line: int


@dataclass(slots=True)
class ParsedStatement:
    rows: list[RawRow] = field(default_factory=list)
    balances: list[BalanceMark] = field(default_factory=list)
    totals: list[PrintedTotal] = field(default_factory=list)
    currency: str | None = None
    account_type: str = "bank"  # "bank" or "card"
    year_hint: int | None = None
    columns: dict[str, int] = field(default_factory=dict)  # "out"/"in"/"balance" -> right edge
    has_balance_column: bool = False


# --- amounts -----------------------------------------------------------------

_MONEY_TOKEN = re.compile(
    r"(?P<lead>[-(])?(?P<sym>[$€£₹])?(?P<lead2>-)?"
    r"(?P<num>\d{1,3}(?:,\d{3})+\.\d{2}|\d{1,2}(?:,\d{2})+,\d{3}\.\d{2}|\d+\.\d{2})"
    r"(?P<trail>-|\)|(?:CR|DR)\.?)?",
    re.IGNORECASE,
)
_CRDR = {"cr", "dr"}


def _money_from_token(text: str, start: int, end: int) -> Money | None:
    match = _MONEY_TOKEN.fullmatch(text)
    if not match:
        return None
    lead = match.group("lead") or match.group("lead2")
    trail = (match.group("trail") or "").lower().rstrip(".")  # some banks print "CR."
    if lead == "(" and trail != ")" or trail == ")" and lead != "(":
        return None  # unbalanced parenthesis: not an amount
    marker = None
    if lead or trail in {"-", ")"}:
        marker = "minus"
    elif trail in _CRDR:
        marker = trail
    return Money(Decimal(match.group("num").replace(",", "")), marker, start, end)


def trailing_amounts(text: str, *, zero_cells: bool = False) -> tuple[list[Money], int]:
    """Amount tokens at the end of ``text`` and where the first one starts.

    Walks whitespace-separated tokens from the right; a standalone CR/DR
    token is attached to the amount before it. With ``zero_cells``, a bare
    "0" beside an amount is an empty column, as some banks print it.
    """
    tokens = [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    found: list[Money] = []
    pending_marker: tuple[str, int] | None = None
    first_start = len(text)
    index = len(tokens) - 1
    while index >= 0:
        token, start, end = tokens[index]
        word = token.lower().removesuffix(".")
        if word in _CRDR and pending_marker is None:
            pending_marker = (word, end)
            index -= 1
            continue
        money = _money_from_token(token, start, end)
        if money is None and zero_cells and token == "0" and found:
            money = Money(Decimal("0"), None, start, end)
        if money is None:
            break
        if pending_marker is not None:
            if money.marker is not None:
                break
            money = Money(money.value, pending_marker[0], start, pending_marker[1])
            pending_marker = None
        found.append(money)
        first_start = start
        index -= 1
    if pending_marker is not None and not found:
        return [], len(text)
    found.reverse()
    return found, first_start


# --- dates -------------------------------------------------------------------

_MONTH_WORD = r"(?P<mon>[A-Za-z]{3,9})\.?"
_DATE_PATTERNS = (
    ("iso", re.compile(r"(?P<y>\d{4})-(?P<a>\d{1,2})-(?P<b>\d{1,2})\b")),
    ("numeric", re.compile(r"(?P<a>\d{1,2})[/.-](?P<b>\d{1,2})[/.-](?P<y>\d{4}|\d{2})\b")),
    ("text_dmy", re.compile(r"(?P<d>\d{1,2})[ -]" + _MONTH_WORD + r",?[ -](?P<y>\d{4})\b")),
    ("text_mdy", re.compile(_MONTH_WORD + r" (?P<d>\d{1,2}),? (?P<y>\d{4})\b")),
    ("text_dm", re.compile(r"(?P<d>\d{1,2})[ -]" + _MONTH_WORD + r"(?=\s|$)")),
    ("text_md", re.compile(_MONTH_WORD + r" (?P<d>\d{1,2})\b")),
)


def leading_date(text: str) -> tuple[DateToken, int] | None:
    """A date at the start of ``text`` and the offset just after it."""
    for kind, pattern in _DATE_PATTERNS:
        match = pattern.match(text)
        if not match:
            continue
        groups = match.groupdict()
        year = groups.get("y")
        year_value = None if year is None else (int(year) + 2000 if len(year) == 2 else int(year))
        if kind == "iso":  # YYYY-MM-DD: groups a=month, b=day; store day first
            token = DateToken(kind, int(groups["b"]), int(groups["a"]), year_value, match.group())
        elif kind == "numeric":
            token = DateToken(kind, int(groups["a"]), int(groups["b"]), year_value, match.group())
        else:
            month = MONTHS.get(groups["mon"][:3].lower())
            if month is None:
                continue
            token = DateToken(kind, int(groups["d"]), month, year_value, match.group())
        return token, match.end()
    return None


# --- line classification -----------------------------------------------------

_OPENING = re.compile(
    r"\b(opening|beginning|previous|starting|start)\s+balance\b|\bbalance\s+(brought\s+forward|b/f|forward)\b|\bbrought\s+forward\b",
    re.IGNORECASE,
)
# "Carried forward" at a page bottom is a running subtotal, not the closing.
_CARRIED = re.compile(r"\bcarried\s+forward\b|\bc/f\b", re.IGNORECASE)
_CLOSING = re.compile(r"\b(closing|ending|new|final)\s+balance\b", re.IGNORECASE)
_TOTAL_OUT = re.compile(
    r"\btotal\s+(debits?|withdrawals?|money\s+out|paid\s+out|payments\s+out|charges|purchases|spending)\b",
    re.IGNORECASE,
)
_TOTAL_IN = re.compile(
    r"\btotal\s+(credits?|deposits?|money\s+in|paid\s+in|payments\s+and\s+credits|receipts)\b",
    re.IGNORECASE,
)
# "Withdrawal Amt." / "Deposit (INR)": the suffix is part of the label, so its
# right edge lines up with the amounts below.
_UNIT = r"(?:\s?\(?(?:amt|amount|inr|rs|usd|gbp|eur)\b\.?\)?)*"
_OUT_HEADER = re.compile(r"\b(debits?|withdrawals?|money\s+out|paid\s+out|charges?|out)\b" + _UNIT, re.IGNORECASE)
_IN_HEADER = re.compile(r"\b(credits?|deposits?|money\s+in|paid\s+in|payments?|in)\b" + _UNIT, re.IGNORECASE)
_BALANCE_HEADER = re.compile(r"\bbalance\b", re.IGNORECASE)
_CARD_HINTS = re.compile(
    r"\b(credit\s+card|card\s+statement|minimum\s+payment|credit\s+limit|payment\s+due)\b",
    re.IGNORECASE,
)
# "Never share your debit/credit card PIN" is a warning on any statement.
_ANY_CARD = re.compile(r"\b(debit|atm)( card)?\s*(/|,|or|and|&)\s*credit\s+cards?\b", re.IGNORECASE)
_CURRENCY_LINE = re.compile(r"\bcurrency\b\W*(?P<code>[A-Z]{3})\b", re.IGNORECASE)
_CURRENCY_CELL = re.compile(r"(?<!\S)(INR|USD|GBP|EUR|AUD|CAD|SGD|AED)(?!\S)")
_BALANCE_ON = re.compile(r"\b(opening|closing)\s+balance\s+(as\s+)?on\b", re.IGNORECASE)
_PAGE_FOOTER = re.compile(r"^\s*(page\s+\d+(\s+of\s+\d+)?|(statement|account)\s+summary\W*"
                          r"|\d{4}[x*]{4,}\d{4})\s*$", re.IGNORECASE)  # the last one heads a card's rows
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
# Only Indian banks have an IFSC. "Rs" alone is no proof: several countries use it.
_IFSC = re.compile(r"\bIFSC\b[^A-Z0-9]*(code\W*)?[A-Z]{4}0[A-Z0-9]{6}\b", re.IGNORECASE)
_SYMBOL_CURRENCY = {"€": "EUR", "£": "GBP", "₹": "INR"}


def _is_header(text: str) -> bool:
    lowered = text.lower()
    return ("date" in lowered and ("description" in lowered or "details" in lowered
                                   or "transaction" in lowered or "particulars" in lowered
                                   or "narration" in lowered or "remarks" in lowered)
            and (_BALANCE_HEADER.search(text) or _OUT_HEADER.search(text) or "amount" in lowered))


def _header_columns(text: str) -> dict[str, int]:
    """Right edges of the money-out / money-in / balance column labels."""
    columns: dict[str, int] = {}
    for key, pattern in (("out", _OUT_HEADER), ("in", _IN_HEADER), ("balance", _BALANCE_HEADER)):
        matches = list(pattern.finditer(text))
        if matches:
            columns[key] = matches[-1].end()
    return columns


_AMOUNT_DUE = re.compile(r"total amount due", re.IGNORECASE)
_SUMMARY_LABELS = (
    ("opening", re.compile(r"(opening|beginning|previous|starting) bal(ance)?\.?", re.IGNORECASE)),
    ("closing", re.compile(r"(closing|ending|new) bal(ance)?\.?", re.IGNORECASE)),
    ("closing", _AMOUNT_DUE),
    ("out", re.compile(r"(total )?(debits?|withdrawals?)( amt\.?| amount)?"
                       r"|purchases ?/ ?charges|cash advances?", re.IGNORECASE)),
    ("in", re.compile(r"(total )?(credits?|deposits?)( amt\.?| amount)?|payments ?/ ?credits", re.IGNORECASE)),
)


def _stacked_summary(labels: str, values: str) -> list[tuple[str, Money]]:
    """Pairs from a label line and the value line under it, or nothing.

    Only when it is unmistakable: an opening or closing balance label, one
    value per label, and every value an amount or a plain count.
    """
    names = [" ".join(cell.split()) for cell in re.split(r"\s{2,}", labels.strip())]
    kinds = [next((kind for kind, pattern in _SUMMARY_LABELS if pattern.fullmatch(name)), None)
             for name in names]
    tokens = [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", values)]
    if (len(names) < 2 and not _AMOUNT_DUE.fullmatch(names[0])) or len(tokens) != len(names) or not {"opening", "closing"} & set(kinds):
        return []
    pairs: list[tuple[str, Money]] = []
    for kind, (token, start, end) in zip(kinds, tokens):
        money = _money_from_token(token, start, end)
        if money is None and (kind is not None or not token.isdigit()):
            return []
        if kind is not None and money is not None:
            pairs.append((kind, money))
    return pairs


# How a bank narration starts when it names the payment rail.
_RAIL_START = re.compile(r"(upi|neft|imps|rtgs|pos|ach|nach|ecs|atm|bil|atw|nwd)\b[-/ ]", re.IGNORECASE)
_VALUE_DATE = re.compile(r"\s\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\s*$")


def _starts_next_row(row: RawRow, text: str, following: str | None) -> bool:
    """Whether an amount-less line under ``row`` opens the *next* row instead.

    Some statements centre the date and amounts on a tall narration, so its
    first line is printed above them. That is only assumed when ``row``
    already has its own rail prefix, this line has one too, and the dated
    line below lacks one.
    """
    if following is None or not _RAIL_START.match(text) or not _RAIL_START.match(row.description):
        return False
    below = following.strip()
    dated = leading_date(below)
    return bool(dated and trailing_amounts(below)[0]
                and not _RAIL_START.match(below[dated[1]:].lstrip()))


def parse_lines(lines: list[Line]) -> ParsedStatement:
    """Classify every line; see the module docstring for the rules."""
    statement = ParsedStatement()
    last_row: RawRow | None = None
    last_row_position: tuple[int, int] | None = None
    seen_opening = False
    has_value_date = has_points = has_ifsc = False
    currency_cells: set[str] = set()  # codes printed on their own, e.g. in an account table
    pending_description = ""    # first narration line printed above its row
    skip: int | None = None     # index of a summary value line already read

    for index, line in enumerate(lines):
        if index == skip:
            continue
        following = lines[index + 1] if index + 1 < len(lines) else None
        if following is not None and following.page != line.page:
            following = None
        text = line.text.rstrip()
        stripped = text.strip()
        if not stripped or _PAGE_FOOTER.match(stripped):
            continue

        if statement.year_hint is None and not statement.rows:
            years = [int(m.group()) for m in _YEAR.finditer(stripped)]
            if years:
                statement.year_hint = min(years)
        # A payment row may name a card ("Credit card bill payment") on any bank
        # statement, so only the text around the rows says what the account is.
        type_so_far = statement.account_type
        if _CARD_HINTS.search(_ANY_CARD.sub("", stripped)):
            statement.account_type = "card"
        currency = _CURRENCY_LINE.search(stripped)
        if currency and statement.currency is None:
            statement.currency = currency.group("code").upper()
        currency_cells.update(_CURRENCY_CELL.findall(text))
        has_ifsc = has_ifsc or (not statement.rows and bool(_IFSC.search(text)))  # the account's own, not a payee's

        summary = _stacked_summary(text, following.text) if following else []
        if len(summary) == 1 and statement.rows:
            summary = []  # "Total Amount Due" in the small print's worked examples
        if summary:
            for flow in ("out", "in"):  # "Purchases" and "Cash advances" are both money out
                parts = [money for kind, money in summary if kind == flow]
                if parts:
                    total = replace(parts[0], value=sum((m.value for m in parts), Decimal("0")))
                    statement.totals.append(PrintedTotal(flow, total, following.page, following.number))
            for kind, money in summary:
                if kind in {"out", "in"}:
                    continue
                statement.balances.append(BalanceMark(kind, money, following.page, following.number,
                                                      "start" if kind == "opening" else "end"))
                seen_opening = seen_opening or kind == "opening"
            last_row, skip = None, index + 1
            continue

        if _is_header(text):
            statement.columns = _header_columns(text) or statement.columns
            has_points = bool(re.search(r"\b(reward|points)\b", text, re.IGNORECASE))
            has_value_date = bool(re.search(r"\bvalue\s+(date|dt)\b", text, re.IGNORECASE))
            last_row = None
            continue

        amounts, money_start = trailing_amounts(text, zero_cells={"out", "in"} <= set(statement.columns))
        label = text[:money_start]
        balance_on = _BALANCE_ON.search(text) if not amounts else None
        if balance_on:  # other text can be printed over the end of this line
            inside = [_money_from_token(m.group(), m.start(), m.end())
                      for m in re.finditer(r"\S+", text) if m.start() >= balance_on.end()]
            inside = [money for money in inside if money is not None]
            if len(inside) == 1:
                amounts, label = inside, text[:inside[0].start]

        # Balance lines may start with a date; the label decides, not the date.
        balance_kind = None
        if amounts and _CLOSING.search(label):
            balance_kind = "closing"
        elif amounts and _CARRIED.search(label):
            balance_kind = "checkpoint"
        elif amounts and _OPENING.search(label):
            balance_kind = "checkpoint" if seen_opening else "opening"
            seen_opening = True
        if balance_kind is not None:
            statement.balances.append(BalanceMark(balance_kind, amounts[-1], line.page, line.number))
            last_row = None
            continue
        if amounts and _TOTAL_OUT.search(label):
            statement.totals.append(PrintedTotal("out", amounts[-1], line.page, line.number))
            last_row = None
            continue
        if amounts and _TOTAL_IN.search(label):
            statement.totals.append(PrintedTotal("in", amounts[-1], line.page, line.number))
            last_row = None
            continue

        offset = len(text) - len(text.lstrip())
        dated = leading_date(text[offset:])
        if dated and amounts:
            token, date_end = dated
            rest = text[offset + date_end:money_start]
            second = leading_date(rest.lstrip())  # optional posting date column
            if second:
                rest = rest.lstrip()[second[1]:]
            if has_value_date:
                rest = _VALUE_DATE.sub("", rest)
            rest = re.sub(r"\s+-\s*$", "", rest) if re.search(r"\s{2,}-\s*$", rest) else rest  # empty cell
            if has_points:  # "SerNo." before the details, reward points after them
                rest = re.sub(r"^\s*\d{9,}\s+|\s+-?\d{1,6}\s*$", "", rest)
            description = " ".join(f"{pending_description} {rest}".split())
            pending_description = ""
            row = RawRow(line.page, line.number, token, description, amounts, None, statement.columns)
            statement.rows.append(row)
            statement.account_type = type_so_far
            if statement.currency is None:
                symbol = next((s for s in _SYMBOL_CURRENCY if s in text), None)
                if symbol:
                    statement.currency = _SYMBOL_CURRENCY[symbol]
            last_row, last_row_position = row, (line.page, line.number)
            continue

        if (last_row is not None and not amounts and dated is None
                and last_row_position == (line.page, line.number - 1)
                and len(stripped) <= 80):
            statement.account_type = type_so_far
            if _starts_next_row(last_row, stripped, following.text if following else None):
                pending_description = stripped
                last_row = None
                continue
            last_row.description = f"{last_row.description} {' '.join(stripped.split())}".strip()
            last_row_position = (line.page, line.number)
            continue
        # The first row of a page can also have its narration start above it.
        if (last_row is None and statement.rows and not amounts and dated is None and following
                and _RAIL_START.match(stripped) and _starts_next_row(
                    RawRow(0, 0, statement.rows[-1].date, stripped, [], None), stripped, following.text)):
            pending_description = stripped
            statement.account_type = type_so_far
        last_row = None

    if statement.currency is None and len(currency_cells) == 1:
        statement.currency = currency_cells.pop()
    if statement.currency is None and not currency_cells and has_ifsc:
        statement.currency = "INR"
    _place_summary_balances(statement)
    _split_balance_column(statement)
    return statement


def _place_summary_balances(statement: ParsedStatement) -> None:
    """Mark balances printed in a summary, away from where they apply.

    A closing balance above the first row is still the balance after the last
    one, and an opening balance below the last row is the balance before the
    first. They are checked there; the values themselves are never relaxed.
    """
    if not statement.rows:
        return
    first = (statement.rows[0].page, statement.rows[0].line)
    last = (statement.rows[-1].page, statement.rows[-1].line)
    # With both balances in the summary box, a "balance" on a later page that
    # has no transactions is small print (a worked example), not this account.
    boxed = {mark.kind for mark in statement.balances if mark.applies}
    if {"opening", "closing"} <= boxed:
        statement.balances = [m for m in statement.balances if m.applies or m.page <= last[0]]
    for index, mark in enumerate(statement.balances):
        place = (mark.page, mark.line)
        if mark.kind == "closing" and place < first:
            statement.balances[index] = replace(mark, applies="end")
        elif mark.kind == "opening" and place > last:
            statement.balances[index] = replace(mark, applies="start")


def _split_balance_column(statement: ParsedStatement) -> None:
    """Decide whether the last amount on rows is a running balance.

    Yes when the header has a Balance column, or when most rows carry two or
    more amounts. Rows with a single amount then have no printed balance
    (common when a bank prints one balance per day).
    """
    rows = statement.rows
    if not rows:
        return
    multi = sum(1 for row in rows if len(row.amounts) >= 2)
    statement.has_balance_column = "balance" in statement.columns or multi >= max(1, len(rows) // 2)
    if not statement.has_balance_column:
        return
    for row in rows:
        columns = row.columns or statement.columns
        balance_edge = columns.get("balance")
        if len(row.amounts) >= 2:
            row.balance = row.amounts.pop()
        elif balance_edge is not None and len(row.amounts) == 1:
            # A lone amount that sits under the Balance label is a balance-only
            # line (e.g. a daily balance); otherwise it is the amount.
            money = row.amounts[0]
            others = [edge for key, edge in columns.items() if key != "balance"]
            if others and abs(money.end - balance_edge) < min(abs(money.end - e) for e in others):
                row.balance = row.amounts.pop()
