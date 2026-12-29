---
name: personal-finance-agent
description: Answer questions about a person's own spending from a transactions CSV, bank export, or PDF bank/credit-card statement, with every figure computed and verified by code, never estimated. PDF statements are used only if they reconcile with their own printed balances. Use when the user asks how much they spent or saved, spending by category or merchant, largest expenses, how months compare, why spending changed, which subscriptions or regular bills they have, what is coming up, how to save more, how they are doing against goals, price rises, or possible double charges, and they have (or can export) their transactions as a file. Also prepares income-tax estimates (India ITR old vs new regime, US Form 1040, UK Self Assessment, other countries via a rule pack): verified tax, return form, deadlines, advance-tax interest, AIS/26AS/1099 mismatches and legal savings. The code runs locally and uploads nothing; its answers are read by the agent using it. Not for investment, credit or loan advice.
---

# Personal Finance Agent

A local, offline agent that analyzes transaction data. It separates **observed facts** (computed from the data and independently re-verified) from interpretation, and refuses to guess when a question is ambiguous.

## How to run it

The agent is bundled in this skill. Run it with one plain command, using the full path to this skill's folder:

```bash
python3 /FULL/PATH/TO/personal-finance-agent/scripts/pfa.py <command> [options]
```

- **One command per call.** No `cd`, `&&`, pipes, or shell variables: many agents block those. Give data files by full path too.
- **Python 3.12 or later is required**; nothing else needs installing. If the tool says Python is too old, try `python3.13` or `python3.12` in place of `python3`, then `uv run --no-project --python 3.12 python` if `uv` is installed. If none works, tell the user they need Python 3.12+ and ask before installing or downloading anything.

### If the tool can't run

If a command is blocked, needs approval you can't get, or fails to start, **stop and tell the user**. Show the exact command and ask them to allow it or run it themselves.

Do not answer another way. Don't open the CSV or PDF to read the figures, and don't add them up yourself or with another script (`awk`, Python, a spreadsheet). Every answer from this skill is checked by its code; a total worked out by hand is not, and it puts the user's raw data in the chat. This holds even if you would label the answer as unchecked.

Commands:

| Command | Use it to |
|---|---|
| `import STATEMENT.pdf [-o FILE.csv]` | Convert a PDF (or text) statement to transactions and prove them against the statement's opening, running, and closing balances |
| `check --csv FILE` | Validate a file before answering: usable and rejected rows, date range, currencies, and spending per month |
| `ask "QUESTION" --csv FILE --json [--previous "QUESTION"]` | Answer one question. For a follow-up ("and October?"), pass the question before it with `--previous`. Always pass `--json` so you can read the status and verification |
| `checkup --csv FILE --json` | Review the whole file: savings rate per month, regular bills and their yearly cost, price rises, possible double charges |
| `coach TOOL --csv FILE [...]` | Look up one thing for a money conversation (see "Talking about money") |
| `goals [--csv FILE] [--set GOAL] [--remove GOAL]` | Show, save or delete the user's monthly goals, and compare a month with them |
| `moves --csv FILE --csv FILE2 [--same ID] [--separate ID] [--forget ID]` | With several files: settle whether an equal amount in two of them is the same money |
| `payees --csv FILE [--own NAME] [--spending NAME] [--forget NAME]` | List large payments only the user can explain, and save their answer: their own account (not spending) or real spending |
| `chat --csv FILE` | Interactive session (only if the user wants to type questions themselves) |
| `tax [SECTION] --profile P.json [--csv FILE] [--reported AIS.csv] --json` | Tax review: computation under every regime with verification, form, deadlines, advance tax, flags, planning. SECTION: `report` (default), `compute`, `compare`, `forms`, `deadlines`, `advance`, `flags`, `reconcile`, `plan`, `documents`, `classify`, `packs`, `init` |
| `serve --csv FILE --open` | Open a private web page on the user's computer with charts and questions. It keeps running until stopped, so start it only if the user wants to look for themselves |
| `mcp [--csv FILE] [--root DIR]` | Run as an MCP server for apps that connect that way (see "Using it over MCP") |

Exit codes: `0` answered or asked for clarification, `1` the file or setup can't be used (the message says why), `3` no verified answer could be produced.

## Workflow

1. **Find the file.** Ask the user for their transactions file if they haven't given one. Never search their disk broadly for financial files.
   - **PDF or text statement:** run `import STATEMENT.pdf` first (see "PDF statements" below). `ask`, `chat`, and `check` also accept the PDF directly via `--csv`, but only if it reconciles.
2. **Run `check` first.** It tells you which months exist, so you don't ask about months that aren't in the data.
3. **If `check` reports missing columns**, the file is probably a raw bank export. Convert it (see below), then run `check` on the converted file.
4. **Ask one question per call** with `ask ... --json`. Split compound questions ("total and top merchants for August") into separate calls.
5. **Report the answer** (see the rules below).

## Money moved between the user's own accounts

A payment to the user's own second account looks like spending, and the file can't settle it. When the output has a `question:` line or an entry in `questions_for_user`:

