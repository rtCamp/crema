"""Tools about the current user: who they are, and their defaults."""

import frappe

from rtcamp_mcp.mcp.defaults import get_user_defaults as build_user_defaults
from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class GetCurrentUser(MCPTool):
    """Return the authenticated user and their roles, which decide what the other tools return."""

    name = "get_current_user"
    title = "Get current user"

    def execute(self) -> dict:
        user = frappe.session.user
        return {
            "user": user,
            "full_name": frappe.utils.get_fullname(user),
            "user_type": frappe.get_cached_value("User", user, "user_type"),
            "roles": sorted(frappe.get_roles(user)),
        }


@register
class GetUserDefaults(MCPTool):
    """Return the current user's defaults: today, and their company, currency, fiscal year and
    employee where the site has them.

    Use these to fill report filters such as company or dates the way the ERP would.
    """

    name = "get_user_defaults"
    title = "Get my defaults"

    def execute(self) -> dict:
        return build_user_defaults()
