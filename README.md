# Personal Finance Agent

A Python project for personal transaction and spending analysis, demonstrating a complete agent-engineering lifecycle from deterministic analytics through an experimental LLM-driven agent loop.

## What It Does

The Personal Finance Agent analyzes transaction/spending data to answer questions like:

- How much did I spend in a given period?
- How does spending compare across months?
- What categories or merchants contributed most to spending?
- Why did spending increase or decrease?

And, as a **tax assistant** that works like a chartered accountant (India, US, UK, or any country via a rule pack):

- How much tax do I owe, and is the old or new regime cheaper?
- Which ITR form do I file, and by when? Am I paying advance-tax interest?
- Does my return match my AIS / 26AS (or 1099s)? What will draw a notice?
- How can I legally pay less?

It distinguishes between **observed facts** (computed from transaction data), **evidence-supported interpretations**, and **unsupported assumptions**.

## Quick Start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync

# Open the web UI (local only; sample data unless you load your own)
uv run personal-finance-agent serve --open

# Ask a question (uses the bundled sample data unless you pass --csv)
uv run personal-finance-agent ask "How much did I spend in August?"
uv run personal-finance-agent ask "Compare August and September" --csv my_transactions.csv
uv run personal-finance-agent ask "and October?" --previous "How much did I spend in September?" --csv bank.csv --csv card.csv
uv run personal-finance-agent coach story --csv bank.csv                       # the month in short, for an agent to read
uv run personal-finance-agent goals --set "group:Dining=200" --csv bank.csv    # monthly goals, kept on this computer

# Interactive session
uv run personal-finance-agent chat --csv my_transactions.csv

# Validate a CSV and see which months it covers
uv run personal-finance-agent check --csv my_transactions.csv
uv run personal-finance-agent checkup --csv my_transactions.csv   # savings rate, regular bills, price rises, double charges

# Import a PDF bank or card statement, proven against its own balances
uv run personal-finance-agent import statement.pdf -o statement.csv
uv run personal-finance-agent ask "How much did I spend in August?" --csv statement.pdf
```

Useful flags: `--json` (machine-readable output), `--trace` (show every lifecycle step), `--provider ollama|gemini` (use the experimental LLM loop; all figures are still computed and verified by deterministic tools). `python -m personal_finance_agent` and `python main.py` work too.

Exit codes: `0` answered or asked a clarifying question, `1` unusable file or configuration, `3` no verified answer.

### Web UI

`serve` opens a local web interface on `http://localhost:8765`. Load a CSV or PDF statement, see a verified overview of each month, and ask questions. Open "Amounts checked" under an answer to see what was calculated and how it was checked. Statements display their reconciliation as a printed receipt. The page runs on your computer: it binds to localhost and refuses cross-site requests. It sends nothing out unless you set up Gemini and switch it on, and it tells you what Gemini gets before you do.

![Web UI: a month at a glance and an answer with its checks open](docs/images/ui-answer.png)

The **Tax** tab prepares a return from a taxpayer profile, your bank data and an optional AIS / 26AS / 1099 / P60 CSV. It shows tax under every option, the return form, deadlines, flags, the AIS match, a sourced computation sheet and lawful savings, and lets you download the workpaper. Press "Try the India example" to see it work.

![Tax tab: the India example](docs/images/ui-tax.png)

The UI source is in [web/](web/) (React + TypeScript). The built app is committed, so Node.js is only needed to change it: `bash scripts/build_web.sh`. Details: [docs/13_web_ui.md](docs/13_web_ui.md).

### Logging and configuration

Every run gets an execution id. Logging is off by default:

```bash
uv run personal-finance-agent ask "How much did I spend in August?" -v                    # events to stderr
uv run personal-finance-agent ask "How much did I spend in August?" --log-file run.jsonl  # JSON lines
```

Events cover each lifecycle stage plus an `execution_completed` summary (status, tools, verification results, error categories, duration). Your question is logged as `[request]` unless `PFA_LOG_REQUEST_TEXT=true`; answers, transactions, and API keys are never logged.

To keep keys and settings with the project, put them in a `.env` file in the project folder, one `NAME=value` per line (for example `GEMINI_API_KEY=...`). Git ignores it, and a value there wins over the same setting in your shell.

