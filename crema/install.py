"""
Any method that needs to executed on the install hooks should be declared here."

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#install-hooks
    - https://docs.frappe.io/framework/user/en/python-api/hooks#uninstall-hooks
"""

import frappe

from crema.mcp.registry import sync_tool_records
from crema.mcp.skills import sync_standard_skills
from crema.utils.contants import (
    MCP_MANAGER_ROLE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETTINGS_DEFAULTS,
    SETTINGS_DOCTYPE,
    SETTINGS_LIST_DEFAULTS,
)

# Each role, and whether it gives Desk access: Crema Manager edits skills in Desk. Skills are the AI's
# instructions for every user, admins included, so Crema Manager is admin-equivalent (see the README).
MCP_ROLES = {MCP_USER_ROLE: 0, MCP_WRITE_ROLE: 0, MCP_MANAGER_ROLE: 1, MCP_PLANNER_ROLE: 0}


def after_install():
    create_mcp_roles()
    # Before Crema Settings is saved: its Disabled Tools link to these records.
    sync_tool_records()
    create_mcp_settings()
    set_settings_lists_default()
    sync_standard_skills()


def create_mcp_roles():
    """Create the roles that grant access to the MCP server, to creating or changing data
    through it, to editing its skills, and to its planner, if they do not exist yet.

    All but Crema Manager don't grant desk access, so assigning them never turns a website user into
    a system user.
    """
    for role, desk_access in MCP_ROLES.items():
        if not frappe.db.exists("Role", role):
            frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": desk_access}).insert(
                ignore_permissions=True
            )


def create_mcp_settings():
    """Save Crema Settings with its defaults, filling in any field that has no value yet.

    Frappe shows a Single DocType's defaults only until it is first saved, so they are stored.
    Values already set are kept. Runs on install, and on every migrate, so a setting added since a
    site installed the app gets its default there too, without a patch of its own. (The patches in
    patches.txt did this for the settings added before.)
    """
    stored = frappe.db.get_singles_dict(SETTINGS_DOCTYPE)
    missing = {name: default for name, default in SETTINGS_DEFAULTS.items() if not stored.get(name)}
    if not missing:
        return

    settings = frappe.get_single(SETTINGS_DOCTYPE)
    settings.update(missing)
    settings.save(ignore_permissions=True)


def set_settings_lists_default(*fieldnames: str):
    """Add the rows in SETTINGS_LIST_DEFAULTS to the lists in Crema Settings, those the site has: to
    the lists named, or to all of them.

    Runs once, on install, and for a list added since, once in a patch on sites that had the app
    already: an admin may change or clear these lists, and they must stay that way.
    """
    settings = frappe.get_single(SETTINGS_DOCTYPE)
    added = False
    for fieldname in fieldnames or SETTINGS_LIST_DEFAULTS:
        for row in SETTINGS_LIST_DEFAULTS[fieldname]:
            listed = any(
                all(entry.get(key) == value for key, value in row.items()) for entry in settings.get(fieldname)
            )
            if not listed and _site_has(row):
                settings.append(fieldname, row)
                added = True
    if added:
        # Install, or a patch, sets the app up, for no user in particular.
        settings.save(ignore_permissions=True)


def _site_has(row: dict) -> bool:
    """Whether the DocType, or the field, a row of the lists names exists on this site."""
    if not frappe.db.exists("DocType", row["document_type"]):
        return False
    return "fieldname" not in row or frappe.get_meta(row["document_type"]).has_field(row["fieldname"])
