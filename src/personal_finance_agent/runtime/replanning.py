"""Bounded follow-up decisions made after observing results.

This is the first place the project demonstrates iterative agent behavior: after
the runtime executes the initial plan and inspects the observations, the
replanning module decides whether more information is required and, if so,
what follow-up actions to add.

The logic is deliberately simple and bounded. When the user asks why spending
changed and the comparison shows a real change between two months that both have
data, category and merchant breakdowns are added for both months, so the change
can be split into its parts. When the user asks why one month's total was what
it was, a category breakdown of that month is added. No follow-up is ever added
twice, so no open-ended loop is introduced.
"""

from __future__ import annotations

from decimal import Decimal

from ..models import Period, PeriodComparison, ResultStatus
from .state import Action, AgentState, Intent

__all__ = [
    "MEANINGFUL_CHANGE_THRESHOLD",
    "decide_followups",
]

# Minimum absolute change (in the period currency) before we treat a spending
# change as meaningful enough to investigate with category/merchant analysis.
MEANINGFUL_CHANGE_THRESHOLD: Decimal = Decimal("0.01")


def _has_meaningful_change(comparison: PeriodComparison) -> bool:
    """True when both periods have spending and the totals really differ."""
    if comparison.status is not ResultStatus.SUCCESS:
        return False
    if not comparison.count_a or not comparison.count_b:
        return False
    return abs(comparison.absolute_difference) >= MEANINGFUL_CHANGE_THRESHOLD


def _already_covered(state: AgentState, action_name: str, period: Period) -> bool:
    """True when the action was planned, queued, or observed for the period.

    Queued follow-ups stay recorded after they run, so one that fails is not
    retried forever.
    """
    for action in (*state.plan, *state.pending_actions, *state.followups):
        if action.name == action_name and action.params.get("period") == period:
            return True
    return any(
        observation.action_name == action_name
        and getattr(observation.result, "period", None) == period
        for observation in state.observations
    )


def _followups(
    state: AgentState, action_names: tuple[str, ...], periods: tuple[Period, ...], purpose: str
) -> list[Action]:
    return [
        Action(name=name, params={"period": period}, purpose=purpose)
        for name in action_names
        for period in periods
        if not _already_covered(state, name, period)
    ]


def decide_followups(state: AgentState) -> list[Action]:
    """Inspect the current state and return any follow-up actions needed.

    Returns an empty list when no follow-ups are needed (which is the common
    case for simple intents).
    """
    if state.intent is Intent.SPENDING_SUMMARY and state.explain:
        periods = tuple(
            observation.result.period
            for observation in state.observations
            if observation.success
            and observation.action_name == "spending_summary"
            and observation.result.status is ResultStatus.SUCCESS
        )
        return _followups(
            state, ("category_analysis",), periods, "follow-up: what made up the total"
        )

    explains_change = state.intent is Intent.SPENDING_CHANGE_EXPLANATION or (
        state.intent is Intent.PERIOD_COMPARISON and state.explain
    )
    if not explains_change:
        return []

    comparison_obs = state.observation_for("period_comparison")
    if comparison_obs is None or not comparison_obs.success:
        return []

    comparison = comparison_obs.result
    if not isinstance(comparison, PeriodComparison) or not _has_meaningful_change(comparison):
        return []

    return _followups(
        state,
        ("category_analysis", "merchant_analysis"),
        (comparison.period_a, comparison.period_b),
        "follow-up: what made up the spending change",
    )
