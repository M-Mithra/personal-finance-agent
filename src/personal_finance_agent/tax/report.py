"""One call that does a CA's whole pre-filing review, and the workpaper it produces.

:func:`build_tax_report` runs, in order: pick the rule pack, read the bank
data (tag, derive, flag what it can't settle), match third-party statements
(AIS / 26AS, W-2 / 1099, P60), compute every filing position and verify
each, choose the position, then forms, deadlines, advance tax, compliance
flags, a document checklist and the planner.

:meth:`TaxReport.to_markdown` renders the result as a workpaper a
professional can review: computation sheet with sources, verification,
reconciliation, flags, dates and suggestions, with the rule pack and its
provenance at the top and the disclaimer at the bottom.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from ..models import Transaction
from . import DISCLAIMER
from .advance import AdvanceTaxPlan, advance_tax_plan
from .compare import RegimeComparison, best_computation
from .compliance import DeadlineStatus, Flag, compliance_flags, deadline_status
from .derive import BankDerivation, derive_from_bank
from .forms import FormRecommendation, recommend_forms
from .model import ZERO, TaxComputation
from .planner import TaxPlan, plan_tax
from .profile import TaxProfile
from .reported import ReportedItem, ReportedReconciliation, reconcile_reported
from .rules import RulePack, get_pack, pack_for_date
from .verify import TaxVerification

__all__ = ["TaxReport", "build_tax_report", "choose_pack", "document_checklist", "format_money"]

SYMBOLS = {"INR": "Rs ", "USD": "$", "GBP": "£", "AUD": "A$", "EUR": "€"}


def format_money(amount: Decimal | None, currency: str) -> str:
    if amount is None:
        return "-"
    sign = "-" if amount < 0 else ""
    value = abs(amount).quantize(Decimal("1") if currency == "INR" else Decimal("0.01"))
    if currency == "INR":
        digits = f"{value:.0f}"
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        text = ",".join(groups + [tail]) if groups else tail
    else:
        text = f"{value:,.2f}"
    return f"{sign}{SYMBOLS.get(currency, currency + ' ')}{text}"


def choose_pack(profile: TaxProfile, today: _dt.date) -> RulePack:
    """The profile's tax year, else the latest year that has ended (the one being filed)."""
    if profile.tax_year:
        return get_pack(profile.jurisdiction, profile.tax_year)
    current = pack_for_date(profile.jurisdiction, today)
    if current is not None:
        previous = pack_for_date(profile.jurisdiction, current.start - _dt.timedelta(days=1))
        if previous is not None:
            return previous
        return current
    return get_pack(profile.jurisdiction)


