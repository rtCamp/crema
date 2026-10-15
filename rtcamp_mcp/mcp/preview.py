"""
Previews: what the user is shown, and confirms, before a tool changes data (see confirm.py).

A tool that changes data describes the change in preview(), which takes the same arguments as
execute() and runs in a read-only transaction; a tool without its own shows its arguments as they
are (arguments_preview). A preview is a dict:

    {
        "action": "Add a comment",                    # what the tool will do
        "record": {"doctype": "Task", "name": "TASK-0001", "title": "...", "url": "..."},
        "details": [{"label": "Comment", "value": "Looks good"}],
        "tables": [{"label": "Time Logs", "columns": ["Activity", "Hours"], "rows": [["Coding", "8"]],
                    "total_rows": 5}],                # child rows; at most MAX_TABLE_ROWS are listed
        "note": "...",                                # what the user must know, e.g. it can't be undone
    }

`record` and `note` may be None. A preview checks the permission execute() will need, as
record_preview() does, so the user is never asked to confirm a change that would be refused.
"""

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import get_url_to_form

# Characters of a record's title shown in a preview.
MAX_TITLE = 140
# Rows of a table listed in a preview; total_rows says how many there are.
MAX_TABLE_ROWS = 20


def make_preview(
    action: str,
    record: dict | None = None,
    details: list[tuple[str, Any]] = (),
    note: str | None = None,
    tables: list[dict] = (),
) -> dict:
    """A preview. Details without a value are left out.

    Args:
        action: What the tool will do, e.g. "Add a comment".
        record: The record it acts on, from record_preview().
        details: (label, value) pairs: what it will set, in order.
        note: What the user must know before confirming.
        tables: Child rows it will set, from make_table().
    """
    return {
        "action": action,
        "record": record,
        "details": [
            {"label": label, "value": as_text(value)} for label, value in details if value not in (None, "", [])
        ],
        "tables": list(tables),
        "note": note,
    }


def make_table(label: str, columns: list[str], rows: list[list[Any]]) -> dict:
    """Child rows for a preview, such as a document's items: a row per child, a value per column."""
    return {
        "label": label,
        "columns": columns,
        "rows": [[as_text(value) if value is not None else "" for value in row] for row in rows[:MAX_TABLE_ROWS]],
        "total_rows": len(rows),
    }


def record_preview(doctype: str, name: str, ptype: str = "read") -> dict:
    """The record a tool will act on, once the user is found to have `ptype` permission on it, the
    permission the tool itself will need."""
    doc = frappe.get_doc(doctype, name)
    doc.check_permission(ptype)
    title = str(doc.get_title() or doc.name)
    return {
        "doctype": doctype,
        "name": str(doc.name),
        "title": title if len(title) <= MAX_TITLE else title[:MAX_TITLE] + "…",
        "url": get_url_to_form(doctype, doc.name),
    }


def arguments_preview(title: str, kind: str, arguments: dict) -> dict:
    """The preview of a tool that doesn't describe its own: its arguments as they are, and the
    record they name, if any."""
    doctype, name = arguments.get("doctype"), arguments.get("name")
    record = None
    if isinstance(doctype, str) and isinstance(name, str):
        record = {"doctype": doctype, "name": name, "title": name, "url": get_url_to_form(doctype, name)}
    details = [
        (frappe.unscrub(key), value) for key, value in arguments.items() if not record or key not in ("doctype", "name")
    ]
    notes = {"irreversible": _("This can't be undone."), "destructive": _("This may delete or remove data.")}
    return make_preview(title, record, details, notes.get(kind))


def as_text(value: Any) -> str:
    """A value as the user reads it."""
    if isinstance(value, bool):
        return _("Yes") if value else _("No")
    if isinstance(value, list) and all(isinstance(item, str | int | float) for item in value):
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)
