"""Jurisdiction engines and the single entry point :func:`compute`."""

from __future__ import annotations

from ..model import TaxComputation
from ..profile import TaxProfile
from ..rules import RulePack
from .generic import compute_generic
from .india import compute_india
from .uk import compute_uk
from .us import compute_us

__all__ = ["compute", "regimes_for", "default_regime"]

_ENGINES = {"india": compute_india, "us": compute_us, "uk": compute_uk, "generic": compute_generic}


def regimes_for(pack: RulePack) -> tuple[str, ...]:
    """The filing positions worth comparing for this pack."""
    if pack.engine == "india":
        return tuple(pack.params["regimes"])
    if pack.engine == "us":
        return ("standard", "itemized")
    return ("standard",)


def default_regime(pack: RulePack) -> str:
    if pack.engine == "india":
        for name, regime in pack.params["regimes"].items():
            if regime.get("default"):
                return name
    if pack.engine == "us":
        return "auto"
    return "standard"


def compute(profile: TaxProfile, pack: RulePack, regime: str | None = None) -> TaxComputation:
    """Compute tax for one filing position (``regime``), defaulting to the law's default."""
    if profile.jurisdiction != pack.jurisdiction:
        raise ValueError(f"profile is for {profile.jurisdiction} but the rule pack is {pack.id}")
    regime = regime or default_regime(pack)
    result = _ENGINES[pack.engine](profile, pack, regime)
    result.assumptions.extend(f"Rule pack {pack.id}: {note}" for note in pack.notes[:1])
    return result
