"""Typed lifecycle vocabulary and the explicit agent state.

The runtime state is a single inspectable value that records every stage of the
agent lifecycle (docs/04_agent_design.md sections 6-12): the original request,
the interpreted intent, the plan, every executed action, every observation, every
verification result, errors, assumptions, the execution trajectory, and the final
response.

The state is intentionally verbose. It is the primary artifact a future evaluator
inspects to determine not only whether the final answer was correct, but whether
the agent took the correct actions to reach it.

No global mutable state: each AgentState is constructed fresh for a
request and mutated only through the runtime loop in agent.py.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from enum import StrEnum

from ..observability import emit_trajectory_entry, new_execution_id

__all__ = [
    "Action",
    "AgentState",
    "ErrorCategory",
    "ErrorRecord",
    "Intent",
    "IntentStatus",
    "Observation",
    "ResponseStatus",
    "TrajectoryEntry",
    "TrajectoryStage",
    "VerificationRecord",
]


class Intent(StrEnum):
    """Supported intents recognized by the deterministic understanding layer."""

    SPENDING_SUMMARY = "spending_summary"
    CATEGORY_ANALYSIS = "category_analysis"
    PERIOD_COMPARISON = "period_comparison"
    MERCHANT_ANALYSIS = "merchant_analysis"
    NOTEWORTHY_TRANSACTIONS = "noteworthy_transactions"
    SPENDING_CHANGE_EXPLANATION = "spending_change_explanation"
    # Tax assistant (answered by personal_finance_agent.tax.advisor).
    TAX_LIABILITY = "tax_liability"
    TAX_REGIME = "tax_regime"
    TAX_FORM = "tax_form"
    TAX_ADVANCE = "tax_advance"
    TAX_DEADLINES = "tax_deadlines"
    TAX_COMPLIANCE = "tax_compliance"
    TAX_RECONCILE = "tax_reconcile"
    TAX_SAVING = "tax_saving"
    TAX_DEDUCTIONS = "tax_deductions"
    TAX_DOCUMENTS = "tax_documents"
    # Whole-data review (answered by personal_finance_agent.checkup).
    MONEY_CHECKUP = "money_checkup"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"


class IntentStatus(StrEnum):
    """Whether the understanding layer produced a usable intent."""

    RECOGNIZED = "recognized"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"


class ResponseStatus(StrEnum):
    """Final outcome of the agent runtime for a request."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    VERIFIED = "verified"
    FAILED_VERIFICATION = "failed_verification"
    INCOMPLETE = "incomplete"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    ERROR = "error"


class TrajectoryStage(StrEnum):
    """Lifecycle stages recorded in the execution trajectory."""

    RECEIVED = "received"
    UNDERSTAND = "understand"
    PLAN = "plan"
    LLM_DECISION = "llm_decision"
    EXECUTE = "execute"
    OBSERVE = "observe"
    VERIFY = "verify"
    REPLAN = "replan"
    RESPOND = "respond"
    ERROR = "error"


class ErrorCategory(StrEnum):
    """Failure categories from docs/06_implementation.md section 15.

    They let the user boundary, logs, and evaluation tell apart bad input, a
    failed tool, a misbehaving model, a failed check, and a genuine bug.
    """

    INPUT = "input"
    DATA_VALIDATION = "data_validation"
    TOOL = "tool"
    MODEL = "model"
    VERIFICATION = "verification"
    AGENT_EXECUTION = "agent_execution"
    UNEXPECTED = "unexpected"


@dataclass(frozen=True, slots=True)
class ErrorRecord:
    """One categorized error, optionally tied to the action that raised it."""

    category: ErrorCategory
    message: str
    action: str | None = None


@dataclass(frozen=True, slots=True)
class Action:
    """One planned analytical action."""

    name: str
    params: dict[str, object] = field(default_factory=dict)
    purpose: str = ""


@dataclass(frozen=True, slots=True)
class Observation:
    """Structured record of one executed action."""

    action_name: str
    success: bool
    result: object | None = None
    error: str | None = None
    verification: object | None = None


@dataclass(frozen=True, slots=True)
class VerificationRecord:
    """A verification outcome paired with the action that produced it."""

    action_name: str
    status: str
    trust: str
    detail: object | None = None


@dataclass(frozen=True, slots=True)
class TrajectoryEntry:
    """One step in the execution trajectory."""

    stage: TrajectoryStage
    description: str
    recorded_at: str = field(
        default_factory=lambda: _dt.datetime.now(_dt.timezone.utc).isoformat()
    )
    # Structured, privacy-safe fields for observability (tool, trust, ...).
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class AgentState:
    """Explicit, inspectable state for one agent request."""

    request: str
    intent: Intent = Intent.UNSUPPORTED
    intent_status: IntentStatus = IntentStatus.UNSUPPORTED
    intent_detail: str = ""
    periods: list[object] = field(default_factory=list)
    # What else the request asked for (see understanding.UnderstandResult).
    clarification: str = ""
    subject: str | None = None
    categories: tuple[tuple[str, str], ...] = ()
    limit: int | None = None
    explain: bool = False
    compare: bool = False
    # Labels of the months that have transactions, oldest first.
    data_months: tuple[str, ...] = ()
    plan: list[Action] = field(default_factory=list)
    pending_actions: list[Action] = field(default_factory=list)
    followups: list[Action] = field(default_factory=list)
    completed_actions: list[str] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    verification_records: list[VerificationRecord] = field(default_factory=list)
    model_identifier: str | None = None
    llm_steps_used: int = 0
    tool_calls_used: int = 0
    termination_reason: str | None = None
    errors: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    trajectory: list[TrajectoryEntry] = field(default_factory=list)
    response_status: ResponseStatus = ResponseStatus.PENDING
    response: str = ""
    response_evidence: list[str] = field(default_factory=list)
    # Observability (docs/06 section 17).
    execution_id: str = field(default_factory=new_execution_id)
    execution_mode: str = "deterministic"
    started_at: str | None = None
    duration_ms: float | None = None
    error_records: list[ErrorRecord] = field(default_factory=list)

    def record(self, stage: TrajectoryStage, description: str, **data: object) -> None:
        """Append a trajectory entry and emit it as an observability event."""
        entry = TrajectoryEntry(stage=stage, description=description, data=data)
        self.trajectory.append(entry)
        emit_trajectory_entry(self, entry)

    def add_error(
        self, category: ErrorCategory, message: str, action: str | None = None
    ) -> None:
        """Record a categorized error (also kept in ``errors`` as text)."""
        self.error_records.append(ErrorRecord(category, message, action))
        self.errors.append(message)

    def observation_for(self, action_name: str) -> Observation | None:
        """Return the most recent observation for an action name."""
        for observation in reversed(self.observations):
            if observation.action_name == action_name:
                return observation
        return None

    def verified(self, action_name: str) -> bool:
        """True when the action result was verified and trusted."""
        for record in self.verification_records:
            if record.action_name == action_name and record.trust == "verified":
                return True
        return False
