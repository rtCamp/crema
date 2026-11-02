"""
Document tools: the DocTypes the user can read, what fields they have, and the records in them,
and the tools that create, update, submit, cancel and delete those records.

import_documents creates or updates many records of one DocType at once, for the planner (see
crema/mcp/imports.py).

Every tool runs as the authenticated user, so results are limited to what their roles, user
permissions, shared documents and field permission levels allow. Each is an MCPTool class
(see crema/mcp/tool.py), run as `crema.mcp.access` describes. The tools that change
records do it through Frappe, as the desk does, once the user has confirmed their preview, and
never on the DocTypes and fields crema/mcp/changes.py keeps from the AI.
"""

import json

import frappe
from frappe import _
from frappe.model import table_fields
from frappe.model.delete_doc import get_dynamic_linked_docs, get_linked_docs, raise_link_exists_exception
from frappe.model.document import Document
from frappe.model.workflow import get_workflow_name
from frappe.query_builder.functions import Count
from frappe.utils import get_url_to_form, get_url_to_list

from crema.mcp.changes import (
    changed_document,
    check_planned_values,
    checked_fieldname,
    created_note,
    form_filled,
    get_writable_meta,
    left_out_note,
    named_by_hand,
    new_document,
    new_name,
    record_name,
    record_version,
    removed_note,
    set_form_filled_note,
    update_undone,
    values_preview,
    writable_document,
)
from crema.mcp.imports import (
    check_rows,
    import_preview,
    import_rows,
    records_version,
    run_import,
    undo_import,
    undo_preview,
)
from crema.mcp.plans import removed_before
from crema.mcp.preview import make_preview, new_record_subject, record_details, record_of, record_tables
from crema.mcp.query import (
    get_listable_meta,
    get_meta_for_mcp,
    get_readable_doc,
    get_readable_fieldnames,
    get_readable_table_fields,
    parse_fields,
    parse_filters,
    parse_order_by,
    parse_page,
)
from crema.mcp.settings import hidden_doctypes, hidden_fields
from crema.mcp.timeline import note_on_timeline
from crema.mcp.tool import MCPTool, register
from crema.mcp.undo import check_unchanged, remember_undo


