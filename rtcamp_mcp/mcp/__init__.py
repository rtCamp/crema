"""
rtCamp MCP server.

Endpoint: /api/method/rtcamp_mcp.mcp.handle_mcp, also served at /mcp (see endpoint.py)

Clients authenticate like any Frappe API client (OAuth bearer token, API key/secret, or a
session). Only users with the MCP User role may connect, and each tool returns only what that
user is permitted to read. Having the AI create or change data, with the tools that change data,
also needs the MCP Write User role, and then the user's own permissions apply.

The tools are MCPTool classes (tool.py), from this app and from other apps' hooks (registry.py).
"""

import frappe
from werkzeug.wrappers import Response

from rtcamp_mcp.mcp.access import check_mcp_access
from rtcamp_mcp.mcp.registry import get_server


def load_app_hooks():
    """Import every installed app's hooks module, as a desk page load does.

    Some apps patch other apps' functions when their hooks module is imported: rtcamp replaces
    hrms's leave-day count, pro-rating and earned-leave allocation. Outside developer mode Frappe
    serves hooks from its cache, so a worker that has only answered API calls may never import
    them, and hrms code a tool runs, such as its leave reports through run_report, would then
    run without rtCamp's leave rules.
    Importing an already imported module does nothing, so this is cheap after the first call.
    """
    for app in frappe.get_installed_apps():
        frappe.get_module(f"{app}.hooks")


# Guests are let through to check_mcp_access, which answers them with HTTP 401: the status on
# which MCP clients start OAuth sign-in. Frappe's own check would answer 403 instead.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep
def handle_mcp() -> Response:
    check_mcp_access()
    load_app_hooks()
    return get_server().handle(frappe.request, Response())
