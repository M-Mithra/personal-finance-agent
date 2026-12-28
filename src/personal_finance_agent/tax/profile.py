"""The taxpayer profile: the facts a tax return needs that bank data can't show.

A bank statement shows *net* pay, not gross salary; it can't show age,
residency, regime choice, TDS deducted by an employer, or a capital-gains
statement. Those come from the taxpayer (Form 16, W-2, P60, broker
statements). The profile holds them, in the jurisdiction's own terms, and
records the source of every figure so the computation can cite it.

Profiles are plain JSON (see ``examples/tax/*.json``). Unknown keys are
rejected so a typo like ``"salery"`` doesn't silently drop income.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .model import ZERO, Evidence

__all__ = [
    "Business",
    "CapitalGain",
    "HouseProperty",
    "Payment",
    "ProfileError",
    "Salary",
    "TaxProfile",
    "load_profile",
    "profile_from_dict",
]

CAPITAL_GAIN_KINDS = (
    # India
    "stcg_111a", "ltcg_112a", "ltcg_112", "stcg_normal",
    # US
    "short_term", "long_term",
    # UK / generic
    "gain",
)


class ProfileError(ValueError):
    """The profile is malformed."""


def _decimal(value: Any, where: str, *, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float) and value != value:
        raise ProfileError(f"{where}: expected a number, got {value!r}")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ProfileError(f"{where}: expected a number, got {value!r}") from exc
    if not result.is_finite():
        raise ProfileError(f"{where}: expected a finite number")
    if result < 0 and not allow_negative:
        raise ProfileError(f"{where}: must not be negative")
    return result


def _optional(raw: dict[str, Any], key: str, where: str, **kw) -> Decimal | None:
    value = raw.get(key)
    return None if value is None else _decimal(value, f"{where}.{key}", **kw)


def _check_keys(raw: dict[str, Any], allowed: set[str], where: str) -> None:
    if not isinstance(raw, dict):
        raise ProfileError(f"{where}: expected an object")
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ProfileError(f"{where}: unknown field(s) {', '.join(unknown)} "
                           f"(allowed: {', '.join(sorted(allowed))})")


@dataclass(frozen=True, slots=True)
class Salary:
    """Employment income for the year, from Form 16 / W-2 / P60."""

    gross: Decimal = ZERO
    basic: Decimal | None = None          # IN: basic + DA, for HRA and NPS limits
    hra_received: Decimal = ZERO          # IN
    professional_tax: Decimal = ZERO      # IN s.16(iii)
    employer_retirement: Decimal = ZERO   # IN 80CCD(2) employer NPS; US/UK info only
    tax_withheld: Decimal = ZERO          # TDS / federal withholding / PAYE
    employee_retirement: Decimal = ZERO   # IN: employee EPF (counts in 80C); UK: net pay pension
    employer: str = ""


@dataclass(frozen=True, slots=True)
class HouseProperty:
    """A property: ``self_occupied`` or ``let_out``."""

    kind: str = "self_occupied"
    rent_received: Decimal = ZERO
    municipal_tax: Decimal = ZERO
    loan_interest: Decimal = ZERO
    expenses: Decimal = ZERO  # UK/US: allowable letting costs
    label: str = ""


@dataclass(frozen=True, slots=True)
class Business:
    """Self-employment / business / profession."""

    gross_receipts: Decimal = ZERO
    expenses: Decimal | None = None
    scheme: str | None = None          # IN: 44AD / 44ADA presumptive
    digital_receipts_pct: Decimal = Decimal(100)  # share received through banks / digital modes
    nature: str = ""                   # "profession" or "business"
    audit_required: bool = False

    @property
    def net_profit(self) -> Decimal | None:
        if self.expenses is None:
            return None
        return self.gross_receipts - self.expenses


@dataclass(frozen=True, slots=True)
class CapitalGain:
    kind: str
    gain: Decimal  # may be negative (a loss)
    asset: str = ""
    proceeds: Decimal | None = None
    acquired_before: str = ""  # IN: e.g. "2024-07-23" for the indexation option


@dataclass(frozen=True, slots=True)
class Payment:
    date: _dt.date | None
    amount: Decimal
    kind: str = "advance"  # advance | self_assessment | estimated | poa | tcs
    evidence: Evidence = Evidence("profile")


@dataclass(frozen=True, slots=True)
class TaxProfile:
    jurisdiction: str
    tax_year: str | None = None
    regime: str = "auto"            # IN: new | old | auto
    filing_status: str = "single"   # US: single | mfj | mfs | hoh
    age: int = 30
    spouse_age: int | None = None
    resident: bool = True
    salary: Salary | None = None
    interest_savings: Decimal | None = None   # bank savings interest (IN 80TTA)
    interest_other: Decimal | None = None     # deposits, bonds
    dividends: Decimal | None = None
    qualified_dividends: Decimal | None = None  # US
    other_income: Decimal = ZERO
    pension_income: Decimal = ZERO
    house_properties: tuple[HouseProperty, ...] = ()
    business: Business | None = None
    capital_gains: tuple[CapitalGain, ...] = ()
    deductions: dict[str, Decimal] = field(default_factory=dict)
    rent_paid: Decimal = ZERO
    metro: bool = False
    payments: tuple[Payment, ...] = ()
    tcs: Decimal = ZERO
    dependents: int = 0             # US: qualifying children under 17
    parents_senior: bool = False    # IN 80D
    hsa_family: bool = False        # US
    prior_year_tax: Decimal | None = None
    prior_year_agi: Decimal | None = None
    foreign_assets: bool = False
    foreign_income: bool = False
    director: bool = False
    unlisted_shares: bool = False
    agricultural_income: Decimal = ZERO
    slab_set: str | None = None     # generic engine
    name: str = ""
    evidence: dict[str, Evidence] = field(default_factory=dict)

    def source(self, key: str) -> Evidence:
        """Evidence for a field path such as ``interest_savings`` or ``deductions.80C``."""
        return self.evidence.get(key, Evidence("profile"))

    @property
    def total_payments(self) -> Decimal:
        return sum((p.amount for p in self.payments), ZERO)

    @property
    def tax_withheld(self) -> Decimal:
        return self.salary.tax_withheld if self.salary else ZERO

    def with_updates(self, **changes: Any) -> "TaxProfile":
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        return _to_jsonable(self)


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, Evidence):
        return value.to_dict()
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_jsonable(v) for k, v in value.items()}
    if hasattr(value, "__dataclass_fields__"):
        return {f.name: _to_jsonable(getattr(value, f.name)) for f in fields(value)
                if getattr(value, f.name) not in (None, "", (), {})}
    return value


_SALARY_KEYS = {"gross", "basic", "hra_received", "professional_tax", "employer_retirement",
                "tax_withheld", "tds", "employee_retirement", "employer"}
_HOUSE_KEYS = {"kind", "rent_received", "municipal_tax", "loan_interest", "expenses", "label"}
_BUSINESS_KEYS = {"gross_receipts", "expenses", "scheme", "digital_receipts_pct", "nature", "audit_required"}
_GAIN_KEYS = {"kind", "gain", "asset", "proceeds", "acquired_before"}
_PAYMENT_KEYS = {"date", "amount", "kind"}
_TOP_KEYS = {
    "jurisdiction", "tax_year", "regime", "filing_status", "age", "spouse_age", "resident",
    "salary", "interest_savings", "interest_other", "dividends", "qualified_dividends",
    "other_income", "pension_income", "house_properties", "business", "capital_gains",
    "deductions", "rent_paid", "metro", "payments", "tcs", "dependents", "parents_senior",
    "hsa_family", "prior_year_tax", "prior_year_agi", "foreign_assets", "foreign_income",
    "director", "unlisted_shares", "agricultural_income", "slab_set", "name", "notes",
}
FILING_STATUSES = ("single", "mfj", "mfs", "hoh")


def _bool(raw: dict[str, Any], key: str, where: str, default: bool = False) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ProfileError(f"{where}.{key}: expected true or false")
    return value


def profile_from_dict(raw: dict[str, Any]) -> TaxProfile:
    """Validate a profile dictionary (as parsed from JSON)."""
    _check_keys(raw, _TOP_KEYS, "profile")
    if not raw.get("jurisdiction"):
        raise ProfileError("profile.jurisdiction is required (e.g. IN, US, UK, AU)")
    where = "profile"

    salary = None
    if raw.get("salary") is not None:
        s = raw["salary"]
        _check_keys(s, _SALARY_KEYS, "profile.salary")
        withheld = s.get("tax_withheld", s.get("tds", 0))
        salary = Salary(
            gross=_decimal(s.get("gross", 0), "profile.salary.gross"),
            basic=_optional(s, "basic", "profile.salary"),
            hra_received=_decimal(s.get("hra_received", 0), "profile.salary.hra_received"),
            professional_tax=_decimal(s.get("professional_tax", 0), "profile.salary.professional_tax"),
            employer_retirement=_decimal(s.get("employer_retirement", 0), "profile.salary.employer_retirement"),
            tax_withheld=_decimal(withheld, "profile.salary.tax_withheld"),
            employee_retirement=_decimal(s.get("employee_retirement", 0), "profile.salary.employee_retirement"),
            employer=str(s.get("employer", "")),
        )

    houses = []
    for index, h in enumerate(raw.get("house_properties", []) or []):
        path = f"profile.house_properties[{index}]"
        _check_keys(h, _HOUSE_KEYS, path)
        kind = h.get("kind", "self_occupied")
        if kind not in ("self_occupied", "let_out"):
            raise ProfileError(f"{path}.kind: use self_occupied or let_out")
        houses.append(HouseProperty(
            kind=kind,
            rent_received=_decimal(h.get("rent_received", 0), f"{path}.rent_received"),
            municipal_tax=_decimal(h.get("municipal_tax", 0), f"{path}.municipal_tax"),
            loan_interest=_decimal(h.get("loan_interest", 0), f"{path}.loan_interest"),
            expenses=_decimal(h.get("expenses", 0), f"{path}.expenses"),
            label=str(h.get("label", "")),
        ))

    business = None
    if raw.get("business") is not None:
        b = raw["business"]
        _check_keys(b, _BUSINESS_KEYS, "profile.business")
        scheme = b.get("scheme")
        if scheme is not None and scheme not in ("44AD", "44ADA"):
            raise ProfileError("profile.business.scheme: use 44AD, 44ADA or null")
        digital = _decimal(b.get("digital_receipts_pct", 100), "profile.business.digital_receipts_pct")
        if digital > 100:
            raise ProfileError("profile.business.digital_receipts_pct: must be 0-100")
        business = Business(
            gross_receipts=_decimal(b.get("gross_receipts", 0), "profile.business.gross_receipts"),
            expenses=_optional(b, "expenses", "profile.business"),
            scheme=scheme,
            digital_receipts_pct=digital,
            nature=str(b.get("nature", "")),
            audit_required=_bool(b, "audit_required", "profile.business"),
        )

    gains = []
    for index, g in enumerate(raw.get("capital_gains", []) or []):
        path = f"profile.capital_gains[{index}]"
        _check_keys(g, _GAIN_KEYS, path)
        kind = g.get("kind")
        if kind not in CAPITAL_GAIN_KINDS:
            raise ProfileError(f"{path}.kind: use one of {', '.join(CAPITAL_GAIN_KINDS)}")
        gains.append(CapitalGain(
            kind=kind,
            gain=_decimal(g.get("gain", 0), f"{path}.gain", allow_negative=True),
            asset=str(g.get("asset", "")),
            proceeds=_optional(g, "proceeds", path),
            acquired_before=str(g.get("acquired_before", "")),
        ))

    deductions: dict[str, Decimal] = {}
    raw_deductions = raw.get("deductions", {}) or {}
    if not isinstance(raw_deductions, dict):
        raise ProfileError("profile.deductions: expected an object of code: amount")
    for code, amount in raw_deductions.items():
        deductions[str(code)] = _decimal(amount, f"profile.deductions.{code}")

    payments = []
    for index, p in enumerate(raw.get("payments", []) or []):
        path = f"profile.payments[{index}]"
        _check_keys(p, _PAYMENT_KEYS, path)
        day = None
        if p.get("date"):
            try:
                day = _dt.date.fromisoformat(str(p["date"]))
            except ValueError as exc:
                raise ProfileError(f"{path}.date: use YYYY-MM-DD") from exc
        payments.append(Payment(day, _decimal(p.get("amount", 0), f"{path}.amount"),
                                str(p.get("kind", "advance"))))

    filing_status = str(raw.get("filing_status", "single")).lower()
    if filing_status not in FILING_STATUSES:
        raise ProfileError(f"profile.filing_status: use one of {', '.join(FILING_STATUSES)}")
    regime = str(raw.get("regime", "auto")).lower()
    age = raw.get("age", 30)
    if isinstance(age, bool) or not isinstance(age, int) or not 0 <= age <= 130:
        raise ProfileError("profile.age: expected a whole number of years")
    dependents = raw.get("dependents", 0)
    if isinstance(dependents, bool) or not isinstance(dependents, int) or dependents < 0:
        raise ProfileError("profile.dependents: expected a whole number")

    return TaxProfile(
        jurisdiction=str(raw["jurisdiction"]).upper(),
        tax_year=None if raw.get("tax_year") is None else str(raw["tax_year"]),
        regime=regime,
        filing_status=filing_status,
        age=age,
        spouse_age=raw.get("spouse_age"),
        resident=_bool(raw, "resident", where, True),
        salary=salary,
        interest_savings=_optional(raw, "interest_savings", where),
        interest_other=_optional(raw, "interest_other", where),
        dividends=_optional(raw, "dividends", where),
        qualified_dividends=_optional(raw, "qualified_dividends", where),
        other_income=_decimal(raw.get("other_income", 0), "profile.other_income"),
        pension_income=_decimal(raw.get("pension_income", 0), "profile.pension_income"),
        house_properties=tuple(houses),
        business=business,
        capital_gains=tuple(gains),
        deductions=deductions,
        rent_paid=_decimal(raw.get("rent_paid", 0), "profile.rent_paid"),
        metro=_bool(raw, "metro", where),
        payments=tuple(payments),
        tcs=_decimal(raw.get("tcs", 0), "profile.tcs"),
        dependents=dependents,
        parents_senior=_bool(raw, "parents_senior", where),
        hsa_family=_bool(raw, "hsa_family", where),
        prior_year_tax=_optional(raw, "prior_year_tax", where),
        prior_year_agi=_optional(raw, "prior_year_agi", where),
        foreign_assets=_bool(raw, "foreign_assets", where),
        foreign_income=_bool(raw, "foreign_income", where),
        director=_bool(raw, "director", where),
        unlisted_shares=_bool(raw, "unlisted_shares", where),
        agricultural_income=_decimal(raw.get("agricultural_income", 0), "profile.agricultural_income"),
        slab_set=raw.get("slab_set"),
        name=str(raw.get("name", "")),
    )


def load_profile(path: str | Path) -> TaxProfile:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ProfileError(f"could not read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ProfileError(f"{path} is not valid JSON: {exc}") from exc
    return profile_from_dict(raw)
