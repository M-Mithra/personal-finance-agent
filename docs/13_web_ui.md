# 13. Web UI

Status: implemented (DEC-033). Run it with `uv run personal-finance-agent serve --open`. Code: `web/` (React), `src/personal_finance_agent/web/` (server).

## 1. Purpose

A local web interface for using and testing the agent as a person would. Load your data, see a verified overview of each month, and ask questions, with the evidence behind every answer one click away. It reflects the project's core promise visually: every number is computed by deterministic code and independently re-verified, and the UI shows that proof instead of asking for trust.

## 2. Running it

```bash
uv run personal-finance-agent serve --open            # sample data, opens the browser
uv run personal-finance-agent serve --csv statement.pdf
uv run personal-finance-agent serve --port 9000 --provider ollama
```

`serve` accepts the same data, statement and model options as `ask`. The server listens on `127.0.0.1:8765` by default.

**Developing the UI:** run `serve`, then `cd web && npm run dev`. Vite serves the app with hot reload and proxies `/api` to the running server. `bash scripts/build_web.sh` rebuilds the production bundle into `src/personal_finance_agent/web/static/`. That bundle is committed, so end users don't need Node.js.

## 3. Architecture

```
browser ── React app (static, built by Vite) ──fetch /api/*──▶ http.server (stdlib)
                                                                 ├─ cli.load_transactions / statements import
                                                                 ├─ web/overview.py → runtime tools + verify_for
                                                                 └─ cli.answer → run() / run_llm_loop()
```

- **The server** (`web/server.py`) uses only the standard library (`ThreadingHTTPServer`). It holds one dataset in memory and reuses the existing layers:
  - the CLI's loaders, so a CSV or a reconciled statement loads exactly as on the command line;
  - the agent's `answer()`, so answers are identical to `ask`;
  - the runtime tools and `verify_for`, so the dashboard carries the same verification trust labels as agent answers.
- **The frontend** (`web/`) is React 18 + TypeScript + Vite. It has no UI framework and no chart library. Charts are hand-built SVG/HTML following the data-viz rules: a single validated series hue, at most 24px marks with 4px rounded data ends, hairline grids, tooltips on hover and keyboard focus, and a table view for every chart.

### API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Version and model providers, each with availability and a note (Ollama reachable? Gemini key and extra present?) |
| GET | `/api/dataset` | What is loaded: source, kind, coverage, monthly spending, rejected rows, statement reconciliation report |
| POST | `/api/dataset/sample` | Load the bundled sample data |
| POST | `/api/dataset/upload` | Body = raw file bytes, `X-Filename` header, optional `?currency=&date_order=&year=&account_type=`. CSV or reconciled statement → 200 with the dataset; statement that doesn't reconcile → 422 with the full reconciliation report (the current dataset is kept) |
| POST | `/api/payees` | `{"payee", "kind": "own"\|"spending"\|"forget"}` for a payee in the loaded file. Saves or undoes the answer on this computer → the refreshed dataset. Refused for sample data and unknown payees |
| GET | `/api/overview?month=YYYY-MM` | Month total, change vs the previous month, categories, merchants, largest expenses, income; each block has its verification trust |
| POST | `/api/ask` | `{"question", "provider": null\|"ollama"\|"gemini"}` → the agent's answer plus evidence summaries, verification, notes, trajectory, execution ID and duration. Tax questions go to the tax advisor with the last tax inputs (DEC-037) |
| GET | `/api/tax/packs` | Tax rule packs with law, verification date, status and sources |
| GET | `/api/tax/starter?jurisdiction=IN\|US\|UK` | A blank taxpayer profile (the same JSON `tax init` writes) |
| GET | `/api/tax/inputs` | The tax inputs in use, or `null` (filled when `serve` is started with `--profile`/`--reported`/`--today`) |
| POST | `/api/tax/sample` | Load the synthetic India example: its bank transactions become the dataset, and its profile, AIS and date are returned and kept |
| POST | `/api/tax/report` | `{"profile", "reported_csv", "today"}` (1 MB cap) → `{"report", "markdown", "inputs"}`: the same `build_tax_report` as `personal-finance-agent tax`, run over the loaded dataset. Bad input → 422 with a message naming the field; the previous inputs are kept |

## 4. The interface

- **Your data (left rail):**
  - the source, its kind (Sample / CSV / Statement), the transaction count, date range and currency;
  - for statements, a **receipt** printed like a till roll: opening balance, + money in, − money out, = computed, printed closing, checks passed, and a *Reconciled* stamp;
  - a drag-and-drop or file-picker upload, with statement options (currency, year, day/month order, account type) and a "stays on this computer" note.
  - A statement that doesn't reconcile is refused with the first failing checks, which name the page and line, and the previous data stays loaded.
- **The month (centre):**
  - one card: what was spent, the change from the previous month, a calendar where a deeper shade means more was spent that day, with every day the same size (point at one to read it, choose one to list its payments in a popup on the date and mark them in the lists below; moves to an own account are listed as not counted), money in, the biggest payment, and money moved between the user's own accounts, which is not counted;
  - categories as bars, the shops and people paid, and the biggest payments. With two or more months, the month buttons above carry each month's total;
  - one line says that every spending total was calculated twice and matched. A block shows a warning chip only if its own check did not pass.
