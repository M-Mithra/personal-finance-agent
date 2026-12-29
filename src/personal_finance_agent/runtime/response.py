"""Deterministic, grounded response generation.

The response generator builds a concise natural-language response from the
structured, verified observations in the agent state. Every amount is read from
a verified analytical result, or is one of the few figures derived from them in
:mod:`.evidence` (a total over several months, a change per category).
"""

from __future__ import annotations

import re

from decimal import Decimal

from ..models import (
    CategoryAnalysis,
    MerchantAnalysis,
    NoteworthyAnalysis,
    Period,
    PeriodComparison,
    ResultStatus,
    SpendingSummary,
)
from .evidence import (
    UNLABELLED,
    Change,
    changes_between,
    combined_total,
    matching_categories,
    matching_merchants,
    missing_periods,
    named_amounts,
    named_change,
    results_by_period,
    unmatched_names,
    verified_results,
)
from .state import AgentState, Intent, ResponseStatus

__all__ = ["generate_response"]


def _format_amount(amount: Decimal, currency: str) -> str:
    """Format a Decimal amount with its currency code."""
    return f"{currency} {amount:.2f}"


def _period_label(period: Period | None) -> str:
    if period is None or period.label is None:
        return "the period"
    return period.label
def _join(items: list[str]) -> str:
    """Join names as "a", "a and b", or "a, b and c"."""
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _coverage(state: AgentState) -> str:
    """Say which months the data covers, or nothing if unknown."""
    months = list(state.data_months)
    if not months:
        return ""
    if len(months) > 3:
        return f" Your data runs from {months[0]} to {months[-1]}."
    return f" Your data covers {_join(months)}."


def _nothing_found(state: AgentState, what: str, label: str) -> str:
    return f"No {what} was found for {label}.{_coverage(state)}"


def _describe_spending_summary(state: AgentState, result: SpendingSummary) -> str:
    label = _period_label(result.period)
    if result.status is ResultStatus.EMPTY:
        return _nothing_found(state, "spending", label)
    amount = _format_amount(result.total, result.currency)
    text = (
        f"Total spending for {label} was {amount} across "
        f"{result.transaction_count} transaction(s)."
    )
    return text + (_describe_makeup(state, result) if state.explain else "")


def _describe_makeup(state: AgentState, summary: SpendingSummary) -> str:
    """Say which categories made up most of a month's total."""
    analysis = next(
        (
            result
            for result in verified_results(state, "category_analysis")
            if result.period == summary.period and result.total_spending == summary.total
        ),
        None,
    )
    if analysis is None or not analysis.category_totals or not summary.total:
        return " I couldn't verify what made up that total."
    top, share = [], Decimal("0")
    for entry in analysis.category_totals[:3]:
        top.append(entry)
        share += entry.total / summary.total
        if share >= Decimal("0.6"):
            break
    names = _join([f"{e.category} ({_format_amount(e.total, analysis.currency)})" for e in top])
    percent = f"{share * 100:.0f}%"
    if len(top) == 1:
        return f" The largest part was {names}, {percent} of the total."
    return f" The largest parts were {names}, together {percent} of the total."


def _describe_category_analysis(state: AgentState, result: CategoryAnalysis) -> str:
    label = _period_label(result.period)
    if result.status is ResultStatus.EMPTY:
        return _nothing_found(state, "categorized spending", label)
    total = _format_amount(result.total_spending, result.currency)
    if state.categories:
        parts = [
            _describe_one_category(result, word, category, label)
            for word, category in state.categories
        ]
        parts.append(f"Total spending for {label} was {total}.")
        if result.uncovered_transaction_count:
            parts.append(_uncategorized_note(result))
        return " ".join(parts)

    entries = result.category_totals
    shown = entries if state.limit is None else entries[: state.limit]
    parts = [f"Spending for {label} totalled {total}."]
    if shown:
        evidence = ", ".join(
            f"{entry.category} {_format_amount(entry.total, result.currency)}"
            for entry in shown
        )
        count = (
            f"All {len(entries)} categories"
            if len(shown) == len(entries)
            else f"Top {len(shown)} of {len(entries)} categories"
        )
        parts.append(f"{count}: {evidence}.")
    if result.uncovered_transaction_count:
        parts.append(_uncategorized_note(result))
    return " ".join(parts)