@register
class ListDoctypes(MCPTool):
    """List the DocTypes (record types) the current user can read."""

    name = "list_doctypes"
    title = "List DocTypes"

    def execute(
        self,
        search: str | None = None,
        module: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """
        Args:
            search: Only DocTypes whose name contains this text.
            module: Only DocTypes in this module, e.g. "HR".
            limit: Most DocTypes to return.
            offset: DocTypes to skip, for paging.
        """
        limit, offset = parse_page(limit, offset)
        hidden = hidden_doctypes()
        readable = [dt for dt in frappe.get_user().get_can_read() if dt not in hidden]
        if not readable:
            return {"doctypes": [], "has_more": False}

        filters = [["name", "in", readable], ["istable", "=", 0], ["is_virtual", "=", 0]]
        if search:
            filters.append(["name", "like", f"%{search}%"])
        if module:
            filters.append(["module", "=", module])

        rows = frappe.get_all(
            "DocType",
            filters=filters,
            fields=["name", "module", "issingle", "is_submittable", "description"],
            order_by="name asc",
            limit=limit + 1,
            offset=offset,
        )
        return {"doctypes": rows[:limit], "has_more": len(rows) > limit}


@register
class DescribeDoctype(MCPTool):
    """Describe a DocType's fields that the current user can read: fieldnames, types and options."""

    name = "describe_doctype"
    title = "Describe DocType"

    def execute(self, doctype: str) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Employee".
        """
        meta = get_meta_for_mcp(doctype)
        if not frappe.has_permission(doctype, "select"):
            frappe.throw(_("You do not have permission to read {0}").format(doctype), frappe.PermissionError)

        readable = set(get_readable_fieldnames(meta))
        tables = set() if frappe.only_has_select_perm(doctype) else set(get_readable_table_fields(meta))

        fields = []
        for df in meta.fields:
            if df.fieldtype in table_fields:
                if df.fieldname in tables:
                    child_meta = frappe.get_meta(df.options)
                    child_readable = set(get_readable_fieldnames(child_meta, parenttype=doctype))
                    child_fields = [_describe_field(d) for d in child_meta.fields if d.fieldname in child_readable]
                    fields.append({**_describe_field(df), "child_fields": child_fields})
            elif df.fieldname in readable:
                fields.append(_describe_field(df))

        return {
            "doctype": meta.name,
            "module": meta.module,
            "description": meta.description,
            "is_single": bool(meta.issingle),
            "is_submittable": bool(meta.is_submittable),
            # create_document then takes the new record's name.
            "named_by_hand": named_by_hand(meta),
            "title_field": meta.title_field,
            "search_fields": [f for f in meta.get_search_fields() if f in readable],
            "standard_fields": [f for f in meta.default_fields if f in readable],
            "fields": fields,
        }


@register
class ListDocuments(MCPTool):
    """List records of a DocType that the current user is permitted to see."""

    name = "list_documents"
    title = "List documents"

    def execute(
        self,
        doctype: str,
        fields: list[str] | None = None,
        filters: list | dict | None = None,
        order_by: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Task".
            fields: Fieldnames to return. Defaults to name and title.
            filters: {"fieldname": value or [operator, value]}, or [[fieldname, operator, value]].
            order_by: e.g. "modified desc".
            limit: Most records to return.
            offset: Records to skip, for paging.
        """
        meta = get_listable_meta(doctype)
        limit, offset = parse_page(limit, offset)

        kwargs = {}
        if order_by := parse_order_by(meta, order_by):
            kwargs["order_by"] = order_by

        rows = frappe.get_list(
            doctype,
            fields=parse_fields(meta, fields),
            filters=parse_filters(meta, filters),
            limit=limit + 1,
            offset=offset,
            **kwargs,
        )
        return {"doctype": doctype, "data": rows[:limit], "has_more": len(rows) > limit}


@register
class CountDocuments(MCPTool):
    """Count records of a DocType that the current user is permitted to see."""

    name = "count_documents"
    title = "Count documents"

    def execute(self, doctype: str, filters: list | dict | None = None) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Task".
            filters: As in list_documents.
        """
        meta = get_listable_meta(doctype)
        query = frappe.get_list(
            doctype, fields=["name"], filters=parse_filters(meta, filters), order_by=None, run=False
        )
        count = frappe.qb.from_(query).select(Count("*")).run()[0][0]
        return {"doctype": doctype, "count": count}


@register
class SearchDocuments(MCPTool):
    """Find records whose name, title or search fields contain the given text."""

    name = "search_documents"
    title = "Search documents"

    def execute(self, doctype: str, text: str, limit: int | None = None) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Employee".
            text: Text to look for.
            limit: Most records to return.
        """
        meta = get_listable_meta(doctype)
        limit, _offset = parse_page(limit, 0)
        readable = get_readable_fieldnames(meta)
        search_fields = [
            f for f in dict.fromkeys(["name", meta.title_field, *meta.get_search_fields()]) if f in readable
        ]

        rows = frappe.get_list(
            doctype,
            fields=search_fields,
            or_filters=[[f, "like", f"%{text}%"] for f in search_fields],
            limit=limit + 1,
        )
        return {"doctype": doctype, "data": rows[:limit], "has_more": len(rows) > limit}


@register
class GetDocument(MCPTool):
    """Get one record with its child tables, limited to the fields the current user can read, and
    its form_url: its link in the ERP."""

    name = "get_document"
    title = "Get document"

    def execute(self, doctype: str, name: str | None = None) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Project".
            name: The record's ID. Left out for a Single DocType, e.g. "System Settings".
        """
        doc = get_readable_doc(doctype, name)
        doc.apply_fieldlevel_read_permissions()

        data = doc.as_dict()
        hidden = hidden_doctypes()
        _drop_hidden(doc.doctype, data)
        for df in doc.meta.get_table_fields():
            if df.options in hidden:
                data.pop(df.fieldname, None)
            for row in data.get(df.fieldname) or []:
                _drop_hidden(df.options, row)
        return {
            "doctype": doc.doctype,
            "name": doc.name,
            "form_url": get_url_to_form(doc.doctype, None if doc.meta.issingle else doc.name),
            "data": data,
        }


@register
class CreateDocument(MCPTool):
    """Create a record, with its child table rows. One that can be submitted is saved as a Draft."""

    name = "create_document"
    kind = "write"
    permission_type = "create"

    def execute(
        self, doctype: str, values: dict, name: str | None = None, set_form_filled: list[str] | None = None
    ) -> dict:
        """
        Args:
            doctype: The DocType, e.g. "Task".
            values: Fields by fieldname, e.g. {"subject": "Fix the build"}. A Link takes the record's ID,
                a table a list of rows.
            name: The new record's name, only for a DocType describe_doctype marks named_by_hand, such
                as "Client Script": a short one that says what it is, e.g. "Sales Invoice - Require PO".
            set_form_filled: Fields the form fills in itself (read-only, hidden or fetched), in the record
                or its rows, whose values given are set rather than left out: only those the save needs,
                as the form's script would set them, e.g. ["reference_document"].
        """
        doc = new_document(doctype, values, name, set_form_filled)
        # A record named by hand gets the name new_document() checked; any other, the ERP's.
        doc.insert(set_name=doc.name if named_by_hand(doc.meta) else None)
        note_on_timeline(doc, _("created this"))
        remember_undo(doctype=doc.doctype, name=doc.name, modified=record_version(doc.doctype, doc.name))
        return document_result(doc)

    def check_planned(
        self,
        doctype: str | None = None,
        values: dict | None = None,
        name: str | None = None,
        set_form_filled: list[str] | None = None,
    ) -> None:
        if doctype:
            check_planned_values(doctype, values or {}, create=True, set_form_filled=set_form_filled)
            # A name from an earlier step's result is given as None, and checked when the step runs.
            if name is not None:
                new_name(get_meta_for_mcp(doctype), name)

    def preview(
        self, doctype: str, values: dict, name: str | None = None, set_form_filled: list[str] | None = None
    ) -> dict:
        doc = new_document(doctype, values, name, set_form_filled)
        values, left_out = form_filled(doc.meta, checked_fieldname(doc.meta, values), set_form_filled)
        details, tables = values_preview(doc.meta, values)
        draft = _("It is saved as a Draft, to be submitted later.") if doc.meta.is_submittable else None
        named = set_form_filled_note(doc.meta, values, set_form_filled)
        note = _notes(named, draft, created_note(doc), left_out_note(left_out))
        subject = doc.name if named_by_hand(doc.meta) else new_record_subject(doc.meta, values)
        return make_preview(_("Create {0}").format(_(doctype)), None, details, note, tables, subject)

    def undo_preview(self, doctype: str, name: str, modified: str) -> dict:
        doc = _created_draft(doctype, name, modified)
        note = _notes(_("This undoes creating it."), removed_note(doc))
        return _record_preview(_("Delete {0}").format(_(doctype)), doc, note)

    def undo_removal(self, doctype: str, name: str, **undo) -> tuple[str, str, str]:
        return doctype, name, "Delete"

    def undo(self, doctype: str, name: str, modified: str) -> dict:
        doc = _created_draft(doctype, name, modified)
        frappe.delete_doc(doc.doctype, doc.name)
        return _deleted(doc)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class UpdateDocument(MCPTool):
    """Change fields of a record or a settings page, and rows of its child tables."""

    name = "update_document"
    kind = "write"

    def execute(
        self,
        doctype: str,
        values: dict,
        name: str | None = None,
        remove_rows: dict[str, list[str]] | None = None,
        set_form_filled: list[str] | None = None,
    ) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Task", or a settings page, e.g. "Stock Settings".
            values: Only the fields to change, e.g. {"status": "Completed"}. In a table, a row with its
                name changes that row, and one without is added.
            name: The record's ID. Left out for a settings page.
            remove_rows: Rows to delete, by table fieldname, e.g. {"items": ["a1b2c3"]}.
            set_form_filled: Fields the form fills in itself (read-only, hidden or fetched), in the record
                or its rows, whose values given are set rather than left out: only those the save needs,
                as the form's script would set them, e.g. ["reference_document"].
        """
        name = record_name(doctype, name)
        before = frappe.get_doc(doctype, name)
        values = form_filled(before.meta, values, set_form_filled)[0]
        doc = changed_document(doctype, name, values, remove_rows, set_form_filled)[0]
        doc.save()
        note_on_timeline(doc, _("changed this"))
        remember_undo(
            doctype=doc.doctype,
            name=doc.name,
            modified=record_version(doc.doctype, doc.name),
            **update_undone(before, doc, values, remove_rows, set_form_filled),
        )
        return document_result(doc)

    def preview(
        self,
        doctype: str,
        values: dict,
        name: str | None = None,
        remove_rows: dict[str, list[str]] | None = None,
        set_form_filled: list[str] | None = None,
    ) -> dict:
        doc, details, tables = changed_document(
            doctype, record_name(doctype, name), values, remove_rows, set_form_filled
        )
        kept, left_out = form_filled(doc.meta, values, set_form_filled)
        note = _notes(set_form_filled_note(doc.meta, kept, set_form_filled), left_out_note(left_out))
        return make_preview(_("Update {0}").format(_(doctype)), record_of(doc), details, note, tables)

    def version(self, doctype: str, name: str | None = None, **arguments) -> str:
        return record_version(doctype, record_name(doctype, name))

    def check_planned(
        self,
        doctype: str | None = None,
        values: dict | None = None,
        name: str | None = None,
        remove_rows: dict[str, list[str]] | None = None,
        set_form_filled: list[str] | None = None,
    ) -> None:
        if not doctype:
            return
        # A settings page has no name; any other record's may be one an earlier step makes.
        single = get_meta_for_mcp(doctype).issingle
        check_planned_values(
            doctype, values or {}, doctype if single else name, remove_rows, set_form_filled=set_form_filled
        )

    def undo_preview(
        self,
        doctype: str,
        name: str,
        modified: str,
        values: dict,
        remove_rows: dict | None,
        set_form_filled: list[str] | None = None,
    ) -> dict:
        check_unchanged(doctype, name, modified)
        doc, details, tables = changed_document(doctype, name, values, remove_rows, set_form_filled)
        note = _("This undoes the update: it puts back the values it had before.")
        return make_preview(_("Restore {0}").format(_(doctype)), record_of(doc), details, note, tables)

    def undo(
        self,
        doctype: str,
        name: str,
        modified: str,
        values: dict,
        remove_rows: dict | None,
        set_form_filled: list[str] | None = None,
    ) -> dict:
        check_unchanged(doctype, name, modified)
        doc = changed_document(doctype, name, values, remove_rows, set_form_filled)[0]
        doc.save()
        note_on_timeline(doc, _("undid a change to this"))
        return document_result(doc)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class SubmitDocument(MCPTool):
    """Submit a Draft record, which makes it final."""

    name = "submit_document"
    kind = "irreversible"
    permission_type = "submit"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Timesheet".
            name: The record's ID.
        """
        doc = _lifecycle_document(doctype, name, "submit")
        doc.submit()
        note_on_timeline(doc, _("submitted this"))
        remember_undo(doctype=doc.doctype, name=doc.name, modified=record_version(doc.doctype, doc.name))
        return document_result(doc)

    def preview(self, doctype: str, name: str) -> dict:
        doc = _lifecycle_document(doctype, name, "submit")
        note = _("Submitting makes it final: to change it later, it must be cancelled and amended.")
        return _record_preview(_("Submit {0}").format(_(doctype)), doc, note)

    def version(self, doctype: str, name: str) -> str:
        return record_version(doctype, name)

    def undo_removal(self, doctype: str, name: str, **undo) -> tuple[str, str, str]:
        return doctype, name, "Cancel"

    def undo_preview(self, doctype: str, name: str, modified: str) -> dict:
        doc = _submitted_to_cancel(doctype, name, modified)
        note = _("This undoes submitting it. The record stays, marked Cancelled, and can then be amended.")
        return _record_preview(_("Cancel {0}").format(_(doctype)), doc, note)

    def undo(self, doctype: str, name: str, modified: str) -> dict:
        doc = _submitted_to_cancel(doctype, name, modified)
        doc.cancel()
        note_on_timeline(doc, _("cancelled this, undoing its submit"))
        return document_result(doc)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class CancelDocument(MCPTool):
    """Cancel a submitted record, which stays, marked Cancelled."""

    name = "cancel_document"
    kind = "destructive"
    permission_type = "cancel"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Timesheet".
            name: The record's ID.
        """
        doc = _lifecycle_document(doctype, name, "cancel")
        doc.cancel()
        note_on_timeline(doc, _("cancelled this"))
        remember_undo(doctype=doc.doctype, name=doc.name, modified=record_version(doc.doctype, doc.name))
        return document_result(doc)

    def preview(self, doctype: str, name: str) -> dict:
        doc = _lifecycle_document(doctype, name, "cancel")
        check_not_linked(doc, "Cancel")
        note = _("The record stays, marked Cancelled. Undoing it amends it into a new Draft copy.")
        return _record_preview(_("Cancel {0}").format(_(doctype)), doc, note)

    def version(self, doctype: str, name: str) -> str:
        return record_version(doctype, name)

    def planned_removal(self, doctype: str, name: str) -> tuple[str, str, str]:
        return doctype, name, "Cancel"

    def undo_preview(self, doctype: str, name: str, modified: str) -> dict:
        doc = _cancelled_to_amend(doctype, name, modified)
        note = _("This undoes cancelling it: a new Draft copy is made from it, to be submitted when it's ready.")
        return _record_preview(_("Amend {0}").format(_(doctype)), doc, note)

    def undo(self, doctype: str, name: str, modified: str) -> dict:
        doc = _cancelled_to_amend(doctype, name, modified)
        amended = frappe.copy_doc(doc)
        amended.amended_from = doc.name
        amended.docstatus = 0
        amended.insert()
        note_on_timeline(amended, _("amended this from {0}, undoing its cancel").format(doc.name))
        return document_result(amended)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class DeleteDocument(MCPTool):
    """Delete a Draft record."""

    name = "delete_document"
    kind = "destructive"
    permission_type = "delete"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Task".
            name: The record's ID.
        """
        doc = _draft_document(doctype, name)
        frappe.delete_doc(doc.doctype, doc.name)
        # Frappe keeps a copy of every deleted record, which undoing it restores.
        deleted = frappe.db.get_value(
            "Deleted Document",
            {"deleted_doctype": doc.doctype, "deleted_name": doc.name, "restored": 0},
            "name",
            order_by="creation desc",
        )
        if deleted:
            remember_undo(doctype=doc.doctype, name=doc.name, deleted_document=deleted)
        return _deleted(doc)

    def preview(self, doctype: str, name: str) -> dict:
        doc = _draft_document(doctype, name)
        check_not_linked(doc, "Delete")
        note = _notes(_("A copy is kept in Deleted Documents, which undoing it restores."), removed_note(doc))
        return _record_preview(_("Delete {0}").format(_(doctype)), doc, note)

    def version(self, doctype: str, name: str) -> str:
        return record_version(doctype, name)

    def planned_removal(self, doctype: str, name: str) -> tuple[str, str, str]:
        return doctype, name, "Delete"

    def undo_preview(self, doctype: str, name: str, deleted_document: str) -> dict:
        doc = _deleted_draft(doctype, name, deleted_document)
        note = _("This undoes deleting it: it comes back from Deleted Documents as it was.")
        return _record_preview(_("Restore {0}").format(_(doctype)), doc, note)

    def undo(self, doctype: str, name: str, deleted_document: str) -> dict:
        doc = _deleted_draft(doctype, name, deleted_document)
        original = {field: doc.get(field) for field in ("owner", "creation", "modified", "modified_by")}
        doc.flags.from_restore = True
        # Under its own name and its rows', which are free again: Frappe would name it anew.
        doc.insert(set_name=name, set_child_names=False)
        # As Deleted Documents' own Restore does: it keeps who made the record and when, and is
        # marked restored. Only System Managers may change Deleted Documents, and its Restore is
        # theirs too, so the user's own deletion is restored here, with their create permission.
        frappe.db.set_value(doc.doctype, doc.name, original, update_modified=False)
        doc.add_comment("Edit", _("restored {0} as {1}").format(name, doc.name))
        note_on_timeline(doc, _("restored this, undoing its delete"))
        frappe.db.set_value("Deleted Document", deleted_document, {"restored": 1, "new_name": doc.name})
        return document_result(doc)


@register
class ImportDocuments(MCPTool):
    """Create or update many records of one DocType at once, such as the rows of a spreadsheet the
    user shares, each mapped to the DocType's fields. The rows are saved together, or none is."""

    name = "import_documents"
    kind = "write"
    planner = True
    permission_type = "create"

    def execute(
        self,
        doctype: str,
        rows: list[dict],
        match_on: str | None = None,
        first_row: int = 1,
        set_form_filled: list[str] | None = None,
    ) -> dict:
        """
        Args:
            doctype: The DocType, e.g. "Customer".
            rows: The records, in the file's order, each its fields by fieldname as create_document's
                values, e.g. [{"customer_name": "Acme", "customer_group": "Retail"}]. name only for a
                DocType named by hand.
            match_on: A field whose value tells an existing record, e.g. "email_id", or "name": a row
                whose value one record has updates it, and any other creates one. Left out, every row
                creates one.
            first_row: The file's row number of the first row, so problems name the file's rows, e.g.
                2 below a row of headers.
            set_form_filled: Fields the form fills in itself whose values given are set rather than
                left out, as create_document's.
        """
        checked = import_rows(doctype, rows, match_on, first_row)
        result, undo = run_import(doctype, checked, set_form_filled)
        remember_undo(**undo)
        return result

    def preview(
        self,
        doctype: str,
        rows: list[dict],
        match_on: str | None = None,
        first_row: int = 1,
        set_form_filled: list[str] | None = None,
    ) -> dict:
        checked = check_rows(doctype, import_rows(doctype, rows, match_on, first_row), set_form_filled)
        return import_preview(doctype, checked, set_form_filled)

    def version(
        self, doctype: str, rows: list[dict], match_on: str | None = None, first_row: int = 1, **arguments
    ) -> str:
        """The versions of the records the rows update: a confirmation is refused once one has changed."""
        rows = import_rows(doctype, rows, match_on, first_row)
        return records_version(doctype, [row.name for row in rows if row.updates])

    def permissions_needed(self, **arguments) -> list[tuple[str, str]]:
        """Create, and write too when rows may update records (match_on)."""
        needed = super().permissions_needed(**arguments)
        return needed + [(doctype, "write") for doctype, _ptype in needed if arguments.get("match_on")]

    def undo_preview(self, doctype: str, created: list[dict], updated: list[dict]) -> dict:
        return undo_preview(doctype, created, updated)

    def undo(self, doctype: str, created: list[dict], updated: list[dict]) -> dict:
        return undo_import(doctype, created, updated)

    def undo_version(self, doctype: str, created: list[dict], updated: list[dict]) -> str:
        return records_version(doctype, [record["name"] for record in [*created, *updated]])


def _lifecycle_document(doctype: str, name: str, action: str) -> Document:
    """The record to submit or cancel, once the user may and it is in the state to be."""
    if not get_writable_meta(doctype).is_submittable:
        frappe.throw(_("{0} records are not submitted or cancelled.").format(_(doctype)))
    if get_workflow_name(doctype):
        frappe.throw(
            _(
                "{0} records are submitted and cancelled through their workflow: use get_workflow_actions and "
                "apply_workflow_action."
            ).format(_(doctype))
        )
    doc = writable_document(doctype, name, action)
    if action == "submit" and not doc.docstatus.is_draft():
        frappe.throw(_("Only a Draft can be submitted."))
    if action == "cancel" and not doc.docstatus.is_submitted():
        frappe.throw(_("Only a submitted record can be cancelled."))
    return doc


def check_not_linked(doc: Document, method: str) -> None:
    """Raise, as Frappe does, if a record that links to `doc` stops deleting it or cancelling it
    (`method` "Delete" or "Cancel"). While a plan is checked before approval, a record a step before
    this one deletes doesn't count, nor, for cancelling, one it cancels (see plans.removed_before).
    A cancelled record still stops deleting the record it links to."""
    for link in get_linked_docs(doc, method) + get_dynamic_linked_docs(doc, method):
        removed = removed_before(link["reference_doctype"], link["reference_docname"])
        if removed == "Delete" or (removed == "Cancel" and method == "Cancel"):
            continue
        raise_link_exists_exception(
            doc, link["reference_doctype"], link["reference_docname"], link.get("at_position", "")
        )


def _draft_document(doctype: str, name: str) -> Document:
    if get_writable_meta(doctype).issingle:
        frappe.throw(_("A settings page can't be deleted."))
    doc = writable_document(doctype, name, "delete")
    if not doc.docstatus.is_draft():
        frappe.throw(_("Only a Draft can be deleted through the AI assistant."))
    return doc


def _created_draft(doctype: str, name: str, modified: str) -> Document:
    """The record the AI created, to delete it, once nothing has changed it or links to it since."""
    check_unchanged(doctype, name, modified)
    doc = _draft_document(doctype, name)
    check_not_linked(doc, "Delete")
    return doc


def _submitted_to_cancel(doctype: str, name: str, modified: str) -> Document:
    """The record the AI submitted, to cancel it, once nothing has changed it since."""
    check_unchanged(doctype, name, modified)
    doc = _lifecycle_document(doctype, name, "cancel")
    check_not_linked(doc, "Cancel")
    return doc


def _cancelled_to_amend(doctype: str, name: str, modified: str) -> Document:
    """The record the AI cancelled, to amend it, once nothing has changed or amended it since and
    the user may amend it, which also takes create permission."""
    check_unchanged(doctype, name, modified)
    doc = writable_document(doctype, name, "amend")
    if not frappe.has_permission(doctype, "create"):
        frappe.throw(_("You are not allowed to create {0}.").format(_(doctype)), frappe.PermissionError)
    if amended := frappe.db.get_value(doctype, {"amended_from": name}, "name"):
        frappe.throw(_("{0} {1} was amended already, as {2}.").format(_(doctype), name, amended))
    return doc


def _deleted_draft(doctype: str, name: str, deleted_document: str) -> Document:
    """The Draft the AI deleted, from its copy in Deleted Documents, once it hasn't been restored
    since, its name is free and the user may create it."""
    get_writable_meta(doctype)
    # The copy this user's own deletion left: Deleted Documents are otherwise System Managers' only.
    data, restored = frappe.db.get_value("Deleted Document", deleted_document, ["data", "restored"]) or (None, 1)
    if restored:
        frappe.throw(_("{0} {1} was restored already, so nothing was undone.").format(_(doctype), name))
    if frappe.db.exists(doctype, name):
        frappe.throw(_("There is a {0} {1} again, so the deleted one can't be restored.").format(_(doctype), name))
    doc = frappe.get_doc(json.loads(data))
    if not (frappe.has_permission(doctype, "create") and frappe.has_permission(doctype, "read", doc=doc)):
        frappe.throw(_("You are not allowed to restore {0} {1}.").format(_(doctype), name), frappe.PermissionError)
    return doc


def _deleted(doc: Document) -> dict:
    """What a tool that deleted a record returns."""
    return {"doctype": doc.doctype, "name": doc.name, "deleted": True, "list_url": get_url_to_list(doc.doctype)}


def _record_preview(action: str, doc: Document, note: str) -> dict:
    """The preview of an action on a whole record: what sums it up, and its child tables."""
    return make_preview(action, record_of(doc), record_details(doc), note, record_tables(doc))


def document_result(doc: Document) -> dict:
    """What a tool that changed a record returns: the record, its link, and for one that can be
    submitted, whether it is a Draft, Submitted or Cancelled."""
    url = get_url_to_form(doc.doctype, None if doc.meta.issingle else doc.name)
    result = {"doctype": doc.doctype, "name": doc.name, "form_url": url}
    if doc.meta.is_submittable:
        result["docstatus"] = {0: "Draft", 1: "Submitted", 2: "Cancelled"}[int(doc.docstatus)]
    return result


def _notes(*notes: str | None) -> str | None:
    """A preview's notes, as one."""
    return " ".join(note for note in notes if note) or None


def _describe_field(df) -> dict:
    field = {"fieldname": df.fieldname, "label": df.label, "fieldtype": df.fieldtype}
    if df.options:
        field["options"] = df.options
    if df.reqd:
        field["required"] = True
    # Filled in by the form rather than the user.
    if df.fetch_from and not df.fetch_if_empty:
        field["fetched_from"] = df.fetch_from
    if df.read_only:
        field["read_only"] = True
    if df.hidden:
        field["hidden"] = True
    # What the form fills in when the field is left out, such as a Series.
    if df.default not in (None, ""):
        field["default"] = df.default
    return field


def _drop_hidden(doctype: str, data: dict) -> None:
    """Take the Hidden Fields of `doctype` in Crema Settings out of a record's or a row's data."""
    for fieldname in hidden_fields(doctype):
        data.pop(fieldname, None)
