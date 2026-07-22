"""Standalone stdio entry point for the Procurement MCP service."""

from procureflow_mcp.procurement_server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
