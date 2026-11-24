"""Smoke test for Streamable HTTP mode: each caller sends its own ErgoHub JWT.

usage: python scripts/smoke_http.py http://127.0.0.1:8765/mcp <jwt> whoami my_projects
"""

import asyncio
import json
import sys

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main(url: str, token: str, calls: list[str]) -> None:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"} if token else {})
    async with streamable_http_client(url, http_client=http) as streams, ClientSession(*streams[:2]) as s:
        await s.initialize()
        for call in calls:
            name, _, raw = call.partition(":")
            res = await s.call_tool(name, json.loads(raw) if raw else {})
            text = "".join(getattr(c, "text", "") for c in res.content)
            print(f"--- {name} [{'ERROR' if res.is_error else 'ok'}]\n{text[:600]}")


asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
