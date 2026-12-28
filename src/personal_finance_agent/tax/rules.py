"""Versioned tax rule packs.

Tax law is data that changes every year, so rates, thresholds, caps and
deadlines live in JSON *rule packs* (``tax/packs/*.json``), one per
jurisdiction and tax year, never in code. Each pack records the law it
implements, the date its figures were last verified, and the sources they
were checked against, so every computation can say which rules it used.

A pack names the ``engine`` that interprets it:

- ``india``: Indian income tax for individuals (old and new regimes),
- ``us``: US federal individual income tax (Form 1040),
- ``uk``: UK income tax and National Insurance (England, Wales, NI),
- ``generic``: progressive slabs, flat deductions, offsets and levies.
  Any other country can be added by writing a generic pack; see
  ``docs/14_tax_assistant.md`` and ``packs/TEMPLATE.generic.json``.

Extra packs can be loaded from a directory given by the ``PFA_TAX_PACKS``
environment variable, so a user can add a country without changing code.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

__all__ = [
    "PACK_DIR",
    "ENGINES",
    "RulePack",
    "RulePackError",
    "Deadline",
    "available_packs",
    "get_pack",
    "latest_pack",
    "load_pack_file",
    "slabs_from",
]

PACK_DIR = Path(__file__).with_name("packs")
ENGINES = ("india", "us", "uk", "generic")
_REQUIRED = ("id", "engine", "jurisdiction", "country", "tax_year", "label", "currency",
             "period", "law", "verified_on", "sources", "params")


class RulePackError(ValueError):
    """A rule pack is missing, malformed, or not found."""


@dataclass(frozen=True, slots=True)
class Deadline:
    """A dated compliance event (filing, payment, installment)."""

    key: str
    label: str
    date: _dt.date
    kind: str = "filing"  # filing | payment | installment | registration
    applies_to: str = "all"
    note: str = ""
    share_pct: Decimal | None = None  # cumulative installment share, if any

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "key": self.key, "label": self.label, "date": self.date.isoformat(),
            "kind": self.kind, "applies_to": self.applies_to,
        }
        if self.note:
            result["note"] = self.note
        if self.share_pct is not None:
            result["share_pct"] = str(self.share_pct)
        return result


@dataclass(frozen=True, slots=True)
class RulePack:
    """One jurisdiction-year of tax rules."""

    id: str
    engine: str
    jurisdiction: str
    country: str
    tax_year: str
    label: str
    currency: str
    start: _dt.date
    end: _dt.date
    law: str
    verified_on: _dt.date
    sources: tuple[dict[str, str], ...]
    params: dict[str, Any]
    status: str = "final"
    notes: tuple[str, ...] = ()
    deadlines: tuple[Deadline, ...] = ()
    sections: dict[str, str] = field(default_factory=dict)
    path: str = ""

    def section(self, code: str) -> str:
        """Display name for a legal provision in this year's law.

        Packs for India's Income-tax Act, 2025 map old familiar codes
        (``80C``) to the new section numbers (``s.123 (old 80C)``).
        """
        return self.sections.get(code, code)

    def contains(self, day: _dt.date) -> bool:
        return self.start <= day <= self.end

    def summary(self) -> dict[str, object]:
        return {
            "id": self.id,
            "engine": self.engine,
            "jurisdiction": self.jurisdiction,
            "country": self.country,
            "tax_year": self.tax_year,
            "label": self.label,
            "currency": self.currency,
            "period": [self.start.isoformat(), self.end.isoformat()],
            "law": self.law,
            "verified_on": self.verified_on.isoformat(),
            "status": self.status,
            "sources": list(self.sources),
            "notes": list(self.notes),
            "regimes": list(self.regimes()),
            "filing_statuses": list(self.params.get("filing_statuses", {}).keys()),
        }

    def regimes(self) -> tuple[str, ...]:
        return tuple(self.params.get("regimes", {}).keys())


def _date(value: object, where: str) -> _dt.date:
    try:
        return _dt.date.fromisoformat(str(value))
    except ValueError as exc:
        raise RulePackError(f"{where}: invalid date {value!r}") from exc


def slabs_from(rows: list[list[Any]], where: str) -> tuple[tuple[Decimal, Decimal | None, Decimal], ...]:
    """Validate ``[[lower, upper|null, rate%], ...]`` into a contiguous schedule."""
    if not rows:
        raise RulePackError(f"{where}: empty slab schedule")
    result = []
    expected_lower = Decimal(0)
    for index, row in enumerate(rows):
        if len(row) != 3:
            raise RulePackError(f"{where}[{index}]: expected [lower, upper, rate]")
        lower = Decimal(str(row[0]))
        upper = None if row[1] is None else Decimal(str(row[1]))
        rate = Decimal(str(row[2]))
        if lower != expected_lower:
            raise RulePackError(f"{where}[{index}]: starts at {lower}, expected {expected_lower}")
        if upper is not None and upper <= lower:
            raise RulePackError(f"{where}[{index}]: upper {upper} must exceed lower {lower}")
        if upper is None and index != len(rows) - 1:
            raise RulePackError(f"{where}[{index}]: only the last slab may be open-ended")
        if not Decimal(0) <= rate <= Decimal(100):
            raise RulePackError(f"{where}[{index}]: rate {rate} outside 0-100")
        result.append((lower, upper, rate))
        expected_lower = upper if upper is not None else expected_lower
    if result[-1][1] is not None:
        raise RulePackError(f"{where}: the last slab must be open-ended (upper null)")
    return tuple(result)


def _validate_slab_tables(node: Any, where: str) -> None:
    """Every ``slabs``/``bands`` table anywhere in params must be well formed."""
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{where}.{key}"
            if key in ("slabs", "brackets") and isinstance(value, dict):
                for name, rows in value.items():
                    slabs_from(rows, f"{path}.{name}")
            elif key in ("slabs", "brackets") and isinstance(value, list):
                slabs_from(value, path)
            else:
                _validate_slab_tables(value, path)


def load_pack_file(path: str | Path) -> RulePack:
    """Load and validate one pack file."""
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    except (OSError, json.JSONDecodeError) as exc:
        raise RulePackError(f"{path.name}: {exc}") from exc
    return pack_from_dict(raw, where=path.name, path=str(path))


def pack_from_dict(raw: dict[str, Any], *, where: str = "pack", path: str = "") -> RulePack:
    missing = [key for key in _REQUIRED if key not in raw]
    if missing:
        raise RulePackError(f"{where}: missing {', '.join(missing)}")
    if raw["engine"] not in ENGINES:
        raise RulePackError(f"{where}: unknown engine {raw['engine']!r} (use one of {', '.join(ENGINES)})")
    period = raw["period"]
    start, end = _date(period.get("start"), f"{where}.period.start"), _date(period.get("end"), f"{where}.period.end")
    if end <= start:
        raise RulePackError(f"{where}: period ends before it starts")
    _validate_slab_tables(raw["params"], f"{where}.params")
    deadlines = tuple(
        Deadline(
            key=str(item["key"]),
            label=str(item["label"]),
            date=_date(item["date"], f"{where}.deadlines.{item.get('key')}"),
            kind=str(item.get("kind", "filing")),
            applies_to=str(item.get("applies_to", "all")),
            note=str(item.get("note", "")),
            share_pct=None if item.get("share_pct") is None else Decimal(str(item["share_pct"])),
        )
        for item in raw.get("deadlines", [])
    )
    return RulePack(
        id=str(raw["id"]),
        engine=str(raw["engine"]),
        jurisdiction=str(raw["jurisdiction"]).upper(),
        country=str(raw["country"]),
        tax_year=str(raw["tax_year"]),
        label=str(raw["label"]),
        currency=str(raw["currency"]).upper(),
        start=start,
        end=end,
        law=str(raw["law"]),
        verified_on=_date(raw["verified_on"], f"{where}.verified_on"),
        sources=tuple(dict(s) for s in raw["sources"]),
        params=raw["params"],
        status=str(raw.get("status", "final")),
        notes=tuple(str(n) for n in raw.get("notes", [])),
        deadlines=deadlines,
        sections={str(k): str(v) for k, v in raw.get("sections", {}).items()},
        path=path,
    )


def _pack_dirs() -> list[Path]:
    dirs = [PACK_DIR]
    extra = os.environ.get("PFA_TAX_PACKS")
    if extra:
        dirs.extend(Path(p) for p in extra.split(os.pathsep) if p)
    return dirs


@lru_cache(maxsize=8)
def _load_all(dirs: tuple[str, ...]) -> dict[str, RulePack]:
    packs: dict[str, RulePack] = {}
    for directory in dirs:
        folder = Path(directory)
        if not folder.is_dir():
            continue
        for file in sorted(folder.glob("*.json")):
            if file.name.startswith("TEMPLATE"):
                continue
            pack = load_pack_file(file)
            packs[pack.id] = pack  # later directories override built-ins
    return packs


def available_packs() -> list[RulePack]:
    """All packs, sorted by jurisdiction then tax year."""
    packs = _load_all(tuple(str(d) for d in _pack_dirs())).values()
    return sorted(packs, key=lambda p: (p.jurisdiction, p.start))


def get_pack(jurisdiction: str, tax_year: str | None = None) -> RulePack:
    """Find a pack by jurisdiction and tax year (or pack id).

    ``tax_year`` may be the pack's ``tax_year`` (``2025-26``, ``2026``) or its
    id (``IN-2025-26``). Without one, the latest pack is returned.
    """
    jurisdiction = jurisdiction.upper()
    packs = [p for p in available_packs() if p.jurisdiction == jurisdiction]
    if not packs:
        known = sorted({p.jurisdiction for p in available_packs()})
        raise RulePackError(
            f"no rule pack for jurisdiction {jurisdiction!r} (available: {', '.join(known)}). "
            "Add one as a generic pack; see docs/14_tax_assistant.md"
        )
    if tax_year is None:
        return packs[-1]
    wanted = str(tax_year).upper()
    for pack in packs:
        if wanted in (pack.tax_year.upper(), pack.id.upper()):
            return pack
    years = ", ".join(p.tax_year for p in packs)
    raise RulePackError(f"no {jurisdiction} rule pack for tax year {tax_year!r} (available: {years})")


def latest_pack(jurisdiction: str) -> RulePack:
    return get_pack(jurisdiction)


def pack_for_date(jurisdiction: str, day: _dt.date) -> RulePack | None:
    """The pack whose tax year contains ``day``, if one exists."""
    for pack in available_packs():
        if pack.jurisdiction == jurisdiction.upper() and pack.contains(day):
            return pack
    return None


def reload_packs() -> None:
    """Forget cached packs (after changing PFA_TAX_PACKS or editing a file)."""
    _load_all.cache_clear()
