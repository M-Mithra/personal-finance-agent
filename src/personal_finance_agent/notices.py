"""What is worth telling the user before they ask.

A few observations about the loaded file, from fixed rules: possible double
charges, price rises, payments far above what a payee usually gets, months
that cost more than came in, a clear rise or fall in spending, bank charges
and the monthly total of regular payments. Each names its payments, so the
user can check it. These are things to look at, never accusations or advice,
and nothing is said when nothing stands out.
"""

from __future__ import annotations

import datetime as _dt
import re
import statistics
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from .checkup import Checkup, build_checkup, verify_checkup
from .left_out import _day
from .models import Direction, Transaction
from .own_accounts import payee_key, payee_name

__all__ = ["find_notices"]

SHOWN = 5
UNUSUAL_TIMES = 3               # times the payee's usual amount
UNUSUAL_SHARE = Decimal("0.03")  # and at least this share of that month's spending
CHANGE = Decimal("0.20")        # month to month
OVERSPENT = Decimal("0.02")     # of the month's income
_BANK_CHARGE_RE = re.compile(
    r"\b(?:bank charges?|(?:sms|service|annual|late(?: payment)?|overdraft|atm|minimum balance|min bal|maintenance|"
    r"non[- ]maintenance|foreign transaction|cash advance|finance|overlimit|processing) (?:fees?|charges?|chgs?|chrgs?))\b", re.I)


def _name(month: str) -> str:
    return f"{_dt.date.fromisoformat(month + '-01'):%B %Y}"


def _date(day: _dt.date) -> str:
    return f"{day.day} {day:%B %Y}"


def _notice(kind: str, title: str, detail: str, question: str | None = None) -> dict[str, str | None]:
    return {"kind": kind, "title": title, "detail": detail, "question": question}


def find_notices(transactions: Sequence[Transaction]) -> list[dict[str, str | None]]:
    """At most five notices, the most useful first."""
    checkup = build_checkup(transactions)
    if not checkup.months or verify_checkup(checkup, transactions):
        return []
    rows = [t for t in transactions if t.currency.upper() == checkup.currency]
    spent = [t for t in rows if t.direction is Direction.EXPENSE]

    def money(amount: Decimal) -> str:
        return f"{checkup.currency} {amount:.2f}"

    found = [*_double(checkup, money), *_prices(checkup, money), *_unusual(spent, money),
             *_overspent(checkup, money), *_change(checkup, spent, money), *_charges(spent, money),
             *_regular(checkup, money)]
    return found[:SHOWN]


def _double(checkup: Checkup, money) -> list:
    newest = sorted(checkup.double_charges, key=lambda c: c.dates, reverse=True)[:2]
    return [_notice("double_charge", f"Possible double charge at {c.payee}",
                    f"{money(c.amount)} was paid {'twice' if len(c.dates) == 2 else f'{len(c.dates)} times'} "
                    + (f"on {_date(c.dates[0])}" if len(set(c.dates)) == 1
                       else f"between {_date(c.dates[0])} and {_date(c.dates[-1])}")
                    + ". Worth checking.", "Was I charged twice for anything?") for c in newest]


def _prices(checkup: Checkup, money) -> list:
    rises = sorted((p for p in checkup.price_changes if p.yearly_change > 0), key=lambda p: -p.yearly_change)[:2]
    return [_notice("price_rise", f"{p.payee} went up",
                    f"From {money(p.previous_amount)} to {money(p.amount)} a month. That is {money(p.yearly_change)} "
                    "more a year.", "Have my regular payments gone up?") for p in rises]


def _unusual(spent: Sequence[Transaction], money) -> list:
    by_payee: dict[str, list[Transaction]] = defaultdict(list)
    by_month: dict[str, Decimal] = defaultdict(Decimal)
    for t in spent:
        by_payee[payee_key(payee_name(t))].append(t)
        by_month[f"{t.date:%Y-%m}"] += t.amount
    found = []
    for group in by_payee.values():
        if len(group) < 4:
            continue
        top = max(group, key=lambda t: (t.amount, t.date))
        usual = statistics.median([t.amount for t in group if t is not top])
        if top.amount >= UNUSUAL_TIMES * usual and top.amount >= UNUSUAL_SHARE * by_month[f"{top.date:%Y-%m}"]:
            found.append((top, usual))
    found.sort(key=lambda pair: (pair[0].date, pair[0].amount), reverse=True)
    return [_notice("unusual", f"A bigger payment than usual to {payee_name(t)}",
                    f"{money(t.amount)} on {_day(t)}. The usual amount is about {money(usual)}.",
                    f"What were my biggest expenses in {t.date:%B %Y}?") for t, usual in found[:2]]


def _overspent(checkup: Checkup, money) -> list:
    over = [f for f in checkup.months if not f.partial and f.income > 0 and f.spending > 0 and -f.net >= OVERSPENT * f.income]
    return [_notice("overspent", f"More went out than came in during {_name(f.month)}",
                    f"The difference was {money(-f.net)}.", f"What was my cash flow in {_name(f.month)}?") for f in over[-1:]]


def _change(checkup: Checkup, spent: Sequence[Transaction], money) -> list:
    whole = [f for f in checkup.months if not f.partial]
    if len(whole) < 2:
        return []
    before, after = whole[-2:]
    index = [int(f.month[:4]) * 12 + int(f.month[5:]) for f in (before, after)]
    if index[1] - index[0] != 1 or not before.spending or not after.spending:
        return []
    difference = after.spending - before.spending
    if abs(difference) < CHANGE * before.spending:
        return []
    by_payee: dict[str, Decimal] = defaultdict(Decimal)
    names: dict[str, str] = {}
    for t in spent:
        month, key = f"{t.date:%Y-%m}", payee_key(payee_name(t))
        if month in {before.month, after.month}:
            by_payee[key] += t.amount if month == after.month else -t.amount
            names[key] = payee_name(t)
    rose = difference > 0
    key = (max if rose else min)(sorted(by_payee), key=lambda k: by_payee[k])
    percent = (abs(difference) / before.spending * 100).quantize(Decimal("1"))
    return [_notice("change", f"Spending {'rose' if rose else 'fell'} {percent}% in {_name(after.month)}",
                    f"{money(abs(difference))} {'more' if rose else 'less'} than {_name(before.month)}. {names[key]} changed the "
                    f"most: {money(abs(by_payee[key]))} {'more' if rose else 'less'}.",
                    f"Why did my {_name(after.month)} spending change?")]


def _charges(spent: Sequence[Transaction], money) -> list:
    charges = [t for t in spent if _BANK_CHARGE_RE.search(t.description)]
    if not charges:
        return []
    total = sum((t.amount for t in charges), Decimal("0"))
    latest = max(charges, key=lambda t: t.date)
    count = "1 payment" if len(charges) == 1 else f"{len(charges)} payments"
    return [_notice("bank_charges", "You paid bank fees", f"{money(total)} in {count}, the latest on {_day(latest)}.")]


def _regular(checkup: Checkup, money) -> list:
    if len(checkup.active) < 2:
        return []
    detail = f"Together they cost {money(checkup.monthly_commitment)} a month."
    unsure = sum(not p.confirmed for p in checkup.active)
    if unsure:
        detail += f" {'All' if unsure == len(checkup.active) else unsure} of them were seen only twice so far."
    return [_notice("regular", f"{len(checkup.active)} payments look monthly", detail, "What are my regular payments?")]
