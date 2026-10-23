"""Store the default of the confirmation lifetime, added to Crema Settings after its other fields."""

from crema.install import create_mcp_settings


def execute():
    create_mcp_settings()
