"""Build the distributable agent skill from this repository.

Produces ``dist/skill/personal-finance-agent/`` and
``dist/personal-finance-agent-skill-<version>.zip`` containing:

    personal-finance-agent/
      SKILL.md                    instructions for the agent (from skill/)
      LICENSE                     PolyForm Noncommercial 1.0.0 + Required Notice
      scripts/pfa.py              launcher (from skill/scripts/)
      lib/personal_finance_agent/ the package, copied from src/
      data/sample/transactions.csv

Usage::

    uv run python scripts/build_skill.py [--out DIR]
"""

from __future__ import annotations

import argparse
import shutil
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL_NAME = "personal-finance-agent"
_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store")


def project_version() -> str:
    with (REPO / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]["version"]


def build(out_dir: Path) -> Path:
    """Assemble the skill folder and zip under ``out_dir``; return the zip path."""
    out_dir = out_dir.resolve()
    staging = out_dir / "skill" / SKILL_NAME
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    shutil.copy2(REPO / "skill" / "SKILL.md", staging / "SKILL.md")
    shutil.copy2(REPO / "LICENSE", staging / "LICENSE")
    shutil.copytree(REPO / "skill" / "scripts", staging / "scripts", ignore=_IGNORE)
    shutil.copytree(REPO / "src" / "personal_finance_agent",
                    staging / "lib" / "personal_finance_agent", ignore=_IGNORE)
    (staging / "data" / "sample").mkdir(parents=True)
    shutil.copy2(REPO / "data" / "sample" / "transactions.csv",
                 staging / "data" / "sample" / "transactions.csv")

    zip_path = out_dir / f"{SKILL_NAME}-skill-{project_version()}.zip"
    zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(staging.parent))
    return zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "dist", help="output directory (default: dist/)")
    args = parser.parse_args()
    zip_path = build(args.out)
    print(f"skill folder: {args.out.resolve() / 'skill' / SKILL_NAME}")
    print(f"skill zip:    {zip_path}")


if __name__ == "__main__":
    main()
