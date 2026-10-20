"""
Undo: reverting a change the AI made, when the user asks.

While a tool's execute() makes a change, it records with remember_undo() what its undo() needs to
revert it. The action log keeps that on the change's row (see log.py), and the server adds the
change's change_id to its result (see access.py): the Confirmation ID the change was made with.
The AI, or the approval card's Undo button, then calls undo_change (tools/undo.py) with it, which
shows a preview of the undo and runs it once the user confirms, like any change.

An undo is refused, and nothing changes, unless the change is the user's own, succeeded, can be
undone and hasn't been undone yet. The tool's undo_preview() then refuses it if what the change
touched has changed since, and Frappe if the user may not do what the undo does: it runs as the
user, as the change did.
"""

import json

import frappe
from frappe import _

from rtcamp_mcp.mcp.access import may_use_planner, not_allowed_to_plan
from rtcamp_mcp.mcp.changes import record_version
from rtcamp_mcp.mcp.log import SUCCESS, current_call
from rtcamp_mcp.mcp.tool import MCPTool
from rtcamp_mcp.utils.contants import ACTION_LOG_DOCTYPE


def remember_undo(**undo) -> None:
    """Record, while a tool's execute() makes its change, the arguments its undo() will take to
    revert it. Call it only once the change is made; a call that fails keeps nothing."""
    if call := current_call():
        call.undo = undo


def find_change(change_id: str, lock: bool = False) -> frappe._dict:
    """The action log row of the user's change `change_id`, or raise unless it can be undone."""
    # The user's own row: the log is otherwise only System Managers' to read.
    row = frappe.db.get_value(
        ACTION_LOG_DOCTYPE,
        {"confirmation": change_id, "result": SUCCESS, "user": frappe.session.user},
        ["name", "tool", "undo", "undone_by"],
        as_dict=True,
        for_update=lock,
    )
    if not row:
        frappe.throw(_("There is no change {0} of yours to undo.").format(change_id), frappe.DoesNotExistError)
    if row.undone_by:
        frappe.throw(_("This change was undone already."))
    if not row.undo:
        frappe.throw(_("This change can't be undone through the AI assistant."))
    return row


def change_tool(row: frappe._dict) -> MCPTool:
    """The tool that made the change in `row`, as the server has it now. The registry has every
    tool, whoever the user is, so a change one of the planner's tools made is undone only by users
    who may use the planner still."""
    from rtcamp_mcp.mcp.registry import get_registry

    tool = next((tool for tool in get_registry().tools if tool.name == row.tool), None)
    if tool is None:
        frappe.throw(_("This change can't be undone through the AI assistant."))
    if tool.planner and not may_use_planner():
        frappe.throw(not_allowed_to_plan(), frappe.PermissionError)
    return tool


def undo_arguments(row: frappe._dict) -> dict:
    return json.loads(row.undo)


def mark_undone(row: frappe._dict) -> None:
    """Record on the change's row that it was undone, by the undo now running. In the undo's own
    transaction, so a failed undo leaves the change as it was."""
    call = current_call()
    # Only the server writes the log.
    frappe.db.set_value(
        ACTION_LOG_DOCTYPE, row.name, "undone_by", call.confirmation if call else "", update_modified=False
    )


def check_unchanged(doctype: str, name: str, modified: str) -> None:
    """Raise unless the record is as the change left it: `modified` is its version just after."""
    if not frappe.db.exists(doctype, name):
        frappe.throw(
            _("{0} {1} no longer exists, so nothing was undone.").format(_(doctype), name), frappe.DoesNotExistError
        )
    if record_version(doctype, name) != modified:
        frappe.throw(_("{0} {1} has changed since, so nothing was undone.").format(_(doctype), name))