def document_checklist(profile: TaxProfile, pack: RulePack, derivation: BankDerivation | None) -> list[str]:
    tags = set(derivation.classification.totals()) if derivation else set()
    docs: list[str] = []
    if pack.engine == "india":
        if profile.salary:
            docs.append("Form 16 (Parts A and B) from each employer")
        docs.append("AIS, TIS and Form 26AS from the income-tax portal (check every entry)")
        if tags & {"interest_savings", "interest_other"} or profile.interest_other:
            docs.append("Interest certificates for savings and FDs (interest accrues yearly even on cumulative FDs)")
        if profile.capital_gains or tags & {"crypto"}:
            docs.append("Capital-gains statements from brokers / CAMS / KFintech (and the exchange for crypto)")
        if profile.rent_paid or "rent_paid" in tags:
            docs.append("Rent receipts / agreement, and the landlord's PAN if rent exceeds Rs 1 lakh")
        if profile.house_properties or "home_loan_emi" in tags:
            docs.append("Home-loan interest and principal certificate from the lender")
        if tags & {"life_insurance", "ppf", "elss", "tuition_fee", "nps", "health_insurance"} or profile.deductions:
            docs.append("Proofs for 80C / 80CCD(1B) / 80D payments")
        if "donation" in tags or "80G" in profile.deductions:
            docs.append("Donation receipts with the donee's PAN and 80G registration")
        if profile.business or "business_receipt" in tags:
            docs.append("Invoices / receipts register and bank statements for professional income")
        if profile.foreign_assets or "foreign_remittance" in tags:
            docs.append("Foreign account / asset statements for Schedule FA (calendar year), Form 67 for foreign tax credit")
    elif pack.engine == "us":
        if profile.salary:
            docs.append("Form W-2 from each employer")
        docs.append("Forms 1099-INT / 1099-DIV / 1099-B (and 1099-NEC / 1099-K / 1099-DA if any)")
        if "home_loan_emi" in tags or "mortgage_interest" in profile.deductions:
            docs.append("Form 1098 (mortgage interest) and property-tax bills")
        if "education_loan" in tags:
            docs.append("Form 1098-E (student-loan interest)")
        if tags & {"retirement", "hsa"} or profile.deductions.get("ira") or profile.deductions.get("hsa"):
            docs.append("Forms 5498 / 5498-SA (IRA / HSA contributions)")
        if profile.dependents:
            docs.append("Dependents' SSNs and dates of birth")
        docs.append("Last year's return (AGI and total tax for the safe harbor)")
    elif pack.engine == "uk":
        if profile.salary:
            docs.append("P60 (and P11D for benefits) from each employer")
        docs.append("Bank and building-society interest statements; dividend vouchers")
        if profile.business or "business_receipt" in tags:
            docs.append("Self-employment income and expense records")
        if profile.deductions.get("pension_relief_at_source"):
            docs.append("Pension provider statements of contributions paid")
        if profile.deductions.get("gift_aid"):
            docs.append("Gift Aid donation records")
    else:
        docs.append("Employer and bank tax statements for the year")
    return docs


