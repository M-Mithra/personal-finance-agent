---
name: personal-finance-agent
description: Answer questions about a person's own spending from a transactions CSV or bank export, with every figure computed and verified by deterministic code, never estimated. Use when the user asks how much they spent, spending by category or merchant, their largest expenses, how one month compares with another, or why their spending changed, and they have (or can export) their transactions as a file. Runs locally; no data leaves the machine. Not for investment, tax, credit, or loan advice.
---

# Personal Finance Agent

A local, offline agent that analyzes transaction data. It separates **observed facts** (computed from the data and independently re-verified) from interpretation, and refuses to guess when a question is ambiguous.

## How to run it

The agent is bundled in this skill. Run it from this skill's directory:

```bash
uv run --no-project --python 3.12 python scripts/pfa.py <command> [options]
```

If `uv` is not available, any Python 3.12+ works: `python3 scripts/pfa.py <command> [options]`. It uses only the standard library, so nothing needs installing.

Commands:

| Command | Use it to |
|---|---|
| `check --csv FILE` | Validate a file before answering: usable and rejected rows, date range, currencies, and spending per month |
| `ask "QUESTION" --csv FILE --json` | Answer one question. Always pass `--json` so you can read the status and verification |
| `chat --csv FILE` | Interactive session (only if the user wants to type questions themselves) |

Exit codes: `0` answered or asked for clarification, `1` the file or setup can't be used (the message says why), `3` no verified answer could be produced.

## Workflow

1. **Find the file.** Ask the user for their transactions file if they haven't given one. Never search their disk broadly for financial files.
2. **Run `check` first.** It tells you which months exist, so you don't ask about months that aren't in the data.
3. **If `check` reports missing columns**, the file is probably a raw bank export. Convert it (see below), then run `check` on the converted file.
4. **Ask one question per call** with `ask ... --json`. Split compound questions ("total and top merchants for August") into separate calls.
5. **Report the answer** (see the rules below).

## Rules for reporting answers

- **Only state figures that appear in the tool's output.** Don't add, average, round differently, or estimate numbers yourself. If the user wants a figure the tool doesn't produce, say so instead of computing it.
- Read `response_status` in the JSON:
  - `verified`: give the `response`, in your own words if you like, keeping every figure exactly as written.
  - `ambiguous`: the agent needs more information. Relay its clarifying question; don't pick an interpretation yourself.
  - `unsupported`: out of scope. Say what it can do instead.
  - `failed_verification`, `incomplete` or `error`: tell the user no verified answer was available, and why (the `errors` field).
- If the response contains "Note: no spending is recorded for …", repeat that caveat. It usually means the data doesn't cover that month.
- Don't give investment, tax, credit, or legal advice, even if asked to "interpret" the numbers.

## Converting a bank export

The tool needs a CSV with exactly these columns:

`transaction_id, date, description, merchant, amount, direction, category, currency`

- `date`: `YYYY-MM-DD`.
- `amount`: always a **positive** number. The sign moves into `direction`.
- `direction`: `expense`, `income`, `transfer`, or `refund`.
- `merchant` and `category` may be empty.
- `transaction_id`: keep the bank's ID if there is one, otherwise number the rows (`R0001`, `R0002`, …).

When converting:

1. Write a **new** file next to the original (e.g. `statement.converted.csv`). Never modify the user's original file.
2. Map the sign or columns explicitly:
   - One signed amount column: negative is `expense`, positive is `income`. Check the bank's convention on a few known rows first, because some banks invert it.
   - Separate debit and credit columns: debit is `expense`, credit is `income`.
3. Mark money moved between the user's own accounts as `transfer`, not `expense`. This includes credit-card bill payments, "transfer to savings" and similar. Otherwise spending is double-counted. Mark merchant refunds as `refund`.
4. Keep the bank's category if it has one. If it doesn't, leave `category` empty unless the user agrees to inferred categories, and then tell them the categories were inferred, not from the bank.
5. Before running questions, show the user a short summary of the mapping: which columns you used, how you set direction, how many rows you marked as transfers or refunds, and any rows you dropped. Let them correct it.

## What it can answer

- Totals: "How much did I spend in August?"
- Categories: "Break down my September spending by category."
- Merchants: "Where did I spend the most in August?"
- Largest expenses: "What were my biggest expenses in September?"
- Comparisons: "Compare August and September."
- Changes: "Why did my September spending go up?" It compares with the previous month and lists the top category and merchant contributors.

Month names without a year use the year of the most recent transaction in the file.

## Privacy

Everything runs locally on the user's machine. Do not upload the file or its contents anywhere. The tool has an optional `--provider gemini` mode that sends transaction summaries to Google. Use it only if the user explicitly asks, and tell them what gets sent first.

## License

PolyForm Noncommercial 1.0.0. See `LICENSE`. Commercial use requires a separate license from the author: https://github.com/M-Mithra/personal-finance-agent
