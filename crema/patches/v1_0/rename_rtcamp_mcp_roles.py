"""Rename the roles rtcamp_mcp left behind (MCP User, MCP Write User, MCP Manager, MCP Planner) to the
Crema roles, on sites that had Crema installed already. A site that installs Crema gets this in
after_install instead, since Frappe marks every patch done when it installs an app."""

from crema.install import rename_old_roles


def execute() -> None:
    rename_old_roles()
