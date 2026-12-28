#!/usr/bin/env bash
# End-to-end demo of statement import (docs/12_statement_import.md).
#
# Regenerates the synthetic sample statements, imports a clean bank statement,
# a credit card statement, and a deliberately broken statement, then asks the
# agent a question straight from the PDF. Uses only synthetic data.
#
#   bash scripts/demo_statement_import.sh
set -uo pipefail
cd "$(dirname "$0")/.."

OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
pfa() { uv run --quiet personal-finance-agent "$@"; }
step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

step "1. Regenerate synthetic sample statements"
uv run --quiet python scripts/make_sample_statements.py

step "2. Import a bank statement and write the CSV (exit 0 = reconciled)"
pfa import data/sample/statement.pdf -o "$OUT/statement.csv"; echo "exit=$?"

step "3. The CSV goes through normal validation"
pfa check --csv "$OUT/statement.csv"

step "4. Credit card statement (charges raise the balance owed)"
pfa import data/sample/card_statement.pdf; echo "exit=$?"

step "5. A statement with one row missing: located, and not written (exit 3)"
pfa import data/sample/statement_broken.pdf -o "$OUT/broken.csv"; echo "exit=$?"
[ -e "$OUT/broken.csv" ] && echo "UNEXPECTED: broken CSV was written" || echo "(no CSV written)"

step "6. Ask a question straight from the PDF"
pfa ask "Compare August and September" --csv data/sample/statement.pdf

step "7. The agent refuses to answer from a statement that doesn't reconcile (exit 1)"
pfa ask "How much did I spend in August?" --csv data/sample/statement_broken.pdf; echo "exit=$?"
