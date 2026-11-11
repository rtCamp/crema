"""
Any method that needs to executed on the install hooks should be declared here."

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#install-hooks
    - https://docs.frappe.io/framework/user/en/python-api/hooks#uninstall-hooks
"""

import frappe
from pypika.terms import Tuple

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

# The roles of rtcamp_mcp, the app Crema was before, and the role each one is now. Sites move to Crema
# by uninstalling that app and installing this one; uninstalling leaves its roles, and who has them.
OLD_ROLES = {
    "MCP User": MCP_USER_ROLE,
    "MCP Write User": MCP_WRITE_ROLE,
    # The write role's name before it was MCP Write User.
    "MCP Prefill User": MCP_WRITE_ROLE,
    "MCP Manager": MCP_MANAGER_ROLE,
    "MCP Planner": MCP_PLANNER_ROLE,
}


def after_install():
    # First, so that users keep their access under the new names, and create_mcp_roles() only
    # creates the roles no old one became.
    rename_old_roles()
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


def rename_old_roles(roles: dict[str, str] | None = None) -> None:
    """Rename the roles rtcamp_mcp left behind to the Crema roles they are now (OLD_ROLES), so that
    users, role profiles and permissions that had them have the new roles instead.

    Runs on install, since Frappe marks an app's patches done when it installs it, and in a patch for
    sites that had Crema already. An old role is merged into its new one when that exists already.
    Does nothing for a role the site doesn't have, so it can run any number of times.
    """
    renamed = False
    for old, new in (roles or OLD_ROLES).items():
        if not frappe.db.exists("Role", old):
            continue
        merge = bool(frappe.db.exists("Role", new))
        if merge:
            _drop_rows_merge_would_duplicate(old, new)
        frappe.rename_doc("Role", old, new, merge=merge, show_alert=False, rebuild_search=False)
        renamed = True
    if renamed:
        # Users' roles are cached.
        frappe.clear_cache()


def _drop_rows_merge_would_duplicate(old: str, new: str) -> None:
    """Delete the old role's rows from users, role profiles, pages, reports and the like that have
    the new role too, which merging the roles would otherwise list twice."""
    has_role = frappe.qb.DocType("Has Role")
    holders = frappe.qb.from_(has_role).select(has_role.parenttype, has_role.parent).where(has_role.role == new).run()
    if not holders:
        return
    (
        frappe.qb.from_(has_role)
        .delete()
        .where(has_role.role == old)
        .where(Tuple(has_role.parenttype, has_role.parent).isin([Tuple(*holder) for holder in holders]))
        .run()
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
