"""
Serve the MCP server at <site>/mcp.

Frappe runs whitelisted methods only under /api/method/, so this before_request hook hands a
request for /mcp to the MCP method's path before Frappe routes it. From then on it is handled
exactly like /api/method/rtcamp_mcp.mcp.handle_mcp, which keeps working: the same login, access
checks, JSON errors and transaction handling.
"""

import frappe

from rtcamp_mcp.utils.contants import MCP_METHOD, MCP_ROUTE

MCP_METHOD_PATH = f"/api/method/{MCP_METHOD}"


def route_mcp_requests() -> None:
    """Point a request for /mcp at the MCP method."""
    request = getattr(frappe.local, "request", None)
    if request is None or request.path.rstrip("/") != MCP_ROUTE:
        return

    # Frappe's API router matches the WSGI path; its dispatch and error handling read request.path.
    request.environ["PATH_INFO"] = MCP_METHOD_PATH
    request.path = MCP_METHOD_PATH
