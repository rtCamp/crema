"""
Limits of the MCP server, set in MCP Settings (/app/mcp-settings).

A setting falls back to its default in `rtcamp_mcp.utils.contants` when MCP Settings has no valid
value for it, for example on a site not yet migrated since the DocType was added. Values come
from the document cache, which Frappe clears when the settings are saved, so a change applies
from the next tool call.
"""

import frappe
from frappe.utils import cint

from rtcamp_mcp.utils.contants import SETTINGS_DEFAULTS, SETTINGS_DOCTYPE

DEFAULTS = SETTINGS_DEFAULTS


def get_setting(name: str):
    """Return the value of setting `name` from MCP Settings, or its default."""
    default = DEFAULTS[name]
    value = stored_settings().get(name)

    if isinstance(default, str):
        return value.strip() if isinstance(value, str) and value.strip() else default
    number = cint(value) if isinstance(value, int | float | str) and not isinstance(value, bool) else 0
    return number if number > 0 else default


def stored_settings() -> dict:
    """The values saved in MCP Settings, or none if the DocType is not installed yet."""
    try:
        settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
    except frappe.DoesNotExistError:
        return {}
    return {name: settings.get(name) for name in DEFAULTS}
