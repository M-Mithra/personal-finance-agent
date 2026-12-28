"""Compliance checks and deadlines: what a CA would raise before filing.

Flags come from the bank data and the profile, each with a severity
(``critical`` / ``high`` / ``medium`` / ``info``), the rule behind it, the
transactions involved and a concrete action. They describe obligations and
reporting rules so the taxpayer can comply; nothing here helps avoid
reporting.

Deadlines come from the rule pack and are dated relative to ``today``.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from .classify import Classification, TaggedTransaction, ids
from .derive import BankDerivation
from .model import ZERO, TaxComputation
from .profile import TaxProfile
from .rules import RulePack

__all__ = ["Flag", "DeadlineStatus", "compliance_flags", "deadline_status", "SEVERITY_ORDER"]

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "info": 3}


@dataclass(frozen=True, slots=True)
class Flag:
    severity: str
    title: str
    detail: str
    action: str
    rule: str = ""
    amount: Decimal | None = None
    transaction_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {"severity": self.severity, "title": self.title, "detail": self.detail, "action": self.action,
                "rule": self.rule, "amount": None if self.amount is None else str(self.amount),
                "transaction_ids": list(self.transaction_ids)}


@dataclass(frozen=True, slots=True)
class DeadlineStatus:
    key: str
    label: str
    date: _dt.date
    kind: str
    days_left: int
    status: str   # passed | due_soon | upcoming
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"key": self.key, "label": self.label, "date": self.date.isoformat(), "kind": self.kind,
                "days_left": self.days_left, "status": self.status, "note": self.note}


def _total(items: Sequence[TaggedTransaction]) -> Decimal:
    return sum((i.amount for i in items), ZERO)


def deadline_status(pack: RulePack, today: _dt.date, *, soon_days: int = 30) -> list[DeadlineStatus]:
    result = []
    for deadline in sorted(pack.deadlines, key=lambda d: d.date):
        days = (deadline.date - today).days
        status = "passed" if days < 0 else ("due_soon" if days <= soon_days else "upcoming")
        result.append(DeadlineStatus(deadline.key, deadline.label, deadline.date, deadline.kind, days, status,
                                     deadline.note))
    return result


def _india_flags(profile: TaxProfile, pack: RulePack, comp: TaxComputation, classification: Classification,
                 today: _dt.date) -> list[Flag]:
    rules = pack.params["compliance"]
    flags: list[Flag] = []
    deposits = classification.by_tag("cash_deposit")
    if deposits:
        total = _total(deposits)
        big = [d for d in deposits if d.amount >= Decimal(rules["cash_receipt_269st"])]
        if total >= Decimal(rules["sft_cash_deposit_savings"]):
            flags.append(Flag("high", "Cash deposits of Rs 10 lakh or more in the year",
                              f"Cash deposits total {total}. Banks report this to the department (SFT), and it "
                              "appears in your AIS.", "Keep evidence of the source (withdrawals, sale deeds, "
                              "gifts with deeds). Unexplained deposits can be taxed at 60% plus surcharge "
                              "(s.68/69A with s.115BBE).", "SFT / s.285BA", total, ids(deposits)))
        elif big:
            flags.append(Flag("medium", "Large cash deposit", f"{len(big)} cash deposit(s) of Rs 2 lakh or more "
                              f"(total {_total(big)}).", "Document where the cash came from. If it was received "
                              "from one person for one transaction, receiving Rs 2 lakh or more in cash breaches "
                              "s.269ST (penalty equal to the amount).", "s.269ST", _total(big), ids(big)))
    withdrawals = classification.by_tag("cash_withdrawal")
    if withdrawals and _total(withdrawals) > Decimal(rules["cash_withdrawal_194n_nonfiler"]):
        flags.append(Flag("medium", "Cash withdrawals above Rs 20 lakh", "Banks deduct 2% TDS u/s 194N for "
                          "people who have not filed returns (above Rs 1 crore for filers).", "File returns on time "
                          "and claim any 194N TDS as credit.", "s.194N", _total(withdrawals), ids(withdrawals)))
    remittances = [t for t in classification.by_tag("foreign_remittance") if t.direction != "income"]
    if remittances:
        total = _total(remittances)
        threshold = Decimal(rules["lrs_tcs_threshold"])
        if total > threshold:
            excess = total - threshold
            tcs = excess * Decimal(rules["lrs_tcs_pct"]) / 100
            flags.append(Flag("high", "Foreign remittances above Rs 10 lakh (LRS)",
                              f"Remittances total {total}. TCS of {rules['lrs_tcs_pct']}% applies to the "
                              f"{excess} above Rs 10 lakh (about {tcs}; 5% for education or medical costs, nil "
                              "for education funded by a loan).",
                              "Claim the TCS shown in Form 26AS as a credit in your return.", "s.206C(1G)", total,
                              ids(remittances)))
        else:
            flags.append(Flag("info", "Foreign remittance under LRS", f"Remittances total {total}, under the "
                              "Rs 10 lakh TCS threshold.", "If the money bought foreign assets (shares, property, "
                              "accounts), report them in Schedule FA, which needs ITR-2 or ITR-3.", "LRS / Schedule FA",
                              total, ids(remittances)))
    crypto = classification.by_tag("crypto")
    if crypto:
        flags.append(Flag("high", "Crypto (virtual digital asset) transactions",
                          f"{len(crypto)} exchange transfer(s) totalling {_total(crypto)}. Gains are taxed at 30% "
                          "(s.115BBH) with no deduction except cost and no set-off of losses; 1% TDS u/s 194S.",
                          "Report each transfer in Schedule VDA with the exchange's statement; claim 194S TDS.",
                          "s.115BBH", _total(crypto), ids(crypto)))
    rent = classification.by_tag("rent_paid")
    if rent:
        monthly = max(r.amount for r in rent)
        if monthly > Decimal(rules["rent_194ib_monthly"]):
            flags.append(Flag("high", "Rent above Rs 50,000 a month: you must deduct TDS",
                              f"Monthly rent up to {monthly}. Tenants paying more than Rs 50,000 a month must "
                              f"deduct {rules['rent_194ib_pct']}% TDS u/s 194-IB and file Form 26QC.",
                              "Deduct TDS (once a year or at the end of the tenancy), deposit it with Form 26QC "
                              "and give the landlord Form 16C.", "s.194-IB", monthly, ids(rent)))
    if comp.regime == "old" and profile.rent_paid and profile.salary and not profile.salary.hra_received:
        flags.append(Flag("medium", "Rent paid but no HRA in salary", "Without HRA, rent can be deducted u/s 80GG "
                          "(up to Rs 5,000 a month) if you, your spouse and children own no house where you live "
                          "and work.", "Check eligibility and file Form 10BA.", "s.80GG", profile.rent_paid))
    refunds = classification.by_tag("tax_refund")
    if refunds:
        flags.append(Flag("info", "Income-tax refund received", f"Refunds total {_total(refunds)}. The refund "
                          "itself is not income, but interest on it (s.244A) is taxable in the year received.",
                          "Declare the refund interest (shown in AIS) under other sources.", "s.244A",
                          _total(refunds), ids(refunds)))
    return flags


def _us_flags(profile: TaxProfile, pack: RulePack, comp: TaxComputation, classification: Classification,
              today: _dt.date) -> list[Flag]:
    flags: list[Flag] = []
    threshold = Decimal(pack.params.get("cash_reporting", {}).get("ctr_threshold", 10000))
    deposits = classification.by_tag("cash_deposit")
    large = [d for d in deposits if d.amount > threshold]
    if large:
        flags.append(Flag("info", "Cash deposits over $10,000", "Banks file a Currency Transaction Report for "
                          "these. That is routine and not a tax problem by itself.", "Keep records of where the "
                          "cash came from.", "31 CFR 1010.311", _total(large), ids(large)))
    near = sorted((d for d in deposits if threshold * Decimal("0.8") <= d.amount <= threshold), key=lambda d: d.date)
    for first, second in zip(near, near[1:]):
        if (second.date - first.date).days <= 10:
            flags.append(Flag("high", "Repeated cash deposits just under $10,000",
                              "Deposits close together just below the reporting threshold look like "
                              "'structuring', which is a federal crime even when the money is legitimate.",
                              "Deposit cash in the amounts you actually have; never split deposits to avoid a "
                              "report.", "31 U.S.C. 5324", first.amount + second.amount,
                              (first.transaction_id, second.transaction_id)))
            break
    if classification.by_tag("crypto"):
        items = classification.by_tag("crypto")
        flags.append(Flag("high", "Digital-asset transactions", "Answer 'Yes' to the digital-asset question on "
                          "Form 1040 and report each sale or exchange on Form 8949; brokers issue Form 1099-DA.",
                          "Collect cost basis from the exchange for every disposal.", "IRC 1001 / 6045",
                          _total(items), ids(items)))
    if classification.by_tag("foreign_remittance") or profile.foreign_assets:
        items = classification.by_tag("foreign_remittance")
        flags.append(Flag("medium", "Foreign accounts or transfers", "If your foreign accounts together exceeded "
                          "$10,000 at any time, file an FBAR (FinCEN 114); larger holdings also need Form 8938.",
                          "Total your foreign account balances at their highest point in the year.", "31 CFR 1010.350",
                          _total(items) if items else None, ids(items)))
    return flags


def _uk_flags(profile: TaxProfile, pack: RulePack, comp: TaxComputation, classification: Classification,
              today: _dt.date) -> list[Flag]:
    flags: list[Flag] = []
    if classification.by_tag("crypto"):
        items = classification.by_tag("crypto")
        flags.append(Flag("high", "Cryptoasset disposals", "Disposals are subject to CGT; exchanges report to HMRC "
                          "under the OECD crypto reporting framework from 2026.", "Work out gains with the "
                          "pooling rules and report them if over the annual exempt amount.", "TCGA 1992",
                          _total(items), ids(items)))
    adjusted = comp.gross_income
    if Decimal(100000) < adjusted <= Decimal(125140):
        flags.append(Flag("medium", "Income in the 60% band (£100,000 to £125,140)", "Each £1 over £100,000 "
                          "removes 50p of personal allowance.", "Pension contributions or Gift Aid reduce "
                          "adjusted net income; see the planner.", "ITA 2007 s.35", adjusted))
    return flags


def compliance_flags(profile: TaxProfile, pack: RulePack, comp: TaxComputation,
                     derivation: BankDerivation | None, today: _dt.date) -> list[Flag]:
    classification = derivation.classification if derivation else Classification()
    flags: list[Flag] = []
    if derivation:
        where = {"india": ("Clients deducting TDS u/s 194J report these in your AIS.", "s.28 / s.44ADA"),
                 "us": ("Payment platforms report these on Forms 1099-NEC / 1099-K.", "IRC 61 / Schedule C"),
                 "uk": ("Above the £1,000 trading allowance you must register for Self Assessment by 5 October.",
                        "ITTOIA 2005 s.783A")}.get(pack.engine, ("", ""))
        for candidate in derivation.candidates:
            if candidate.kind == "undeclared_income":
                flags.append(Flag("critical", candidate.title, f"{candidate.amount} received with no matching "
                                  f"income in the profile. {where[0]}".strip(), candidate.action, where[1],
                                  candidate.amount, candidate.transaction_ids))
    if pack.engine == "india":
        flags += _india_flags(profile, pack, comp, classification, today)
    elif pack.engine == "us":
        flags += _us_flags(profile, pack, comp, classification, today)
    elif pack.engine == "uk":
        flags += _uk_flags(profile, pack, comp, classification, today)
    for warning in comp.warnings:
        flags.append(Flag("medium", "Computation note", warning, "Review before filing."))
    flags.sort(key=lambda f: SEVERITY_ORDER[f.severity])
    return flags
