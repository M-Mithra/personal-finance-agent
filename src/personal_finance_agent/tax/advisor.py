"""Answer tax questions the way the spending agent answers spending questions.

The advisor runs the same lifecycle as the deterministic agent (receive,
understand, plan, execute, verify, respond) and returns an
:class:`~personal_finance_agent.runtime.state.AgentState`, so the CLI, web
UI and observability treat a tax answer like any other. Understanding is
keyword-based and deterministic; the work is :func:`build_tax_report`; the
answer quotes only figures from that report, and its status is
``verified`` only if the computation passed every independent check.

Without a taxpayer profile the advisor still answers what bank data can
support (deadlines, flags, documents, deductions found) and says plainly
what it needs (gross salary, age, regime) to compute the tax itself.
"""

from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Sequence

from ..models import Transaction
from ..observability import track_execution
from ..runtime.state import AgentState, ErrorCategory, Intent, IntentStatus, ResponseStatus, TrajectoryStage
from ..runtime.state import VerificationRecord
from . import DISCLAIMER
from .profile import TaxProfile, profile_from_dict
from .report import TaxReport, build_tax_report
from .reported import ReportedItem
from .rules import RulePackError, available_packs

__all__ = ["answer_tax", "classify_tax_intent", "is_tax_question", "default_profile_for"]

_TAX_RE = re.compile(
    r"\b(tax(es|ed|able)?|itr(-?[1-4])?|income[- ]tax|regime|80c|80d|80ccd|80g|80tta|hra|tds|tcs|"
    r"advance tax|form ?16|26as|ais|1040s?|w-?2s?|1099s?|irs|hmrc|self[- ]assessment|p60s?|deductions?|"
    r"tax refund|capital gains?|cgt|filing|file (my )?return|tax return|ira|hsa|isa|nps|section 87a|rebate)\b",
    re.IGNORECASE,
)

# Ordered: the first match wins.
_INTENT_PATTERNS: tuple[tuple[Intent, str], ...] = (
    (Intent.TAX_REGIME, r"\bregime\b|old or new|new or old|standard or itemi|itemi[sz]e|standard deduction or"),
    (Intent.TAX_FORM, r"which itr|itr[- ]?form|itr-?[1-4]\b|which (tax )?form|which return|form (should|do) i file|"
                      r"need to file|have to file|self[- ]assessment return|do i need a return"),
    (Intent.TAX_ADVANCE, r"advance tax|estimated tax|quarterly|payments? on account|234b|234c|installment"),
    (Intent.TAX_DEADLINES, r"deadline|due date|last date|when (should|do|must|can) i file|by when|belated|revise"),
    (Intent.TAX_RECONCILE, r"\bais\b|26as|1099|w-?2|p60|mismatch|reconcil|match"),
    (Intent.TAX_COMPLIANCE, r"notice|scrutiny|red flag|risk|complian|cash deposit|audit|remittance|crypto|problem"),
    (Intent.TAX_SAVING, r"save|saving|reduce|lower|minimi[sz]e|cut my tax|invest|plan(ning)?\b"),
    (Intent.TAX_DOCUMENTS, r"document|checklist|papers|what do i need|proofs?"),
    (Intent.TAX_DEDUCTIONS, r"deduction|deduct|claim|exemption|80c|80d|hra"),
    (Intent.TAX_LIABILITY, r"how much|liabilit|owe|refund|payable|compute|calculate|estimate|my tax|tax due"),
)

CURRENCY_JURISDICTION = {"INR": "IN", "USD": "US", "GBP": "UK", "AUD": "AU"}


_CONTEXT_RE = re.compile(
    r"\b(deadline|due date|last date|file|filing|red flags?|notice|scrutiny|compliance|save|saving|deduct\w*|"
    r"documents?|checklist|regime|form|advance|installment|owe|refund|reconcil\w*|mismatch)\b", re.IGNORECASE)
_SPENDING_RE = re.compile(r"\b(spend|spent|spending|merchant|categor\w*|expenses?|largest|biggest|purchases?)\b",
                          re.IGNORECASE)


