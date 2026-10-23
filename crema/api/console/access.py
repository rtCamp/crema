"""
The admin console's Access screen: who holds Crema's roles, and whether a user may make a call,
gate by gate, as the server checks it.
"""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import now_datetime

from crema.api.console.common import (
    ACTIVE_TOKEN,
    ADMINISTRATOR,
    CLIENT_DOCTYPE,
    CREMA_ROLES,
    TOKEN_DOCTYPE,
    as_text,
    log_query,
    text_argument,
)
from crema.api.console.permissions import PERMISSIONS
from crema.mcp.access import has_permissions, tool_enabled, whitelist_for_permission
from crema.mcp.registry import get_registry
from crema.mcp.settings import (
    hidden_doctypes,
    planner_enabled,
    planner_only_doctypes,
    read_only_doctypes,
    writes_paused,
)
from crema.mcp.tool import MCPTool
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    CONSOLE_TOOL_STATS_DAYS,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETTINGS_DOCTYPE,
)

# What check_user_access says of each gate, and of the call as a whole.
PASS, BLOCKED, CONFIRM, SKIPPED = "pass", "blocked", "confirm", "skipped"
ALLOWED, NEEDS_CONFIRMATION = "allowed", "needs_confirmation"


@whitelist_for_permission(*PERMISSIONS["access"], methods=["GET"])
@frappe.read_only()
def get_access_overview() -> dict:
    """The users who hold any of Crema's roles, among those the session user may read, and what
    they may do through the AI.

    Returns:
        {"users": [{user, full_name, enabled, roles, can_write, may_plan, clients, active_tokens,
        last_used, calls_7d}]}: can_write and may_plan say whether the user may have the AI change
        data and use the planner now, with the switches in Crema Settings. clients (the OAuth
        clients of their active tokens) and active_tokens are null for a user who may not read OAuth
        Bearer Tokens, and last_used and calls_7d (their latest call, and their calls over the last
        7 days) for one who may not read the Crema Action Log.
    """
    holders = role_holders(CREMA_ROLES)
    users = (
        frappe.get_list(
            "User",
            filters={"name": ["in", list(holders)]},
            fields=["name", "full_name", "enabled"],
            order_by="full_name asc",
            limit=0,
        )
        if holders
        else []
    )
    names = [user.name for user in users]
    tokens = user_tokens(names)
    activity = user_activity(names)
    paused, planner_on = writes_paused(), planner_enabled()

    shown = []
    for user in users:
        roles = holders[user.name]
        enabled = bool(user.enabled)
        connected = tokens.get(user.name, {}) if tokens is not None else None
        used = activity.get(user.name, {}) if activity is not None else None
        shown.append(
            {
                "user": user.name,
                "full_name": user.full_name or user.name,
                "enabled": enabled,
                "roles": [role for role in CREMA_ROLES if role in roles],
                "can_write": enabled and not paused and {MCP_USER_ROLE, MCP_WRITE_ROLE} <= roles,
                "may_plan": enabled and planner_on and {MCP_USER_ROLE, MCP_PLANNER_ROLE} <= roles,
                "clients": sorted(connected.get("clients", ())) if connected is not None else None,
                "active_tokens": connected.get("tokens", 0) if connected is not None else None,
                "last_used": as_text(used.get("last_used")) if used is not None else None,
                "calls_7d": used.get("calls", 0) if used is not None else None,
            }
        )
    return {"users": shown}


def role_holders(roles: tuple[str, ...]) -> dict[str, set[str]]:
    """The users who hold any of `roles`, with which of them they hold, among those the session user
    may read: one query."""
    rows = frappe.get_list(
        "Has Role",
        filters={"parenttype": "User", "role": ["in", list(roles)]},
        fields=["parent", "role"],
        parent_doctype="User",
        limit=0,
    )
    holders: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        holders[row.parent].add(row.role)
    return dict(holders)


