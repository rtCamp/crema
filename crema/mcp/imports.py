"""
Importing records: many rows of one DocType at once, such as the customers in a spreadsheet the user
shares in the chat, which the AI maps to the DocType's fields (import_documents, in
tools/documents.py). It is one of the planner's tools.

Each row is one record, checked as create_document or update_document checks it (see changes.py).
With match_on, a row whose value for that field one record has updates that record, and any other
row creates one; without it, every row creates one. The preview checks every row and lists every
problem at once, by the file's row number, rows with the same problem together, so the AI can fix
its mapping, or ask the user, before anything is confirmed. Once confirmed, the rows are saved in
order, in the call's one transaction: if one fails, none is saved. Undoing the import deletes the
records it created, last first, and puts back the old values of those it updated.

A call takes at most max_import_rows rows (Crema Settings): a longer file is imported in parts, each
confirmed on its own, whose first_row makes problems name the file's rows.
"""

import hashlib
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.model import no_value_fields, table_fields
from frappe.model.delete_doc import get_dynamic_linked_docs, get_linked_docs, raise_link_exists_exception
from frappe.model.document import Document
from frappe.utils import cstr, get_url_to_list

from crema.mcp.access import with_message
from crema.mcp.changes import (
    NothingToChange,
    changed_document,
    form_filled,
    get_writable_meta,
    left_out_note,
    named_by_hand,
    new_document,
    record_version,
    set_form_filled_note,
    update_undone,
    writable_document,
)
from crema.mcp.preview import display_value, make_preview, make_table
from crema.mcp.query import get_readable_fieldnames
from crema.mcp.settings import get_setting
from crema.mcp.timeline import note_on_timeline
from crema.mcp.undo import check_unchanged

# What checking or saving a row raises that is the row's own problem: anything else stops the call.
ROW_ERRORS = (frappe.ValidationError, frappe.PermissionError, frappe.NameError)
# Problems a refusal lists; the others are counted.
MAX_PROBLEMS = 20
# Row numbers named for a problem many rows have; the others are counted.
MAX_ROW_NUMBERS = 6
# The created and updated records a result names; its counts give them all.
MAX_NAMES = 100

CREATE, UPDATE, UNCHANGED = "create", "update", "unchanged"


@dataclass
class ImportRow:
    """A row to import: its number in the file, its values, and the record it updates, or for a
    DocType named by hand, the name of the one it creates."""

    number: int
    values: dict
    name: str | None = None
    updates: bool = False


@dataclass
class CheckedRow:
    """A row as its check found it: whether it creates, updates or leaves its record unchanged, and
    for an update, what it changes, by field label."""

    row: ImportRow
    action: str
    changes: dict[str, str] = field(default_factory=dict)


class Problems:
    """What is wrong with the rows, each problem with the rows that have it, in the order found."""

    def __init__(self):
        self.rows: dict[str, list[int]] = {}
        self.denied = False

    def add(self, numbers: int | list[int], problem: str) -> None:
        self.rows.setdefault(problem, []).extend(numbers if isinstance(numbers, list) else [numbers])

    def add_error(self, number: int, error: Exception) -> None:
        self.denied = self.denied or isinstance(error, frappe.PermissionError)
        self.add(number, str(with_message(error)))

    def throw(self) -> None:
        """Raise, listing every problem, if there are any."""
        if not self.rows:
            return
        lines = [f"{rows_text(numbers)}: {problem}" for problem, numbers in self.rows.items()]
        if len(lines) > MAX_PROBLEMS:
            lines = [*lines[:MAX_PROBLEMS], _("And {0} more problems.").format(len(lines) - MAX_PROBLEMS)]
        frappe.throw("\n".join(lines), frappe.PermissionError if self.denied else frappe.ValidationError)


def rows_text(numbers: list[int]) -> str:
    """The rows by their numbers, e.g. "Row 4", "Rows 4, 9 and 12", or "Rows 4, 9, … and 30 more"."""
    numbers = sorted(set(numbers))
    if len(numbers) == 1:
        return _("Row {0}").format(numbers[0])
    if len(numbers) > MAX_ROW_NUMBERS:
        shown = ", ".join(str(number) for number in numbers[:MAX_ROW_NUMBERS])
        return _("Rows {0} and {1} more").format(shown, len(numbers) - MAX_ROW_NUMBERS)
    return _("Rows {0} and {1}").format(", ".join(str(number) for number in numbers[:-1]), numbers[-1])


