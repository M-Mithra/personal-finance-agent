"""Live integration tests (require external services; skipped by default).

These tests call real model providers, cost money or time, and depend on
network and service health, so they never run in the normal test command.
Opt in explicitly::

    PFA_LIVE_TESTS=1 uv run python -m unittest discover -s tests/integration -t .
"""

import os

LIVE_TESTS_ENABLED = os.environ.get("PFA_LIVE_TESTS") == "1"
LIVE_TESTS_SKIP_REASON = "live tests disabled (set PFA_LIVE_TESTS=1 to run)"