Settings can also come from environment variables (flags win): `PFA_CSV`, `PFA_PROVIDER`, `PFA_MODEL`, `PFA_OLLAMA_URL`, `PFA_TIMEOUT`, `PFA_MAX_MODEL_STEPS`, `PFA_MAX_TOOL_CALLS`, `PFA_LOG_LEVEL`, `PFA_LOG_FORMAT` (`text`/`json`), `PFA_LOG_FILE`, `PFA_LOG_REQUEST_TEXT`. See [config.py](src/personal_finance_agent/config.py).

### CSV format

One row per transaction, with a header containing these columns:

| Column | Example | Notes |
|---|---|---|
| `transaction_id` | `T-0001` | Unique per row |
| `date` | `2025-08-14` | ISO `YYYY-MM-DD` |
| `description` | `Weekly groceries` | |
| `merchant` | `Fresh Mart` | May be empty |
| `amount` | `52.10` | Positive magnitude; direction is separate |
| `direction` | `expense` | `expense`, `income`, `transfer`, `refund` |
| `category` | `Groceries` | May be empty |
| `currency` | `USD` | Totals are never added across currencies |

Rows that fail validation are skipped and reported (`check` lists them); the rest are analyzed. See [data/sample/transactions.csv](data/sample/transactions.csv) for a complete example.

### PDF statements

`import` reads a bank or credit-card statement (PDF with a text layer, or text) locally, and checks every extracted row against the statement's own numbers. Opening balance plus transactions must equal every running balance, every "brought/carried forward" line, the closing balance, and printed totals, to the cent. Only a statement that reconciles is used. When one doesn't, you get the page and line where the numbers break, and the likely cause:

```
FAIL  running balance printed 6010.31, rows give 6051.51 (off by 41.20): a transaction of 41.20
      is probably missing or misread between page 1 line 12 and page 1 line 13
```

Requires the `pdf` extra (`uv sync --extra pdf`; included in the dev group and bundled in the skill). Details, supported formats and limitations: [docs/12_statement_import.md](docs/12_statement_import.md). Try it with `bash scripts/demo_statement_import.sh`.

### Tax assistant

`tax` does a CA's pre-filing review from a taxpayer profile (the Form 16 / W-2 / P60 facts a bank statement can't show), your bank data, and optionally the AIS / 26AS / 1099 figures:

```bash
uv run personal-finance-agent tax init --jurisdiction IN -o me.json       # starter profile to fill in
uv run personal-finance-agent tax --profile examples/tax/india_profile.json \
    --csv data/sample/tax_india_transactions.csv --reported examples/tax/india_ais.csv
uv run personal-finance-agent ask "Old or new regime?" --profile me.json --csv bank.csv
```

It computes the tax under every filing position (India old vs new regime, US standard vs itemized), verifies each computation independently, and reports the return form, deadlines, advance-tax interest (s.234B/234C), mismatches with the AIS, compliance flags (cash deposits, LRS TCS, crypto, rent TDS) and savings, each saving an exact recomputation. Every rate comes from a dated, sourced JSON rule pack: India FY 2025-26 and tax year 2026-27 (Income-tax Act, 2025), US 2025/2026 (incl. OBBBA), UK 2025-26/2026-27, Australia, and a template for any other country. `-o workpaper.md` writes a reviewable workpaper. Estimates for preparation, not tax advice; it never files or pays anything. Details: [docs/14_tax_assistant.md](docs/14_tax_assistant.md). Try it with `bash scripts/demo_tax.sh`.

### MCP server (Claude Desktop, Cursor, LangChain)

`mcp` runs a Model Context Protocol server, so any MCP client can use the verified tools: load a CSV or PDF statement, get a verified month overview or money check-up, ask the agent, or prepare a tax return. Add it to Claude Desktop (`claude_desktop_config.json`):

```json
{"mcpServers": {"personal-finance-agent": {"command": "uv",
  "args": ["--directory", "/ABSOLUTE/PATH/TO/personal-finance-agent", "run", "personal-finance-agent", "mcp"]}}}
```

LangChain / LangGraph agents get the same tools through `langchain-mcp-adapters`; there is no LangChain dependency here. Files are read only from the folders you allow (`--root`), nothing is filed or sent, and tool results go to the client's model, so a cloud model sees your figures. Details: [docs/15_mcp_server.md](docs/15_mcp_server.md).

## Architecture

The project is built in slices, from deterministic foundation to experimental LLM integration:

### Deterministic Analytical Foundation
- Canonical transaction model with exact `Decimal` arithmetic
- Spending summary, category analysis, merchant analysis, noteworthy transactions, period comparison
- CSV loading with validation and normalization
- Committed synthetic sample data for reproducible tests

