"""Reconcile the return against what third parties reported to the tax authority.

Before filing, a CA matches the client's figures to the Annual Information
Statement / Form 26AS (India), the W-2s and 1099s (US) or the P60 and HMRC
record (UK). The tax department runs the same match automatically; any
income reported by a bank or employer but missing from the return produces
a notice (India s.143(1)(a) adjustment, IRS CP2000, HMRC enquiry). Tax
deducted at source shown there is also credit the taxpayer is owed.

Input: a CSV with columns ``category,amount,tax_deducted,source,reference,date``
(only ``category`` and ``amount`` are required). Categories: ``salary``,
``interest_savings``, ``interest_other``, ``interest``, ``dividends``,
``rent``, ``business``, ``securities_sale``, ``property_sale``,
``advance_tax``, ``self_assessment_tax``, ``cash_deposits``,
``foreign_remittance``, ``other``.
"""

from __future__ import annotations

import csv
import datetime as _dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .model import ZERO, Evidence
from .profile import Payment, TaxProfile

__all__ = ["ReportedItem", "ReportedError", "ReconciliationRow", "ReportedReconciliation",
           "load_reported", "parse_reported", "reconcile_reported", "STATEMENT_NAMES"]

CATEGORIES = ("salary", "interest_savings", "interest_other", "interest", "dividends", "rent", "business",
              "securities_sale", "property_sale", "advance_tax", "self_assessment_tax", "cash_deposits",
              "foreign_remittance", "other")
STATEMENT_NAMES = {"IN": "AIS / Form 26AS", "US": "Forms W-2 and 1099", "UK": "P60 and HMRC records"}


class ReportedError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ReportedItem:
    category: str
    amount: Decimal
    tax_deducted: Decimal = ZERO
    source: str = ""
    reference: str = ""
    date: _dt.date | None = None
    row: int = 0


@dataclass(frozen=True, slots=True)
class ReconciliationRow:
    item: str
    reported: Decimal
    declared: Decimal
    status: str   # match | under_declared | over_declared | not_in_statement | info
    action: str
    sources: tuple[str, ...] = ()

    @property
    def difference(self) -> Decimal:
        return self.reported - self.declared

    def to_dict(self) -> dict[str, object]:
        return {"item": self.item, "reported": str(self.reported), "declared": str(self.declared),
                "difference": str(self.difference), "status": self.status, "action": self.action,
                "sources": list(self.sources)}


@dataclass(slots=True)
class ReportedReconciliation:
    statement: str
    rows: list[ReconciliationRow] = field(default_factory=list)
    credits_applied: Decimal = ZERO
    profile: TaxProfile | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def issues(self) -> list[ReconciliationRow]:
        return [r for r in self.rows if r.status in ("under_declared", "excess_credit")]

    def to_dict(self) -> dict[str, object]:
        return {"statement": self.statement, "rows": [r.to_dict() for r in self.rows],
                "credits_applied": str(self.credits_applied), "issues": len(self.issues),
                "notes": list(self.notes)}


def _amount(text: str, where: str) -> Decimal:
    cleaned = (text or "0").replace(",", "").replace("₹", "").replace("$", "").replace("£", "").strip() or "0"
    try:
        value = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ReportedError(f"{where}: not a number: {text!r}") from exc
    if value < 0:
        raise ReportedError(f"{where}: must not be negative")
    return value


def load_reported(path: str | Path) -> list[ReportedItem]:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ReportedError(f"could not read {path}: {exc}") from exc
    return parse_reported(text, path.name)


def parse_reported(text: str, name: str = "reported.csv") -> list[ReportedItem]:
    """Parse third-party statement CSV text (the format ``load_reported`` reads)."""
    text = text.lstrip("\ufeff")
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames or not {"category", "amount"} <= {f.strip().lower() for f in reader.fieldnames}:
        raise ReportedError(f"{name}: needs at least the columns category,amount")
    items = []
    for number, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        if not any(row.values()):
            continue
        category = row.get("category", "").lower()
        if category not in CATEGORIES:
            raise ReportedError(f"{name} row {number}: unknown category {category!r} "
                                f"(use {', '.join(CATEGORIES)})")
        day = None
        if row.get("date"):
            try:
                day = _dt.date.fromisoformat(row["date"])
            except ValueError as exc:
                raise ReportedError(f"{name} row {number}: date must be YYYY-MM-DD") from exc
        items.append(ReportedItem(
            category=category,
            amount=_amount(row.get("amount", ""), f"{name} row {number} amount"),
            tax_deducted=_amount(row.get("tax_deducted", ""), f"{name} row {number} tax_deducted"),
            source=row.get("source", ""), reference=row.get("reference", ""), date=day, row=number,
        ))
    return items


