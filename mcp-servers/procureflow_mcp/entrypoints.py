"""Console entry points that keep every MCP server independently runnable."""

from __future__ import annotations

import os
from typing import Literal, cast

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

Transport = Literal["stdio", "sse", "streamable-http"]


def _run(server: FastMCP) -> None:
    transport_value = os.getenv("MCP_TRANSPORT", "stdio")
    if transport_value not in {"stdio", "sse", "streamable-http"}:
        raise ValueError("MCP_TRANSPORT must be stdio, sse, or streamable-http")
    transport = cast(Transport, transport_value)
    if transport != "stdio":
        host = os.getenv("MCP_HOST", "0.0.0.0")
        port = int(os.getenv("PORT", os.getenv("MCP_PORT", "8000")))
        allowed_hosts = [
            value.strip()
            for value in os.getenv(
                "MCP_ALLOWED_HOSTS",
                "127.0.0.1:*,localhost:*,[::1]:*",
            ).split(",")
            if value.strip()
        ]
        allowed_origins = [
            value.strip()
            for value in os.getenv(
                "MCP_ALLOWED_ORIGINS",
                "http://127.0.0.1:*,http://localhost:*",
            ).split(",")
            if value.strip()
        ]
        server.settings.host = host
        server.settings.port = port
        server.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        )
    server.run(transport=transport)


def run_vendor() -> None:
    from .vendor_server import mcp

    _run(mcp)


def run_quotation() -> None:
    from .quotation_server import mcp

    _run(mcp)


def run_policy() -> None:
    from .policy_server import mcp

    _run(mcp)


def run_procurement() -> None:
    from .procurement_server import mcp

    _run(mcp)


def run_communication() -> None:
    from .communication_server import mcp

    _run(mcp)
