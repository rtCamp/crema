"""
Any method that needs to executed on the install hooks should be declared here."

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#install-hooks
    - https://docs.frappe.io/framework/user/en/python-api/hooks#uninstall-hooks
"""

import frappe

from rtcamp_mcp.utils.contants import MCP_USER_ROLE


def after_install():
    create_mcp_role()


def create_mcp_role():
    """Create the role that grants access to the MCP server, if it does not exist yet.

    It does not grant desk access, so assigning it never turns a website user into a system user.
    """
    if frappe.db.exists("Role", MCP_USER_ROLE):
        return

    frappe.get_doc({"doctype": "Role", "role_name": MCP_USER_ROLE, "desk_access": 0}).insert(ignore_permissions=True)