@dataclass(slots=True)
class TaxReport:
    pack: RulePack
    today: _dt.date
    original_profile: TaxProfile
    profile: TaxProfile
    computation: TaxComputation
    comparison: RegimeComparison
    verification: TaxVerification
    derivation: BankDerivation | None
    reconciliation: ReportedReconciliation | None
    forms: FormRecommendation
    advance: AdvanceTaxPlan
    flags: list[Flag]
    deadlines: list[DeadlineStatus]
    plan: TaxPlan
    documents: list[str]
    notes: list[str] = field(default_factory=list)

    @property
    def currency(self) -> str:
        return self.pack.currency

    def money(self, amount: Decimal | None) -> str:
        return format_money(amount, self.currency)

    @property
    def trust(self) -> str:
        return self.verification.trust

    def headline(self) -> str:
        comp = self.computation
        due = comp.balance_due
        position = comp.regime_label
        result = (f"{self.pack.label}: total tax {self.money(comp.total_tax)} under the {position}; "
                  + (f"{self.money(due)} still to pay." if due > 0 else
                     f"refund of {self.money(-due)} due." if due < 0 else "nothing more to pay."))
        return result

    def urgent_deadline(self) -> DeadlineStatus | None:
        soon = [d for d in self.deadlines if d.status == "due_soon"]
        return soon[0] if soon else None

    def to_dict(self) -> dict[str, object]:
        return {
            "pack": self.pack.summary(),
            "today": self.today.isoformat(),
            "headline": self.headline(),
            "computation": self.computation.to_dict(),
            "verification": self.verification.to_dict(),
            "comparison": self.comparison.to_dict(),
            "bank": None if self.derivation is None else self.derivation.to_dict(),
            "reported": None if self.reconciliation is None else self.reconciliation.to_dict(),
            "forms": self.forms.to_dict(),
            "advance_tax": self.advance.to_dict(),
            "flags": [f.to_dict() for f in self.flags],
            "deadlines": [d.to_dict() for d in self.deadlines],
            "plan": self.plan.to_dict(),
            "documents": list(self.documents),
            "profile": self.profile.to_dict(),
            "notes": list(self.notes),
            "disclaimer": DISCLAIMER,
        }

    # ---- workpaper -----------------------------------------------------------
    def to_markdown(self) -> str:
        m = self.money
        comp = self.computation
        pack = self.pack
        out: list[str] = []
        add = out.append
        title = self.profile.name or "Taxpayer"
        add(f"# Tax computation workpaper: {title}")
        add("")
        add(f"**{pack.country}, {pack.label}** · prepared {self.today.isoformat()} · rule pack `{pack.id}` "
            f"({pack.law}; figures verified {pack.verified_on.isoformat()}, status {pack.status})")
        add("")
        add(f"> {self.headline()}  ")
        add(f"> Verification: **{self.trust}** ({sum(c.ok for c in self.verification.checks)}/"
            f"{len(self.verification.checks)} independent checks passed).")
        urgent = self.urgent_deadline()
        if urgent:
            add(f">  \n> **Due in {urgent.days_left} day(s):** {urgent.label} ({urgent.date.isoformat()}).")
        add("")

        add("## 1. Filing position")
        add("")
        add("| Position | Taxable income | Total tax | Balance (- = refund) | Check |")
        add("|---|---:|---:|---:|---|")
        for name, other in self.comparison.computations.items():
            marker = " (chosen)" if name == comp.regime else ""
            add(f"| {other.regime_label}{marker} | {m(other.taxable_income)} | {m(other.total_tax)} | "
                f"{m(other.balance_due)} | {self.comparison.verifications[name].trust} |")
        add("")
        if len(self.comparison.computations) > 1:
            add(f"Recommended: **{self.comparison.computations[self.comparison.recommended].regime_label}**, "
                f"saving {m(self.comparison.saving)}.")
            if self.comparison.breakeven_extra_deductions is not None:
                add(f" The old regime would need {m(self.comparison.breakeven_extra_deductions)} more in "
                    "deductions to be cheaper.")
            for note in self.comparison.notes:
                add(f" {note}")
            add("")

        add(f"## 2. Computation ({comp.regime_label})")
        add("")
        add("| | Amount | Section | Source |")
        add("|---|---:|---|---|")
        for line in comp.lines:
            label = f"**{line.label}**" if line.kind in ("subtotal", "total") else line.label
            if line.kind in ("deduction", "exempt", "relief", "credit", "payment"):
                label = f"Less: {label}"
            source = line.evidence.source
            if line.evidence.transaction_ids:
                ids = line.evidence.transaction_ids
                source += f" ({len(ids)} txn: {', '.join(ids[:3])}{'…' if len(ids) > 3 else ''})"
            add(f"| {label} | {m(line.amount)} | {line.section} | {source} |")
        add("")
        add(f"Effective rate {comp.effective_rate}% of gross income; marginal rate {comp.marginal_rate}%.")
        add("")
        notes = [n for n in comp.lines if n.note]
        if notes:
            add("Working notes:")
            add("")
            for line in notes:
                add(f"- *{line.label}*: {line.note}")
            add("")

        add("## 3. Verification")
        add("")
        for check in self.verification.checks:
            add(f"- {'PASS' if check.ok else 'FAIL'} `{check.name}`: {check.detail}")
        add("")

        if self.derivation is not None:
            add("## 4. From the bank statement")
            add("")
            d = self.derivation
            add(f"{d.in_period} transaction(s) in the tax year were read; "
                f"{len(d.classification.tagged)} carry tax meaning.")
            add("")
            if d.applied:
                add("| Used in the computation | Amount | Transactions |")
                add("|---|---:|---|")
                for item in d.applied:
                    add(f"| {item.field} ({item.note}) | {m(item.amount)} | {len(item.transaction_ids)} |")
                add("")
            for note in d.notes:
                add(f"- {note}")
            if d.notes:
                add("")

        if self.reconciliation is not None:
            r = self.reconciliation
            add(f"## 5. Match with {r.statement}")
            add("")
            add("| Item | Reported | In return | Difference | Status |")
            add("|---|---:|---:|---:|---|")
            for row in r.rows:
                add(f"| {row.item} | {m(row.reported)} | {m(row.declared)} | {m(row.difference)} | "
                    f"{row.status.replace('_', ' ')} |")
            add("")
            for row in r.rows:
                if row.status in ("under_declared", "excess_credit", "unclaimed_credit"):
                    add(f"- **{row.item}**: {row.action}")
            for note in r.notes:
                add(f"- {note}")
            add("")

        add("## 6. Points to resolve before filing")
        add("")
        if not self.flags and not (self.derivation and self.derivation.candidates):
            add("None found.")
        for flag in self.flags:
            add(f"- **[{flag.severity.upper()}] {flag.title}**: {flag.detail} *Action:* {flag.action}"
                + (f" ({flag.rule})" if flag.rule else ""))
        if self.derivation:
            for candidate in self.derivation.candidates:
                if candidate.kind == "undeclared_income":
                    continue
                add(f"- **[{candidate.kind.upper()}] {candidate.title}** ({m(candidate.amount)}): {candidate.action}")
        add("")

        add(f"## 7. Return to file: {self.forms.title}")
        add("")
        for reason in self.forms.reasons:
            add(f"- {reason}")
        for form, why in self.forms.ruled_out.items():
            add(f"- Not {form}: {why}.")
        for caveat in self.forms.caveats:
            add(f"- **Note:** {caveat}")
        for form, why in self.forms.schedules:
            add(f"- Attach **{form}**: {why}")
        if self.forms.must_file_reasons:
            add(f"- Filing is {'mandatory' if self.forms.must_file else 'optional'}: "
                + " ".join(self.forms.must_file_reasons))
        add("")

        add("## 8. Dates")
        add("")
        add("| Date | Deadline | Status |")
        add("|---|---|---|")
        for deadline in self.deadlines:
            status = {"passed": "passed", "due_soon": f"**{deadline.days_left} day(s) left**",
                      "upcoming": f"in {deadline.days_left} days"}[deadline.status]
            add(f"| {deadline.date.isoformat()} | {deadline.label} | {status} |")
        add("")

        add("## 9. Advance / estimated tax")
        add("")
        if self.advance.installments:
            add("| Due | Required (cumulative) | Paid by then | Shortfall | Interest |")
            add("|---|---:|---:|---:|---:|")
            for item in self.advance.installments:
                add(f"| {item.due.isoformat()} | {m(item.required)} | {m(item.paid_by_due)} | {m(item.shortfall)} | "
                    f"{m(item.interest)} |")
            add("")
        for note in self.advance.notes:
            add(f"- {note}")
        add("")

        add("## 10. Tax planning")
        add("")
        if self.plan.suggestions:
            add("| Suggestion | Amount | Tax saved | Return | Act by |")
            add("|---|---:|---:|---:|---|")
            for s in self.plan.suggestions:
                add(f"| {s.title} | {m(s.amount)} | {m(s.saving)} | "
                    f"{'-' if s.return_pct is None else str(s.return_pct) + '%'} | "
                    f"{s.deadline.isoformat() if s.deadline else 'with the return'} |")
            add("")
            for s in self.plan.suggestions:
                add(f"- *{s.title}*: {s.action} {s.conditions}")
            add("")
        if self.plan.missed:
            add("Missed for this year (do these in the current year):")
            add("")
            for s in self.plan.missed:
                add(f"- {s.title}: would have saved {m(s.saving)} on {m(s.amount)}.")
            add("")
        for idea in self.plan.ideas:
            add(f"- {idea}")
        add("")

        add("## 11. Documents to collect")
        add("")
        for doc in self.documents:
            add(f"- [ ] {doc}")
        add("")

        assumptions = comp.assumptions + self.notes
        if assumptions:
            add("## 12. Assumptions")
            add("")
            for note in assumptions:
                add(f"- {note}")
            add("")
        add("## Sources")
        add("")
        for source in pack.sources:
            add(f"- [{source.get('title', source.get('url'))}]({source.get('url', '')})")
        for note in pack.notes:
            add(f"- {note}")
        add("")
        add(f"*{DISCLAIMER}*")
        add("")
        return "\n".join(out)


