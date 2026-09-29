"""
Limits of the MCP server that a site can override in its config.

Each setting defaults to a constant in `rtcamp_mcp.utils.contants`. A site overrides it in
site_config.json, or every site on the bench in common_site_config.json, under "rtcamp_mcp":

    "rtcamp_mcp": {
        "max_statement_seconds": 90,
        "call_log": "rtcamp_mcp",
        "default_page_length": 50,
        "max_page_length": 500,
        "default_report_rows": 100,
        "max_report_rows": 1000
    }

A site's "rtcamp_mcp" block replaces the bench-wide one as a whole (Frappe merges the two files
key by key), so list every setting the site should change. Settings are read on each call, and
Frappe re-reads the config files within a minute of a change, so no restart is needed. A value
that is missing, not a positive number, or (for call_log) empty falls back to its default.
"""

import frappe
from frappe.utils import cint

from rtcamp_mcp.utils.contants import (
    CALL_LOG,
    CONFIG_KEY,
    DEFAULT_PAGE_LENGTH,
    DEFAULT_REPORT_ROWS,
    MAX_PAGE_LENGTH,
    MAX_REPORT_ROWS,
    MAX_STATEMENT_SECONDS,
)

DEFAULTS = {
    "max_statement_seconds": MAX_STATEMENT_SECONDS,
    "call_log": CALL_LOG,
    "default_page_length": DEFAULT_PAGE_LENGTH,
    "max_page_length": MAX_PAGE_LENGTH,
    "default_report_rows": DEFAULT_REPORT_ROWS,
    "max_report_rows": MAX_REPORT_ROWS,
}


def get_setting(name: str):
    """Return the site's value for setting `name`, or its default."""
    default = DEFAULTS[name]
    section = frappe.conf.get(CONFIG_KEY)
    value = section.get(name) if isinstance(section, dict) else None

    if isinstance(default, str):
        return value.strip() if isinstance(value, str) and value.strip() else default
    number = cint(value) if isinstance(value, int | float | str) and not isinstance(value, bool) else 0
    return number if number > 0 else default
