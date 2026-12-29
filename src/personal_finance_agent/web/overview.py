"""Month overview for the web UI, built from the same verified tools as the agent.

Every figure on the dashboard comes from a deterministic tool and carries the
trust label of its independent re-verification, exactly like agent answers.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from decimal import Decimal

from ..coach import build_story
from ..models import Direction, Period, Transaction
from ..money_in import payers
from ..notices import find_notices
from ..outlook import build_outlook, outlook_to_dict
from ..own_accounts import payee_key, payee_name
from ..sorting import GROUPS
from ..runtime.checks import verify_for
from ..runtime.tools import execute_tool

__all__ = ["dataset_summary", "month_overview", "primary_currency"]


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def primary_currency(transactions: Sequence[Transaction]) -> str | None:
    counts = Counter(t.currency for t in transactions)
    return counts.most_common(1)[0][0] if counts else None


def _months(transactions: Sequence[Transaction]) -> list[str]:
    return sorted({t.date.strftime("%Y-%m") for t in transactions})


def _run(tool: str, transactions: Sequence[Transaction], **params):
    result = execute_tool(tool, {"transactions": transactions, **params})
    trust, _ = verify_for(tool, result, transactions)
    return result, trust


def dataset_summary(report, source_name: str) -> dict[str, object]:
    """What is loaded: source, coverage, data quality, statement proof."""
    transactions = report.transactions
    currency = primary_currency(transactions)
    monthly = []
    for month, totals in report.monthly_spending().items():
        monthly.append({"month": month, "total": _money(totals.get(currency, Decimal("0"))),
                        "currency": currency})
    date_range = report.date_range
    return {
        "source": source_name,
        "kind": "sample" if report.is_sample else ("statement" if report.statement else "csv"),
        "transactions": len(transactions),
        "rejected_rows": len(report.rejected),
        "rejected": [
            {"row": r.row_number, "issues": [f"{i.field}: {i.message}" for i in r.issues]}
            for r in report.rejected[:20]
        ],
        "date_range": list(date_range) if date_range else None,
        "months": _months(transactions),
        "currency": currency,
        "currencies": sorted({t.currency for t in transactions}),
        "directions": dict(Counter(t.direction.value for t in transactions)),
        "monthly_spending": monthly,
        "statement": report.statement,
        "own_transfers": report.own_transfers,
        "questions_for_user": [q.to_dict() for q in report.questions],
        "own_payees": _own_payees(report),
        "notices": find_notices(transactions),
        "story": build_story(transactions),
        "outlook": outlook_to_dict(build_outlook(transactions)),
        "sorted_by_user": list(report.sorted_by_user),
        "groups": list(GROUPS) if report.sorts else [],  # to choose from; empty when the file has its own
    }


def _own_payees(report) -> list[str]:
    """Names in this file that the user's saved answers turned into transfers."""
    if report.as_loaded is None or not report.own_transfers:
        return []
    return sorted({payee_name(after) for before, after in zip(report.as_loaded, report.transactions)
                   if before.direction is not after.direction})


def _days(in_month: Sequence[Transaction], period: Period, total: Decimal) -> list[dict[str, object]]:
    """Spending and payments for every day; empty unless they add up to the verified total.

    Moves between the user's own accounts are listed too, marked ``moved``, but never counted.
    """
    spent: dict[int, list[Transaction]] = {day: [] for day in range(1, period.end.day + 1)}
    moved: dict[int, list[Transaction]] = {day: [] for day in spent}
    for t in in_month:
        if t.direction is Direction.EXPENSE:
            spent[t.date.day].append(t)
        elif t.direction is Direction.TRANSFER:
            moved[t.date.day].append(t)
    if sum((t.amount for payments in spent.values() for t in payments), Decimal("0")) != total:
        return []

    def rows(payments: list[Transaction], is_move: bool) -> list[dict[str, object]]:
        return [{"id": t.transaction_id, "amount": _money(t.amount), "merchant": t.merchant,
                 "description": t.description, "category": t.category, "moved": is_move}
                for t in sorted(payments, key=lambda t: (-t.amount, t.transaction_id))]

    return [{"day": day, "total": _money(sum((t.amount for t in payments), Decimal("0"))), "count": len(payments),
             "payments": rows(payments, False) + rows(moved[day], True)}
            for day, payments in spent.items()]


