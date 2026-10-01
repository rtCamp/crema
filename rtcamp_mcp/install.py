"""
Any method that needs to executed on the install hooks should be declared here."

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#install-hooks
    - https://docs.frappe.io/framework/user/en/python-api/hooks#uninstall-hooks
"""

import frappe

from rtcamp_mcp.utils.contants import MCP_USER_ROLE, SETTINGS_DEFAULTS, SETTINGS_DOCTYPE


def after_install():
    create_mcp_role()
    create_mcp_settings()


def create_mcp_role():
    """Create the role that grants access to the MCP server, if it does not exist yet.

    It does not grant desk access, so assigning it never turns a website user into a system user.
    """
    if frappe.db.exists("Role", MCP_USER_ROLE):
        return

    frappe.get_doc({"doctype": "Role", "role_name": MCP_USER_ROLE, "desk_access": 0}).insert(ignore_permissions=True)


def create_mcp_settings():
    """Save MCP Settings with its defaults, filling in any field that has no value yet.

    Frappe shows a Single DocType's defaults only until it is first saved, so they are stored.
    Values already set are kept. Runs on install, and on existing sites through the patches in
    patches.txt, one for the original settings and one for each setting added since (Frappe marks
    every patch as done when an app is installed).
    """
    stored = frappe.db.get_singles_dict(SETTINGS_DOCTYPE)
    missing = {name: default for name, default in SETTINGS_DEFAULTS.items() if not stored.get(name)}
    if not missing:
        return

    settings = frappe.get_single(SETTINGS_DOCTYPE)
    settings.update(missing)
    settings.save(ignore_permissions=True)