def user_tokens(users: list[str]) -> dict[str, dict] | None:
    """Each user's active OAuth bearer tokens: how many, and the names of their clients. None for a
    session user who may not read the tokens."""
    if not has_permissions((TOKEN_DOCTYPE, "read")):
        return None
    if not users:
        return {}
    rows = frappe.get_list(
        TOKEN_DOCTYPE,
        filters={"user": ["in", users], "status": ACTIVE_TOKEN},
        fields=["user", "client", {"COUNT": "*", "as": "tokens"}],
        group_by="user, client",
        limit=0,
    )
    names = client_names({row.client for row in rows if row.client})
    tokens: dict[str, dict] = defaultdict(lambda: {"tokens": 0, "clients": set()})
    for row in rows:
        tokens[row.user]["tokens"] += row.tokens
        if row.client:
            tokens[row.user]["clients"].add(names.get(row.client) or row.client)
    return dict(tokens)


def client_names(clients: set[str]) -> dict[str, str]:
    """The app names of the OAuth clients the session user may read, by client ID."""
    if not clients or not has_permissions((CLIENT_DOCTYPE, "read")):
        return {}
    rows = frappe.get_list(
        CLIENT_DOCTYPE, filters={"name": ["in", list(clients)]}, fields=["name", "app_name"], limit=0
    )
    return {row.name: row.app_name for row in rows if row.app_name}


def user_activity(users: list[str]) -> dict[str, dict] | None:
    """Each user's latest call, and their calls over the last 7 days. None for a session user who
    may not read the Crema Action Log."""
    if not has_permissions(*PERMISSIONS["overview"]):
        return None
    if not users:
        return {}
    in_users = {"user": ["in", users]}
    activity: dict[str, dict] = defaultdict(dict)
    latest = frappe.qb.get_query(
        ACTION_LOG_DOCTYPE,
        fields=["user", {"MAX": "creation", "as": "last_used"}],
        filters=in_users,
        group_by="user",
        ignore_permissions=False,
    ).run(as_dict=True)
    for row in latest:
        activity[row.user]["last_used"] = row.last_used
    since = now_datetime() - timedelta(days=CONSOLE_TOOL_STATS_DAYS)
    for row in log_query(["user", {"COUNT": "*", "as": "calls"}], since, filters=in_users, group_by="user").run(
        as_dict=True
    ):
        activity[row.user]["calls"] = row.calls
    return dict(activity)


@whitelist_for_permission(*PERMISSIONS["access"], *PERMISSIONS["tools"], methods=["GET"])
@frappe.read_only()
def check_user_access(user: str, tool: str, doctype: str | None = None) -> dict:
    """Whether a user may call a tool through the AI, on a DocType if one is given, gate by gate, as
    the server checks a call: MCP access, Tool, Write access, Planner, DocType rules, Frappe
    permission and Confirmation.

    Args:
        user: The user's ID (email), among the users the session user may read.
        tool: The tool's name.
        doctype: The DocType the call would read or change, if any.

    Returns:
        {"verdict": "allowed" | "needs_confirmation" | "blocked", "gates": [{gate, status, detail}]}:
        each gate's status is pass, blocked, confirm or skipped (every gate after the first that
        blocks, and those that don't apply), with a sentence saying why.
    """
    user, tool_name, doctype = (text_argument(user), text_argument(tool), text_argument(doctype))
    if not user or not tool_name:
        frappe.throw(_("Give a user and a tool."), frappe.ValidationError)
    if not frappe.get_list("User", filters={"name": user}, pluck="name", limit=1):
        frappe.throw(_("User {0} not found.").format(user), frappe.DoesNotExistError)
    if doctype and not frappe.db.exists("DocType", doctype):
        frappe.throw(_("DocType {0} not found.").format(doctype), frappe.ValidationError)

    found = next((served for served in get_registry().tools if served.name == tool_name), None)
    gates = _access_gates(user, tool_name, found, doctype)

    statuses, blocked = [], False
    for gate, (status, detail) in gates:
        if blocked:
            status, detail = SKIPPED, _("Not checked: an earlier gate blocks the call.")
        blocked = blocked or status == BLOCKED
        statuses.append({"gate": gate, "status": status, "detail": detail})
    verdict = BLOCKED if blocked else NEEDS_CONFIRMATION if any(g["status"] == CONFIRM for g in statuses) else ALLOWED
    return {"verdict": verdict, "gates": statuses}


