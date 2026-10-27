"""
The admin console's page of one user: their Crema roles, which it gives and takes away, the AI
clients they have connected, which it signs out, and their recent calls.
"""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import now_datetime

from crema.api.console.access import client_names
from crema.api.console.common import (
    ACTIVE_TOKEN,
    ADMINISTRATOR,
    CREMA_ROLES,
    REVOKED_TOKEN,
    TOKEN_DOCTYPE,
    as_text,
    log_query,
    text_argument,
)
from crema.api.console.permissions import PERMISSIONS
from crema.mcp.access import has_permissions, whitelist_for_permission
from crema.mcp.log import DENIED, ERROR
from crema.mcp.settings import (
    planner_enabled,
    writes_paused,
)
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    CONSOLE_TOOL_STATS_DAYS,
    CONSOLE_TOP_TOOLS,
    MCP_MANAGER_ROLE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
)


@whitelist_for_permission(*PERMISSIONS["access"], methods=["GET"])
@frappe.read_only()
def get_user_access(user: str) -> dict:
    """One user's access through the AI, for the console's page of that user: the Crema roles they
    hold, what those let them do now, the AI clients they have connected, and their recent calls.

    Args:
        user: The user's ID (email), among the users the session user may read.

    Returns:
        {user, full_name, enabled, user_image, roles, can_connect, can_write, may_plan,
        edits_skills, connections, activity}: roles are the Crema roles the user holds, in the order
        of CREMA_ROLES. connections ([{client, app_name, active_tokens, last_connected}]) is null
        for a session user who may not read OAuth Bearer Tokens, and activity ({last_used, calls_7d,
        denied_7d, errors_7d, top_tools: [{tool, calls}]}) for one who may not read the Crema
        Action Log.
    """
    found = _readable_user(user)
    roles = set(
        frappe.get_list(
            "Has Role",
            filters={"parenttype": "User", "parent": found.name, "role": ["in", list(CREMA_ROLES)]},
            pluck="role",
            parent_doctype="User",
            limit=0,
        )
    )
    enabled = bool(found.enabled)
    return {
        "user": found.name,
        "full_name": found.full_name or found.name,
        "enabled": enabled,
        "user_image": found.user_image or None,
        "roles": [role for role in CREMA_ROLES if role in roles],
        "can_connect": enabled and (found.name == ADMINISTRATOR or MCP_USER_ROLE in roles),
        "can_write": enabled and not writes_paused() and {MCP_USER_ROLE, MCP_WRITE_ROLE} <= roles,
        "may_plan": enabled and planner_enabled() and {MCP_USER_ROLE, MCP_PLANNER_ROLE} <= roles,
        "edits_skills": MCP_MANAGER_ROLE in roles,
        "connections": user_connections(found.name),
        "activity": user_recent_activity(found.name),
    }


@whitelist_for_permission(*PERMISSIONS["access_write"], methods=["POST"])
def update_user_access(user: str, role: str, enabled: bool) -> dict:
    """Give a user one of Crema's roles, or take it away. The user is saved through Frappe, as the
    session user, so their permission to change the user and its roles applies.

    Args:
        user: The user's ID (email), among the users the session user may read.
        role: One of Crema's roles: Crema User, Crema Write User, Crema Planner or Crema Manager.
        enabled: True to give the role, False to take it away.

    Returns:
        {"user": str, "roles": [str]}: the Crema roles the user now holds.
    """
    role = text_argument(role)
    if role not in CREMA_ROLES:
        frappe.throw(_("Choose one of these roles: {0}").format(", ".join(CREMA_ROLES)), frappe.ValidationError)
    doc = frappe.get_doc("User", _readable_user(user).name)
    doc.check_permission("write")
    held = {row.role for row in doc.roles}
    if frappe.parse_json(enabled) if isinstance(enabled, str) else enabled:
        if role not in held:
            doc.append("roles", {"role": role})
            doc.save()
    elif role in held:
        doc.set("roles", [row for row in doc.roles if row.role != role])
        doc.save()
    return {"user": doc.name, "roles": [name for name in CREMA_ROLES if name in {row.role for row in doc.roles}]}


