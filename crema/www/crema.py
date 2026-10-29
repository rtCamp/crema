"""
The admin console's page, at /crema and every path under it (website_route_rules in hooks.py): a
single-page app whose HTML entry, crema.html, the frontend build writes next to this file. It starts
with the boot crema/api/console/boot.py makes.

Guests are sent to sign in, and come back here once they have. A signed-in user who isn't
Administrator, a Crema Manager or a System Manager, or who may see none of the console's screens, is
refused (HTTP 403).
"""

from urllib.parse import quote

import frappe
from frappe import _

from crema.api.console.boot import get_console_boot
from crema.api.console.permissions import has_app_permission
from crema.utils.contants import CONSOLE_ROUTE

no_cache = 1


def get_context(context: frappe._dict) -> frappe._dict:
    """The page's context: the boot and the CSRF token the console sends with its POST requests."""
    if frappe.session.user == "Guest":
        redirect_to_login()
    if not has_app_permission():
        frappe.throw(_("You are not allowed to open the Crema console."), frappe.PermissionError)

    context.no_cache = 1
    context.boot = get_console_boot()
    context.csrf_token = frappe.sessions.get_csrf_token()
    return context


def redirect_to_login() -> None:
    """Send a guest to the login page, which brings them back to the console's path they asked for."""
    request = getattr(frappe.local, "request", None)
    path = request.path if request is not None and request.path.startswith(CONSOLE_ROUTE) else CONSOLE_ROUTE
    frappe.local.flags.redirect_location = f"/login?redirect-to={quote(path)}"
    # 302 rather than 301: a browser keeps a permanent redirect, and would send the user to the login
    # page again once they are signed in.
    raise frappe.Redirect(302)
