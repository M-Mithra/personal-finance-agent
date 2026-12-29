# 15. MCP Server

## 1. Purpose

`personal-finance-agent mcp` exposes the verified spending and tax tools over the
[Model Context Protocol](https://modelcontextprotocol.io), so any MCP client can use them.
That includes Claude Desktop, Claude Code, Cursor, and LangChain / LangGraph through `langchain-mcp-adapters`.
The client's model picks the tools and phrases the answer. Every figure still comes from the same
deterministic, independently verified code as the CLI and the web UI (DEC-038).

It is the answer to "can LangChain use this?" without adding LangChain here: the project keeps zero
runtime dependencies (DEC-019), and one server works for every MCP-speaking framework.

## 2. Running it

The server speaks JSON-RPC 2.0 over stdin/stdout (the MCP stdio transport), one message per line.
The client starts it. You don't run it in a terminal yourself.

```bash
personal-finance-agent mcp [--csv FILE] [--root DIR ...] [--profile P.json --reported AIS.csv --today D]
```

- `--csv` loads data at start (default: the bundled sample). The model can load other files with `load_data`.
- `--root DIR` allows `load_data` and `tax_report` to read files in `DIR` too. The working directory is always allowed; with `uv --directory` that is the repository.
- `--profile/--reported/--today` pre-load tax inputs, so `tax_report` and tax questions work at once.
- `-v` logs execution events to stderr. stdout carries protocol messages only.

### Claude Desktop

`~/Library/Application Support/Claude/claude_desktop_config.json` (Windows: `%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "personal-finance-agent": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/personal-finance-agent", "run",
               "personal-finance-agent", "mcp", "--root", "/Users/you/Documents/finance"]
    }
  }
}
```

Restart Claude Desktop. Then ask, for example: "Load ~/Documents/finance/hdfc-march.pdf and tell me where
my money went", or "Load the India tax sample and review the return."

### Claude Code

```bash
claude mcp add personal-finance-agent -- uv --directory /ABSOLUTE/PATH/TO/personal-finance-agent run personal-finance-agent mcp
```

### Cursor

`~/.cursor/mcp.json` takes the same `mcpServers` block as Claude Desktop.

### LangChain / LangGraph

```python
from langchain_mcp_adapters.client import MultiServerMCPClient

client = MultiServerMCPClient({"finance": {
    "command": "uv", "transport": "stdio",
    "args": ["--directory", "/ABSOLUTE/PATH/TO/personal-finance-agent", "run", "personal-finance-agent", "mcp"],
}})
tools = await client.get_tools()   # LangChain tools, usable in any LangGraph agent
```

## 3. Tools

| Tool | Does | Notes |
|---|---|---|
| `load_data` | Load one file (`path`) or several together (`paths`): a CSV, or a PDF/text statement (only if it reconciles), or `sample: spending \| tax_india` | Paths must be inside an allowed folder. A statement that doesn't reconcile is refused with the first failing check. With several files, `same_money_questions` lists equal amounts that may be one transfer; the user's answers go back in `same_money` or `separate_money` |
| `dataset_summary` | Source, counts, date range, months, currency, monthly spending, rejected rows, statement reconciliation, whether tax inputs are loaded | |
| `money_checkup` | Income, spending and savings rate per month, regular payments, price changes, possible double charges | Whole dataset, main currency; carries `trust` |
| `month_overview` | Verified month: total with the change from the previous month, categories, merchants, largest expenses, income | Same as the web overview; each block carries its trust |
| `ask` | The deterministic agent: spending questions, and tax questions once tax inputs exist | Returns status, verification and evidence. Takes `previous` for follow-ups; `understood_as` says how an everyday wording was read. Investment, credit and loan advice is declined |
| `month_story` | The latest month in a few sentences, with one thing to do | |
| `find_payments` | Payments to one shop, person or group, in all and per month | |
| `whats_next` | Regular bills and income, what is expected next, month-end estimate | Estimates |
| `savings_plan`, `what_if` | What it takes to have an amount left over; what spending less would keep | Estimates from recent months |
| `check_goals` | A month against goals passed in the call | Nothing is saved |
| `calculate` | One exact sum, so the model does no arithmetic | |
| `tax_packs` | Rule packs with law, verification date, status and sources | |
| `tax_starter_profile` | A blank IN, US or UK profile to fill in | |
| `tax_report` | The full review from `build_tax_report` | `profile` (object) or `profile_path`; `reported_csv` or `reported_path`; `today`; `section` (`summary` by default, `all`, or one of `comparison`, `computation`, `verification`, `bank`, `reported`, `forms`, `advance_tax`, `flags`, `deadlines`, `plan`, `documents`); `format: markdown` for workpaper text. Without a profile the last inputs are reused, and the inputs are kept for `ask` |

Results are JSON text plus `structuredContent` for objects. Bad arguments come back as tool results with
`isError: true` and a message the model can act on (for example, the months that exist, or the profile field
that is wrong), not as protocol errors. All tools are annotated read-only, idempotent and closed-world.

The `initialize` result carries instructions for the model:
- quote figures exactly as returned, with their trust;
- present tax results as estimates for professional review;
- never claim anything was filed or paid;
- understand that results go to the client's model.

## 4. Protocol

- Versions `2025-06-18` (preferred), `2025-03-26` and `2024-11-05`. The server echoes the client's version when it supports it, otherwise it answers with the newest.
- Methods: `initialize`, `ping`, `tools/list`, `tools/call`. Notifications (`notifications/initialized`, `notifications/cancelled`, ...) get no reply.
- Errors: parse error (-32700), invalid request (-32600), unknown method (-32601), unknown tool or malformed arguments (-32602), and unexpected exceptions (-32603). For -32603 the traceback goes to stderr and is not sent to the client; the server keeps running.
- Batches (arrays) are answered for older clients.

## 5. Safety and privacy

- **File access:** only inside the allowed folders. Paths are resolved, symlinks included, before the check, so `../` and links out of a folder are refused. Files are only parsed, never written.
- **No actions:** no tool files a return, pays, moves money, or sends anything anywhere. The server makes no network requests.
- **Where data goes:** tool results go to the client's model. With Claude Desktop, Cursor or a cloud LangChain model, the totals, merchant names, largest expenses and tax figures leave the computer. The server's instructions say so, and so does this page. For fully local use, pair it with a local model (for example, a LangGraph agent on Ollama), or use the CLI or web UI with the deterministic agent.
- **No model inside:** `ask` always uses the deterministic agent. The client's model is the only model involved.

## 6. Tests and checks

- `tests/test_mcp_server.py` (19 tests) covers:
  - version negotiation, notifications, ping, every error code, batches, contained exceptions;
  - well-formed tool schemas and stdout carrying only protocol lines (`serve` over in-memory streams), plus a real subprocess run of the CLI;
  - refused paths (absolute, `../`, home directory, a symlink out of a root), relative paths, a reconciled and a broken PDF statement;
  - the verified month overview, answers and declines from `ask`;
  - the India sample end to end (same figures as the CLI and web), UK from a starter, profile and AIS from files, bad tax inputs, and packs.
- `scripts/mcp_sdk_check.py` runs the server under the official MCP Python SDK client (`uv run --no-project --with "mcp==1.12.4" python scripts/mcp_sdk_check.py`). It checks negotiation, each kind of tool, an error result and ping.

## 7. Limitations

- stdio only (no HTTP transport), one client per process, one dataset per server.
- Tools only: no MCP resources or prompts yet.
- Tool results can be large (`section=all`, full overviews). The compact `summary` section is the default for that reason.
