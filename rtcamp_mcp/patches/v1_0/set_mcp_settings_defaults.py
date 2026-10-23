"""Store the defaults of Crema Settings, which replaces the "rtcamp_mcp" block in site config."""

from rtcamp_mcp.install import create_mcp_settings


def execute():
    create_mcp_settings()
