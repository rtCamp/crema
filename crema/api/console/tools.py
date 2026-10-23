"""
The admin console's Tools screen: the tools the site serves, what each needs, and switching them
on and off.
"""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import now_datetime

from crema.api.console.common import (
    log_query,
)
from crema.api.console.permissions import PERMISSIONS
from crema.mcp.access import has_permissions, tool_enabled, whitelist_for_permission
from crema.mcp.log import DENIED, ERROR
from crema.mcp.registry import get_registry
from crema.mcp.schema import parse_docstring
from crema.mcp.settings import (
    writes_paused,
)
from crema.mcp.tool import MCPTool
from crema.utils.contants import (
    CONSOLE_TOOL_STATS_DAYS,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETTINGS_DOCTYPE,
)


@whitelist_for_permission(*PERMISSIONS["tools"], methods=["GET"])
@frappe.read_only()
def get_tools() -> dict:
    """Every tool the site serves, whoever it is served to, and whether an admin has switched it off.

    Returns:
        {"writes_paused": bool, "tools": [{name, title, kind, planner, description, source, roles,
        enabled, calls, errors, denied}]}: description is the first paragraph of what the AI reads,
        source the app that adds the tool, and roles those a user needs for it. calls, errors and
        denied count the last 7 days' calls, and are null for a user who may not read the Crema
        Action Log.
    """
    stats = tool_call_stats() if has_permissions(*PERMISSIONS["overview"]) else None
    tools = []
    for tool in get_registry().tools:
        counts = stats.get(tool.name, {}) if stats is not None else None
        tools.append(
            {
                "name": tool.name,
                "title": _(tool.title or frappe.unscrub(tool.name)),
                "kind": tool.kind,
                "planner": tool.planner,
                "description": tool_summary(tool),
                "source": tool_source(tool),
                "roles": roles_needed(tool),
                "enabled": tool_enabled(tool.name),
                **{key: counts.get(key, 0) if counts is not None else None for key in ("calls", "errors", "denied")},
            }
        )
    return {"writes_paused": writes_paused(), "tools": tools}


@whitelist_for_permission(*PERMISSIONS["tools_write"], methods=["POST"])
def update_tool_status(tool: str, enabled: bool) -> dict:
    """Switch a tool on or off for every user, in Crema Settings' Disabled Tools.

    Args:
        tool: The tool's name, as get_tools lists it.
        enabled: Whether the tool is served.

    Returns:
        {"tool": str, "enabled": bool}, as the tool now is.
    """
    tool = (tool or "").strip() if isinstance(tool, str) else ""
    if tool not in {served.name for served in get_registry().tools}:
        frappe.throw(_("There is no tool {0}.").format(tool or '""'), frappe.ValidationError)

    if enabled != tool_enabled(tool):
        settings = frappe.get_single(SETTINGS_DOCTYPE)
        rows = [{"tool": row.tool} for row in settings.disabled_tools if row.tool != tool]
        settings.set("disabled_tools", rows if enabled else [*rows, {"tool": tool}])
        # Saved as the user, so their permission on Crema Settings and its validation apply.
        settings.save()
    return {"tool": tool, "enabled": bool(enabled)}


def tool_call_stats() -> dict[str, dict[str, int]]:
    """Each tool's calls over the last days the tools screen covers, those that failed and those
    that were refused, by the tool's name: one query."""
    since = now_datetime() - timedelta(days=CONSOLE_TOOL_STATS_DAYS)
    rows = log_query(["tool", "result", {"COUNT": "*", "as": "calls"}], since, group_by="tool, result").run(
        as_dict=True
    )
    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "errors": 0, "denied": 0})
    for row in rows:
        counts = stats[row.tool]
        counts["calls"] += row.calls
        counts["errors"] += row.calls if row.result == ERROR else 0
        counts["denied"] += row.calls if row.result == DENIED else 0
    return dict(stats)


def tool_summary(tool: MCPTool) -> str:
    """The first paragraph of the tool's description, on one line."""
    description = parse_docstring(type(tool).__doc__ or "")[0]
    return " ".join(description.split("\n\n")[0].split())


def tool_source(tool: MCPTool) -> str:
    """The app that adds the tool: the top package of the module defining its class or function."""
    return type(tool).__module__.split(".")[0]


def roles_needed(tool: MCPTool) -> list[str]:
    """The roles a user needs for the tool, on top of their permissions on what it reads or changes."""
    return [
        MCP_USER_ROLE,
        *([MCP_WRITE_ROLE] if tool.writes else []),
        *([MCP_PLANNER_ROLE] if tool.planner else []),
    ]
