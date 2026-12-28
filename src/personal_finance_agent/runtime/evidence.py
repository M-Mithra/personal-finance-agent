"""Verified evidence and the figures derived from it.

The analytical tools answer for one period at a time. Some questions need a
figure none of them returns: a total over several months, or how much each
category moved between two months. Those are derived here, only from results
that passed verification, and only when they reconcile, so the response layer
and the grounding gate share one definition of what may be stated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from ..models import (
    CategoryAnalysis,
    MerchantAnalysis,
    MerchantTotal,
    PeriodComparison,
    ResultStatus,
    SpendingSummary,
)
from .state import AgentState

__all__ = [
    "UNLABELLED",
    "Change",
    "changes_between",
    "combined_total",
    "derived_figures",
    "matching_categories",
    "matching_merchants",
    "named_amounts",
    "named_change",
    "missing_periods",
    "unmatched_names",
    "results_by_period",
    "verified_results",
]

# Group name for expenses that carry no category or merchant.
UNLABELLED = "(none recorded)"

_VERIFIED = "verified"


@dataclass(frozen=True, slots=True)
class Change:
    """How much one category or merchant moved between two periods."""

    name: str
    before: Decimal
    after: Decimal

    @property
    def amount(self) -> Decimal:
        return self.after - self.before


def verified_results(state: AgentState, action_name: str) -> list[object]:
    """Verified results of an action, in execution order.

    A verification record is appended for every successful observation, so the
    two lists pair up. If they do not, an action counts as verified only when
    every record for it is.
    """
    successes = [obs for obs in state.observations if obs.success]
    records = state.verification_records
    if len(successes) == len(records) and all(
        obs.action_name == record.action_name for obs, record in zip(successes, records)
    ):
        return [
            obs.result
            for obs, record in zip(successes, records)
            if obs.action_name == action_name and record.trust == _VERIFIED
        ]
    trusts = [record.trust for record in records if record.action_name == action_name]
    if not trusts or any(trust != _VERIFIED for trust in trusts):
        return []
    return [obs.result for obs in successes if obs.action_name == action_name]


def results_by_period(state: AgentState, action_name: str) -> list[object]:
    """Verified single-period results that answer the plan, one per period.

    When the plan names periods for this action, only those are returned, in
    planned order. Without a matching plan the latest result stands alone.
    """
    latest = {result.period: result for result in verified_results(state, action_name)}
    planned = _planned_periods(state, action_name)
    wanted = [latest[period] for period in planned if period in latest]
    return wanted or list(latest.values())[-1:]


def _planned_periods(state: AgentState, action_name: str) -> list[object]:
    return list(
        dict.fromkeys(
            action.params["period"]
            for action in state.plan
            if action.name == action_name and "period" in action.params
        )
    )


def missing_periods(state: AgentState, action_name: str) -> list[object]:
    """Planned periods for which there is no verified result."""
    have = {result.period for result in verified_results(state, action_name)}
    return [period for period in _planned_periods(state, action_name) if period not in have]


def combined_total(results: list[object]) -> Decimal | None:
    """Sum of spending over distinct periods, or ``None`` if not summable."""
    summaries = [
        result
        for result in results
        if isinstance(result, SpendingSummary) and result.status is ResultStatus.SUCCESS
    ]
    if len(summaries) < 2 or len({summary.currency for summary in summaries}) != 1:
        return None
    ordered = sorted(summaries, key=lambda summary: summary.period.start)
    if any(a.period.end >= b.period.start for a, b in zip(ordered, ordered[1:])):
        return None  # overlapping periods would count a transaction twice
    return sum((summary.total for summary in summaries), Decimal("0"))


def _groups(result: object) -> dict[str, Decimal]:
    if isinstance(result, CategoryAnalysis):
        totals = {entry.category: entry.total for entry in result.category_totals}
        rest = result.uncovered_amount
    else:
        totals = {entry.merchant: entry.total for entry in result.merchants}
        rest = result.unattributed_amount
    if rest:
        totals[UNLABELLED] = totals.get(UNLABELLED, Decimal("0")) + rest
    return totals


def changes_between(
    state: AgentState, comparison: PeriodComparison, action_name: str
) -> list[Change]:
    """Changes per category or merchant, largest movement first.

    Empty unless both periods have a verified breakdown and the individual
    changes add up to the verified overall change.
    """
    results = {result.period: result for result in verified_results(state, action_name)}
    before = results.get(comparison.period_a)
    after = results.get(comparison.period_b)
    if before is None or after is None:
        return []
    if {before.currency, after.currency} != {comparison.currency}:
        return []
    old, new = _groups(before), _groups(after)
    zero = Decimal("0")
    changes = [
        Change(name, old.get(name, zero), new.get(name, zero))
        for name in dict.fromkeys([*old, *new])
    ]
    if sum((change.amount for change in changes), zero) != comparison.absolute_difference:
        return []
    moved = [change for change in changes if change.amount]
    return sorted(moved, key=lambda change: (-abs(change.amount), change.name))


def _merchant_lookup(
    result: MerchantAnalysis, subject: str
) -> list[tuple[str, list[MerchantTotal]]]:
    """Pair each name in the subject with the merchants it matches."""

    def matches(name: str) -> list[MerchantTotal]:
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
        return [entry for entry in result.merchants if pattern.search(entry.merchant)]

    whole = matches(subject)
    parts = [part for part in re.split(r"\s+(?:and|or|&)\s+|\s*,\s*", subject) if part]
    if whole or len(parts) < 2:
        return [(subject, whole)]
    return [(part, matches(part)) for part in parts]


def matching_merchants(result: MerchantAnalysis, subject: str) -> list[MerchantTotal]:
    """Merchants matching a name the user typed, as whole words, any case.

    "metro" finds "Metro Apartments". A list such as "Target and Walmart" is
    split only if the full text matches nothing.
    """
    found = [entry for _, entries in _merchant_lookup(result, subject) for entry in entries]
    return list(dict.fromkeys(found))


def unmatched_names(result: MerchantAnalysis, subject: str) -> list[str]:
    """Names in the subject that match no merchant."""
    return [name for name, entries in _merchant_lookup(result, subject) if not entries]


def derived_figures(state: AgentState) -> list[Decimal]:
    """Every derived amount the response layer may state for this request."""
    figures: list[Decimal] = []
    total = combined_total(results_by_period(state, "spending_summary"))
    if total is not None:
        figures.append(total)

    for result in verified_results(state, "category_analysis"):
        figures.append(result.uncovered_amount)
    merchant_results = verified_results(state, "merchant_analysis")
    for result in merchant_results:
        figures.append(result.unattributed_amount)
    subtotals = [amount for _, amount in named_amounts(state)]
    figures.extend(subtotals)
    if len(subtotals) > 1:
        figures.append(sum(subtotals, Decimal("0")))
    change = named_change(state)
    if change is not None:
        figures.append(abs(change[2]))

    for comparison in verified_results(state, "period_comparison"):
        figures.append(abs(comparison.absolute_difference))
        for action_name in ("category_analysis", "merchant_analysis"):
            for change in changes_between(state, comparison, action_name):
                figures.extend((change.amount, abs(change.amount)))
    return figures


def matching_categories(result: CategoryAnalysis, word: str, category: str) -> tuple[list, bool]:
    """Entries for a category the user named, and whether it had to be mapped.

    The word the user typed wins over the category it usually stands for.
    """

    def find(name: str) -> list:
        pattern = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
        return [entry for entry in result.category_totals if pattern.search(entry.category)]

    found = find(word)
    if found or category == word:
        return found, False
    return find(category), True


def named_amounts(state: AgentState) -> list[tuple[object, Decimal]]:
    """Per period, what was spent on the merchant or categories the user named.

    Periods without any recorded spending are left out: they are missing data,
    not zero.
    """
    if state.subject:
        return [
            (result, sum((e.total for e in matching_merchants(result, state.subject)), Decimal("0")))
            for result in results_by_period(state, "merchant_analysis")
            if result.status is ResultStatus.SUCCESS
        ]
    if not state.categories:
        return []
    amounts = []
    for result in results_by_period(state, "category_analysis"):
        if result.status is not ResultStatus.SUCCESS:
            continue
        entries = dict.fromkeys(
            entry for word, name in state.categories for entry in matching_categories(result, word, name)[0]
        )
        amounts.append((result, sum((entry.total for entry in entries), Decimal("0"))))
    return amounts


def named_change(state: AgentState) -> tuple[object, object, Decimal] | None:
    """``(earlier, later, change)`` for the named merchant or category."""
    amounts = sorted(named_amounts(state), key=lambda item: item[0].period.start)
    if len(amounts) != 2 or amounts[0][0].currency != amounts[1][0].currency:
        return None
    (before, old), (after, new) = amounts
    return before, after, new - old
