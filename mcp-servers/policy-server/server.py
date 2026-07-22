"""Standalone stdio entry point for the Policy MCP service."""

from procureflow_mcp.policy_server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