def is_tax_question(text: str, has_profile: bool = False) -> bool:
    """True for tax questions. With a tax profile loaded, tax-flavoured questions
    that don't say "tax" (deadlines, red flags, refunds) count too, unless they are
    plainly about spending."""
    if not text:
        return False
    if _TAX_RE.search(text):
        return True
    return has_profile and bool(_CONTEXT_RE.search(text)) and not _SPENDING_RE.search(text)


def classify_tax_intent(text: str) -> Intent:
    lowered = text.lower()
    for intent, pattern in _INTENT_PATTERNS:
        if re.search(pattern, lowered):
            return intent
    return Intent.TAX_LIABILITY


def default_profile_for(transactions: Sequence[Transaction]) -> TaxProfile | None:
    """A minimal profile inferred from the data's currency (no income facts)."""
    currencies = {t.currency.upper() for t in transactions}
    known = {p.jurisdiction for p in available_packs()}
    for currency in sorted(currencies):
        jurisdiction = CURRENCY_JURISDICTION.get(currency)
        if jurisdiction in known:
            return profile_from_dict({"jurisdiction": jurisdiction})
    return None


def _respond(report: TaxReport, intent: Intent, has_profile: bool) -> str:
    m = report.money
    comp = report.computation
    pack = report.pack
    lines: list[str] = []
    needs_profile = salary_missing(report, has_profile)

    if intent is Intent.TAX_REGIME:
        comparison = report.comparison
        if len(comparison.computations) < 2:
            lines.append(f"{pack.country} has a single filing position in this model: {comp.regime_label}.")
        else:
            parts = [f"{c.regime_label}: {m(c.total_tax)}" for c in comparison.computations.values()]
            best = comparison.computations[comparison.recommended]
            lines.append(f"For {pack.label}, " + "; ".join(parts) + ".")
            lines.append(f"The {best.regime_label} is cheaper by {m(comparison.saving)}.")
            if comparison.breakeven_extra_deductions is not None:
                lines.append(f"The old regime would need {m(comparison.breakeven_extra_deductions)} more in "
                             "deductions to win.")
            lines.extend(comparison.notes)
    elif intent is Intent.TAX_FORM:
        forms = report.forms
        lines.append(f"File {forms.title}." if forms.form != "none" else forms.title + ".")
        lines.extend(forms.reasons)
        lines.extend(f"Not {form}: {why}." for form, why in forms.ruled_out.items())
        lines.extend(forms.caveats)
        if forms.schedules:
            lines.append("Attach: " + "; ".join(f"{f} ({why.rstrip('.')})" for f, why in forms.schedules) + ".")
        if forms.must_file_reasons:
            lines.append(("Filing is mandatory: " if forms.must_file else "") + " ".join(forms.must_file_reasons))
    elif intent is Intent.TAX_ADVANCE:
        plan = report.advance
        if plan.installments:
            for item in plan.installments:
                lines.append(f"{item.due.isoformat()}: {item.cumulative_pct}% = {m(item.required)} due, "
                             f"{m(item.paid_by_due)} paid ({item.status}"
                             + (f", interest {m(item.interest)}" if item.interest else "") + ").")
        lines.extend(plan.notes)
    elif intent is Intent.TAX_DEADLINES:
        upcoming = [d for d in report.deadlines if d.status != "passed"]
        if not upcoming:
            lines.append(f"Every deadline for {pack.label} has passed.")
        for d in upcoming[:5]:
            when = f"in {d.days_left} day(s)" if d.days_left else "today"
            lines.append(f"{d.date.isoformat()} ({when}): {d.label}." + (f" {d.note}" if d.note else ""))
        passed = [d for d in report.deadlines if d.status == "passed" and d.kind == "filing"]
        if passed:
            lines.append(f"Passed: {passed[-1].label} ({passed[-1].date.isoformat()}).")
    elif intent is Intent.TAX_RECONCILE:
        if report.reconciliation is None:
            lines.append("Give me your AIS / 26AS (India), 1099s / W-2 (US) or P60 (UK) as a CSV with --reported "
                         "to check the return against what was reported to the tax department.")
        else:
            r = report.reconciliation
            lines.append(f"Compared with your {r.statement}:")
            for row in r.rows:
                lines.append(f"- {row.item}: reported {m(row.reported)}, in the return {m(row.declared)} "
                             f"({row.status.replace('_', ' ')})." + (f" {row.action}" if row.status not in
                                                                    ("match", "info") else ""))
            lines.extend(r.notes)
    elif intent is Intent.TAX_COMPLIANCE:
        if not report.flags:
            lines.append("No compliance issues found in the data provided.")
        for flag in report.flags[:6]:
            lines.append(f"[{flag.severity}] {flag.title}: {flag.action}")
    elif intent is Intent.TAX_SAVING:
        plan = report.plan
        if plan.suggestions:
            for s in plan.suggestions[:5]:
                lines.append(f"{s.title}: {s.action} Saves {m(s.saving)}"
                             + (f" ({s.return_pct}% of the amount)" if s.return_pct else "") + ".")
        if plan.missed:
            lines.append("Missed for this year: " + "; ".join(f"{s.title} ({m(s.saving)})" for s in plan.missed[:3])
                         + ". The same limits apply this year.")
        lines.extend(plan.ideas[:3])
        if not plan.suggestions and not plan.missed and not plan.ideas:
            lines.append("No further savings found within the provisions modeled.")
    elif intent is Intent.TAX_DOCUMENTS:
        lines.append("Collect these before filing:")
        lines.extend(f"- {doc}" for doc in report.documents)
        if report.derivation:
            lines.extend(f"- {c.title}: {c.action}" for c in report.derivation.candidates if c.kind == "document")
    elif intent is Intent.TAX_DEDUCTIONS:
        claimed = [line for line in comp.lines if line.kind in ("deduction", "exempt")]
        if not claimed:
            lines.append("No deductions are claimed in this computation.")
        for line in claimed:
            source = line.evidence.source + (f", {len(line.evidence.transaction_ids)} transaction(s)"
                                             if line.evidence.transaction_ids else "")
            lines.append(f"{line.label}: {m(line.amount)} ({line.section or 'rule'}; {source}).")
        lines.extend(comp.assumptions[:2])
    elif needs_profile:  # liability without salary: partial figures only, no refund claim
        lines.append(f"From the bank data alone ({pack.label}): taxable income found {m(comp.taxable_income)} "
                     f"(interest, dividends and other credits), tax on it {m(comp.total_tax)}, tax payments found "
                     f"{m(comp.taxes_paid)}. These are not your liability until salary is included.")
    else:  # liability
        lines.append(report.headline())
        lines.append(f"Taxable income {m(comp.taxable_income)}; effective rate {comp.effective_rate}%, "
                     f"marginal rate {comp.marginal_rate}%.")
        if len(report.comparison.computations) > 1 and report.comparison.saving:
            best = report.comparison.computations[report.comparison.recommended]
            if best.regime != comp.regime:
                lines.append(f"The {best.regime_label} would save {m(report.comparison.saving)}.")
        urgent = report.urgent_deadline()
        if urgent:
            lines.append(f"Due in {urgent.days_left} day(s): {urgent.label}.")
        critical = [f for f in report.flags if f.severity == "critical"]
        if critical:
            lines.append(f"Resolve first: {critical[0].title}.")

    if needs_profile and intent in (Intent.TAX_LIABILITY, Intent.TAX_REGIME, Intent.TAX_SAVING, Intent.TAX_ADVANCE):
        lines.insert(0, "This uses bank data only, so salary is missing (bank credits are net pay). For a real "
                        "computation give me a profile with gross salary, tax withheld, age and regime "
                        "(--profile; see examples/tax/).")
    trust = report.trust
    lines.append(f"[{pack.id}, {pack.law}; computation {trust}. {DISCLAIMER}]")
    return "\n".join(lines)


