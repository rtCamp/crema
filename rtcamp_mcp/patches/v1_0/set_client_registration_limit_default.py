"""Store the default of the client registration limit, added to MCP Settings after its other fields."""

from rtcamp_mcp.install import create_mcp_settings


def execute():
    create_mcp_settings()
