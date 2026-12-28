# Marketplace listing draft

Draft copy for listing the skill on a marketplace (e.g. Agensi). Not shipped in
the skill zip. Edit before publishing; the price is the author's decision.

**Title:** Personal Finance Agent: verified spending answers from your bank CSV

**One-line summary:** Ask your coding agent where your money went, and get answers it can't make up. Every figure is computed and re-verified by deterministic code, locally.

**Description:**

Point your agent at a transactions CSV or bank export and ask plain questions:

- "How much did I spend in March?"
- "Break down April by category."
- "Where did I spend the most?"
- "Why did my spending go up last month?"

What makes it different from asking an LLM to read your statement:

- **No invented numbers.** Totals, comparisons, and breakdowns come from deterministic code with exact decimal arithmetic. Each result is independently recomputed before it's reported.
- **Honest about gaps.** It asks for clarification instead of guessing, and flags comparisons against months your data doesn't cover.
- **Private by default.** Runs entirely on your machine, with everything it needs bundled. No API keys, no accounts, no uploads.
- **Reads your PDF statements, and proves it read them right.** Every extracted transaction is checked against the statement's own opening, running, and closing balances, to the cent. If a row is missing or misread, it tells you the exact page and line instead of giving you wrong numbers.
- **Handles real exports.** Guides your agent through converting a bank export to the expected format: transfers marked so they aren't double-counted, the mapping shown to you before anything is analyzed.

Out of scope by design: investment, tax, credit, and loan advice.

**Requirements:** Python 3.12+ (or `uv`, which fetches it automatically). Works with any agent that supports SKILL.md skills (Claude Code, Codex CLI, Cursor, and others).

**Tags:** finance, personal-finance, budgeting, csv, pdf, bank-statement, data-analysis, privacy, local

**License:** PolyForm Noncommercial 1.0.0. Personal use is included. Commercial use requires a license from the author.

**Before publishing:**

- Rebuild the zip from the current code: `uv run python scripts/build_skill.py`.
- Try it end to end in a fresh agent session with a real (anonymized) bank export.
- Decide the price. A free listing maximizes reach and reviews early on; a low price ($3–5) tests demand.
- Read the marketplace's creator terms (revenue share, refunds, licensing of uploaded content) and confirm they're compatible with PolyForm Noncommercial.
