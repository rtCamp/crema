"""Rename the MCP Prefill User role to Crema Write User, which now also lets the AI call the tools
other apps add that change data. Users who had the role keep it, under its new name."""

import frappe

from rtcamp_mcp.utils.contants import MCP_WRITE_ROLE

OLD_ROLE = "MCP Prefill User"


def execute():
    if frappe.db.exists("Role", OLD_ROLE):
        # Merged into the new role if that exists already.
        frappe.rename_doc("Role", OLD_ROLE, MCP_WRITE_ROLE, merge=bool(frappe.db.exists("Role", MCP_WRITE_ROLE)))
