"""Convenience entry point: ``python main.py ask "..."`` (same as the CLI)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from personal_finance_agent.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
