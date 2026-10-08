"""
rtCamp read-only MCP server.

Endpoint: /api/method/rtcamp_mcp.mcp.handle_mcp

Clients authenticate like any Frappe API client (OAuth bearer token, API key/secret, or a
session). Only users with the MCP User role may connect, and each tool returns only what that
user is permitted to read.
"""

import frappe
import frappe_mcp

from rtcamp_mcp.mcp.access import check_mcp_access

mcp = frappe_mcp.MCP("rtcamp-mcp")


def load_app_hooks():
    """Import every installed app's hooks module, as a desk page load does.

    Some apps patch other apps' functions when their hooks module is imported: rtcamp replaces
    hrms's leave-day count, pro-rating and earned-leave allocation. Outside developer mode Frappe
    serves hooks from its cache, so a worker that has only answered API calls may never import
    them, and tools like leave_balance would then run hrms without rtCamp's leave rules.
    Importing an already imported module does nothing, so this is cheap after the first call.
    """
    for app in frappe.get_installed_apps():
        frappe.get_module(f"{app}.hooks")


def load_tools():
    """Import every module that registers tools or prompts on `mcp`."""
    import rtcamp_mcp.mcp.analytics_tools
    import rtcamp_mcp.mcp.context_tools
    import rtcamp_mcp.mcp.prompts
    import rtcamp_mcp.mcp.rtcamp_tools
    import rtcamp_mcp.mcp.tools

    # Throwaway MCP Apps test (step 1 of the AI guide plan); delete with ui_spike.py. Loaded only
    # on sites with "rtcamp_mcp_ui_spike": 1 in their site config.
    if frappe.conf.get("rtcamp_mcp_ui_spike") and not frappe.flags.in_test:
        import rtcamp_mcp.mcp.ui_spike  # noqa: F401


# Guests are let through to check_mcp_access, which answers them with HTTP 401: the status on
# which MCP clients start OAuth sign-in. Frappe's own check would answer 403 instead.
@mcp.register(allow_guest=True)
def handle_mcp():
    check_mcp_access()
    load_app_hooks()
    load_tools()