### Deterministic Verification
- Independent recomputation of analytical results
- Trust classification: verified / failed / inconclusive / unverified
- Verification is separate from analysis and cannot be overridden

### Deterministic Agent Runtime
- Explicit lifecycle: Understand → Plan → Act → Observe → Validate → Update State → Replan → Verify → Respond
- Explicit `AgentState` with full trajectory recording
- Deterministic understanding (keyword matching), planning, and response generation

### Experimental LLM-Driven Execution Loop (DEC-023)
- Opt-in bounded loop that uses an LLM as a reasoning subroutine
- LLM proposes tool calls or final responses; runtime validates, executes, verifies
- Budgets: 6 model steps / 4 tool calls / 2 repeated identical calls / 1 invalid-response retry
- Reversed `period_comparison` periods rejected (not normalized)
- Deterministic grounding gate on currency-anchored monetary figures
- Hybrid pending-action handling: deterministic gap-fill after LLM tool calls

### Provider-Neutral LLM Abstraction
- `LLMClient` interface: `model_identifier`, `complete`, `reason`, `generate_response`
- Structured response types (`ToolCall`, `ModelResponse`, `LLMRequest`)
- Tool definitions, error vocabulary, deterministic `FakeLLMClient` for tests
- No provider SDK or hard-coded model dependencies in the runtime

### LLM Providers (Experimental)
- `OllamaLLMClient` adapter for Ollama's local HTTP API (stdlib only, no SDK)
- Qwen3:1.7B is the current **provisional** MVP model candidate; Qwen3:4B retained as evaluation baseline
- `GeminiLLMClient` adapter (hosted) behind the same interface, installed via the optional `gemini` extra (`uv sync --extra gemini`; included in the dev group). When used, your question, totals, categories and the names of shops or people you paid are sent to Google's Gemini API; bank descriptions and reference numbers are not
- Shared `create_llm_client(provider, ...)` factory used by the CLI and the evaluation runner

### Command Line Interface
- `ask`, `chat`, and `check` commands over a user-supplied CSV
- Deterministic agent by default; `--provider` opts into the LLM loop
- Bare month names resolve to the year of the most recent transaction in the file

## Current Status

