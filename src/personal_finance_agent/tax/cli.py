"""``personal-finance-agent tax``: the CA's review from the command line.

Examples::

    personal-finance-agent tax --profile examples/tax/india_profile.json \\
        --csv data/sample/tax_india_transactions.csv --reported examples/tax/india_ais.csv
    personal-finance-agent tax compare --profile me.json
    personal-finance-agent tax report --profile me.json --csv bank.pdf -o workpaper.md
    personal-finance-agent tax packs
    personal-finance-agent tax init --jurisdiction IN -o me.json
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from . import DISCLAIMER
from .classify import TAGS
from .profile import ProfileError, TaxProfile, load_profile, profile_from_dict
from .report import build_tax_report, format_money
from .reported import ReportedError, ReportedItem, load_reported
from .rules import RulePackError, available_packs, get_pack

__all__ = ["SECTIONS", "TaxContext", "add_tax_context_args", "register", "tax_context_from_args"]

# section name -> workpaper heading numbers it prints
SECTIONS = {
    "report": None, "compare": ("1",), "compute": ("2", "3"), "bank": ("4",), "reconcile": ("5",),
    "flags": ("6",), "forms": ("7",), "deadlines": ("8",), "advance": ("9",), "plan": ("10",),
    "documents": ("11",),
}
STARTERS = {
    "IN": {"jurisdiction": "IN", "tax_year": "2025-26", "regime": "auto", "age": 30, "resident": True,
           "salary": {"gross": 0, "basic": 0, "hra_received": 0, "professional_tax": 0, "tax_withheld": 0},
           "rent_paid": 0, "metro": False, "parents_senior": False,
           "deductions": {"80C": 0, "80D_self": 0}, "house_properties": [], "capital_gains": [], "payments": []},
    "US": {"jurisdiction": "US", "tax_year": "2025", "filing_status": "single", "age": 30, "dependents": 0,
           "salary": {"gross": 0, "tax_withheld": 0}, "deductions": {"ira": 0, "hsa": 0},
           "capital_gains": [], "payments": [], "prior_year_tax": 0, "prior_year_agi": 0},
    "UK": {"jurisdiction": "UK", "tax_year": "2025-26", "salary": {"gross": 0, "tax_withheld": 0},
           "deductions": {"pension_relief_at_source": 0, "gift_aid": 0}, "capital_gains": [], "payments": []},
}


class TaxCLIError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class TaxContext:
    profile: TaxProfile | None
    reported: tuple[ReportedItem, ...] | None
    today: _dt.date | None


def add_tax_context_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("tax options")
    group.add_argument("--profile", default=None, help="taxpayer profile JSON (see examples/tax/)")
    group.add_argument("--reported", default=None,
                       help="AIS / 26AS / 1099 / P60 figures as CSV (category,amount,tax_deducted,...)")
    group.add_argument("--today", default=None, help="treat this date (YYYY-MM-DD) as today")


def _date(text: str | None) -> _dt.date | None:
    if not text:
        return None
    try:
        return _dt.date.fromisoformat(text)
    except ValueError as exc:
        raise TaxCLIError(f"--today must be YYYY-MM-DD, got {text!r}") from exc


def tax_context_from_args(args: argparse.Namespace) -> TaxContext:
    try:
        profile = load_profile(args.profile) if getattr(args, "profile", None) else None
        reported = tuple(load_reported(args.reported)) if getattr(args, "reported", None) else None
    except (ProfileError, ReportedError) as exc:
        raise TaxCLIError(str(exc)) from exc
    jurisdiction = getattr(args, "jurisdiction", None)
    year = getattr(args, "tax_year", None)
    regime = getattr(args, "regime", None)
    if profile is None and jurisdiction:
        profile = profile_from_dict({"jurisdiction": jurisdiction})
    if profile is not None:
        updates = {}
        if year:
            updates["tax_year"] = year
        if regime:
            updates["regime"] = regime
        if updates:
            profile = profile.with_updates(**updates)
    return TaxContext(profile, reported, _date(getattr(args, "today", None)))


def _sections(markdown: str) -> tuple[str, dict[str, str]]:
    parts = markdown.split("\n## ")
    header = parts[0]
    sections = {}
    for part in parts[1:]:
        number = part.split(".", 1)[0]
        sections[number] = "## " + part
    return header, sections


def _cmd_packs(args: argparse.Namespace) -> int:
    packs = available_packs()
    if args.json:
        print(json.dumps([p.summary() for p in packs], indent=2))
        return 0
    print(f"{'Pack':<12} {'Engine':<8} {'Status':<8} {'Verified':<11} Label")
    for pack in packs:
        print(f"{pack.id:<12} {pack.engine:<8} {pack.status:<8} {pack.verified_on.isoformat():<11} {pack.label}")
    print("\nAdd a country: copy src/personal_finance_agent/tax/packs/TEMPLATE.generic.json into a folder named in "
          "PFA_TAX_PACKS (docs/14_tax_assistant.md, section 3).")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    jurisdiction = (args.jurisdiction or "").upper()
    if jurisdiction not in STARTERS:
        raise TaxCLIError(f"tax init needs --jurisdiction {' / '.join(STARTERS)}")
    text = json.dumps(STARTERS[jurisdiction], indent=2) + "\n"
    if args.output:
        target = Path(args.output)
        if target.exists() and not args.force:
            raise TaxCLIError(f"{target} exists; pass --force to overwrite")
        target.write_text(text, encoding="utf-8")
        print(f"Wrote a starter {jurisdiction} profile to {target}. Fill it in from Form 16 / W-2 / P60.")
    else:
        print(text, end="")
    return 0


def _cmd_classify(args: argparse.Namespace, transactions, context: TaxContext) -> int:
    from .classify import classify_transactions
    jurisdiction = context.profile.jurisdiction if context.profile else (args.jurisdiction or "")
    result = classify_transactions(transactions, jurisdiction)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0
    print(f"{len(result.tagged)} of {len(result.tagged) + result.untagged_count} transactions carry tax meaning.\n")
    for item in result.tagged:
        print(f"  {item.date}  {item.transaction_id:<16} {item.amount:>12} {item.currency}  "
              f"{item.tag:<18} {item.confidence:<6} {item.description}")
    print("\nTotals:")
    for tag, amount in sorted(result.totals().items()):
        print(f"  {TAGS[tag]:<55} {amount}")
    return 0


def run_tax(args: argparse.Namespace, load_transactions, statement_options) -> int:
    section = args.section
    if section == "packs":
        return _cmd_packs(args)
    if section == "init":
        return _cmd_init(args)
    context = tax_context_from_args(args)
    transactions = ()
    if args.csv:
        transactions = load_transactions(args.csv, statement_options).transactions
    if section == "classify":
        if not transactions:
            raise TaxCLIError("tax classify needs --csv")
        return _cmd_classify(args, transactions, context)
    profile = context.profile
    if profile is None:
        from .advisor import default_profile_for
        profile = default_profile_for(transactions) if transactions else None
        if profile is None:
            raise TaxCLIError("give --profile (see examples/tax/ or `tax init`), or --jurisdiction with --csv")
        print(f"No --profile: using {profile.jurisdiction} rules with bank data only (salary unknown).",
              file=sys.stderr)
    try:
        report = build_tax_report(profile, transactions, context.reported, context.today)
    except (RulePackError, ValueError) as exc:
        raise TaxCLIError(str(exc)) from exc
    markdown = report.to_markdown()
    if args.output:
        target = Path(args.output)
        if target.exists() and not args.force:
            raise TaxCLIError(f"{target} exists; pass --force to overwrite")
        target.write_text(markdown if not args.json else json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        print(f"Wrote the {'report' if args.json else 'workpaper'} to {target}", file=sys.stderr)
    if args.json:
        payload = report.to_dict()
        if SECTIONS.get(section):
            keys = {"compare": "comparison", "compute": "computation", "bank": "bank", "reconcile": "reported",
                    "flags": "flags", "forms": "forms", "deadlines": "deadlines", "advance": "advance_tax",
                    "plan": "plan", "documents": "documents"}
            payload = {"pack": payload["pack"], "headline": payload["headline"],
                       keys[section]: payload[keys[section]], "verification": payload["verification"],
                       "disclaimer": DISCLAIMER}
        if not args.output:
            print(json.dumps(payload, indent=2))
    elif not args.output or section != "report":
        wanted = SECTIONS.get(section)
        if wanted is None:
            print(markdown)
        else:
            header, sections = _sections(markdown)
            print(header.rstrip())
            for number in wanted:
                if number in sections:
                    print()
                    print(sections[number].rstrip())
            print(f"\n*{DISCLAIMER}*")
    return 0 if report.trust == "verified" else 3


def register(sub, add_statement_args, handler) -> None:
    tax = sub.add_parser("tax", help="tax computation, forms, deadlines and planning (IN / US / UK / any country)",
                         description="A chartered accountant's pre-filing review: computes tax under every "
                                     "filing position, verifies it independently, and lists forms, deadlines, "
                                     "advance tax, compliance flags and legal savings.")
    tax.add_argument("section", nargs="?", default="report",
                     choices=list(SECTIONS) + ["classify", "packs", "init"],
                     help="what to show (default: report, the full workpaper)")
    tax.add_argument("--csv", default=None, help="bank transactions (CSV or a statement PDF) for the tax year")
    add_tax_context_args(tax)
    tax.add_argument("--jurisdiction", default=None, help="IN, US, UK, AU or a custom pack (if no --profile)")
    tax.add_argument("--tax-year", default=None, help="tax year, e.g. 2025-26 or 2025 (overrides the profile)")
    tax.add_argument("--regime", choices=("auto", "new", "old"), default=None, help="India: force a regime")
    tax.add_argument("-o", "--output", default=None, help="write the workpaper (or JSON with --json) here")
    tax.add_argument("--force", action="store_true", help="overwrite --output if it exists")
    tax.add_argument("--json", action="store_true", help="machine-readable output")
    tax.add_argument("-v", "--verbose", action="store_true", help="log events to stderr")
    tax.add_argument("--log-file", default=None, help="also write events as JSON lines here")
    add_statement_args(tax)
    tax.set_defaults(handler=handler)
