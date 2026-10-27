"""
Who may open the admin console and what they may see and change on it: only Administrator, Crema
Managers and System Managers open it (access.has_console_role), and every screen, and every change
made on one, is then gated by Frappe permissions on the DocType it shows (PERMISSIONS), which admins
grant with the Role Permission Manager.
"""

import frappe

from crema.api.console.common import TOKEN_DOCTYPE
from crema.mcp.access import has_console_role, has_permissions
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    SETTINGS_DOCTYPE,
    SETUP_PLAN_DOCTYPE,
    SKILL_DOCTYPE,
)

# What each screen of the console, and each change made on it, needs: every one of the permissions,
# as (DocType, permission type). The boot's `permissions` says which the user has, and the endpoints
# below are gated by the same ones. Revoking a user's connections needs delete on OAuth Bearer Token
# rather than write, which Frappe gives no role: System Managers may read and delete tokens.
PERMISSIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "overview": ((ACTION_LOG_DOCTYPE, "read"),),
    "activity": ((ACTION_LOG_DOCTYPE, "read"),),
    # Users, and Crema Settings, which decide what they may do: Frappe gives every desk user read on
    # User (through the Desk User role), so User alone would open the screen to all of them.
    "access": (("User", "read"), (SETTINGS_DOCTYPE, "read")),
    "access_write": (("User", "write"), (SETTINGS_DOCTYPE, "read")),
    "revoke": ((TOKEN_DOCTYPE, "read"), (TOKEN_DOCTYPE, "delete")),
    "tools": ((SETTINGS_DOCTYPE, "read"),),
    "tools_write": ((SETTINGS_DOCTYPE, "write"),),
    "skills": ((SKILL_DOCTYPE, "read"),),
    "skills_write": ((SKILL_DOCTYPE, "write"),),
    "skills_create": ((SKILL_DOCTYPE, "create"),),
    "settings": ((SETTINGS_DOCTYPE, "read"),),
    "settings_write": ((SETTINGS_DOCTYPE, "write"),),
    "planner": ((SETUP_PLAN_DOCTYPE, "read"),),
}
# The screens: the console opens for a user who may see at least one of them.
SECTIONS = ("overview", "activity", "access", "tools", "skills", "settings", "planner")


def console_permissions() -> dict[str, bool]:
    """Which of the console's screens the session user may see, and which changes they may make."""
    return {key: has_permissions(*permissions) for key, permissions in PERMISSIONS.items()}


def has_app_permission() -> bool:
    """Whether the session user may open the console, which the apps screen asks
    (add_to_apps_screen in hooks.py): Administrator, a Crema Manager or a System Manager
    (has_console_role) who may see at least one of its screens."""
    if frappe.session.user == "Guest" or not has_console_role():
        return False
    permissions = console_permissions()
    return any(permissions[section] for section in SECTIONS)
