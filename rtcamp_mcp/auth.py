"""
Let MCP clients send the API key and secret as two headers.

An MCP client that connects over HTTP is configured with a URL and headers. So that users can
enter their key and secret as they are, instead of building Frappe's
`Authorization: token <api_key>:<api_secret>` value, the MCP endpoint also accepts:

    X-API-Key: <api_key>
    X-API-Secret: <api_secret>

They are checked by the same function Frappe uses for the Authorization header, and only on the
MCP endpoint; every other URL ignores them.
"""

import frappe
from frappe.auth import validate_api_key_secret

from rtcamp_mcp.utils.contants import API_KEY_HEADER, API_SECRET_HEADER, MCP_METHOD, MCP_ROUTE

MCP_PATHS = {MCP_ROUTE, *(f"/api/{version}method/{MCP_METHOD}" for version in ("", "v1/", "v2/"))}


def authenticate_mcp_request() -> None:
    """Log the request in with the API key headers, if it is for the MCP endpoint.

    Runs as an auth hook, after Frappe has tried the Authorization header and the session cookie.
    A wrong or missing key or secret raises `frappe.AuthenticationError` (HTTP 401).
    """
    if frappe.session.user not in ("", "Guest") or not _is_mcp_request():
        return

    api_key = frappe.get_request_header(API_KEY_HEADER, "").strip()
    api_secret = frappe.get_request_header(API_SECRET_HEADER, "").strip()
    if api_key or api_secret:
        validate_api_key_secret(api_key, api_secret)


def _is_mcp_request() -> bool:
    request = getattr(frappe.local, "request", None)
    return bool(request) and request.path.rstrip("/") in MCP_PATHS
