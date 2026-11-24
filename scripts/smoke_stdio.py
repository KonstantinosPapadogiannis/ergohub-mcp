"""Smoke test: start the server over stdio, exactly like Claude Desktop does, and call tools.

usage: ERGOHUB_USERNAME=admin1 ERGOHUB_PASSWORD=... python scripts/smoke_stdio.py whoami admin_overview
"""

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main(calls: list[str]) -> None:
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "ergohub_mcp"], env=dict(os.environ)
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
        await s.initialize()
        for call in calls:
            name, _, raw = call.partition(":")
            res = await s.call_tool(name, json.loads(raw) if raw else {})
            flag = "ERROR" if res.is_error else "ok"
            text = "".join(getattr(c, "text", "") for c in res.content)
            print(f"--- {name} [{flag}]\n{text[:1500]}")


asyncio.run(main(sys.argv[1:]))