def _uncategorized_note(result: CategoryAnalysis) -> str:
    amount = _format_amount(result.uncovered_amount, result.currency)
    return (
        f"{result.uncovered_transaction_count} expense(s) totalling {amount} "
        "have no category."
    )


def _describe_one_category(
    result: CategoryAnalysis, word: str, category: str, label: str
) -> str:
    """Answer for a category the user named, saying so if it was mapped."""
    found, mapped = matching_categories(result, word, category)
    if not found:
        return f"You had no spending recorded under {category.capitalize()} in {label}."
    listed = _join(
        [
            f"{_format_amount(entry.total, result.currency)} on {entry.category}"
            for entry in found
        ]
    )
    text = f"You spent {listed} in {label}."
    if mapped:
        names = _join([entry.category for entry in found])
        text += f' Your data has no "{word}" category; {names} is the closest match.'
    return text


# Merchants listed when the user names neither a merchant nor a number.
_DEFAULT_MERCHANTS = 3


def _describe_merchant_analysis(state: AgentState, result: MerchantAnalysis) -> str:
    label = _period_label(result.period)
    if result.status is ResultStatus.EMPTY:
        return _nothing_found(state, "merchant spending", label)
    if state.subject:
        return _describe_named_merchant(result, state.subject, label)
    total = _format_amount(result.total_spending, result.currency)
    entries = result.merchants
    shown = entries[: state.limit or _DEFAULT_MERCHANTS]
    parts = [f"Spending for {label} totalled {total}."]
    if shown:
        evidence = ", ".join(
            f"{entry.merchant} {_format_amount(entry.total, result.currency)}"
            for entry in shown
        )
        parts.append(f"Top {len(shown)} of {len(entries)} merchants: {evidence}.")
    return " ".join(parts)


def _describe_named_merchant(result: MerchantAnalysis, subject: str, label: str) -> str:
    found = matching_merchants(result, subject)
    text = ""
    if found:
        amount = _format_amount(
            sum((entry.total for entry in found), Decimal("0")), result.currency
        )
        count = sum(entry.transaction_count for entry in found)
        names = _join([entry.merchant for entry in found])
        text = f"You spent {amount} at {names} in {label}, across {count} transaction(s)."
    unmatched = unmatched_names(result, subject)
    if not unmatched:
        return text
    quoted = " or ".join(f'"{name}"' for name in unmatched)
    text = (
        f"{text} You had no purchases recorded under {quoted} in {label}. "
        f"I checked all {len(result.merchants)} merchants in that month."
    ).strip()
    if result.unattributed_transaction_count:
        text += (
            f" {result.unattributed_transaction_count} expense(s) have no merchant "
            "name, so I can't rule those out."
        )
    return text


def _is_bank_reference(description: str) -> bool:
    """A narration such as "UPI/DR/1234567890/SHOP", which tells a reader nothing more."""
    return re.search(r"\d{6,}", description) is not None or description.count("/") >= 2


def _describe_noteworthy(state: AgentState, result: NoteworthyAnalysis) -> str:
    label = _period_label(result.period)
    if result.status is ResultStatus.EMPTY:
        return _nothing_found(state, "noteworthy expenses", label).replace(" was ", " were ", 1)
    total = _format_amount(result.total_spending, result.currency)
    heading = "Largest expense:" if len(result.largest) == 1 else "Largest expenses:"
    parts = [f"Spending for {label} totalled {total}. {heading}"]
    for entry in result.largest:
        merchant = entry.merchant or "unknown merchant"
        detail = "" if entry.merchant and _is_bank_reference(entry.description) else f" ({entry.description})"
        parts.append(
            f"  {entry.rank}. {_format_amount(entry.amount, result.currency)} at {merchant}{detail}"
        )
    if state.limit is not None and len(result.largest) < state.limit:
        parts.append(f"That is every expense recorded for {label}.")
    return "\n".join(parts)


