# Marketplace listing draft

Draft copy for listing the skill on a marketplace (e.g. Agensi). Not shipped in
the skill zip. Edit before publishing; the price is the author's decision.

**Title:** Personal Finance Agent: checked answers from your bank statement

**One-line summary:** Ask your AI agent where your money went and get figures worked out and re-checked by code, not guessed by a model.

**Description:**

Give your agent a bank CSV or PDF statement and ask plain questions:

- "How much did I spend in March and April combined?"
- "Did I spend more on groceries this month than last?"
- "Why did my spending go up?"
- "What subscriptions do I have, and did any get more expensive?"
- "How much did I save in August?"
- "How am I doing, and how could I have 500 left over each month?"
- "Old or new tax regime: which is cheaper for me?"

What it does:

- **Spending answers.** Totals, categories, shops, largest expenses, comparisons, and what drove a change. Every figure is calculated with exact decimal arithmetic and then checked a second time.
- **PDF statements that prove themselves.** Transactions are used only if they add up to the balances printed on the statement. If a row is missing, it points to where the numbers stop adding up. It reads bank account and credit card layouts, including Indian ones (lakh commas, UPI and NEFT entries).
- **Money check-up.** Savings rate by month, regular bills and their yearly cost, price rises, and possible double charges.
- **Goals and plans.** The month in short, monthly limits and saving goals kept on your computer, what spending less would keep, and what bills are expected next (estimates, and labelled that way).
- **Several files together.** Months, accounts and cards in one go. Overlaps are counted once, and it asks before treating a transfer between your accounts as one.
- **Tax preparation estimates.** India (old and new regime), US Form 1040, UK, and Australia, with the return form, deadlines, mismatches against AIS / 26AS / 1099 / P60, and a workpaper to review with a professional. It never files or pays anything.
- **Asks instead of guessing.** If one payment makes up a large share of your spending, it asks whether you spent it or moved it to your own account, and remembers your answer on your computer. If a question is unclear, or a month isn't in your data, it says so.
- **Doesn't trust hidden text.** In some PDFs, the text a program reads differs from what is printed. The tool detects that and reads the printed page instead (on a Mac), or refuses the file.

Works as a skill or as an MCP server; both are in the download.

**Privacy:** The tool runs on your computer, needs no account or API key, and uploads nothing. The agent you use it with reads its answers, so if that agent runs in the cloud, those figures go to its provider.

**Good to know:** Tax results are estimates and have not been reviewed by a CA or CPA. It doesn't give investment, credit, or loan advice. Scanned and password-protected PDFs aren't supported. PDF import has been tried on two real statements (one card, one savings account, December 2026) plus made-up ones. Bank layouts vary, so yours may be refused; a CSV export is the fallback.

**Requirements:** Python 3.12+ (or `uv`, which can fetch it). For agents that support SKILL.md skills, or apps that support MCP servers.

**Tags:** finance, personal-finance, budgeting, subscriptions, tax, csv, pdf, bank-statement, mcp, local

**License:** PolyForm Noncommercial 1.0.0. Personal use is included. Commercial use requires a separate license from the author.

**Before publishing:**

- Rebuild the zip from the current code: `uv run python scripts/build_skill.py`.
- Tried in Claude Code (headless, 29 Dec 2026) with made-up data. The two real statements were run with the tool directly, not through an agent.
- Have a few people with other banks try it: `docs/launch/tester_guide.md`.
- Decide the price. The source is public and free for noncommercial use, so say what buyers pay for: setup, updates, support, or commercial rights.
- Write the commercial license terms if you want to sell to businesses.
- Read the marketplace's creator terms (revenue share, refunds, licensing of uploaded content) and confirm they're compatible with PolyForm Noncommercial.
