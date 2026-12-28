# 12. Statement Import: PDF Statements to Verified Transactions

Status: implemented (DEC-032). Code: `src/personal_finance_agent/statements/`. Demo: `scripts/demo_statement_import.sh`.

## 1. Purpose

People rarely have their transactions in a clean CSV. They have PDF statements. Extracting tables from PDFs is unreliable, which is exactly why users don't trust tools that do it.

This feature turns a statement into transactions and then **proves the extraction correct using the statement's own numbers**. The opening balance plus every extracted transaction must reach each printed running balance, each "balance brought/carried forward", the closing balance, and any printed totals, exactly to the cent. If anything is missing, duplicated or misread, the numbers stop adding up at a specific line, and the importer says where and why.

A statement that does not reconcile is never silently used for answers.

## 2. Pipeline

```
statement.pdf ──pypdf (layout mode)──▶ text lines (page, line, text)
              ──parse.py──▶ rows, balance lines, printed totals, header columns   (what is printed)
              ──reconcile.py──▶ directions + checks + status                       (what it means, proven)
              ──importer.py──▶ canonical CSV rows ──▶ normal validate/normalize pipeline
```

- **Extraction** (`importer.read_statement_lines`) uses `pypdf`'s layout mode, which rebuilds column spacing from glyph positions. `.txt` files are read directly, with pages separated by form feeds. `pypdf` is the optional `pdf` extra; the skill bundles it.
- **Parsing** (`parse.py`) is literal. A *row* starts with a date and ends with one to three amounts. A *balance line* is an opening/previous/beginning balance, a brought/carried forward line, or a closing/ending/new balance. A *printed total* is "Total money out/debits/withdrawals/charges" or "Total money in/credits/deposits". The *column header* gives the right edge of the Money out / Money in / Balance columns. An amount-less line directly under a row extends its description. Page footers are skipped.
- **Reconciliation** (`reconcile.py`) decides each row's direction and runs every check (sections 3–4).
- **Output** (`importer.py`) gives canonical rows: positive amounts, a direction, the statement currency, a merchant name derived from the description, and an empty category. Transaction IDs encode the page and line (`statement-p2l14`), so every transaction traces back to the printed line. The rows then go through the same validation and normalization as any CSV.

## 3. Which way did the money move?

Each row is "money out" (spent, or charged on a card) or "money in" (received, or a card payment or refund). Sources, in order of trust:

| Source | Example | Notes |
|---|---|---|
| Sign marker | `-12.00`, `12.00-`, `(12.00)`, `12.00 DR`, `12.00 CR` | Meaning depends on account type (on a card, `CR` is a payment or refund) |
| Column | amount sits under "Money out" vs "Money in" | Nearest header right edge, using layout-mode spacing |
| Statement convention | the statement marks money out with `-`, so unmarked amounts are money in | "Soft": a running balance may overrule it, and that is recorded as a note |
| Running balance | the balance moved by +5,200.00, so the 5,200.00 row was money in | Unknown rows between two printed balances are solved by trying every sign combination (up to 2¹⁴). Only a **unique** solution is accepted |

A row whose direction can't be determined is never guessed. It is reported as unresolved, and the statement fails.

Credit-card statements, detected from wording such as "credit card", "minimum payment" or "credit limit" (or `--account-type card`), use the opposite balance convention: charges *raise* the balance owed.

**Directions in the canonical data:**
- Money out is an `expense`, unless the wording indicates a transfer between the user's own accounts ("transfer", "to savings", "credit card payment"), which becomes a `transfer`.
- Money in is `income`, or a `refund` when the wording says so.
- On cards, money in is a `transfer` (a card payment) or a `refund`.
- A card purchase converted to instalments appears as the purchase, an equal credit, and an instalment. The purchase and its credit are marked `transfer`, so spending counts what was billed. This needs the same payee, the same amount, a credit that is not earlier, and a "Principal ... <1/12>SHOP" row for that payee. A note reports it. If the purchase and its credit are on different statements, they are not matched.

Every wording-based classification is listed as a note for the user to check.

## 4. Checks and status

| Check | Passes when |
|---|---|
| `balance@pPlL` | previous balance + rows since it = the balance printed at page P line L (running balance, brought/carried forward, or closing) |
| `statement_total` | printed opening + all rows = printed closing |
| `printed_total_out` / `printed_total_in` | the sum of money-out / money-in rows = the printed total |

Arithmetic is exact `Decimal`, with no tolerance. After a failed balance check, the chain resynchronizes to the printed figure, so one problem is reported once and doesn't cascade through the rest of the statement.

| Status | Meaning | Used for answers? |
|---|---|---|
| `reconciled` | printed opening and closing exist, every check passes, every row resolved | yes |
| `partial` | running balances check out, but there is no printed opening/closing pair | only with `--allow-unreconciled` |
| `failed` | a check failed, or a row could not be resolved | no |
| `unverified` | the statement prints no balances at all | no |

