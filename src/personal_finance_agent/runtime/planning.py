"""Deterministic planner producing structured actions.

The planner maps a recognized intent (with its parsed periods) to an ordered list
of Action objects. It does not execute anything: it only describes what should
be done. Actions are structured, not prose, so the runtime can execute them and
the trajectory remains inspectable.
"""

from __future__ import annotations

from ..models import Period
from .state import Action, Intent
from .understanding import UnderstandResult

__all__ = ["plan_for", "PLAN_EMPTY", "PLAN_UNSUPPORTED"]

PLAN_EMPTY: tuple[Action, ...] = ()
PLAN_UNSUPPORTED: tuple[Action, ...] = ()

# How many expenses to list when the user doesn't say.
DEFAULT_LIMIT = 5


def _first_period(periods):
    """Return the first recognized Period, if any."""
    for item in periods:
        if isinstance(item, Period):
            return item
    return None


def _second_period(periods):
    """Return the second recognized Period, if any."""
    seen = 0
    for item in periods:
        if isinstance(item, Period):
            seen += 1
            if seen == 2:
                return item
    return None
def plan_for(understanding: UnderstandResult) -> tuple[Action, ...]:
    """Return the planned actions for a recognized understanding."""
    intent = understanding.intent
    periods = understanding.periods

    if intent in (Intent.UNSUPPORTED, Intent.AMBIGUOUS):
        return PLAN_EMPTY

    # Every month the user named is planned, so none is dropped silently.
    distinct = tuple(dict.fromkeys(item for item in periods if isinstance(item, Period)))
    if len(distinct) == 2:
        periods = distinct  # "in September, why ... September vs August"

    period = _first_period(periods)
    second = _second_period(periods)

    if intent is Intent.SPENDING_SUMMARY:
        if period is None:
            return PLAN_EMPTY
        return tuple(
            Action(
                name="spending_summary",
                params={"period": each},
                purpose="compute total spending for the requested period",
            )
            for each in distinct
        )

    if intent is Intent.CATEGORY_ANALYSIS:
        if period is None:
            return PLAN_EMPTY
        return tuple(
            Action(
                name="category_analysis",
                params={"period": each},
                purpose="break spending down by category for the period",
            )
            for each in distinct
        )

    if intent is Intent.MERCHANT_ANALYSIS:
        if period is None:
            return PLAN_EMPTY
        return tuple(
            Action(
                name="merchant_analysis",
                params={"period": each},
                purpose="identify top merchants contributing to spending",
            )
            for each in distinct
        )

    if intent is Intent.NOTEWORTHY_TRANSACTIONS:
        if period is None:
            return PLAN_EMPTY
        limit = DEFAULT_LIMIT if understanding.limit is None else understanding.limit
        return tuple(
            Action(
                name="noteworthy_transactions",
                params={"period": each, "limit": limit},
                purpose="identify the largest expenses in the period",
            )
            for each in distinct
        )

    if intent is Intent.PERIOD_COMPARISON:
        if period is None:
            return PLAN_EMPTY
        # DEC-023 convention: period_a is the earlier period, so the reported
        # change (total_b - total_a) reads forward in time regardless of the
        # order the user named the months in. A single period is compared
        # with the month before it rather than with itself.
        if second is None:
            prior = _prior_month(period)
            target_a, target_b = Period.for_month(prior.year, prior.month), period
        elif second.start < period.start:
            target_a, target_b = second, period
        else:
            target_a, target_b = period, second
        return (
            Action(
                name="period_comparison",
                params={"period_a": target_a, "period_b": target_b},
                purpose="compare spending between two periods",
            ),
        )

    if intent is Intent.SPENDING_CHANGE_EXPLANATION:
        return _plan_spending_change(periods)

    return PLAN_EMPTY
def _plan_spending_change(periods) -> tuple[Action, ...]:
    """Plan the spending-change explanation trajectory."""
    period = _first_period(periods)
    second = _second_period(periods)

    if period is None:
        return PLAN_EMPTY

    if second is not None:
        if second.start < period.start:
            period_a, period_b = second, period
        else:
            period_a, period_b = period, second
        return (
            Action(
                name="period_comparison",
                params={"period_a": period_a, "period_b": period_b},
                purpose="compare spending to detect the change",
            ),
            Action(
                name="category_analysis",
                params={"period": period_b},
                purpose="analyze category contributors to the change",
            ),
            Action(
                name="merchant_analysis",
                params={"period": period_b},
                purpose="analyze merchant contributors to the change",
            ),
        )

    prior = _prior_month(period)
    period_a = Period.for_month(prior.year, prior.month)
    return (
        Action(
            name="period_comparison",
            params={"period_a": period_a, "period_b": period},
            purpose="compare this month spending with the prior month",
        ),
        Action(
            name="category_analysis",
            params={"period": period},
            purpose="analyze category contributors to the change",
        ),
        Action(
            name="merchant_analysis",
            params={"period": period},
            purpose="analyze merchant contributors to the change",
        ),
    )


def _prior_month(period):
    """Return the first day of the month before the period start month."""
    import datetime

    first = period.start
    if first.month == 1:
        return datetime.date(first.year - 1, 12, 1)
    return datetime.date(first.year, first.month - 1, 1)
