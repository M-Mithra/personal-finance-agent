"""Payees the user has explained: their own accounts, or real spending.

A payment to the user's own second account looks exactly like spending in a
bank statement, and nothing in the file settles it. So the tool never guesses:
it asks about unusually large payments, and remembers the answer.

* A payee marked **own** makes every payment to it, and every receipt from it,
  a transfer: neither spending nor income.
* A payee marked **spending** is counted as before and not asked about again.

Answers are kept in one small file on this computer
(``~/.personal-finance-agent/payees.json``, readable only by the user; set
``PERSONAL_FINANCE_AGENT_HOME`` to move it). It holds payee names, no amounts.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from .models import Direction, Transaction

__all__ = ["OWN", "SPENDING", "PayeeFileError", "Question", "apply_answers", "forget", "load_answers",
           "payee_key", "payee_name", "questions", "remember"]

OWN = "own"
SPENDING = "spending"
LARGE_SHARE = Decimal("0.25")   # ask when one payment is at least this share of all spending
MIN_PAYMENTS = 10               # in a very short file, any payment is a large share


class PayeeFileError(ValueError):
    """The saved answers cannot be read."""


@dataclass(frozen=True, slots=True)
class Question:
    """Large payments to one payee that only the user can explain."""

    transaction_id: str         # of the latest of them
    date: str
    payee: str
    amount: Decimal             # all of them together
    currency: str
    share: Decimal              # of all spending in the file, same currency
    payments: int = 1

    def to_dict(self) -> dict[str, str]:
        return {"transaction_id": self.transaction_id, "date": self.date, "payee": self.payee,
                "amount": str(self.amount), "currency": self.currency, "payments": str(self.payments),
                "percent_of_spending": str((self.share * 100).quantize(Decimal("1")))}


def payee_name(transaction: Transaction) -> str:
    return transaction.merchant or transaction.description


def payee_key(name: str) -> str:
    """Same payee regardless of case, spacing and punctuation; nothing fuzzier."""
    return re.sub(r"[\W_]+", "", name.casefold())


def _file(name: str = "payees.json") -> Path:
    home = os.environ.get("PERSONAL_FINANCE_AGENT_HOME")
    return (Path(home).expanduser() if home else Path.home() / ".personal-finance-agent") / name


def load_answers() -> dict[str, dict[str, str]]:
    """Saved answers by payee key: ``{"name": ..., "kind": "own" | "spending"}``."""
    path = _file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        payees = data["payees"]
        if not all(entry["kind"] in {OWN, SPENDING} and isinstance(entry["name"], str)
                   for entry in payees.values()):
            raise ValueError("unknown entry")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PayeeFileError(f"the saved payee answers in {path} cannot be read; fix or delete that file") from exc
    return payees


def write_private(path: Path, data: dict[str, object]) -> None:
    """Replace a small JSON file that only the user can read."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
    temp.replace(path)


def _save(answers: dict[str, dict[str, str]]) -> None:
    write_private(_file(), {"version": 1, "payees": answers})


def remember(name: str, kind: str) -> None:
    key = payee_key(name)
    if not key or kind not in {OWN, SPENDING}:
        raise ValueError("a payee name and a kind of 'own' or 'spending' are needed")
    _save({**load_answers(), key: {"name": " ".join(name.split()), "kind": kind}})


def forget(name: str) -> bool:
    answers = load_answers()
    found = answers.pop(payee_key(name), None) is not None
    if found:
        _save(answers)
    return found


def apply_answers(transactions: Iterable[Transaction], answers: dict[str, dict[str, str]],
                  ) -> tuple[tuple[Transaction, ...], int]:
    """Transactions with own-account money marked as transfers, and how many changed."""
    own = {key for key, entry in answers.items() if entry["kind"] == OWN}
    result, changed = [], 0
    for t in transactions:
        if t.direction in {Direction.EXPENSE, Direction.INCOME} and payee_key(payee_name(t)) in own:
            t, changed = replace(t, direction=Direction.TRANSFER), changed + 1
        result.append(t)
    return tuple(result), changed


def questions(transactions: Sequence[Transaction], answers: dict[str, dict[str, str]]) -> tuple[Question, ...]:
    """Large payments to payees the user has not explained yet, one entry per payee, largest first."""
    found = []
    for currency in sorted({t.currency for t in transactions}):
        spent = [t for t in transactions if t.direction is Direction.EXPENSE and t.currency == currency]
        total = sum((t.amount for t in spent), Decimal("0"))
        if len(spent) < MIN_PAYMENTS or not total:
            continue
        by_payee: dict[str, list[Transaction]] = {}
        for t in spent:
            if t.amount >= LARGE_SHARE * total and payee_key(payee_name(t)) not in answers:
                by_payee.setdefault(payee_key(payee_name(t)), []).append(t)
        for group in by_payee.values():
            latest = max(group, key=lambda t: t.date)
            amount = sum((t.amount for t in group), Decimal("0"))
            found.append(Question(latest.transaction_id, latest.date.isoformat(), payee_name(latest), amount,
                                  currency, amount / total, len(group)))
    return tuple(sorted(found, key=lambda q: (-q.share, q.date)))
