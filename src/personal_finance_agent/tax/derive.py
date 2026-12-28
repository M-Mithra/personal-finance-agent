"""Fold tagged bank transactions into the taxpayer profile.

Rules a CA would follow:

- The taxpayer's stated figures win. Bank-derived amounts only fill fields
  the profile leaves empty, and each one carries the transaction ids it was
  summed from.
- Only ``high``-confidence tags change the computation. Medium-confidence
  tags (category-only matches, broad patterns) become *candidates* to
  confirm.
- Items the bank can't settle become document requests rather than
  guesses: an EMI mixes principal and interest (needs the lender's
  certificate); a net salary credit is not gross salary (needs Form 16 /
  W-2); a donation's deductible share depends on the donee.
- Receipts that look like undeclared income (freelance payments, rent) are
  flagged, never silently added and never silently ignored.
- Only transactions inside the tax year and in the pack's currency count.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from ..models import Transaction
from .classify import Classification, TaggedTransaction, classify_transactions, ids
from .model import ZERO, Evidence
from .profile import Payment, TaxProfile
from .rules import RulePack

__all__ = ["Applied", "BankDerivation", "Candidate", "derive_from_bank"]

HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class Applied:
    field: str
    amount: Decimal
    transaction_ids: tuple[str, ...]
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"field": self.field, "amount": str(self.amount),
                "transaction_ids": list(self.transaction_ids), "note": self.note}


@dataclass(frozen=True, slots=True)
class Candidate:
    """Something in the bank data that needs the taxpayer's confirmation or a document."""

    kind: str           # confirm | document | undeclared_income
    title: str
    amount: Decimal
    transaction_ids: tuple[str, ...]
    action: str

    def to_dict(self) -> dict[str, object]:
        return {"kind": self.kind, "title": self.title, "amount": str(self.amount),
                "transaction_ids": list(self.transaction_ids), "action": self.action}


@dataclass(slots=True)
class BankDerivation:
    profile: TaxProfile
    classification: Classification
    applied: list[Applied] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    in_period: int = 0
    out_of_period: int = 0
    other_currency: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "applied": [a.to_dict() for a in self.applied],
            "candidates": [c.to_dict() for c in self.candidates],
            "notes": list(self.notes),
            "transactions_in_period": self.in_period,
            "transactions_out_of_period": self.out_of_period,
            "transactions_other_currency": self.other_currency,
            "classification": self.classification.to_dict(),
        }


def _total(items: Sequence[TaggedTransaction]) -> Decimal:
    return sum((item.amount for item in items), ZERO)


# Bank tag -> deduction code, per jurisdiction. Values are (code, share%).
DEDUCTION_MAP: dict[str, dict[str, tuple[str, Decimal]]] = {
    "IN": {
        "life_insurance": ("80C", HUNDRED), "ppf": ("80C", HUNDRED), "elss": ("80C", HUNDRED),
        "tuition_fee": ("80C", HUNDRED), "nps": ("80CCD1B", HUNDRED), "health_insurance": ("80D_self", HUNDRED),
        "donation": ("80G", Decimal(50)),
    },
    "US": {
        "hsa": ("hsa", HUNDRED), "retirement": ("ira", HUNDRED), "property_tax": ("salt", HUNDRED),
        "state_tax": ("salt", HUNDRED), "donation": ("charity", HUNDRED), "medical": ("medical", HUNDRED),
    },
    "UK": {
        "retirement": ("pension_relief_at_source", HUNDRED), "donation": ("gift_aid", HUNDRED),
    },
}

DOCUMENT_REQUESTS: dict[str, dict[str, str]] = {
    "IN": {
        "home_loan_emi": "Get the lender's interest certificate: the interest part goes under s.24(b), "
                         "the principal part under 80C. The EMI total is not deductible as is.",
        "education_loan": "Get the bank's certificate of interest paid: only interest is deductible u/s 80E "
                          "(for 8 years).",
        "rent_paid": "",
    },
    "US": {
        "home_loan_emi": "Use Form 1098 for deductible mortgage interest; the payment also includes principal "
                         "and escrow.",
        "education_loan": "Use Form 1098-E for student-loan interest (up to $2,500).",
    },
    "UK": {
        "home_loan_emi": "Residential mortgage interest is not deductible for your own home; for a let property, "
                         "use the lender's annual interest statement (20% tax reduction).",
    },
}