def answer_tax(question: str, transactions: Sequence[Transaction] = (), profile: TaxProfile | None = None,
               reported: Sequence[ReportedItem] | None = None, today: _dt.date | None = None) -> AgentState:
    state = AgentState(request=question)
    with track_execution(state, "tax"):
        state.record(TrajectoryStage.RECEIVED, f"received tax request: {question!r}")
        intent = classify_tax_intent(question)
        state.intent, state.intent_status = intent, IntentStatus.RECOGNIZED
        state.intent_detail = f"tax intent '{intent.value}'"
        state.record(TrajectoryStage.UNDERSTAND, "understand tax request", intent=intent.value)
        has_profile = profile is not None
        if profile is None:
            profile = default_profile_for(transactions)
            if profile is None:
                state.intent_status = IntentStatus.AMBIGUOUS
                state.response_status = ResponseStatus.AMBIGUOUS
                state.response = ("Which country's tax? I couldn't tell from the data. Give me a profile "
                                  "(--profile) with a jurisdiction such as IN, US, UK or AU.")
                state.record(TrajectoryStage.RESPOND, "respond: jurisdiction unknown")
                return state
            state.assumptions.append(f"No profile: jurisdiction {profile.jurisdiction} inferred from the currency.")
        state.plan = []
        state.record(TrajectoryStage.PLAN, "plan: build the tax report",
                     steps=["choose rule pack", "read bank data", "match statements", "compute and verify",
                            "forms, deadlines, advance tax, flags, planning"])
        state.record(TrajectoryStage.EXECUTE, "execute tool 'tax_report'", tool="tax_report")
        try:
            report = build_tax_report(profile, transactions, reported, today)
        except (RulePackError, ValueError) as exc:
            state.add_error(ErrorCategory.INPUT, str(exc), "tax_report")
            state.response_status = ResponseStatus.ERROR
            state.response = f"I couldn't compute the tax: {exc}"
            state.record(TrajectoryStage.RESPOND, "respond: tax input error")
            return state
        state.completed_actions.append("tax_report")
        state.periods = [report.pack.label]
        state.verification_records.append(VerificationRecord("tax_report", report.trust, report.trust,
                                                             report.verification))
        state.record(TrajectoryStage.VERIFY, "verify tax computation", tool="tax_report", trust=report.trust,
                     checks=len(report.verification.checks))
        state.assumptions.extend(report.computation.assumptions)
        state.assumptions.extend(report.notes)
        incomplete = salary_missing(report, has_profile) and intent in (
            Intent.TAX_LIABILITY, Intent.TAX_REGIME, Intent.TAX_SAVING, Intent.TAX_ADVANCE)
        if report.trust == "verified" and incomplete:
            state.response_status = ResponseStatus.INCOMPLETE
            state.add_error(ErrorCategory.INPUT, "no gross salary in the profile: tax liability is partial",
                            "tax_report")
        elif report.trust == "verified":
            state.response_status = ResponseStatus.VERIFIED
        else:
            state.response_status = ResponseStatus.FAILED_VERIFICATION
            state.add_error(ErrorCategory.VERIFICATION, "tax computation failed verification: "
                            + ", ".join(c.name for c in report.verification.failures), "tax_report")
        state.response = _respond(report, intent, has_profile)
        state.response_evidence = [line.key for line in report.computation.lines]
        state.observations.append(_observation(report))
        state.record(TrajectoryStage.RESPOND, "generate tax response", status=state.response_status.value)
    return state


def salary_missing(report: TaxReport, has_profile: bool) -> bool:
    """No profile at all, or salary credits in the bank with no gross salary in the profile.

    A profile without salary (a pensioner, a freelancer) is complete as given.
    """
    if not has_profile:
        return True
    tags = report.derivation.classification.totals() if report.derivation else {}
    return "salary" in tags and report.profile.salary is None


def _observation(report: TaxReport):
    from ..runtime.state import Observation
    return Observation(action_name="tax_report", success=True, result=report)