**Diagnosis of a failed balance check** (difference *d* within the rows since the previous balance):
- a row of amount *d*/2: its direction is probably flipped;
- a row of amount *d*: it may be duplicated or not belong there;
- otherwise: a transaction of *d* is probably missing or misread between the previous balance's line and this one.

Example from the committed broken sample (one row removed):

```
FAIL  running balance printed 6010.31, rows give 6051.51 (off by 41.20): a transaction of 41.20
      is probably missing or misread between page 1 line 12 and page 1 line 13
```

## 5. Dates

Supported formats: `2025-08-03`, `03/08/2025` (also with `.` or `-`, and 2-digit years), `3 Aug 2025`, `Aug 3, 2025`, and the year-less `03 Aug` and `Aug 03`. A second (posting) date column is skipped.

**Day/month order for numeric dates** is decided for the whole statement:
1. `--date-order` if given;
2. else the only order under which every date is valid (a 25 means day-first);
3. else the only order under which the statement runs chronologically;
4. else stop and ask. Guessing could silently move transactions between months.

Year-less dates take the year printed in the statement header (e.g. the statement period) and roll over at a December → January boundary. `--year` overrides.

## 6. Command line

```bash
personal-finance-agent import statement.pdf                 # report only
personal-finance-agent import statement.pdf -o tx.csv       # write CSV if reconciled
personal-finance-agent import statement.pdf --json          # machine-readable report
personal-finance-agent ask "Compare August and September" --csv statement.pdf
personal-finance-agent check --csv card_statement.pdf
```

Options: `--currency XXX`, `--date-order dmy|mdy`, `--year YYYY`, `--account-type bank|card`. For `import` only: `--allow-unreconciled` and `--force` (overwrite).

Exit codes: `import` returns 0 if reconciled and 3 if not. `ask`/`chat`/`check` refuse a statement that doesn't reconcile (exit 1) and print the first failing check.

## 7. Privacy

Everything runs locally. The PDF, its text and the extracted transactions are not sent anywhere and are not logged (see DEC-031). Output is written only to the path given with `-o`, and existing files are never overwritten without `--force`.

## 8. Limitations

- **Scanned (image-only) PDFs** have no text layer and are rejected; OCR is out of scope. **Password-protected PDFs** are rejected.
- **PDFs with a hidden second copy of the text** (`statements/printed.py`): when dated rows exist both visibly and as invisible text, the text is not used, because the hidden amounts can differ from the printed ones. The page is read as printed with macOS text recognition, on the computer. Elsewhere the statement is refused with a suggestion to use a CSV export. A misread digit makes reconciliation fail.
- **Credit card summary boxes** (previous balance, purchases / charges, cash advances, payments / credits, total amount due) are used as the opening balance, printed totals and closing balance.
- **Payee names are not covered by the balance checks.** They are derived from the narration and can be wrong even when every amount is proven.
- **Comma-decimal amounts** (`1.234,56`) are not supported; lakh grouping (`1,23,456.78`) is. Amounts must show two decimal places.
- **One statement per import, one currency per statement.** Multi-account statements are not split.
- **Unusual layouts** (amounts that are not on the dated line, columns that wrap) may not parse. When they don't, reconciliation fails instead of producing wrong data. Narrations that wrap over several lines are supported.
- **Merchant names** are derived from descriptions by stripping card-network prefixes and reference numbers. They are not authoritative.
- **Transfer/refund classification** from wording is a heuristic. It is always listed for review, and it does not affect reconciliation (which uses money in/out only).
- **Tested only on synthetic PDFs.** These cover 4 layouts × 3 date formats, bank and card, whole-line and separately positioned cells, in monospaced and proportional fonts. Two more, printed by a browser and laid out like Indian and US bank statements (lakh commas, UPI narrations, summary balances above the rows), are in `tests/fixtures/`; all data is made up. **Only two real statements have been tried** (a credit card and a savings account from different layouts, 29 Dec 2026). Both were refused at first and reconciled after fixes. Nothing from them is stored in this repository.

## 9. Tests and scripts

- `tests/test_statements.py` covers:
  - amount and date formats, and line classification;
  - day/month inference, including the truly ambiguous case, and year rollover;
  - round trips for every layout and date format, bank and card;
  - missing, flipped and duplicated rows located correctly;
  - lost sign recovery, ambiguous directions refused, and the partial/unverified statuses;
  - real PDF extraction with positioned cells in Courier and Helvetica, and a PDF with no text layer;
  - that the committed samples are reproducible byte for byte;
  - the CLI paths.
- `tests/test_skill_bundle.py` checks PDF import from the unpacked skill in isolated mode.
- `scripts/make_sample_statements.py` regenerates `data/sample/statement.pdf`, `card_statement.pdf` and `statement_broken.pdf` from the synthetic CSV.
- `scripts/demo_statement_import.sh` runs the whole feature end to end.