- **Ask (right):**
  - starter questions built from the months in the data, and two more after each answer;
  - progress is shown one step at a time. The steps follow a clock, because the server sends the answer in one piece;
  - lists in an answer are drawn as bars from the verified evidence, only when the whole list matches it. Otherwise the text is shown as written;
  - one line under an answer says "Amounts checked" and, for a model, "worded by Gemini". It opens to the sums that were run, notes and a technical log;
  - only usable models are offered. The first time one is chosen, a notice lists what it gets and never gets, and it is used only after "Use Gemini". Tax questions never go to a model;
  - drag the left edge to change the width (arrow keys work, double-click resets). The width is remembered. On narrower screens the panel is below, and its height can be dragged.
- **Tax tab** (top-bar switch, or `?view=tax`):
  - *left:* country (one per rule pack), "Try the India example", tax year (from the packs), quick fields for the common figures (salary, tax withheld, regime / filing status, HRA and rent, 80C/80D, IRA/HSA, pension, Gift Aid) and the full profile as JSON, kept in step both ways. Fields that bank data can fill say "from bank data" when empty. Then the third-party statement CSV (AIS / 26AS / 1099 / P60), the "as of" date, and **Compute and verify**;
  - *centre:* the review in workpaper order. A combined alert for filing deadlines due within 30 days comes first. Then: hero total tax with the verification chip, then refund or balance due, taxable income, best position and points to resolve. Then filing positions as bars or a table, the return form with its caveats, flags by severity (icon and label, never colour alone), the AIS / 26AS match, and the computation sheet (section and source on every line, with transaction IDs on hover, an optional slab-by-slab view, and the independent checks). Then dates, advance tax, lawful savings (with missed ones apart), what was read from the bank, the document checklist, working notes, sources and the disclaimer;
  - **Workpaper** downloads the markdown workpaper and **JSON** the full report, both generated in the browser from what the server returned;
  - the Ask panel switches to tax suggestions and footer text. Questions use the computed inputs.
- **Theme:** system, light or dark (toggle in the top bar, remembered per browser). Dark mode uses its own palette steps, not an inversion.
- **Links:** `?q=` asks a question on load, `?month=YYYY-MM` opens a month, `?view=tax` opens the Tax tab, and `?theme=light|dark` sets the theme (used by the screenshot script and handy for sharing a view).
- **Responsive:** three columns on wide screens, two below 1280px (Ask moves below), one below 860px. Checked at 1440px, 500px, and 390px phone emulation.

## 5. Security and privacy

- **Local by default:** binds to `127.0.0.1`. `--host` with another address prints a warning, because there is no authentication.
- **DNS rebinding:** requests whose `Host` header isn't this server get 403.
- **Cross-site requests:** POSTs with a foreign `Origin` get 403, so a website open in the browser can't load files into the agent or ask questions.
- **Uploads:** at most 20 MB, and only `.csv`, `.pdf` or `.txt`. They are written to a private temporary file just long enough to parse, then deleted, and error messages never reveal the temporary path.
- **No persistence:** the dataset and the tax inputs live in server memory only; nothing is filed. Answers about own-account payees are saved on this computer (`~/.personal-finance-agent/payees.json`). The browser stores only the theme and the width of the chat.
- **No external requests from the page:** no web fonts, CDNs or analytics. Only the optional Gemini mode sends anything out, from the local server, after the user accepts a notice of what is sent. The UI uses system fonts and inline SVG icons.
- **Static files:** only files inside the built app directory are served. Path traversal falls back to the app's index page.

## 6. Tests and scripts

- `tests/test_web.py` (24 tests) covers:
  - every endpoint, including the deterministic and LLM-provider ask paths and an unavailable provider;
  - CSV, reconciled and broken statement uploads, statement options, size, type and empty-file limits, and temp-file deletion;
  - Host and Origin protections;
  - that the committed build is complete (every asset referenced by `index.html` exists);
  - the SPA fallback, path traversal, and the "not built" page;
  - that overview categories reconcile to the month total.
- `tests/test_web_tax.py` (13 tests) covers the tax endpoints: packs and starters, the India sample (figures equal to the CLI's), a report with no bank data in that currency, tax-aware Ask and the spending boundary, clear 422s for bad profiles, statements, dates and years (the previous inputs kept), the Origin check, and `parse_reported`.
- `scripts/build_web.sh` builds the UI with `npm ci` and the pinned versions in `web/package-lock.json`.
- `scripts/ui_screenshots.mjs` drives the real UI in the local Chrome through the DevTools protocol (Node's built-in WebSocket, no extra packages). It types a question, opens "Show the work", loads a reconciled statement in dark mode, uploads a broken statement through the file picker, and renders a 390px phone view. For the Tax tab it presses "Try the India example", types a tax question, and captures the whole review in dark mode and at 390px. `--only spending|tax` runs one half.

## 7. Limitations

- **Single user, single dataset per server.** Opening the UI in two tabs shares the dataset.
- **No conversation memory:** each question is independent, as in the CLI (follow-up questions are a roadmap item).
- **No automated frontend tests:** UI behaviour is checked through the Python API tests, TypeScript strict typechecking, and the screenshot script, not a JS test runner.
- **The committed build can drift from `web/` source** if someone edits the source without rebuilding. The tests catch a broken build (missing assets) but not a stale one.
