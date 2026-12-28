"""Tax endpoints for the local web UI, kept free of HTTP so they can be tested directly.

The web tab sends a taxpayer profile (the same JSON ``--profile`` reads), an
optional third-party statement as CSV text (AIS / 26AS / 1099 / P60, the format
``--reported`` reads) and an optional "today". The server runs the same
``build_tax_report`` as ``personal-finance-agent tax`` over the loaded dataset
and returns the report as JSON plus the markdown workpaper.
"""

from __future__ import annotations

import copy
import datetime as _dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from ..synthetic import PACKAGE_ROOT
from ..tax.cli import STARTERS, TaxContext
from ..tax.profile import ProfileError, profile_from_dict
from ..tax.report import build_tax_report
from ..tax.reported import ReportedError, parse_reported
from ..tax.rules import RulePackError, available_packs

__all__ = ["TaxInputError", "TaxInputs", "packs_payload", "starter_profile", "sample_inputs",
           "SAMPLE_TRANSACTIONS", "report_payload", "MAX_REPORTED_CHARS"]

SAMPLE_TRANSACTIONS = PACKAGE_ROOT / "data" / "sample" / "tax_india_transactions.csv"
SAMPLE_PROFILE = PACKAGE_ROOT / "examples" / "tax" / "india_profile.json"
SAMPLE_REPORTED = PACKAGE_ROOT / "examples" / "tax" / "india_ais.csv"
SAMPLE_TODAY = "2026-12-28"  # the date the sample's deadlines and planning are written against
MAX_REPORTED_CHARS = 200_000


class TaxInputError(ValueError):
    """The profile, statement or date can't be used; the message says why."""


@dataclass(frozen=True, slots=True)
class TaxInputs:
    """What the user entered, kept as entered so the tab can show it again."""

    profile: dict[str, Any]
    reported_csv: str = ""
    today: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {"profile": self.profile, "reported_csv": self.reported_csv, "today": self.today}

    def context(self) -> TaxContext:
        """Validate into the context the advisor and the report use."""
        try:
            profile = profile_from_dict(copy.deepcopy(self.profile))
        except ProfileError as exc:
            message = str(exc)
            raise TaxInputError(message if message.lower().startswith("profile") else f"Profile: {message}") from exc
        reported = None
        if self.reported_csv.strip():
            try:
                reported = tuple(parse_reported(self.reported_csv, "Statement CSV"))
            except ReportedError as exc:
                raise TaxInputError(str(exc)) from exc
        today = None
        if self.today:
            try:
                today = _dt.date.fromisoformat(self.today)
            except ValueError as exc:
                raise TaxInputError(f"Today must be YYYY-MM-DD, got {self.today!r}") from exc
        return TaxContext(profile, reported, today)


def inputs_from_json(data: dict[str, Any]) -> TaxInputs:
    """Read the POST body: ``{"profile": {...}, "reported_csv": "...", "today": "YYYY-MM-DD"}``."""
    profile = data.get("profile")
    if not isinstance(profile, dict):
        raise TaxInputError("Profile: send a JSON object (start from a template)")
    reported = data.get("reported_csv") or ""
    if not isinstance(reported, str):
        raise TaxInputError("Statement: send the CSV as text")
    if len(reported) > MAX_REPORTED_CHARS:
        raise TaxInputError(f"Statement: over {MAX_REPORTED_CHARS:,} characters")
    today = data.get("today") or None
    if today is not None and not isinstance(today, str):
        raise TaxInputError("Today must be YYYY-MM-DD")
    return TaxInputs(profile, reported, today)


def packs_payload() -> list[dict[str, object]]:
    return [pack.summary() for pack in available_packs()]


def starter_profile(jurisdiction: str) -> dict[str, Any]:
    key = (jurisdiction or "").upper()
    if key not in STARTERS:
        raise TaxInputError(f"No starter for {jurisdiction!r}; choose {', '.join(STARTERS)}")
    return copy.deepcopy(STARTERS[key])


def sample_inputs() -> TaxInputs:
    """The synthetic India example: profile, AIS and the date its deadlines assume."""
    try:
        profile = json.loads(SAMPLE_PROFILE.read_text(encoding="utf-8"))
        reported = SAMPLE_REPORTED.read_text(encoding="utf-8")
    except (OSError, json.JSONDecodeError) as exc:
        raise TaxInputError(f"The bundled tax sample was not found ({exc}); run scripts/make_tax_samples.py") from exc
    return TaxInputs(profile, reported, SAMPLE_TODAY)


def report_payload(inputs: TaxInputs, transactions: Sequence[Any]) -> tuple[TaxContext, dict[str, object]]:
    """Run the full review; returns the validated context and ``{"report", "markdown", "inputs"}``."""
    context = inputs.context()
    try:
        report = build_tax_report(context.profile, transactions, context.reported, context.today)
    except RulePackError as exc:
        raise TaxInputError(str(exc)) from exc
    except ValueError as exc:  # engine input problems (e.g. an unknown regime for this pack)
        raise TaxInputError(str(exc)) from exc
    return context, {"report": report.to_dict(), "markdown": report.to_markdown(),
                     "inputs": inputs.to_dict()}


def read_inputs_files(profile_path: str | Path | None, reported_path: str | Path | None,
                      today: str | None) -> TaxInputs | None:
    """Inputs from ``serve --profile/--reported/--today`` so the tab opens filled in."""
    if not profile_path:
        return None
    try:
        profile = json.loads(Path(profile_path).read_text(encoding="utf-8-sig"))
        reported = Path(reported_path).read_text(encoding="utf-8-sig") if reported_path else ""
    except (OSError, json.JSONDecodeError) as exc:
        raise TaxInputError(f"could not read the tax inputs: {exc}") from exc
    if not isinstance(profile, dict):
        raise TaxInputError("the profile must be a JSON object")
    return TaxInputs(profile, reported, today)
