"""Check the MCP server against the official MCP Python SDK as the client.

The server itself has no dependencies; this script borrows the SDK for one run
(uv fetches it into a throwaway environment, nothing is added to the project):

    uv run --no-project --with "mcp==1.12.4" python scripts/mcp_sdk_check.py

It starts `personal-finance-agent mcp` over stdio exactly as Claude Desktop
does, negotiates the protocol, lists the tools, and calls each kind of tool:
a verified month overview, a declined advice question, a US tax return built
from the starter profile, a markdown workpaper section, an error result, and
ping. Exit code 0 means every step behaved as expected.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[1]


def check(condition: bool, label: str) -> None:
    print(f"{'ok  ' if condition else 'FAIL'} {label}")
    if not condition:
        raise SystemExit(1)


async def main() -> None:
    params = StdioServerParameters(command="uv", args=["--directory", str(REPO), "run", "personal-finance-agent", "mcp"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            check(init.serverInfo.name == "personal-finance-agent", f"initialize: protocol {init.protocolVersion}")
            tools = [t.name for t in (await session.list_tools()).tools]
            check({"load_data", "month_overview", "ask", "tax_report"} <= set(tools), f"tools/list: {', '.join(tools)}")

            overview = (await session.call_tool("month_overview", {"month": "2025-09"})).structuredContent
            check(overview["summary"] == {"total": "3162.20", "count": 29, "trust": "verified"},
                  "month_overview 2025-09: 3162.20, verified")
            declined = (await session.call_tool("ask", {"question": "Should I invest in stocks?"})).structuredContent
            check(declined["response_status"] == "unsupported", "ask: investment advice declined")

            profile = (await session.call_tool("tax_starter_profile", {"jurisdiction": "US"})).structuredContent["profile"]
            profile["salary"] = {"gross": 95000, "tax_withheld": 11000}
            us = (await session.call_tool("tax_report", {"profile": profile, "today": "2026-12-28"})).structuredContent
            check(us["trust"] == "verified" and str(us["total_tax"]).startswith("12349"),
                  f"tax_report US 2025, $95,000 single: total tax {us['total_tax']}, verified")
            markdown = (await session.call_tool("tax_report", {"section": "flags", "format": "markdown"})).content[0].text
            check(markdown.startswith("# Tax computation workpaper"), "tax_report markdown section")

            error = await session.call_tool("month_overview", {"month": "1999-01"})
            check(error.isError, "tool error reported as isError")
            await session.send_ping()
            check(True, "ping")


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
