"""Command line entry point: `ergohub-mcp` (stdio) or `ergohub-mcp --http` (Streamable HTTP)."""

from __future__ import annotations

import argparse
import os

import logging

from .server import mcp


def main() -> None:
    parser = argparse.ArgumentParser(prog="ergohub-mcp", description=__doc__)
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "8765")))
    args = parser.parse_args()
    # httpx logs every request at INFO, including URLs with usernames; keep stderr quiet
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.http:
        # stateless: every request carries its own auth, so the server can run as several replicas
        mcp.run("streamable-http", host=args.host, port=args.port, stateless_http=True)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