def _access_gates(user: str, name: str, tool: MCPTool | None, doctype: str | None) -> list[tuple[str, tuple]]:
    """Each gate's (status, detail) for a call of `tool` by `user`, in the order the server checks
    them. Gates after one that blocks are skipped by the caller."""
    roles = set(frappe.get_roles(user))
    is_admin = user == ADMINISTRATOR

    def holds(*needed: str) -> bool:
        return is_admin or set(needed) <= roles

    may_plan = planner_enabled() and holds(MCP_USER_ROLE, MCP_PLANNER_ROLE)
    gates = [("MCP access", _mcp_access_gate(user, holds(MCP_USER_ROLE)))]
    if tool is None:
        gates.append(("Tool", (BLOCKED, _("There is no tool {0}.").format(name))))
        return gates + [(gate, (SKIPPED, "")) for gate in _AFTER_TOOL]  # the caller says why
    if not tool_enabled(tool.name):
        gates.append(("Tool", (BLOCKED, _("{0} is switched off in Crema Settings.").format(tool.name))))
    else:
        gates.append(("Tool", (PASS, _("{0} is served.").format(tool.name))))

    if not tool.writes:
        gates.append(("Write access", (PASS, _("Reads need no write access"))))
    elif writes_paused():
        gates.append(("Write access", (BLOCKED, _("Writes over MCP are paused in Crema Settings."))))
    elif not holds(MCP_USER_ROLE, MCP_WRITE_ROLE):
        gates.append(("Write access", (BLOCKED, _("The user doesn't have the {0} role.").format(_(MCP_WRITE_ROLE)))))
    else:
        gates.append(("Write access", (PASS, _("The user may have the AI change data."))))

    if not tool.planner:
        gates.append(("Planner", (PASS, _("Not one of the planner's tools"))))
    elif not planner_enabled():
        gates.append(("Planner", (BLOCKED, _("The planner is off in Crema Settings."))))
    elif not may_plan:
        gates.append(("Planner", (BLOCKED, _("The user doesn't have the {0} role.").format(_(MCP_PLANNER_ROLE)))))
    else:
        gates.append(("Planner", (PASS, _("The user may use the planner."))))

    gates.append(("DocType rules", _doctype_rules_gate(tool, doctype, may_plan)))
    if not doctype:
        gates.append(("Frappe permission", (SKIPPED, _("No DocType given"))))
    else:
        ptype = "read" if not tool.writes else tool.permission_type
        if frappe.has_permission(doctype, ptype, user=user):
            detail = _("The user has {0} permission on {1}.").format(_(ptype), _(doctype))
            gates.append(("Frappe permission", (PASS, detail)))
        else:
            detail = _("The user doesn't have {0} permission on {1}.").format(_(ptype), _(doctype))
            gates.append(("Frappe permission", (BLOCKED, detail)))

    if tool.writes:
        gates.append(("Confirmation", (CONFIRM, _("The user confirms the change before it runs."))))
    else:
        gates.append(("Confirmation", (PASS, _("Reads run without confirmation."))))
    return gates


# The gates after Tool, which can't be worked out for a tool that doesn't exist.
_AFTER_TOOL = ("Write access", "Planner", "DocType rules", "Frappe permission", "Confirmation")


def _mcp_access_gate(user: str, has_role: bool) -> tuple[str, str]:
    if user != ADMINISTRATOR and not frappe.db.get_value("User", user, "enabled"):
        return BLOCKED, _("The user is disabled.")
    if not has_role:
        return BLOCKED, _("The user doesn't have the {0} role.").format(_(MCP_USER_ROLE))
    return PASS, _("The user may connect to the MCP server.")


def _doctype_rules_gate(tool: MCPTool, doctype: str | None, may_plan: bool) -> tuple[str, str]:
    """What the lists in Crema Settings say of `tool` on `doctype` (see changes.get_writable_meta)."""
    if not doctype:
        return SKIPPED, _("No DocType given")
    if doctype in hidden_doctypes():
        return BLOCKED, _("{0} is hidden from the AI in Crema Settings.").format(_(doctype))
    if tool.writes and (doctype == SETTINGS_DOCTYPE or doctype in read_only_doctypes()):
        return BLOCKED, _("{0} is read-only for the AI.").format(_(doctype))
    if tool.writes and doctype in planner_only_doctypes() and not may_plan:
        return BLOCKED, _("{0} may be changed only by users who may use the planner.").format(_(doctype))
    return PASS, _("No rule in Crema Settings keeps {0} from this tool.").format(_(doctype))