def _sum(items, *categories) -> tuple[Decimal, tuple[str, ...]]:
    chosen = [i for i in items if i.category in categories]
    return sum((i.amount for i in chosen), ZERO), tuple(i.source or f"row {i.row}" for i in chosen)


def _compare(name: str, reported: Decimal, declared: Decimal, sources, under_action: str) -> ReconciliationRow:
    tolerance = max(Decimal(1), reported * Decimal("0.005"))
    if reported == 0 and declared == 0:
        status, action = "match", ""
    elif reported == 0:
        status, action = "not_in_statement", "Declared but not in the statement: fine if correct; keep proof."
    elif abs(reported - declared) <= tolerance:
        status, action = "match", "Matches."
    elif reported > declared:
        status, action = "under_declared", under_action
    else:
        status, action = "over_declared", ("Declared more than reported. Fine if the statement is incomplete; "
                                           "otherwise check for double counting.")
    return ReconciliationRow(name, reported, declared, status, action, sources)


def reconcile_reported(profile: TaxProfile, items: list[ReportedItem]) -> ReportedReconciliation:
    jur = profile.jurisdiction
    statement = STATEMENT_NAMES.get(jur, "third-party statements")
    result = ReportedReconciliation(statement=statement, profile=profile)
    notice = {"IN": "the CPC will add the difference and may levy tax and interest (s.143(1)(a)); declare it "
                    "or, if the statement is wrong, file feedback on the AIS",
              "US": "the IRS matches 1099s and sends a CP2000 for the difference; include it on the return",
              "UK": "HMRC holds this information; include it or explain the difference"}.get(
        jur, "the tax authority may already have this figure; include it")

    salary_declared = profile.salary.gross if profile.salary else ZERO
    reported, sources = _sum(items, "salary")
    if reported or salary_declared:
        result.rows.append(_compare("Salary", reported, salary_declared, sources,
                                    f"Salary reported is higher: {notice}. A second employer?"))
    interest_declared = (profile.interest_savings or ZERO) + (profile.interest_other or ZERO)
    reported, sources = _sum(items, "interest_savings", "interest_other", "interest")
    if reported or interest_declared:
        result.rows.append(_compare("Interest", reported, interest_declared, sources,
                                    f"Interest reported by banks is higher: {notice}. FD interest accrues "
                                    "yearly even if not paid out."))
    reported, sources = _sum(items, "dividends")
    declared = profile.dividends or ZERO
    if reported or declared:
        result.rows.append(_compare("Dividends", reported, declared, sources, f"Dividends reported are higher: {notice}."))
    reported, sources = _sum(items, "rent")
    declared = sum((h.rent_received for h in profile.house_properties if h.kind == "let_out"), ZERO)
    if reported or declared:
        result.rows.append(_compare("Rent received", reported, declared, sources,
                                    f"Rent reported (e.g. TDS by a tenant) is higher: {notice}."))
    reported, sources = _sum(items, "business")
    declared = profile.business.gross_receipts if profile.business else ZERO
    if reported or declared:
        result.rows.append(_compare("Business / professional receipts", reported, declared, sources,
                                    f"Receipts reported by clients are higher: {notice}."))
    for category, label in (("securities_sale", "Sale of shares / mutual funds"),
                            ("property_sale", "Sale of immovable property")):
        reported, sources = _sum(items, category)
        if not reported:
            continue
        declared = sum((g.proceeds or ZERO for g in profile.capital_gains), ZERO)
        if not profile.capital_gains:
            result.rows.append(ReconciliationRow(label, reported, ZERO, "under_declared",
                                                 f"Sales were reported but no capital gains are declared: compute "
                                                 f"the gain or loss from your broker's statement; {notice}.",
                                                 sources))
        else:
            result.rows.append(_compare(label, reported, declared, sources,
                                        "Sale value reported is higher than the proceeds entered; check every "
                                        "sale is included."))
    for category, label in (("cash_deposits", "Cash deposits (SFT)"), ("foreign_remittance", "Foreign remittances")):
        reported, sources = _sum(items, category)
        if reported:
            result.rows.append(ReconciliationRow(label, reported, ZERO, "info",
                                                 "Reported as a high-value transaction. Keep the source of funds "
                                                 "documented; it is not income by itself.", sources))

    # Tax credits: TDS on salary vs the profile; other TDS/TCS and advance tax claimed as credits.
    salary_tds = sum((i.tax_deducted for i in items if i.category == "salary"), ZERO)
    if any(i.category == "salary" for i in items):
        declared = profile.salary.tax_withheld if profile.salary else ZERO
        row = _compare("Tax withheld on salary", salary_tds, declared, (), "")
        if row.status == "under_declared":  # statement shows more credit than claimed: in the taxpayer's favour
            row = ReconciliationRow(row.item, row.reported, row.declared, "unclaimed_credit",
                                    "More tax was withheld than entered: claim it in the return (it reduces "
                                    "what you owe). Update salary.tax_withheld.", ())
        elif row.status in ("over_declared", "not_in_statement"):
            row = ReconciliationRow(row.item, row.reported, row.declared, "excess_credit",
                                    "Claiming more tax withheld than the statement shows: the excess credit will "
                                    "be refused. Ask the employer to correct their TDS return / W-2.", ())
        result.rows.append(row)
    other_tds = [i for i in items if i.category not in ("salary", "advance_tax", "self_assessment_tax")
                 and i.tax_deducted > 0]
    paid_rows = [i for i in items if i.category in ("advance_tax", "self_assessment_tax")]
    new_payments = list(profile.payments)
    credits = ZERO
    undeclared = {row.item for row in result.rows if row.status == "under_declared" and row.declared == 0}
    category_item = {"interest_savings": "Interest", "interest_other": "Interest", "interest": "Interest",
                     "dividends": "Dividends", "rent": "Rent received", "business": "Business / professional receipts",
                     "securities_sale": "Sale of shares / mutual funds", "property_sale": "Sale of immovable property"}
    held = [i for i in other_tds if category_item.get(i.category) in undeclared]
    other_tds = [i for i in other_tds if i not in held]
    if held:
        amount = sum((i.tax_deducted for i in held), ZERO)
        result.notes.append(f"TDS of {amount} relates to income not yet declared "
                            f"({', '.join(sorted({category_item[i.category] for i in held}))}); it is not claimed. "
                            "Declare the income and the credit follows: claiming TDS without the income makes the "
                            "CPC disallow the credit or add the income.")
    if other_tds and not any(p.kind == "tds" for p in profile.payments):
        for item in other_tds:
            new_payments.append(Payment(item.date, item.tax_deducted, "tds",
                                        Evidence("reported", (), f"{item.category} {item.source}".strip())))
            credits += item.tax_deducted
        result.notes.append(f"Claimed {credits} of tax deducted on non-salary income as shown in the {statement}.")
    if paid_rows:
        reported = sum((i.amount for i in paid_rows), ZERO)
        declared = sum((p.amount for p in profile.payments if p.kind in ("advance", "self_assessment",
                                                                           "estimated", "poa")), ZERO)
        if declared == 0:
            for item in paid_rows:
                kind = "advance" if item.category == "advance_tax" else "self_assessment"
                new_payments.append(Payment(item.date, item.amount, kind,
                                            Evidence("reported", (), item.reference or item.source)))
            credits += reported
            result.notes.append(f"Claimed {reported} of tax paid as shown in the {statement}.")
        else:
            result.rows.append(_compare("Advance / self-assessment tax", reported, declared, (),
                                        "The statement shows more tax paid than entered: add the missing challans."))
    if credits:
        result.credits_applied = credits
        result.profile = profile.with_updates(payments=tuple(new_payments))
    if not result.issues:
        result.notes.append(f"No income in the {statement} is missing from the return.")
    return result