1. Give the answer, and say that it counts this payment as spending for now.
2. **Ask the user** whether it was real spending or a move to their own account (a card bill or a transfer into savings or investments counts as a move). Never decide this yourself, even if the name looks like theirs.
3. Only after they answer, run `payees --csv FILE --own "NAME"` or `--spending "NAME"`, with the name exactly as shown, then ask the original question again.

The answer applies to **every** payment to or from that name, in every file, so check that this is what they mean. It is saved only on their computer (`~/.personal-finance-agent/payees.json`); `--forget "NAME"` deletes it. If the output says payments to their own accounts were left out, mention it.

## Several files

Repeat `--csv` to use several months, accounts or cards together, with any command: `ask "..." --csv jan.pdf --csv card.csv --json`. The same file or an overlapping month is counted once. Pass on the `note:` lines.

Money sent from one of the user's accounts to another appears in both files. When a `question:` line or `same_money_questions` shows such a pair, **ask the user** whether it is the same money, then run `moves` with the same files and `--same ID` or `--separate ID`. Until then it counts as spending and as income; say so. Answers are saved on their computer in `~/.personal-finance-agent/moves.json` (dates and amounts).

## Talking about money

For open questions ("how am I doing?", "I want to save more", "where does it all go?"), look things up with `coach`, then answer like a helpful person: a few plain sentences, the answer first, and one useful next step. Never make the user feel judged.

| Lookup | Gives |
|---|---|
| `coach story` | The latest month in short, what changed, and one thing to do |
| `coach month_overview [--month YYYY-MM]` | Spent, money in, left over, change, groups, top payees |
| `coach find_payments --name "NAME" [--month YYYY-MM]` | All payments to a shop, person or group |
| `coach regular_and_upcoming` | Regular bills, what is expected next, month-end estimate, price changes |
| `coach savings_plan --target AMOUNT` | What it takes to have that much left over each month |
| `coach what_if --name "NAME" --percent-less N` | What spending less there would keep, a month and a year |
| `coach goals [--month YYYY-MM]` | The saved goals against a month |
| `coach calculate --operation add --a X --b Y` | One sum (`add`, `subtract`, `multiply`, `divide`, `percent`). Use it instead of doing arithmetic yourself |

- Add `--csv FILE` to each. The output is JSON; a `problem` says what to change.
- When you explain why spending changed, give both sides from `coach month_overview`: the largest rise (`groups_up`) and the largest fall (`groups_down`), and say when one cancels out much of the other.
- Call anything about the future, a savings plan or a what-if an **estimate**.
- **Goals are the user's decision.** Suggest one if it helps, and run `goals --csv FILE --set` only after they agree: `--set all=30000`, `--set save=5000`, `--set "group:Dining=2000"` or `--set "payee:NAME=500"`, a month. `--remove` takes the same without the amount. They are saved on their computer in `~/.personal-finance-agent/goals.json`; goals set on the web page are separate, in the browser.

## Rules for reporting answers

- If `understood_as` is set, tell the user how their question was read.

- **Only state figures that appear in the tool's output.** Don't add, average, round differently, or estimate numbers yourself; use `coach calculate` for a simple sum. If the user wants a figure the tool can't produce, say so instead of computing it.
- Read `response_status` in the JSON:
  - `verified`: give the `response`, in your own words if you like, keeping every figure exactly as written.
  - `ambiguous`: the agent needs more information. Relay its clarifying question; don't pick an interpretation yourself.
  - `unsupported`: out of scope. Say what it can do instead.
  - `failed_verification`, `incomplete` or `error`: tell the user no verified answer was available, and why (the `errors` field).
- If the response says no spending is recorded for a month, repeat that and ask for that month's statement or data. It usually means the data doesn't cover the month, so never treat it as zero spending.
- Don't give investment, credit, or legal advice, even if asked to "interpret" the numbers. Tax figures come only from the `tax` command or a tax answer from `ask` (see below).

## Tax returns

1. **Get the facts a bank statement can't show.** Run `tax init --jurisdiction IN|US|UK -o profile.json` and fill it with the user from Form 16 / W-2 / P60: gross salary, tax withheld, age, regime (India), filing status (US). Never derive gross salary from bank credits (they are net pay).
2. **Run** `tax --profile profile.json --csv BANK --reported AIS.csv --json` (the AIS / 26AS / 1099 CSV is optional: `category,amount,tax_deducted,source`). Add `-o workpaper.md` for a reviewable workpaper.
3. **Report only figures from the output**, with the rule pack id and its `verified_on` date. Lead with: total tax and balance, the recommended regime and saving, any deadline `due_soon`, and every `critical` / `high` flag and `under_declared` reconciliation row.
4. If `verification.trust` is not `verified`, or `ask` returns `incomplete` (salary missing), say the figure is not reliable and why.
5. Always pass on the disclaimer: it is an estimate for preparation; a qualified professional should review it before filing. Never file, pay or submit anything for the user.

## PDF statements

`import` reads the statement locally and checks every row against the statement's own numbers: opening balance + transactions must equal each running balance, each "balance brought/carried forward", the closing balance, and any printed totals, to the cent.

