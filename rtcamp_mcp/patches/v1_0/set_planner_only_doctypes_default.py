"""Start the Planner-only DocTypes in Crema Settings with Client Script and Server Script, on sites that
had the app before the list was added."""

from rtcamp_mcp.install import create_mcp_settings, set_settings_lists_default


def execute():
    # Patches run before after_migrate: Crema Settings can't be saved until settings added since have
    # their defaults.
    create_mcp_settings()
    set_settings_lists_default("planner_only_doctypes")
