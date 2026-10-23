"""Store the defaults of Crema Settings, which replaces the app's old block in site config."""

from crema.install import create_mcp_settings


def execute():
    create_mcp_settings()
