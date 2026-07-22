"""Standalone stdio entry point for the Vendor MCP service."""

from procureflow_mcp.vendor_server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
