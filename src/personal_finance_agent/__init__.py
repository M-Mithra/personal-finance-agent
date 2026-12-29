"""Personal Finance Agent: grounded, verified answers about transaction data.

Layers (see README.md and docs/):

    data.py -> validation.py -> normalization.py   CSV to canonical transactions
    analytics.py, verification.py                  deterministic tools + checks
    runtime/                                       agent lifecycle and LLM loop
    llm/                                           provider-neutral LLM boundary
    observability.py, config.py                    events, logging, settings
    cli.py                                         user-facing commands

The core uses only the Python standard library; provider SDKs are extras.
"""

from .models import (
    CategoryOrigin,
    DataQualityStatus,
    Direction,
    NormalizationStatus,
    Period,
    ResultStatus,
    Transaction,
)

__all__ = [
    "CategoryOrigin",
    "DataQualityStatus",
    "Direction",
    "NormalizationStatus",
    "Period",
    "ResultStatus",
    "Transaction",
]

__version__ = "0.2.21"