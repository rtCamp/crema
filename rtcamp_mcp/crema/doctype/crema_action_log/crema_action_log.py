# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

"""
One MCP tool call: who made it, from which client, on which record, and what came of it. The rows
are written by rtcamp_mcp/mcp/log.py and never edited. Log Settings deletes old ones (see
default_log_clearing_doctypes in hooks.py).
"""

import frappe
from frappe.model.document import Document
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now

from rtcamp_mcp.utils.contants import ACTION_LOG_DOCTYPE, ACTION_LOG_RETENTION_DAYS


class CremaActionLog(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        arguments: DF.Code | None
        client: DF.Data | None
        client_id: DF.Data | None
        confirmation: DF.Data | None
        duration_ms: DF.Int
        gate: DF.Literal["", "MCP access", "Write access", "Planner", "Confirmation", "Frappe permission"]
        kind: DF.Literal["read", "write", "irreversible", "destructive"]
        message: DF.SmallText | None
        plan: DF.Data | None
        plan_step: DF.Int
        ref_doctype: DF.Link | None
        ref_name: DF.DynamicLink | None
        response_bytes: DF.Int
        result: DF.Literal["Success", "Preview", "Denied", "Error"]
        tool: DF.Data
        undo: DF.Code | None
        undone_by: DF.Data | None
        user: DF.Link
    # end: auto-generated types

    @staticmethod
    def clear_old_logs(days: int = ACTION_LOG_RETENTION_DAYS) -> None:
        """Delete the rows older than `days`. Log Settings calls this daily."""
        table = frappe.qb.DocType(ACTION_LOG_DOCTYPE)
        frappe.db.delete(table, filters=(table.creation < (Now() - Interval(days=days))))


def on_doctype_update() -> None:
    # For "what did the AI do to this record".
    frappe.db.add_index(ACTION_LOG_DOCTYPE, ["ref_doctype", "ref_name"])