def import_rows(doctype: str, rows: list, match_on: str | None, first_row: int) -> list[ImportRow]:
    """The rows to import, each with the record it updates, if any, once the DocType may take them
    and no row names more than one record. Raises listing every problem, by the file's row."""
    meta = get_writable_meta(doctype)
    if meta.issingle:
        frappe.throw(_("{0} is a settings page: change it with update_document.").format(_(doctype)))
    limit = get_setting("max_import_rows")
    if not rows:
        frappe.throw(_("Give the rows to import."))
    if len(rows) > limit:
        frappe.throw(
            _(
                "An import takes at most {0} rows: import the file in parts, each with first_row, the number "
                "of its first row in the file."
            ).format(limit)
        )
    if match_on and match_on != "name" and not _matchable(meta, match_on):
        frappe.throw(_("{0} has no field {1} to match records on.").format(_(doctype), match_on))

    problems, found = Problems(), []
    for number, values in enumerate(rows, first_row):
        if not isinstance(values, dict) or not values:
            problems.add(number, _("Give the row's values by fieldname."))
            continue
        values = dict(values)
        name = values.pop("name", None)
        key = name if match_on == "name" else values.get(match_on) if match_on else None
        if match_on and key in (None, ""):
            problems.add(number, _("Give its {0}, to match it to a record.").format(_label(meta, match_on)))
            continue
        found.append((ImportRow(number, values, name), key))

    if match_on:
        _match(meta, match_on, found, problems)
    elif named_by_hand(meta):
        # The same name twice would be refused only when saving the second.
        _same_key(meta, "name", [(row, row.name) for row, _key in found if row.name], problems)
    problems.throw()
    return [row for row, _key in found]


def _matchable(meta, fieldname: str) -> bool:
    """Whether records of `meta` can be told apart by `fieldname`, a field the user may read."""
    df = meta.get_field(fieldname)
    if not df or df.fieldtype in table_fields or df.fieldtype in no_value_fields:
        return False
    return fieldname in get_readable_fieldnames(meta)


def _match(meta, match_on: str, found: list[tuple[ImportRow, object]], problems: Problems) -> None:
    """Set on each row the record whose `match_on` value is the row's, in one query, and add a
    problem for a row whose value several records have, or another row too. A row that matches no
    record creates one: for a DocType named by hand, matched by name, the one of that name."""
    keys = list(dict.fromkeys(cstr(key) for _row, key in found))
    fieldname = "name" if match_on == "name" else match_on
    records: dict[str, list[str]] = {}
    fields = list(dict.fromkeys(["name", fieldname]))
    for record in frappe.get_list(meta.name, filters={fieldname: ["in", keys]}, fields=fields, limit_page_length=0):
        records.setdefault(cstr(record.get(fieldname)), []).append(record.name)
    _same_key(meta, match_on, found, problems)
    label = _label(meta, match_on)
    for row, key in found:
        names = records.get(cstr(key), [])
        if len(names) > 1:
            problems.add(
                row.number,
                _("{0} {1} records have {2} {3}: match on a field that tells them apart.").format(
                    len(names), _(meta.name), label, key
                ),
            )
        elif names:
            row.name, row.updates = names[0], True
        elif match_on == "name" and not named_by_hand(meta):
            problems.add(
                row.number,
                _("There is no {0} {1} to update, and the ERP names new ones: match on another field.").format(
                    _(meta.name), key
                ),
            )


def _same_key(meta, fieldname: str, found: list[tuple[ImportRow, object]], problems: Problems) -> None:
    """Add a problem for the rows that share a value of `fieldname`, which would be the same record."""
    rows: dict[str, list[int]] = {}
    for row, key in found:
        rows.setdefault(cstr(key), []).append(row.number)
    for key, numbers in rows.items():
        if len(numbers) > 1:
            problems.add(numbers, _("They have the same {0}, {1}.").format(_label(meta, fieldname), key))


def _label(meta, fieldname: str) -> str:
    if fieldname == "name":
        return _("ID")
    df = meta.get_field(fieldname)
    return _(df.label) if df and df.label else fieldname


