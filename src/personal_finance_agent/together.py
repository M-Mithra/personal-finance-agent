"""Several files as one set of records: months, and bank and card accounts.

* A payment printed in two files of the same account is counted once. Files
  are taken as the same account only if nearly everything agrees in the days
  both cover; otherwise nothing is dropped and the likeness is mentioned.
* A card statement's own "payment received" settles what the matching bank
  payment was: a card bill, not spending.
* Equal amounts leaving one account and reaching another may be the same
  money. That is asked, never assumed.
"""

from __future__ import annotations

import datetime as _dt
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from .cli import DataReport, with_answers
from .models import Direction, Transaction
from .own_accounts import PayeeFileError, _file, payee_name, write_private

__all__ = ["Combined", "LoadedFile", "Move", "combine", "load_moves", "load_together", "save_move"]

SAME_ACCOUNT = Decimal("0.9")   # share of payments that agree in the days both files cover
MOVE_DAYS = 3
CARD_DAYS = 5


@dataclass(frozen=True, slots=True)
class LoadedFile:
    key: int                    # stable while loaded, so ids survive another file being removed
    name: str
    report: DataReport

    @property
    def account_type(self) -> str | None:
        return self.report.statement["account_type"] if self.report.statement else None


@dataclass(frozen=True, slots=True)
class Move:
    """Money that left one file's account and may have reached another's."""

    out: Transaction
    into: Transaction
    out_file: str
    in_file: str
    same: bool | None           # the user's answer, if given

    @property
    def id(self) -> str:
        return f"{self.out.transaction_id}|{self.into.transaction_id}"

    @property
    def lasting_id(self) -> str:
        """The same in any order of files, so an answer can be saved."""
        return f"{self.out.date}_{self.into.date}_{self.out.currency}_{self.out.amount:.2f}"

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "amount": f"{self.out.amount:.2f}", "currency": self.out.currency,
                "out_date": self.out.date.isoformat(), "in_date": self.into.date.isoformat(),
                "to": payee_name(self.out), "from": payee_name(self.into),
                "out_file": self.out_file, "in_file": self.in_file, "same": self.same}


@dataclass(frozen=True, slots=True)
class Combined:
    report: DataReport
    moves: tuple[Move, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)


def _print(t: Transaction) -> tuple:
    return t.date, t.amount, t.currency


def _repeated(first: Sequence[Transaction], second: Sequence[Transaction]) -> tuple[Counter, bool]:
    """Payments of ``second`` already in ``first``, and whether both are the same account."""
    if not first or not second:
        return Counter(), False
    start = max(min(t.date for t in first), min(t.date for t in second))
    end = min(max(t.date for t in first), max(t.date for t in second))
    a = Counter(_print(t) for t in first if start <= t.date <= end)
    b = Counter(_print(t) for t in second if start <= t.date <= end)
    both, either = a & b, a | b
    if not both:
        return both, False
    if both.total() < 3:  # too few to tell by amounts alone: the wording has to agree too
        def words(rows):
            return Counter((*_print(t), t.normalized_description) for t in rows if start <= t.date <= end)
        same = words(first) == words(second)
    else:
        same = both.total() >= SAME_ACCOUNT * either.total()
    return both, same


def _pairs(outs: Sequence[tuple[int, Transaction]], ins: Sequence[tuple[int, Transaction]], days: int):
    """Equal amounts in different files, close in time, where only one match is possible either way."""
    def fits(a, b) -> bool:
        return (a[0] != b[0] and a[1].amount == b[1].amount and a[1].currency == b[1].currency
                and abs((a[1].date - b[1].date).days) <= days)

    for out in outs:
        found = [i for i in ins if fits(out, i)]
        if len(found) == 1 and sum(fits(o, found[0]) for o in outs) == 1:
            yield out, found[0]


