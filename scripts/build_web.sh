#!/usr/bin/env bash
# Build the React web UI (web/) into the Python package
# (src/personal_finance_agent/web/static/), where `personal-finance-agent serve`
# serves it. The built files are committed so the UI works without Node.js;
# rebuild and commit them whenever web/ changes. Needs Node.js 18+.
#
#   bash scripts/build_web.sh
set -euo pipefail
cd "$(dirname "$0")/../web"
npm ci --no-audit --no-fund
npm run build
echo "Built into src/personal_finance_agent/web/static/"