def _describe_missing_month(state: AgentState, comparison: PeriodComparison) -> str:
    """Decline to compare when a month has no recorded spending, else "".

    A month with no expenses in the data is usually a month the data does not
    cover, not a month of zero spending, so no change is reported for it.
    """
    sides = (
        (comparison.period_a, comparison.count_a, comparison.total_a),
        (comparison.period_b, comparison.count_b, comparison.total_b),
    )
    empty = [_period_label(period) for period, count, _ in sides if not count]
    if not empty:
        return ""
    names = " or ".join(dict.fromkeys(empty))
    text = (
        f"I can't make that comparison: no spending is recorded for {names} in your "
        f"data, and missing data isn't the same as spending nothing.{_coverage(state)}"
    )
    for period, count, total in sides:
        if count:
            amount = _format_amount(total, comparison.currency)
            text += f" Spending for {_period_label(period)} was {amount}."
    return text + f" To compare, please add a statement or transaction data for {names}."


def _describe_period_comparison(state: AgentState, result: PeriodComparison) -> str:
    missing = _describe_missing_month(state, result)
    if missing:
        return missing
    if state.explain:
        return _describe_spending_change(state, result)
    label_a = _period_label(result.period_a)
    label_b = _period_label(result.period_b)
    total_a = _format_amount(result.total_a, result.currency)
    total_b = _format_amount(result.total_b, result.currency)
    return (
        f"{label_a}: {total_a}; {label_b}: {total_b}. "
        f"Change: {_format_amount(result.absolute_difference, result.currency)} "
        f"({result.change_direction})."
    )


def _describe_spending_change(state: AgentState, comparison: PeriodComparison) -> str:
    """Say how much spending changed and which parts of it moved."""
    missing = _describe_missing_month(state, comparison)
    if missing:
        return missing
    if comparison.change_direction == "no_change":
        return "Spending did not change meaningfully between the periods."

    currency = comparison.currency
    verb = "decreased" if comparison.change_direction == "decrease" else "increased"
    text = (
        f"Spending {verb} by {_format_amount(abs(comparison.absolute_difference), currency)} "
        f"from {_period_label(comparison.period_a)} to {_period_label(comparison.period_b)} "
        f"({_format_amount(comparison.total_a, currency)} to "
        f"{_format_amount(comparison.total_b, currency)})."
    )
    categories = changes_between(state, comparison, "category_analysis")
    if not categories:
        return text + " I couldn't verify which categories changed."

    sign = comparison.absolute_difference
    same = [change for change in categories if (change.amount > 0) == (sign > 0)]
    opposite = [change for change in categories if (change.amount > 0) != (sign > 0)]
    text += f" By category, the biggest movers were {_list_changes(same, currency)}."
    if opposite:
        text += f" Partly offset by {_list_changes(opposite, currency)}."
    merchants = changes_between(state, comparison, "merchant_analysis")
    if merchants:
        text += f" By merchant: {_list_changes(merchants, currency)}."
    return text


def _list_changes(changes: list[Change], currency: str, shown: int = 3) -> str:
    """List the largest changes, and say how many smaller ones are left out."""
    items = [
        f"{'no category or merchant' if change.name == UNLABELLED else change.name} "
        f"{'up' if change.amount > 0 else 'down'} "
        f"{_format_amount(abs(change.amount), currency)}"
        for change in changes[:shown]
    ]
    rest = len(changes) - len(items)
    if rest:
        items.append(f"{rest} smaller change{'s' if rest > 1 else ''}")
    return _join(items)


_DESCRIBERS = {
    Intent.SPENDING_SUMMARY: ("spending_summary", _describe_spending_summary),
    Intent.CATEGORY_ANALYSIS: ("category_analysis", _describe_category_analysis),
    Intent.MERCHANT_ANALYSIS: ("merchant_analysis", _describe_merchant_analysis),
    Intent.NOTEWORTHY_TRANSACTIONS: ("noteworthy_transactions", _describe_noteworthy),
    Intent.PERIOD_COMPARISON: ("period_comparison", _describe_period_comparison),
    Intent.SPENDING_CHANGE_EXPLANATION: ("period_comparison", _describe_spending_change),
}


