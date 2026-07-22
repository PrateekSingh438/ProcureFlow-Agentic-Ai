"""Standalone stdio entry point for the Quotation MCP service."""

from procureflow_mcp.quotation_server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