| Component | Status |
|---|---|
| Deterministic analytics | Implemented and tested |
| Deterministic verification | Implemented and tested |
| Deterministic agent runtime | Implemented and tested |
| Provider-neutral LLM abstraction | Implemented and tested |
| Ollama adapter | Implemented and tested |
| Gemini adapter (optional extra) | Implemented and tested (experimental) |
| Command line interface | Implemented and tested |
| Observability, error categories, config (Milestone 7) | Implemented and tested |
| PDF statement import with reconciliation | Implemented and tested on synthetic statements; not yet tried on real bank PDFs |
| Local web UI (`serve`) | Implemented; API tested, UI checked by screenshots at desktop and phone sizes |
| Tax assistant (IN / US / UK / generic rule packs) | Implemented; engines tested against hand-computed examples, every computation independently re-verified; not a substitute for professional review |
| MCP server (stdio; Claude Desktop, Claude Code, Cursor, LangChain via adapters) | Implemented; tested in-process, as a subprocess and with the official MCP SDK client |
| LLM-driven execution loop (DEC-023) | Implemented and tested |
| DEC-023 decision status | **PROPOSED / provisional-experimental** |
| Qwen3:1.7B via Ollama | Provisional MVP candidate |
| Deterministic evaluation (28 cases) | 9 pass, 0 fail, 19 need human review |
| Blind evaluation (1,020 generated questions, unseen wording, no LLM, 2026-12-28) | 82.6% correct, 15.6% declined or asked back, 1.8% wrong ([method](docs/07_testing_and_evaluation.md#3413-blind-evaluation)) |
| Money check-up (`checkup`, `ask`, MCP) | Implemented and tested on synthetic data |
| LLM-mode evaluation | Runs locally; human review not yet completed |

**This is not a production-ready system.** The LLM integration is experimental and provisional. The deterministic path remains the default and regression baseline.

## Testing

Run the full test suite (offline, deterministic, no model needed):

```bash
uv run python -m unittest discover -s tests
```

Current test suite: **803 tests: 801 pass, 2 skipped** (the live-provider tests, off by default). LLM-loop and CLI tests use the scripted `FakeLLMClient`.

Live provider tests call real models and only run when you opt in:

```bash
PFA_LIVE_TESTS=1 uv run python -m unittest discover -s tests/integration -t .
```

The Ollama test also needs a reachable Ollama server; the Gemini test also needs `GEMINI_API_KEY`.

## Evaluation

```bash
uv run python -m eval                                  # deterministic agent, all 28 cases
uv run python -m eval --suite core --mode llm          # LLM loop via Ollama (qwen3:1.7b)
uv run python -m eval --mode llm --provider gemini     # LLM loop via Gemini
```

Reports are written to `eval/results/` (git-ignored). Cases marked "needs review" require human judgment (explanation quality, safety tone) by design.

## Local LLM Experiments

To run live experiments with a local model:

1. Install and run [Ollama](https://ollama.ai/)
2. Pull the model: `ollama pull qwen3:1.7b`
3. Ensure Ollama is running on `http://localhost:11434`
4. Ask with `--provider ollama`, e.g. `uv run personal-finance-agent ask "Why did my September spending change?" --provider ollama`

Live model behavior is non-deterministic; budgets, verification, the grounding gate, and deterministic fallback exist precisely because of this.

## Documentation

Detailed documentation is in the `docs/` directory:

- `docs/01_problem_and_objectives.md` — Problem statement and objectives
- `docs/02_requirements.md` — Functional, agent, data, safety, and non-functional requirements
- `docs/03_system_design.md` — High-level system architecture and boundaries
- `docs/04_agent_design.md` — Agent behavior, runtime model, state, planning, evaluation considerations
- `docs/05_data_design.md` — Logical transaction data model
- `docs/06_implementation.md` — Implementation slices, module mapping, development workflow
- `docs/07_testing_and_evaluation.md` — Testing strategy, evaluation phases, LLM-loop test evidence
- `docs/08_deployment_and_operations.md` — Deployment and operations approach
- `docs/09_decisions_and_changes.md` — Engineering decision log (DEC-001 through DEC-042)
- `docs/10_llm_integration_design.md` — LLM integration architecture and boundary design
- `docs/11_local_llm_integration.md` — Local LLM experiments, Qwen3 results, live verification
- `docs/12_statement_import.md` — PDF statement import and self-reconciliation
- `docs/13_web_ui.md` — local web UI: architecture, API, security
- `docs/14_tax_assistant.md` — tax assistant: rule packs, engines, verification, bank reading, AIS matching, forms, deadlines, planning
- `docs/15_mcp_server.md` — MCP server: setup for Claude Desktop, Claude Code, Cursor and LangChain, tools, safety
- `scripts/README.md` — every script and what it does

## Project Philosophy

- **Start simple** — Build a working vertical slice before adding complexity
- **Evidence before complexity** — Add infrastructure only when justified by requirements
- **Deterministic where possible** — Use conventional computation for arithmetic, filtering, aggregation
- **LLM/agent where useful** — Use reasoning for understanding, planning, interpretation
- **Verification is part of the system** — Important outputs are checked against data
- **Evaluation-driven development** — Agent quality is assessed through defined cases, not impressions
- **Documentation as an engineering artifact** — Decisions and reasoning are recorded as the system evolves

## Online Version

The same page can run as a plain website, with no server: the Python package runs inside the visitor's browser (Pyodide, in a web worker), so an uploaded statement stays on their device. Model providers are off, and answers about a visitor's own accounts are forgotten when the page is closed.

```bash
(cd web && npm ci)
uv run python scripts/build_online.py     # -> dist/online/, about 14 MB, for any static host
```

PDFs whose hidden text differs from the printed text need the text recognition built into macOS, so the online version refuses them.

## Agent Skill

The agent is also packaged as a SKILL.md skill for coding agents (Claude Code, Codex CLI, Cursor, and others). The skill bundles the standard-library package, so it runs offline with no installation beyond Python 3.12+ or `uv`.

```bash
uv run python scripts/build_skill.py
# -> dist/personal-finance-agent-skill-<version>.zip
```

To try it in Claude Code, unzip it into `~/.claude/skills/`. The same download also works as an MCP server: `python3 scripts/pfa.py mcp`. Sources: [skill/SKILL.md](skill/SKILL.md) (agent instructions), [skill/scripts/pfa.py](skill/scripts/pfa.py) (launcher), and [skill/LISTING.md](skill/LISTING.md) (draft marketplace listing). Launch drafts are in [docs/launch/](docs/launch/).

## License

[PolyForm Noncommercial 1.0.0](LICENSE). Use, modification, and sharing are free for personal, research, educational, and other noncommercial purposes. Commercial use requires a separate license from the author: open an issue at https://github.com/M-Mithra/personal-finance-agent to ask.

Copyright (c) 2026 Mithra.
