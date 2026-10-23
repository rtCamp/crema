"""
The admin console's Overview: the figures, by day and by tool, of the calls made through the AI.
"""

from datetime import date, datetime

import frappe
from frappe.query_builder.functions import Date
from frappe.utils import add_days, getdate, nowdate

from crema.api.console.access import role_holders
from crema.api.console.common import ACTIVE_TOKEN, TOKEN_DOCTYPE, as_text, log_query, start_of
from crema.api.console.permissions import PERMISSIONS
from crema.mcp.access import has_permissions, whitelist_for_permission
from crema.mcp.log import DENIED, ERROR, PREVIEW, SUCCESS
from crema.mcp.tool import READ
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    CONSOLE_DEFAULT_DAYS,
    CONSOLE_MAX_DAYS,
    CONSOLE_RECENT_DENIALS,
    CONSOLE_TOP_TOOLS,
    MCP_USER_ROLE,
)


@whitelist_for_permission(*PERMISSIONS["overview"], methods=["GET"])
@frappe.read_only()
def get_overview_stats(days: int = CONSOLE_DEFAULT_DAYS) -> dict:
    """The overview screen's figures, from the Crema Action Log.

    Args:
        days: How many days, up to today, the chart and the lists cover: 1 to 90, clamped.

    Returns:
        {"kpis": {calls_today, calls_same_day_last_week, writes_today, previews_today, denied_today,
        errors_today, active_users, users_with_access, connections, clients}, "daily": [{date,
        reads, writes, denied, errors}] for each day oldest first, "top_tools": [{tool, calls}],
        "denials_by_gate": [{gate, count}], "recent_denials": [{name, creation, user, tool,
        ref_doctype, ref_name, gate, message}]}. A read or a write is a call that succeeded, of a
        read tool or of any other. users_with_access is null for a user who may not read users, and
        connections and clients for one who may not read OAuth Bearer Tokens.
    """
    days = min(max(int(days), 1), CONSOLE_MAX_DAYS)
    today = getdate(nowdate())
    first_day, week_ago = add_days(today, -(days - 1)), add_days(today, -7)
    window_start = start_of(first_day)

    daily = {add_days(first_day, offset): _empty_day(add_days(first_day, offset)) for offset in range(days)}
    kpis = dict.fromkeys(
        ("calls_today", "calls_same_day_last_week", "writes_today", "previews_today", "denied_today", "errors_today"),
        0,
    )
    for row in _calls_by_day(start_of(min(first_day, week_ago))):
        day, writes = getdate(row.day), row.kind != READ
        if day == today:
            kpis["calls_today"] += row.calls
            kpis["writes_today"] += row.calls if writes and row.result == SUCCESS else 0
            kpis["previews_today"] += row.calls if row.result == PREVIEW else 0
            kpis["denied_today"] += row.calls if row.result == DENIED else 0
            kpis["errors_today"] += row.calls if row.result == ERROR else 0
        if day == week_ago:
            kpis["calls_same_day_last_week"] += row.calls
        if day in daily:
            _count_in_day(daily[day], writes, row.result, row.calls)

    kpis["active_users"] = len(log_query(["user"], start_of(today), group_by="user").run())
    kpis["users_with_access"] = users_with_access() if has_permissions(*PERMISSIONS["access"]) else None
    kpis["connections"], kpis["clients"] = active_connections()

    top_tools = log_query(
        ["tool", {"COUNT": "*", "as": "calls"}],
        window_start,
        group_by="tool",
        order_by="calls desc",
        limit=CONSOLE_TOP_TOOLS,
    ).run(as_dict=True)
    denials = log_query(
        ["gate", {"COUNT": "*", "as": "count"}],
        window_start,
        filters={"result": DENIED},
        group_by="gate",
        order_by="count desc",
    ).run(as_dict=True)
    recent = frappe.get_list(
        ACTION_LOG_DOCTYPE,
        filters={"result": DENIED},
        fields=["name", "creation", "user", "tool", "ref_doctype", "ref_name", "gate", "message"],
        order_by="creation desc",
        limit=CONSOLE_RECENT_DENIALS,
    )
    return {
        "kpis": kpis,
        "daily": list(daily.values()),
        "top_tools": [{"tool": row.tool, "calls": row.calls} for row in top_tools],
        "denials_by_gate": [{"gate": row.gate or "", "count": row.count} for row in denials],
        "recent_denials": [{**row, "creation": as_text(row.creation)} for row in recent],
    }


def _calls_by_day(since: datetime) -> list:
    """The calls since `since` the user may read, counted by day, kind and result: one query."""
    day = Date(frappe.qb.DocType(ACTION_LOG_DOCTYPE).creation)
    query = log_query(["kind", "result", {"COUNT": "*", "as": "calls"}], since, group_by="kind, result")
    return query.select(day.as_("day")).groupby(day).run(as_dict=True)


def _empty_day(day: date) -> dict:
    return {"date": str(day), "reads": 0, "writes": 0, "denied": 0, "errors": 0}


def _count_in_day(day: dict, writes: bool, result: str, calls: int) -> None:
    if result == SUCCESS:
        day["writes" if writes else "reads"] += calls
    elif result == DENIED:
        day["denied"] += calls
    elif result == ERROR:
        day["errors"] += calls


def users_with_access() -> int:
    """How many enabled users the session user may read have the Crema User role."""
    holders = list(role_holders((MCP_USER_ROLE,)))
    if not holders:
        return 0
    return len(frappe.get_list("User", filters={"name": ["in", holders], "enabled": 1}, pluck="name", limit=0))


def active_connections() -> tuple[int | None, int | None]:
    """How many OAuth bearer tokens are active, and of how many OAuth clients: (None, None) for a
    user who may not read them."""
    if not has_permissions((TOKEN_DOCTYPE, "read")):
        return None, None
    rows = frappe.get_list(
        TOKEN_DOCTYPE,
        filters={"status": ACTIVE_TOKEN},
        fields=["client", {"COUNT": "*", "as": "tokens"}],
        group_by="client",
        limit=0,
    )
    return sum(row.tokens for row in rows), len({row.client for row in rows if row.client})
