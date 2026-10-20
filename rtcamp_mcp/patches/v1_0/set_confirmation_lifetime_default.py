"""Store the default of the confirmation lifetime, added to MCP Settings after its other fields."""

from rtcamp_mcp.install import create_mcp_settings


def execute():
    create_mcp_settings()
