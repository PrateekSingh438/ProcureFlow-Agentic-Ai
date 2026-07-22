"""Standalone stdio entry point for the Communication MCP service."""

from procureflow_mcp.communication_server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
