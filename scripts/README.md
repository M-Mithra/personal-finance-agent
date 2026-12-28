# Scripts

Every repeatable task in this project has a script here. Run them from the repository root with `uv`.

| Script | What it does | Feature / decision |
|---|---|---|
| `build_skill.py` | Builds the distributable SKILL.md skill: `dist/personal-finance-agent-skill-<version>.zip`, with the package, bundled `pypdf`, sample data, LICENSE and third-party notices | Agent skill (DEC-030, DEC-032) |
| `make_sample_statements.py` | Regenerates the synthetic sample statements in `data/sample/` (`statement.pdf`, `card_statement.pdf`, `statement_broken.pdf`) from `transactions.csv`. The output is byte-for-byte reproducible, and the tests check that | Statement import (DEC-032) |
| `demo_statement_import.sh` | End-to-end demo: import a bank statement and a card statement, show a broken one being located and refused, and ask a question straight from a PDF | Statement import (DEC-032) |

Related commands that aren't scripts:

```bash
uv run python -m unittest discover -s tests                      # full offline test suite
PFA_LIVE_TESTS=1 uv run python -m unittest discover -s tests/integration -t .   # live model tests
uv run python -m eval                                            # deterministic evaluation (28 cases)
```
