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

`record` and `note` may be None. A change with no record yet may have a `subject`, what it is
about, such as the title of the record it creates. A preview checks the permission execute() will
need, as record_preview() does, so the user is never asked to confirm a change that would be refused.

A plan's preview (see plans.py) also has a `title` and its `steps`, each a step's preview with its
`number`, whether it `asks_again` and the earlier steps it `uses`; a step that asks again is shown
on its own with its `step`: {"number": 3, "of": 5}.
"""

import json
from typing import Any

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.model.document import Document
from frappe.utils import cint, format_datetime, formatdate, get_url_to_form, strip_html

from rtcamp_mcp.mcp.query import get_readable_fieldnames, get_readable_table_fields

# Characters of a record's title shown in a preview.
MAX_TITLE = 140
# Rows of a table listed in a preview; total_rows says how many there are.
MAX_TABLE_ROWS = 20
# Fields of a record, and columns of its child tables, shown in a preview of an action on all of it.
MAX_DETAILS = 10
MAX_COLUMNS = 5


def make_preview(
    action: str,
    record: dict | None = None,
    details: list[tuple[str, Any]] = (),
    note: str | None = None,
    tables: list[dict] = (),
    subject: str | None = None,
) -> dict:
    """A preview. Details without a value are left out.

    Args:
        action: What the tool will do, e.g. "Add a comment".
        record: The record it acts on, from record_preview().
        details: (label, value) pairs: what it will set, in order.
        note: What the user must know before confirming.
        tables: Child rows it will set, from make_table().
        subject: What it is about when there's no record yet, e.g. from new_record_subject().
    """
    preview = {
        "action": action,
        "record": record,
        "details": [
            {"label": label, "value": as_text(value)} for label, value in details if value not in (None, "", [])
        ],
        "tables": list(tables),
        "note": note,
    }
    if subject:
        preview["subject"] = subject
    return preview


def new_record_subject(meta, values: dict) -> str | None:
    """What a new record is called, from the value given for its title field, if any."""
    value = values.get(meta.get_title_field())
    return as_text(value) if value not in (None, "") else None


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
    return record_of(doc)


def record_of(doc: Document) -> dict:
    """A preview's record: `doc`, which the tool has already checked the user may act on."""
    title = str(doc.get_title() or doc.name)
    return {
        "doctype": doc.doctype,
        "name": str(doc.name),
        "title": title if len(title) <= MAX_TITLE else title[:MAX_TITLE] + "…",
        "url": get_url_to_form(doc.doctype, None if doc.meta.issingle else doc.name),
    }


def record_details(doc: Document) -> list[tuple[str, str]]:
    """What sums a record up, for a preview of an action on all of it, such as submitting it: its
    status, and the fields its list view shows, its form shows in bold, or it requires, that the
    user may read and that have a value."""
    meta = doc.meta
    readable = set(get_readable_fieldnames(meta))
    fields = [
        df
        for df in meta.fields
        if df.fieldname in readable
        and df.fieldtype not in no_value_fields
        and not df.hidden
        and df.fieldname != meta.title_field
        and (df.fieldname == "status" or df.in_list_view or df.bold or df.reqd)
        and doc.get(df.fieldname) not in (None, "")
    ]
    return [(_(df.label), display_value(df, doc.get(df.fieldname))) for df in fields[:MAX_DETAILS]]


def record_tables(doc: Document) -> list[dict]:
    """A record's child tables that the user may read and that have rows, with the columns their
    list view shows."""
    tables = []
    for fieldname in get_readable_table_fields(doc.meta):
        rows = doc.get(fieldname)
        if not rows:
            continue
        df = doc.meta.get_field(fieldname)
        child = frappe.get_meta(df.options)
        readable = set(get_readable_fieldnames(child, parenttype=doc.doctype))
        fields = [d for d in child.fields if d.fieldname in readable and d.fieldtype not in no_value_fields]
        columns = ([d for d in fields if d.in_list_view] or [d for d in fields if d.reqd] or fields)[:MAX_COLUMNS]
        tables.append(
            make_table(
                _(df.label),
                [_(column.label) for column in columns],
                [[display_value(column, row.get(column.fieldname)) for column in columns] for row in rows],
            )
        )
    return tables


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


def display_value(df, value: Any) -> str:
    """A field's value as the user reads it on the form."""
    if value in (None, ""):
        return ""
    if df.fieldtype == "Check":
        return _("Yes") if cint(value) else _("No")
    if df.fieldtype == "Date":
        return formatdate(value)
    if df.fieldtype == "Datetime":
        return format_datetime(value)
    if df.fieldtype in ("Text Editor", "HTML Editor"):
        return strip_html(str(value)).strip()
    return as_text(value)


def as_text(value: Any) -> str:
    """A value as the user reads it."""
    if isinstance(value, bool):
        return _("Yes") if value else _("No")
    if isinstance(value, list) and all(isinstance(item, str | int | float) for item in value):
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)
