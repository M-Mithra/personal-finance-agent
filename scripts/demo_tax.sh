#!/usr/bin/env bash
# End-to-end demo of the tax assistant (docs/14_tax_assistant.md).
#
# Regenerates the synthetic tax samples, then walks through a CA's review of a
# salaried Indian taxpayer for FY 2025-26: regime choice, the computation with
# its independent checks, bank-statement reading, the AIS / 26AS match, red
# flags, the return form, deadlines (as of 28 Dec 2026) and legal savings. Ends
# with the same person's questions through `ask`, plus a US and a UK profile.
# Uses only synthetic data.
#
#   bash scripts/demo_tax.sh
set -uo pipefail
cd "$(dirname "$0")/.."

OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
pfa() { uv run --quiet personal-finance-agent "$@"; }
step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
IN=(--profile examples/tax/india_profile.json --csv data/sample/tax_india_transactions.csv
    --reported examples/tax/india_ais.csv --today 2026-12-28)

step "1. Regenerate the synthetic tax samples"
uv run --quiet python scripts/make_tax_samples.py

step "2. Rule packs available (add any country as JSON)"
pfa tax packs

step "3. Old vs new regime"
pfa tax compare "${IN[@]}"

step "4. Computation with sources and independent verification"
pfa tax compute "${IN[@]}"

step "5. Match with AIS / Form 26AS"
pfa tax reconcile "${IN[@]}"

step "6. Points to resolve before filing"
pfa tax flags "${IN[@]}"

step "7. Return form, dates and planning"
pfa tax forms "${IN[@]}"
pfa tax deadlines "${IN[@]}"
pfa tax plan "${IN[@]}"

step "8. Full workpaper written to a file"
pfa tax "${IN[@]}" -o "$OUT/workpaper.md" && wc -l "$OUT/workpaper.md"

step "9. Asking the agent"
for q in "How much tax do I owe?" "Should I choose the old or new regime?" \
         "Which ITR form should I file?" "When is the last date to file?"; do
  printf '\n> %s\n' "$q"
  pfa ask "$q" "${IN[@]}"
done

step "10. United States (tax year 2025) and United Kingdom (2026-27)"
pfa ask "How much tax will I owe?" --profile examples/tax/us_profile.json --today 2026-02-01
pfa tax compute --profile examples/tax/uk_profile.json --today 2026-12-28