def build_tax_report(profile: TaxProfile, transactions: Sequence[Transaction] = (),
                     reported: Sequence[ReportedItem] | None = None, today: _dt.date | None = None,
                     pack: RulePack | None = None) -> TaxReport:
    today = today or _dt.date.today()
    pack = pack or choose_pack(profile, today)
    original = profile
    notes: list[str] = []
    derivation = None
    if transactions:
        derivation = derive_from_bank(profile, pack, transactions)
        profile = derivation.profile
    reconciliation = None
    if reported:
        reconciliation = reconcile_reported(profile, list(reported))
        if reconciliation.profile is not None:
            profile = reconciliation.profile
    computation, comparison = best_computation(profile, pack)
    verification = comparison.verifications[computation.regime] if computation.regime in comparison.verifications \
        else None
    if verification is None:
        from .verify import verify_computation
        verification = verify_computation(computation)
    pending: list[str] = []
    if derivation and any(c.kind == "undeclared_income" and "business" in c.title for c in derivation.candidates):
        pending.append("business")
    if reconciliation:
        issues = {row.item for row in reconciliation.issues}
        if any("Business" in item for item in issues) and "business" not in pending:
            pending.append("business")
        if any(item.startswith("Sale of") for item in issues):
            pending.append("capital_gains")
    bank_totals = derivation.classification.totals() if derivation else {}
    forms = recommend_forms(profile, pack, computation, bank_totals, tuple(pending))
    advance = advance_tax_plan(profile, pack, computation, today)
    flags = compliance_flags(profile, pack, computation, derivation, today)
    deadlines = deadline_status(pack, today)
    plan = plan_tax(profile, pack, derivation, today)
    documents = document_checklist(profile, pack, derivation)
    if profile.salary is None and pack.engine in ("india", "us", "uk"):
        notes.append("No salary entered: if you are employed, add gross salary and tax withheld from "
                     "Form 16 / W-2 / P60, or the tax shown will be too low.")
    notes.extend(_late_filing_notes(pack, computation, today))
    if advance.total_interest:
        notes.append(f"Interest of {format_money(advance.total_interest, pack.currency)} under s.234B/234C is not "
                     "included in the total tax above; it is payable with the self-assessment tax.")
    return TaxReport(pack=pack, today=today, original_profile=original, profile=profile, computation=computation,
                     comparison=comparison, verification=verification, derivation=derivation,
                     reconciliation=reconciliation, forms=forms, advance=advance, flags=flags,
                     deadlines=deadlines, plan=plan, documents=documents, notes=notes)