def derive_from_bank(profile: TaxProfile, pack: RulePack, transactions: Sequence[Transaction]) -> BankDerivation:
    in_period: list[Transaction] = []
    out_of_period = other_currency = 0
    for transaction in transactions:
        if not pack.contains(transaction.date):
            out_of_period += 1
        elif transaction.currency.upper() != pack.currency:
            other_currency += 1
        else:
            in_period.append(transaction)
    classification = classify_transactions(in_period, pack.jurisdiction)
    result = BankDerivation(profile=profile, classification=classification, in_period=len(in_period),
                            out_of_period=out_of_period, other_currency=other_currency)
    if out_of_period:
        result.notes.append(f"{out_of_period} transaction(s) fall outside {pack.label} "
                            f"({pack.start} to {pack.end}) and were not used.")
    if other_currency:
        result.notes.append(f"{other_currency} transaction(s) are not in {pack.currency} and were not used; "
                            "convert foreign-currency income at the prescribed rate and enter it in the profile.")
    if not in_period:
        result.notes.append(f"No {pack.currency} transactions inside {pack.label}: the computation uses the "
                            "profile only.")
        return result

    updates: dict[str, object] = {}
    evidence = dict(profile.evidence)
    jur = pack.jurisdiction

    def high(tag: str) -> list[TaggedTransaction]:
        return classification.by_tag(tag, min_confidence="high")

    def apply(field_name: str, items: list[TaggedTransaction], amount: Decimal, note: str = "") -> None:
        result.applied.append(Applied(field_name, amount, ids(items), note))
        evidence[field_name] = Evidence("bank", ids(items), note)

    # Interest and dividends: declared from the bank when the profile is silent.
    for tag, field_name in (("interest_savings", "interest_savings"), ("interest_other", "interest_other"),
                            ("dividend", "dividends")):
        items = high(tag)
        if not items:
            continue
        amount = _total(items)
        stated = getattr(profile, field_name)
        if stated is None:
            updates[field_name] = amount
            apply(field_name, items, amount, f"{len(items)} credit(s) in the bank statement")
        elif stated < amount:
            result.candidates.append(Candidate(
                "confirm", f"{field_name.replace('_', ' ').capitalize()} in the bank exceeds the profile",
                amount - stated, ids(items),
                f"The profile states {stated} but the bank shows {amount}. Declare the higher figure unless "
                "some credits are not income (e.g. a refund)."))

    # Deductions.
    mapping = DEDUCTION_MAP.get(jur, {})
    deductions = dict(profile.deductions)
    grouped: dict[str, tuple[Decimal, list[TaggedTransaction], list[str]]] = {}
    for tag, (code, share) in mapping.items():
        items = high(tag)
        if not items:
            continue
        amount = _total(items) * share / HUNDRED
        total, collected, notes = grouped.get(code, (ZERO, [], []))
        note = f"{tag.replace('_', ' ')} {_total(items)}"
        if share != HUNDRED:
            note += f" x {share}%"
        grouped[code] = (total + amount, collected + items, notes + [note])
    for code, (amount, items, notes) in grouped.items():
        if code in profile.deductions:
            continue  # the taxpayer's figure (from proofs) wins
        deductions[code] = amount
        apply(f"deductions.{code}", items, amount, "; ".join(notes))
    if deductions != profile.deductions:
        updates["deductions"] = deductions
    if jur == "IN" and "80G" in grouped and "80G" not in profile.deductions:
        result.candidates.append(Candidate(
            "document", "Donations: confirm the deductible share", grouped["80G"][0], ids(grouped["80G"][1]),
            "Counted at 50% (the common 80G rate, assuming no qualifying limit applies). Some donees "
            "(e.g. PM CARES) qualify for 100%. Keep receipts with the donee's PAN and 80G number. "
            "Cash donations above Rs 2,000 are not deductible."))
    if jur == "UK" and "gift_aid" in grouped and "gift_aid" not in profile.deductions:
        result.candidates.append(Candidate(
            "confirm", "Donations treated as Gift Aid", grouped["gift_aid"][0], ids(grouped["gift_aid"][1]),
            "Only donations with a Gift Aid declaration extend your basic-rate band. Remove any without one."))

    # Rent paid (India HRA / 80GG).
    rent = high("rent_paid")
    if jur == "IN" and rent and profile.rent_paid == 0:
        amount = _total(rent)
        updates["rent_paid"] = amount
        apply("rent_paid", rent, amount, f"{len(rent)} rent payment(s)")
        if amount > 100000:
            result.candidates.append(Candidate(
                "document", "Rent above Rs 1 lakh a year: landlord's PAN required", amount, ids(rent),
                "Give the landlord's PAN to your employer (or keep it for the return) to claim HRA."))

    # Tax already paid.
    payments = high("tax_payment")
    if payments and not profile.payments:
        kind = {"IN": "advance", "US": "estimated", "UK": "poa"}.get(jur, "advance")
        new_payments = tuple(Payment(item.date, item.amount, kind, Evidence("bank", (item.transaction_id,)))
                             for item in payments)
        updates["payments"] = new_payments
        apply("payments", payments, _total(payments),
              f"{len(payments)} tax payment(s); check each challan / confirmation is for {pack.tax_year}")
    elif payments:
        result.notes.append("Tax payments found in the bank but the profile already lists payments; "
                            "the profile's list is used.")

    # Document requests and undeclared-income checks.
    for tag, action in DOCUMENT_REQUESTS.get(jur, {}).items():
        items = classification.by_tag(tag)
        if items and action:
            result.candidates.append(Candidate("document", f"{TAG_TITLE.get(tag, tag)} found in the bank",
                                               _total(items), ids(items), action))
    salary_credits = classification.by_tag("salary")
    if salary_credits:
        net = _total(salary_credits)
        if profile.salary is None:
            result.candidates.append(Candidate(
                "document", "Salary credits found but no gross salary in the profile", net, ids(salary_credits),
                "Bank credits are net pay. Enter gross salary and tax withheld from Form 16 / W-2 / P60."))
        else:
            expected = profile.salary.gross - profile.salary.tax_withheld
            gap = expected - net
            if expected > 0 and abs(gap) > expected * Decimal("0.25"):
                result.notes.append(
                    f"Net salary credits ({net}) differ from gross less tax withheld ({expected}) by {gap}. "
                    "Normal if the statement covers part of the year or pay has other deductions (PF, "
                    "insurance); otherwise check for a second employer or missing months.")
    for tag, title, action in (
        ("business_receipt", "Receipts that look like business or freelance income",
         "Declare them as business/professional income (India: consider 44ADA/44AD), or confirm they are "
         "not income (reimbursements, loans, own transfers)."),
        ("rent_received", "Rent received",
         "Declare rental income under house property / Schedule E / UK property income."),
    ):
        items = classification.by_tag(tag)
        if not items:
            continue
        declared = (profile.business is not None if tag == "business_receipt"
                    else any(h.kind == "let_out" for h in profile.house_properties))
        if not declared:
            result.candidates.append(Candidate("undeclared_income", title, _total(items), ids(items), action))
    for tag in ("interest_savings", "interest_other", "dividend", "medical"):
        medium = [t for t in classification.by_tag(tag) if t.confidence == "medium"]
        if medium:
            result.candidates.append(Candidate(
                "confirm", f"Possible {TAG_TITLE.get(tag, tag).lower()} (category match only)", _total(medium),
                ids(medium), "Confirm and add to the profile if correct."))

    if updates:
        updates["evidence"] = evidence
        result.profile = profile.with_updates(**updates)
    return result


TAG_TITLE = {
    "home_loan_emi": "Home-loan EMI / mortgage payments",
    "education_loan": "Education-loan repayments",
    "rent_paid": "Rent payments",
    "interest_savings": "Savings interest",
    "interest_other": "Deposit interest",
    "dividend": "Dividends",
    "medical": "Medical expenses",
}