def generate_response(state: AgentState) -> str:
    """Generate a grounded response from the agent state."""
    if state.response_status is ResponseStatus.UNSUPPORTED:
        return (
            "I can't help with that. I can answer questions about your recorded "
            "spending: totals, categories, merchants, largest expenses, and how "
            "one month compares with another. I can also say how much money came "
            "in, and who it came from."
        )

    if state.response_status is ResponseStatus.AMBIGUOUS:
        if state.clarification:
            return state.clarification
        if not state.periods:
            return (
                "Your request is ambiguous: no time period was recognized. "
                f"Which month do you mean?{_coverage(state)}"
            )
        return (
            "Your request is ambiguous: it asks about a spending change but "
            "names a single analysis. Which two months should I compare? For "
            "example: 'Why did my September spending increase compared to August?'"
        )

    if state.response_status is ResponseStatus.ERROR:
        errors = "; ".join(state.errors) or "unknown error"
        return f"The request could not be completed. Errors: {errors}"

    entry = _DESCRIBERS.get(state.intent)
    if entry is None:
        return "No response could be generated."

    action_name, describer = entry
    obs = state.observation_for(action_name)
    if obs is None or not obs.success and not verified_results(state, action_name):
        return "No verified result was available to answer the request."

    if action_name == "period_comparison":
        results = verified_results(state, action_name)[-1:]
    else:
        results = results_by_period(state, action_name)
    if not results:
        return "The analytical result could not be verified."

    parts = [describer(state, result) for result in results]
    if len(results) > 1:
        # The coverage note is the same for every empty month: say it once.
        coverage = _coverage(state)
        if coverage and sum(part.endswith(coverage) for part in parts) > 1:
            parts = [part.removesuffix(coverage) for part in parts] + [coverage.strip()]
        parts[:0] = _describe_combined(state, results)
    if action_name != "period_comparison":
        missing = [_period_label(period) for period in missing_periods(state, action_name)]
        if missing:
            parts.append(f"I couldn't verify {_join(missing)}, so it isn't included here.")
    parts.extend(_scope_note(state))
    return "\n".join(parts)


def _describe_combined(state: AgentState, results: list[object]) -> list[str]:
    """The change or total over the requested months that have spending."""
    if state.compare:
        change = named_change(state)
        if change is None:
            return []
        before, after, amount = change
        name = state.subject or _join([category.capitalize() for _, category in state.categories])
        labels = f"from {_period_label(before.period)} to {_period_label(after.period)}"
        if not amount:
            return [f"Spending on {name} did not change {labels}."]
        verb = "increased" if amount > 0 else "decreased"
        return [f"Spending on {name} {verb} by {_format_amount(abs(amount), after.currency)} {labels}."]
    if state.intent is Intent.SPENDING_SUMMARY:
        total = combined_total(results)
        lead = "You spent {amount} {months} combined."
        used = [result for result in results if result.status is ResultStatus.SUCCESS]
    elif state.intent is Intent.MERCHANT_ANALYSIS and state.subject:
        used, total = _named_total(state)
        lead = f'You spent {{amount}} under "{state.subject}" {{months}} combined.'
    elif state.intent is Intent.CATEGORY_ANALYSIS and state.categories:
        used, total = _named_total(state)
        names = _join([category.capitalize() for _, category in state.categories])
        lead = f"You spent {{amount}} on {names} {{months}} combined."
    else:
        return []
    if total is None:
        return []
    return [lead.format(amount=_format_amount(total, used[0].currency),
                        months=_span([result.period for result in used]))]


def _span(periods: list) -> str:
    """"in A and B", or "from A to C" for three or more months in a row."""
    labels = [_period_label(period) for period in periods]
    numbers = [period.start.year * 12 + period.start.month for period in periods]
    if len(labels) > 2 and numbers == list(range(numbers[0], numbers[0] + len(numbers))):
        return f"from {labels[0]} to {labels[-1]}"
    return f"in {_join(labels)}"


def _named_total(state: AgentState) -> tuple[list[object], Decimal | None]:
    """Months with spending on the named merchant or category, and their sum."""
    amounts = [(result, amount) for result, amount in named_amounts(state) if amount]
    used = [result for result, _ in amounts]
    if len(used) < 2 or len({result.currency for result in used}) != 1:
        return used, None
    return used, sum((amount for _, amount in amounts), Decimal("0"))


def _scope_note(state: AgentState) -> list[str]:
    """Own up when a named merchant or category did not narrow the answer."""
    if state.intent not in (
        Intent.NOTEWORTHY_TRANSACTIONS,
        Intent.PERIOD_COMPARISON,
        Intent.SPENDING_CHANGE_EXPLANATION,
    ):
        return []
    names = [state.subject] if state.subject else []
    names += [category.capitalize() for _, category in state.categories]
    if not names:
        return []
    return [f"This covers all your spending, not only {_join(list(dict.fromkeys(names)))}."]