def combine(files: Sequence[LoadedFile], answers: Mapping[str, bool]) -> Combined:
    """All files as one report. ``answers`` holds the user's replies about moves, by move id."""
    if len(files) == 1:
        return Combined(with_answers(files[0].report))  # answers may be newer than the file
    notes: list[str] = []
    kept: list[tuple[LoadedFile, list[Transaction]]] = []
    for file in files:
        rows = list(file.report.as_loaded if file.report.as_loaded is not None else file.report.transactions)
        for earlier, _ in kept:
            before = earlier.report.as_loaded if earlier.report.as_loaded is not None else earlier.report.transactions
            if {earlier.account_type, file.account_type} == {"bank", "card"}:
                continue
            repeated, same = _repeated(before, rows)
            if same:
                fresh, left = [], repeated.copy()
                for t in rows:
                    if left[_print(t)] > 0:
                        left[_print(t)] -= 1
                    else:
                        fresh.append(t)
                dropped = len(rows) - len(fresh)
                rows = fresh
                if dropped:
                    notes.append(f"{dropped} payment{'s are' if dropped > 1 else ' is'} in both {earlier.name} and "
                                 f"{file.name}, so {'they are' if dropped > 1 else 'it is'} counted once.")
            elif repeated.total() >= 3:
                notes.append(f"{repeated.total()} payments have the same date and amount in {earlier.name} and {file.name}. "
                             "The files don't look like the same account, so both are counted.")
        kept.append((file, [replace(t, transaction_id=f"f{file.key}-{t.transaction_id}") for t in rows]))

    names = {file.key: file.name for file, _ in kept}
    cards = {file.key for file, _ in kept if file.account_type == "card"}
    everything = [(file.key, t) for file, rows in kept for t in rows]
    moved: set[str] = set()     # left one account for another: a transfer
    arrived: set[str] = set()   # the other end of the same money: left out, or it would show twice

    # A bank payment that the card's own statement shows as received.
    received = [(k, t) for k, t in everything if k in cards and t.direction is Direction.TRANSFER]
    paid = [(k, t) for k, t in everything if k not in cards and t.direction is Direction.EXPENSE]
    bills = list(_pairs(paid, received, CARD_DAYS))
    for (_, out), (_, into) in bills:
        moved.add(out.transaction_id)
        arrived.add(into.transaction_id)
    if bills:
        notes.append(f"{len(bills)} card bill payment{'s were' if len(bills) > 1 else ' was'} matched to the card statement "
                     "and not counted as spending.")

    outs = [(k, t) for k, t in paid if t.transaction_id not in moved]
    ins = [(k, t) for k, t in everything if k not in cards and t.direction is Direction.INCOME]
    moves = []
    for (out_key, out), (in_key, into) in _pairs(outs, ins, MOVE_DAYS):
        move = Move(out, into, names[out_key], names[in_key], None)
        move = replace(move, same=answers.get(move.id))
        moves.append(move)
        if move.same:
            moved.add(out.transaction_id)
            arrived.add(into.transaction_id)

    kinds = {file.account_type for file, _ in kept}
    if {"bank", "card"} <= kinds:
        covered = {kind: {f"{t.date:%Y-%m}" for file, rows in kept if file.account_type == kind for t in rows}
                   for kind in ("bank", "card")}
        for kind, other in (("bank", "card"), ("card", "bank")):
            only = sorted(covered[kind] - covered[other])
            if only:
                months = ", ".join(f"{_dt.date.fromisoformat(f'{month}-01'):%B %Y}" for month in only)
                notes.append(f"Only {kind} payments are loaded for {months}, so "
                             f"{'that month is' if len(only) == 1 else 'those months are'} not complete.")

    parts = [[replace(t, direction=Direction.TRANSFER) if t.transaction_id in moved else t
              for t in rows if t.transaction_id not in arrived] for _, rows in kept]
    rows = tuple(t for part in parts for t in part)
    report = with_answers(DataReport(
        path=files[-1].report.path, is_sample=False, transactions=rows,
        rejected=tuple(r for file in files for r in file.report.rejected), batches=tuple(map(len, parts))))
    return Combined(report, tuple(sorted(moves, key=lambda m: -m.out.amount)), tuple(notes))


def load_moves() -> dict[str, bool]:
    """Saved answers to "is this the same money?", by lasting id (command line only)."""
    path = _file("moves.json")
    try:
        moves = json.loads(path.read_text(encoding="utf-8"))["moves"]
        if not all(isinstance(v, bool) for v in moves.values()):
            raise ValueError("unknown entry")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise PayeeFileError(f"the saved answers in {path} cannot be read; fix or delete that file") from exc
    return moves


def save_move(move: str, same: bool | None) -> None:
    """Remember an answer; ``None`` deletes it."""
    moves = {k: v for k, v in load_moves().items() if k != move}
    if same is not None:
        moves[move] = same
    write_private(_file("moves.json"), {"version": 1, "moves": moves})


def load_together(reports: Sequence[DataReport], saved: Mapping[str, bool]) -> DataReport:
    """Several files as one report, with saved answers about moves applied."""
    files = [LoadedFile(n, report.path.name, report) for n, report in enumerate(reports, 1)]
    first = combine(files, {})
    answers = {m.id: saved[m.lasting_id] for m in first.moves if m.lasting_id in saved}
    result = combine(files, answers) if answers else first
    return replace(result.report, file_notes=result.notes, moves=tuple({**m.to_dict(), "id": m.lasting_id} for m in result.moves))