def _readable_user(user: str) -> frappe._dict:
    """The user with ID `user`, if the session user may read them: else they are not found."""
    user = text_argument(user)
    if not user:
        frappe.throw(_("Give a user."), frappe.ValidationError)
    found = frappe.get_list(
        "User", filters={"name": user}, fields=["name", "full_name", "enabled", "user_image"], limit=1
    )
    if not found:
        frappe.throw(_("User {0} not found.").format(user), frappe.DoesNotExistError)
    return found[0]


def user_connections(user: str) -> list[dict] | None:
    """The AI clients `user` has connected: each OAuth client with active tokens, how many, and when
    the latest was issued. None for a session user who may not read the tokens."""
    if not has_permissions((TOKEN_DOCTYPE, "read")):
        return None
    rows = frappe.get_list(
        TOKEN_DOCTYPE,
        filters={"user": user, "status": ACTIVE_TOKEN},
        fields=["client", {"COUNT": "*", "as": "tokens"}, {"MAX": "creation", "as": "last_connected"}],
        group_by="client",
        order_by="last_connected desc",
        limit=0,
    )
    names = client_names({row.client for row in rows if row.client})
    return [
        {
            "client": row.client,
            "app_name": names.get(row.client) or row.client or _("Unknown client"),
            "active_tokens": row.tokens,
            "last_connected": as_text(row.last_connected),
        }
        for row in rows
    ]


def user_recent_activity(user: str) -> dict | None:
    """`user`'s latest call, and their calls over the last 7 days: how many, how many were denied or
    failed, and the tools they called most. None for a session user who may not read the Crema
    Action Log."""
    if not has_permissions(*PERMISSIONS["overview"]):
        return None
    by_user = {"user": user}
    latest = frappe.qb.get_query(
        ACTION_LOG_DOCTYPE,
        fields=[{"MAX": "creation", "as": "last_used"}],
        filters=by_user,
        ignore_permissions=False,
    ).run(as_dict=True)
    since = now_datetime() - timedelta(days=CONSOLE_TOOL_STATS_DAYS)
    results = {
        row.result: row.calls
        for row in log_query(["result", {"COUNT": "*", "as": "calls"}], since, filters=by_user, group_by="result").run(
            as_dict=True
        )
    }
    top_tools = log_query(
        ["tool", {"COUNT": "*", "as": "calls"}],
        since,
        filters=by_user,
        group_by="tool",
        order_by="calls desc",
        limit=CONSOLE_TOP_TOOLS,
    ).run(as_dict=True)
    return {
        "last_used": as_text(latest[0].last_used) if latest else None,
        "calls_7d": sum(results.values()),
        "denied_7d": results.get(DENIED, 0),
        "errors_7d": results.get(ERROR, 0),
        "top_tools": [{"tool": row.tool, "calls": row.calls} for row in top_tools],
    }


@whitelist_for_permission(*PERMISSIONS["revoke"], methods=["POST"])
def revoke_user_connections(user: str, client: str | None = None) -> dict:
    """Revoke a user's active OAuth bearer tokens, which signs every AI client they connected out,
    or only `client` if one is given: each must sign in again to call a tool.

    Args:
        user: The user's ID (email).
        client: The ID of the OAuth client to sign out, if not all of them.

    Returns:
        {"revoked": int}: how many tokens were revoked.
    """
    user = text_argument(user)
    if not user:
        frappe.throw(_("Give a user."), frappe.ValidationError)
    # The tokens the session user may read, whose DocType they may delete from (checked above).
    filters = {"user": user, "status": ACTIVE_TOKEN}
    if client := text_argument(client):
        filters["client"] = client
    names = frappe.get_list(TOKEN_DOCTYPE, filters=filters, pluck="name", limit=0)
    if names:
        # One update for all of them, as Frappe's own revocation sets the status (frappe/oauth.py).
        token = frappe.qb.DocType(TOKEN_DOCTYPE)
        (
            frappe.qb.update(token)
            .set(token.status, REVOKED_TOKEN)
            .set(token.modified, now_datetime())
            .set(token.modified_by, frappe.session.user)
            .where(token.name.isin(names))
            .run()
        )
    return {"revoked": len(names)}