def month_overview(transactions: Sequence[Transaction], month: str) -> dict[str, object]:
    """Totals, change vs the previous month, categories, merchants, largest."""
    year, number = (int(part) for part in month.split("-"))
    period = Period.for_month(year, number)
    previous = Period.for_month(year - 1, 12) if number == 1 else Period.for_month(year, number - 1)
    currency = primary_currency(transactions)
    scoped = {"currency": currency}

    summary, summary_trust = _run("spending_summary", transactions, period=period, **scoped)
    categories, category_trust = _run("category_analysis", transactions, period=period, **scoped)
    merchants, merchant_trust = _run("merchant_analysis", transactions, period=period, **scoped)
    largest, largest_trust = _run("noteworthy_transactions", transactions, period=period, limit=5, **scoped)

    has_previous = any(previous.contains(t.date) for t in transactions)
    comparison = None
    if has_previous:
        result, trust = _run("period_comparison", transactions, period_a=previous, period_b=period, **scoped)
        comparison = {
            "previous_month": previous.label,
            "previous_total": _money(result.total_a),
            "absolute_difference": _money(result.absolute_difference),
            "percentage_difference": _money(result.percentage_difference),
            "direction": result.change_direction,
            "trust": trust,
        }

    total = summary.total
    in_month = [t for t in transactions if period.contains(t.date) and t.currency == currency]
    transfers = [t.amount for t in in_month if t.direction is Direction.TRANSFER]
    spent = [t for t in in_month if t.direction is Direction.EXPENSE]
    group_of = {payee_key(payee_name(t)): t.category for t in spent}
    received = [t for t in in_month if t.direction is Direction.INCOME]
    return {
        "month": period.label,
        "currency": currency,
        "mixed_currencies": len({t.currency for t in transactions}) > 1,
        "summary": {"total": _money(total), "count": summary.transaction_count, "trust": summary_trust},
        "comparison": comparison,
        "days": _days(in_month, period, total),
        "transfers": {"count": len(transfers), "total": _money(sum(transfers, Decimal("0")))},
        "categories": {
            "trust": category_trust,
            "items": [
                {"name": entry.category, "total": _money(entry.total), "count": entry.transaction_count,
                 "share": _money(entry.total / total * 100) if total else None}
                for entry in categories.category_totals
            ],
            "uncategorized": _money(categories.uncovered_amount),
        },
        "merchants": {
            "trust": merchant_trust,
            "items": [
                {"name": entry.merchant, "total": _money(entry.total), "count": entry.transaction_count,
                 "category": group_of.get(payee_key(entry.merchant or ""))}
                for entry in merchants.merchants[:8]
            ],
        },
        "unsorted": [{"name": name, "total": _money(amount), "count": count}
                     for name, amount, count in payers([t for t in spent if t.category is None])],
        "largest": {
            "trust": largest_trust,
            "items": [
                {"id": entry.transaction_id, "amount": _money(entry.amount),
                 "merchant": entry.merchant, "description": entry.description,
                 "category": entry.category, "date": entry.date.isoformat()}
                for entry in largest.largest
            ],
        },
        "income": _money(sum((t.amount for t in received), Decimal("0"))),
        "received": {
            "count": len(received),
            "payers": [{"name": name, "total": _money(amount), "count": count}
                       for name, amount, count in payers(received)[:8]],
            "largest": [{"id": t.transaction_id, "amount": _money(t.amount), "merchant": t.merchant,
                         "description": t.description, "category": t.category, "date": t.date.isoformat()}
                        for t in sorted(received, key=lambda t: (-t.amount, t.date, t.transaction_id))[:5]],
        },
    }