- **RECONCILED:** the transactions are proven complete and correct. Use them.
- **FAILED:** show the user the first `FAIL` line verbatim. It names the page and line where the numbers stop adding up and the likely cause (a missing row, a flipped sign, a duplicate). Do **not** answer from this data, and don't pass `--allow-unreconciled` unless the user explicitly accepts unverified numbers.
- **PARTIAL / UNVERIFIED:** the statement doesn't print enough balances to prove the total. Tell the user, and only continue if they accept that.
- If it asks for `--currency`, `--date-order dmy|mdy`, `--year`, or `--account-type card`, ask the user rather than guessing (for example, whether `03/04` means 3 April or March 4).
- Read the `note` lines aloud to the user: rows marked as transfers or refunds from their wording, and any direction taken from the balance.
- If a note says a purchase was **converted to instalments**, tell the user: spending then counts what was billed (instalment, interest, tax), not the full price of that purchase.

Some banks hide a second copy of the text whose amounts differ from the printed ones, so copying from the PDF gives wrong numbers. The tool detects this and reads the printed page with the Mac's own text recognition (needs macOS with the Command Line Tools), then checks it like any other statement. Never read the amounts from such a PDF yourself.

Scanned (image-only) PDFs and password-protected PDFs are not supported; the tool says so. Ask the user for a downloadable statement or a CSV export instead.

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
4. Keep the bank's category if it has one. If it doesn't, leave `category` empty unless the user agrees to inferred categories, and then tell them the categories were inferred, not from the bank. With no categories in the file, the tool sorts well-known shops, bank fees and cash itself; the rest have no category, so say that a breakdown by category may be incomplete.
5. Before running questions, show the user a short summary of the mapping: which columns you used, how you set direction, how many rows you marked as transfers or refunds, and any rows you dropped. Let them correct it.

## What it can answer

- Totals: "How much did I spend in August?" or "… from June to August?"
- Categories: "Break down my September spending by category."
- Merchants: "Where did I spend the most in August?" or "How much did I spend at FreshMart in August?"
- Largest expenses: "What were my biggest expenses in September?"
- Payments above or below an amount: "Any payment bigger than 5000 in September?"
- Comparisons: "Compare August and September."
- Money that came in: "How much money came in during August?", "Who paid me in August?" or "How much did I receive from Acme in August?" Refunds and moves between the user's own accounts are left out. Banks shorten names, so two payers can appear as one.
- Averages and dates: "What was my average spend in August?", "How much do I spend a month on groceries?", "Which day did I spend the most in August?" or "When did I last pay the gym?" The answer says what it divided by; keep that when you report it.
- What comes next: "What bills are coming up?", "When is my next salary?" or "How much will I spend this month?" It goes by what already repeated monthly and counts from the last day in the file, not from today. Always pass on that these are expected dates and, for the month-end figure, an **estimate**; never present them as facts.
- Changes: "Why did my September spending go up?" It compares with the previous month and lists the categories and merchants that moved most.

- Months together: "How much did I spend in August and September combined?"
- A whole year: "How much did I spend in 2026?" It adds the months of that year that are in the file, so say which months those are. Lists and comparisons need a month.
- One shop or category compared: "Did I spend more on groceries in September than in August?"
- Money check-up: run `checkup --csv FILE --json`, or ask "How much did I save in August?", "What subscriptions do I have?" or "Was I charged twice?" Present findings as things to check: never call a charge fraudulent or tell the user to cancel something.

Month names without a year use the year of the most recent transaction in the file.

## Try it without the user's data

The skill includes synthetic examples, so you can show what it does first:

```bash
python3 scripts/pfa.py checkup
python3 scripts/pfa.py import data/sample/statement_broken.pdf    # refused: 41.20 is missing
python3 scripts/pfa.py tax --profile examples/tax/india_profile.json --csv data/sample/tax_india_transactions.csv --reported examples/tax/india_ais.csv --today 2026-12-28
```

Say that they are made-up data, and never mix them with the user's own figures.

## Using it over MCP

Apps that take MCP servers (Claude Desktop, Cursor, LangChain through `langchain-mcp-adapters`) can use the same tools without this file. Add this to the app's MCP settings, with real paths:

```json
{"mcpServers": {"personal-finance-agent": {
  "command": "python3",
  "args": ["/PATH/TO/personal-finance-agent/scripts/pfa.py", "mcp", "--root", "/PATH/TO/STATEMENTS"]}}}
```

`python3` must be version 3.12 or later. The server reads files only from the folder it starts in and the `--root` folders. Change the user's app settings only if they ask you to.

## Privacy

The tool runs locally and uploads nothing. But its output is read by you: if your model runs in the cloud, the figures and merchant names in the answers go there. Tell the user this before using their real data, and don't print or read the raw file when the tool can answer. Do not upload the file or its contents anywhere. The tool has an optional `--provider gemini` mode that sends the question, totals, categories and payee names to Google. Use it only if the user explicitly asks, and tell them what gets sent first.

## License

PolyForm Noncommercial 1.0.0. See `LICENSE`. Commercial use requires a separate license from the author: https://github.com/M-Mithra/personal-finance-agent
