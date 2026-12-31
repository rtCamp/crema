"""
Any method that needs to executed on the migrate hooks should be declared here.

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#migrate-hooks"
"""

import frappe

from crema.install import create_mcp_roles, create_mcp_settings
from crema.mcp.registry import bump_registry_version, sync_tool_records
from crema.mcp.skills import sync_standard_skills
from crema.utils.contants import ACTION_LOG_DOCTYPE

# Indexes for the queries Crema runs most, on its own tables and on Frappe's, added on every migrate
# (migrate_indexes). A list is a composite index, its columns in the order its queries filter on
# them. Leave out what a DocType's JSON or on_doctype_update already adds.
INDEX_TO_ADD = {
    # A row per tool call, read by the console. (user, creation): a person's last call and their
    # calls since a date (Access, a user's page). (result, creation): the latest denials (Overview),
    # where result alone has four values and the creation index alone walks every call.
    ACTION_LOG_DOCTYPE: [["user", "creation"], ["result", "creation"]],
    # (status, client): the active tokens by client (Overview). refresh_token: Frappe finds the token
    # by it each time a client renews its access. A person's tokens (Access, a user's page, Sign out)
    # use Frappe's own user index: a person has few tokens.
    "OAuth Bearer Token": [["status", "client"], "refresh_token"],
    # The holders of Crema's roles (Access): Frappe indexes Has Role by parent only.
    "Has Role": [["role", "parenttype"]],
    # The people Give access offers: enabled System Users.
    "User": [["user_type", "enabled"]],
}


def after_migrate():
    create_mcp_roles()
    # Before Crema Settings is saved: its Disabled Tools link to these records.
    sync_tool_records()
    # Settings added since the site installed the app start with their defaults.
    create_mcp_settings()
    sync_standard_skills()
    migrate_indexes()
    # Apps, their tools and their skills may have changed: have every worker load them again.
    bump_registry_version()


def migrate_indexes() -> None:
    """Add the indexes in INDEX_TO_ADD that a table doesn't have yet. Adding one that is there does
    nothing, so this runs on every migrate."""
    for doctype, fields in INDEX_TO_ADD.items():
        # add_index reads the table's indexes, and would fail on a table that isn't there.
        if not frappe.db.table_exists(doctype):
            continue
        for field in fields:
            frappe.db.add_index(doctype, [field] if isinstance(field, str) else field)