def _late_filing_notes(pack: RulePack, comp: TaxComputation, today: _dt.date) -> list[str]:
    """India: what filing now costs, if the original due date has passed and the return isn't filed yet."""
    if pack.engine != "india":
        return []
    dates = {d.key: d.date for d in pack.deadlines}
    due, belated = dates.get("itr_due"), dates.get("belated")
    if not due or not belated or not (due < today <= belated):
        return []
    fee_rule = pack.params["late_fee"]
    fee = Decimal(fee_rule["small"] if comp.taxable_income <= Decimal(fee_rule["small_income_limit"]) else fee_rule["large"])
    fee = min(fee, comp.total_tax) if comp.taxable_income <= Decimal(fee_rule["small_income_limit"]) and \
        comp.total_tax == 0 else fee
    notes = [f"If the return is not filed yet: the due date {due.isoformat()} has passed; a belated return can be "
             f"filed until {belated.isoformat()} with a late fee of {format_money(fee, pack.currency)} "
             f"(s.234F){' (nil when total income is under the exemption limit)' if fee == 0 else ''}."]
    if comp.balance_due > 0:
        months = (today.year - due.year) * 12 + today.month - due.month + 1
        interest = (comp.balance_due / 100).to_integral_value() * 100 * Decimal(pack.params["interest"]["monthly_pct"]) \
            / 100 * months
        notes.append(f"Interest u/s 234A of about {format_money(interest, pack.currency)} (1% a month for {months} "
                     "month(s) on the unpaid tax) also applies until it is paid.")
    else:
        notes.append("No s.234A interest: the taxes already paid cover the liability. A belated return still gets "
                     "the refund, but losses (other than house property) can't be carried forward.")
    return notes
