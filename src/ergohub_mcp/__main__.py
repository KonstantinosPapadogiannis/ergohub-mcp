"""Command line entry point: `ergohub-mcp` (stdio) or `ergohub-mcp --http` (Streamable HTTP)."""

from __future__ import annotations

import argparse
import os

import logging

from mcp.server.transport_security import TransportSecuritySettings

from .server import mcp


def main() -> None:
    parser = argparse.ArgumentParser(prog="ergohub-mcp", description=__doc__)
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP instead of stdio")
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "8765")))
    parser.add_argument(
        "--path",
        default=os.environ.get("MCP_PATH", "/mcp"),
        help="HTTP endpoint path; use a long random one when exposing a demo through a tunnel",
    )
    parser.add_argument(
        "--allowed-host",
        action="append",
        default=[h for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h],
        help="extra Host header to accept, e.g. the tunnel or proxy hostname (repeatable)",
    )
    args = parser.parse_args()
    # httpx logs every request at INFO, including URLs with usernames; keep stderr quiet
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.http:
        security = None
        if args.allowed_host:
            # The SDK only accepts localhost Host headers by default (DNS rebinding
            # protection). Behind a tunnel or reverse proxy, allow exactly that name.
            local = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
            security = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=local + args.allowed_host,
                allowed_origins=[f"https://{h}" for h in args.allowed_host],
            )
        # stateless: every request carries its own auth, so the server can run as several replicas
        mcp.run(
            "streamable-http",
            host=args.host, port=args.port, streamable_http_path=args.path, stateless_http=True,
            transport_security=security,
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
