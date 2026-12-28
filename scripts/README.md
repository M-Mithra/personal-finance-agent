# Scripts

Every repeatable task in this project has a script here. Run them from the repository root with `uv`.

| Script | What it does | Feature / decision |
|---|---|---|
| `build_skill.py` | Builds the distributable SKILL.md skill: `dist/personal-finance-agent-skill-<version>.zip`, with the package, bundled `pypdf`, sample data, LICENSE and third-party notices | Agent skill (DEC-030, DEC-032) |
| `make_sample_statements.py` | Regenerates the synthetic sample statements in `data/sample/` (`statement.pdf`, `card_statement.pdf`, `statement_broken.pdf`) from `transactions.csv`. The output is byte-for-byte reproducible, and the tests check that | Statement import (DEC-032) |
| `build_web.sh` | Builds the React UI (`web/`) into `src/personal_finance_agent/web/static/` with `npm ci` and pinned versions. Run it after changing `web/` and commit the output | Web UI (DEC-033) |
| `ui_screenshots.mjs` | Drives the running UI in local Chrome through the DevTools protocol (no extra packages): asks a question, opens "Show the work", loads a statement in dark mode, uploads a broken statement via the file picker, renders a 390px phone view, then on the Tax tab loads the India example, asks a tax question and captures the review in dark mode and at 390px (`--only spending\|tax`) | Web UI (DEC-033), tax (DEC-037) |
| `mcp_sdk_check.py` | Runs `personal-finance-agent mcp` under the official MCP Python SDK client (`uv run --no-project --with "mcp==1.12.4" python scripts/mcp_sdk_check.py`): negotiation, tool listing, a verified overview, a declined advice question, a US tax return, a markdown workpaper section, an error result, ping | MCP server (DEC-038) |
| `demo_statement_import.sh` | End-to-end demo: import a bank statement and a card statement, show a broken one being located and refused, and ask a question straight from a PDF | Statement import (DEC-032) |
| `make_tax_samples.py` | Regenerates the synthetic tax samples: `data/sample/tax_india_transactions.csv` (an Indian taxpayer's FY 2025-26 bank account), `examples/tax/india_profile.json`, `india_ais.csv` (AIS / 26AS) and the US and UK profiles. Deterministic; a test checks the committed CSV matches | Tax assistant (DEC-035) |
| `demo_tax.sh` | End-to-end tax demo: a CA's review of the synthetic Indian taxpayer for FY 2025-26 (regime, computation and verification, AIS match, flags, form, deadlines as of 28 Dec 2026, planning, workpaper), questions through `ask`, plus US and UK profiles | Tax assistant (DEC-034 to DEC-037) |

Related commands that aren't scripts:

```bash
uv run python -m unittest discover -s tests                      # full offline test suite
PFA_LIVE_TESTS=1 uv run python -m unittest discover -s tests/integration -t .   # live model tests
uv run python -m eval                                            # deterministic evaluation (28 cases)
uv run personal-finance-agent serve --open                       # web UI
```