def check_rows(doctype: str, rows: list[ImportRow], set_form_filled: list[str] | None) -> list[CheckedRow]:
    """Each row checked as create_document or update_document checks its record, with what it
    changes. Raises listing every problem, by the file's row."""
    problems, checked = Problems(), []
    for row in rows:
        try:
            if not row.updates:
                new_document(doctype, row.values, row.name, set_form_filled)
                checked.append(CheckedRow(row, CREATE))
                continue
            try:
                details, tables = changed_document(doctype, row.name, row.values, None, set_form_filled)[1:]
            except NothingToChange:
                checked.append(CheckedRow(row, UNCHANGED))
                continue
            checked.append(CheckedRow(row, UPDATE, _changes(details, tables)))
        except ROW_ERRORS as e:
            problems.add_error(row.number, e)
    problems.throw()
    return checked


def import_preview(doctype: str, checked: list[CheckedRow], set_form_filled: list[str] | None) -> dict:
    """What the user confirms: how many records the import creates, updates and leaves as they are,
    with tables of the new records, a column for each field the rows give, and of the updates, a
    column for each field they change. A preview lists the first rows of each (MAX_TABLE_ROWS)."""
    meta = frappe.get_meta(doctype)
    creates = [item.row for item in checked if item.action == CREATE]
    updates = [item for item in checked if item.action == UPDATE]
    unchanged = len(checked) - len(creates) - len(updates)
    details = [
        (_("Rows"), len(checked)),
        (_("To create"), len(creates) or None),
        (_("To update"), len(updates) or None),
        (_("Unchanged, left as they are"), unchanged or None),
    ]
    tables = []
    if creates:
        fields = [
            meta.get_field(fieldname) for fieldname in dict.fromkeys(key for row in creates for key in row.values)
        ]
        fields = [df for df in fields if df]
        rows = [[row.number, *(_cell(df, row.values.get(df.fieldname)) for df in fields)] for row in creates]
        tables.append(make_table(_("To create"), [_("Row"), *(_(df.label) for df in fields)], rows))
    if updates:
        rows = [([item.row.number, item.row.name], item.changes) for item in updates]
        tables.append(_changes_table(_("To update"), [_("Row"), _("Record")], rows))

    given = {key: value for item in checked for key, value in item.row.values.items()}
    left_out = sorted({name for item in checked for name in form_filled(meta, item.row.values, set_form_filled)[1]})
    notes = [
        set_form_filled_note(meta, given, set_form_filled),
        _("New records are saved as Drafts, to be submitted later.") if creates and meta.is_submittable else None,
        left_out_note(left_out),
        _("The rows are saved together: if one fails, none is."),
    ]
    note = " ".join(note for note in notes if note)
    return make_preview(_("Import {0}").format(_(doctype)), None, details, note, tables)


def _cell(df, value) -> str:
    """A new record's value for the field `df`, as a preview's table shows it: a table's, its rows."""
    if df.fieldtype in table_fields:
        return rows_count(len(value)) if value else ""
    return display_value(df, value)


def _changes(details: list[tuple[str, str]], tables: list[dict]) -> dict[str, str]:
    """An update's changes, by field label, as its preview shows them: "Open → Closed", or for a
    table, how many of its rows change."""
    changes = dict(details)
    changes.update({table["label"]: rows_count(table["total_rows"]) for table in tables})
    return changes


def _changes_table(label: str, columns: list[str], rows: list[tuple[list, dict[str, str]]]) -> dict:
    """A table of updates: `columns`, then a column for each field any of them changes, empty
    where a row leaves the field as it is."""
    fields = list(dict.fromkeys(name for _cells, changes in rows for name in changes))
    lines = [[*cells, *(changes.get(name, "") for name in fields)] for cells, changes in rows]
    return make_table(label, [*columns, *fields], lines)


def rows_count(count: int) -> str:
    return _("1 row") if count == 1 else _("{0} rows").format(count)


