"""
What the admin console's page (crema/www/crema.py) starts with.
"""

import frappe
from frappe.translate import get_all_translations
from frappe.utils import get_url

from crema.api.console.permissions import console_permissions
from crema.mcp.settings import (
    planner_enabled,
    writes_paused,
)
from crema.utils.contants import (
    MCP_ROUTE,
)


def get_console_boot() -> dict:
    """What the console's page starts with (crema/www/crema.py): the user, whether they may open
    Desk (System Users only), the MCP endpoint, the switches, the user's translations, and which
    screens and changes they may see and make."""
    user = frappe.session.user
    full_name, user_image, user_type = frappe.db.get_value("User", user, ["full_name", "user_image", "user_type"]) or (
        user,
        None,
        None,
    )
    return {
        "user": {"name": user, "full_name": full_name or user, "user_image": user_image or None},
        "desk_access": user_type == "System User",
        "site_name": frappe.local.site,
        "mcp_url": get_url(MCP_ROUTE),
        "writes_paused": writes_paused(),
        "planner_enabled": planner_enabled(),
        "translations": get_all_translations(frappe.local.lang),
        "permissions": console_permissions(),
    }
