#!/usr/bin/env python3
"""Run the Personal Finance Agent CLI bundled in this skill.

Standard library only; needs Python 3.12+. The package lives in ../lib and the
sample data in ../data, mirroring the repository layout so the CLI's defaults
work unchanged.
"""

import sys
from pathlib import Path

if sys.version_info < (3, 12):
    print(
        f"error: Python 3.12+ is required (found {sys.version.split()[0]}). "
        f"Try: uv run --no-project --python 3.12 python {Path(__file__).name} ...",
        file=sys.stderr,
    )
    sys.exit(2)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from personal_finance_agent.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