def run_import(doctype: str, rows: list[ImportRow], set_form_filled: list[str] | None) -> tuple[dict, dict]:
    """Save the rows in order: create each new record and update each matched one. Return the
    result, and what undoing the import needs. A row that fails stops the import, naming the row,
    and the call's transaction is rolled back, so none is saved."""
    created, updated, unchanged = [], [], 0
    for row in rows:
        try:
            if not row.updates:
                doc = new_document(doctype, row.values, row.name, set_form_filled)
                doc.insert(set_name=doc.name if named_by_hand(doc.meta) else None)
                note_on_timeline(doc, _("created this"))
                created.append({"name": doc.name, "modified": record_version(doctype, doc.name)})
                continue
            before = frappe.get_doc(doctype, row.name)
            values = form_filled(before.meta, row.values, set_form_filled)[0]
            try:
                doc = changed_document(doctype, row.name, values, None, set_form_filled)[0]
            except NothingToChange:
                unchanged += 1
                continue
            doc.save()
            note_on_timeline(doc, _("changed this"))
            undone = update_undone(before, doc, values, None, set_form_filled)
            updated.append({"name": doc.name, "modified": record_version(doctype, doc.name), **undone})
        except ROW_ERRORS as e:
            raise type(e)(_("Row {0}: {1}").format(row.number, with_message(e))) from e
    result = {
        "doctype": doctype,
        "created": [record["name"] for record in created][:MAX_NAMES],
        "created_count": len(created),
        "updated": [record["name"] for record in updated][:MAX_NAMES],
        "updated_count": len(updated),
        "unchanged": unchanged,
        "list_url": get_url_to_list(doctype),
    }
    return result, {"doctype": doctype, "created": created, "updated": updated}


def records_version(doctype: str, names: list[str]) -> str:
    """When the records were last changed, as one value, which a confirmation is checked against."""
    if not names:
        return ""
    versions = frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["name", "modified"], order_by="name")
    text = "|".join(f"{record.name}:{record.modified}" for record in versions)
    return hashlib.sha256(text.encode()).hexdigest()


# Undoing an import


def undo_preview(doctype: str, created: list[dict], updated: list[dict]) -> dict:
    """What undoing the import does, once every record is as the import left it, the user may delete
    those it created and change those it updated, and nothing else links to those it created."""
    deleted = [_created(doctype, record) for record in created]
    names = {record["name"] for record in created}
    for doc in deleted:
        _check_not_linked(doc, names)
    restored = []
    for record in updated:
        check_unchanged(doctype, record["name"], record["modified"])
        details, tables = changed_document(
            doctype, record["name"], record["values"], record["remove_rows"], record.get("set_form_filled")
        )[1:]
        restored.append(([record["name"]], _changes(details, tables)))
    details = [(_("To delete"), len(deleted) or None), (_("To restore"), len(restored) or None)]
    tables = []
    if deleted:
        tables.append(make_table(_("To delete"), [_("Record")], [[doc.name] for doc in deleted]))
    if restored:
        tables.append(_changes_table(_("To restore"), [_("Record")], restored))
    note = _("This undoes the import: it deletes the records it created and puts back the values of those it updated.")
    return make_preview(_("Undo the import of {0}").format(_(doctype)), None, details, note, tables)


def undo_import(doctype: str, created: list[dict], updated: list[dict]) -> dict:
    """Put back the values of the records the import updated, then delete those it created, last
    first, as undo_preview checked."""
    for record in updated:
        check_unchanged(doctype, record["name"], record["modified"])
        doc = changed_document(
            doctype, record["name"], record["values"], record["remove_rows"], record.get("set_form_filled")
        )[0]
        doc.save()
        note_on_timeline(doc, _("undid a change to this"))
    for record in reversed(created):
        doc = _created(doctype, record)
        frappe.delete_doc(doc.doctype, doc.name)
    return {
        "doctype": doctype,
        "deleted": [record["name"] for record in created][:MAX_NAMES],
        "deleted_count": len(created),
        "restored": [record["name"] for record in updated][:MAX_NAMES],
        "restored_count": len(updated),
        "list_url": get_url_to_list(doctype),
    }


def _created(doctype: str, record: dict) -> Document:
    """A record the import created, to delete, once it is as the import left it, a Draft if it can
    be submitted, and the user may delete it."""
    check_unchanged(doctype, record["name"], record["modified"])
    doc = writable_document(doctype, record["name"], "delete")
    if not doc.docstatus.is_draft():
        frappe.throw(_("{0} {1} isn't a Draft any more, so nothing was undone.").format(_(doctype), doc.name))
    return doc


def _check_not_linked(doc: Document, created: set[str]) -> None:
    """Raise, as Frappe does, if a record links to `doc`, but for those the import created, which the
    undo deletes first."""
    for link in get_linked_docs(doc, "Delete") + get_dynamic_linked_docs(doc, "Delete"):
        if link["reference_doctype"] == doc.doctype and link["reference_docname"] in created:
            continue
        raise_link_exists_exception(
            doc, link["reference_doctype"], link["reference_docname"], link.get("at_position", "")
        )
