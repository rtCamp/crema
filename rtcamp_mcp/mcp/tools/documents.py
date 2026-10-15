"""
Document tools: the DocTypes the user can read, what fields they have, and the records in them,
and the tools that create, update, submit, cancel and delete those records.

Every tool runs as the authenticated user, so results are limited to what their roles, user
permissions, shared documents and field permission levels allow. Each is an MCPTool class
(see rtcamp_mcp/mcp/tool.py), run as `rtcamp_mcp.mcp.access` describes. The tools that change
records do it through Frappe, as the desk does, once the user has confirmed their preview, and
never on the DocTypes and fields rtcamp_mcp/mcp/changes.py keeps from the AI.
"""

import json

import frappe
from frappe import _
from frappe.model import table_fields
from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, check_if_doc_is_linked
from frappe.model.document import Document
from frappe.model.workflow import get_workflow_name
from frappe.query_builder.functions import Count
from frappe.utils import get_url_to_form, get_url_to_list

from rtcamp_mcp.mcp.changes import (
    changed_document,
    get_writable_meta,
    new_document,
    record_version,
    update_undone,
    values_preview,
    writable_document,
)
from rtcamp_mcp.mcp.preview import make_preview, record_details, record_of, record_tables
from rtcamp_mcp.mcp.query import (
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
from rtcamp_mcp.mcp.settings import hidden_doctypes, hidden_fields
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.mcp.undo import check_unchanged, remember_undo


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
            module: Only DocTypes in this module, e.g. "HR" or "Projects".
            limit: Maximum number of DocTypes to return (capped at the site's max_page_length, 500 by default).
            offset: Number of DocTypes to skip, for paging.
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
    """Describe a DocType's fields, limited to the fields the current user can read.

    Call this before list_documents to learn valid fieldnames for fields, filters and order_by.
    Fields marked `fetched_from`, `read_only` or `hidden` are filled in by the form itself.
    """

    name = "describe_doctype"
    title = "Describe DocType"

    def execute(self, doctype: str) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Employee" or "Project".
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
            fields: Fieldnames to return, or ["*"] for every readable field. Defaults to name and title.
            filters: Either {"fieldname": value} / {"fieldname": [operator, value]}, or a list of
                [fieldname, operator, value]. Operators: =, !=, >, <, >=, <=, like, not like, in,
                not in, between, is ("set" / "not set").
            order_by: e.g. "modified desc" or "status asc, modified desc".
            limit: Maximum number of records to return. Defaults to the site's default_page_length (50)
                and is capped at its max_page_length (500).
            offset: Number of records to skip, for paging.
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
            filters: Same format as the filters of list_documents.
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
            limit: Maximum number of records to return. Defaults to the site's default_page_length (50)
                and is capped at its max_page_length (500).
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
    """Get one record with its child tables, limited to the fields the current user can read.

    The result's data holds the record's fields. Its form_url is the record's link in the ERP: give
    it when you point the user to the record, for example to change, submit or cancel it
    themselves. It is kept apart from the fields, so a field that happens to be called form_url
    stays in data and never stands in for the link.
    """

    name = "get_document"
    title = "Get document"

    def execute(self, doctype: str, name: str | None = None) -> dict:
        """
        Args:
            doctype: DocType name, e.g. "Project".
            name: The record's name (ID). Leave empty for a Single DocType such as "System Settings".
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
    """Create a record, with its child table rows. A record that can be submitted is saved as a
    Draft: submit it with submit_document only when the user asks.

    Call describe_doctype first. Give only fields the user can fill in, not those marked read_only,
    fetched_from or hidden, and a value for every required one. A Link field takes the linked
    record's name (ID); a child table takes a list of rows, each an object of its fields.
    """

    name = "create_document"
    kind = "write"

    def execute(self, doctype: str, values: dict) -> dict:
        """
        Args:
            doctype: The DocType, e.g. "Task".
            values: The record's fields by fieldname, e.g. {"subject": "Fix the build", "priority": "High"}.
        """
        doc = new_document(doctype, values)
        doc.insert()
        remember_undo(doctype=doc.doctype, name=doc.name, modified=record_version(doc.doctype, doc.name))
        return _result(doc)

    def preview(self, doctype: str, values: dict) -> dict:
        doc = new_document(doctype, values)
        details, tables = values_preview(doc.meta, values)
        note = _("It is saved as a Draft, to be submitted later.") if doc.meta.is_submittable else None
        return make_preview(_("Create {0}").format(_(doctype)), None, details, note, tables)

    def undo_preview(self, doctype: str, name: str, modified: str) -> dict:
        doc = _created_draft(doctype, name, modified)
        return _record_preview(_("Delete {0}").format(_(doctype)), doc, _("This undoes creating it."))

    def undo(self, doctype: str, name: str, modified: str) -> dict:
        doc = _created_draft(doctype, name, modified)
        frappe.delete_doc(doc.doctype, doc.name)
        return _deleted(doc)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class UpdateDocument(MCPTool):
    """Change fields of a record, and rows of its child tables.

    Give only the fields to change, not those describe_doctype marks read_only, fetched_from or
    hidden. A child table takes a list of rows: a row with its name (from get_document) changes
    only the fields given, and a row without one is added. A submitted record can only change the
    fields allowed after submission, and a cancelled one can't change.
    """

    name = "update_document"
    kind = "write"

    def execute(self, doctype: str, name: str, values: dict, remove_rows: dict[str, list[str]] | None = None) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Task".
            name: The record's name (ID).
            values: The fields to change by fieldname, e.g. {"status": "Completed"}.
            remove_rows: Child table rows to delete, by table fieldname: the rows' names, e.g. {"items": ["a1b2c3"]}.
        """
        before = frappe.get_doc(doctype, name)
        doc = changed_document(doctype, name, values, remove_rows)[0]
        doc.save()
        remember_undo(
            doctype=doc.doctype,
            name=doc.name,
            modified=record_version(doc.doctype, doc.name),
            **update_undone(before, doc, values, remove_rows),
        )
        return _result(doc)

    def preview(self, doctype: str, name: str, values: dict, remove_rows: dict[str, list[str]] | None = None) -> dict:
        doc, details, tables = changed_document(doctype, name, values, remove_rows)
        return make_preview(_("Update {0}").format(_(doctype)), record_of(doc), details, None, tables)

    def version(self, doctype: str, name: str, **arguments) -> str:
        return record_version(doctype, name)

    def undo_preview(self, doctype: str, name: str, modified: str, values: dict, remove_rows: dict | None) -> dict:
        check_unchanged(doctype, name, modified)
        doc, details, tables = changed_document(doctype, name, values, remove_rows)
        note = _("This undoes the update: it puts back the values it had before.")
        return make_preview(_("Restore {0}").format(_(doctype)), record_of(doc), details, note, tables)

    def undo(self, doctype: str, name: str, modified: str, values: dict, remove_rows: dict | None) -> dict:
        check_unchanged(doctype, name, modified)
        doc = changed_document(doctype, name, values, remove_rows)[0]
        doc.save()
        return _result(doc)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class SubmitDocument(MCPTool):
    """Submit a Draft record, which makes it final: to change it later, it must be cancelled and
    amended. Records with a workflow are submitted through the workflow, in the ERP."""

    name = "submit_document"
    kind = "irreversible"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Timesheet".
            name: The record's name (ID).
        """
        doc = _lifecycle_document(doctype, name, "submit")
        doc.submit()
        remember_undo(doctype=doc.doctype, name=doc.name, modified=record_version(doc.doctype, doc.name))
        return _result(doc)

    def preview(self, doctype: str, name: str) -> dict:
        doc = _lifecycle_document(doctype, name, "submit")
        note = _("Submitting makes it final: to change it later, it must be cancelled and amended.")
        return _record_preview(_("Submit {0}").format(_(doctype)), doc, note)

    def version(self, doctype: str, name: str) -> str:
        return record_version(doctype, name)

    def undo_preview(self, doctype: str, name: str, modified: str) -> dict:
        doc = _submitted_to_cancel(doctype, name, modified)
        note = _("This undoes submitting it. The record stays, marked Cancelled, and can then be amended.")
        return _record_preview(_("Cancel {0}").format(_(doctype)), doc, note)

    def undo(self, doctype: str, name: str, modified: str) -> dict:
        doc = _submitted_to_cancel(doctype, name, modified)
        doc.cancel()
        return _result(doc)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class CancelDocument(MCPTool):
    """Cancel a submitted record. It stays, marked Cancelled, and can then be amended. It can't be
    cancelled while submitted records link to it. Records with a workflow are cancelled through the
    workflow, in the ERP."""

    name = "cancel_document"
    kind = "destructive"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Timesheet".
            name: The record's name (ID).
        """
        doc = _lifecycle_document(doctype, name, "cancel")
        doc.cancel()
        remember_undo(doctype=doc.doctype, name=doc.name, modified=record_version(doc.doctype, doc.name))
        return _result(doc)

    def preview(self, doctype: str, name: str) -> dict:
        doc = _lifecycle_document(doctype, name, "cancel")
        doc.check_no_back_links_exist()
        note = _("The record stays, marked Cancelled. Undoing it amends it into a new Draft copy.")
        return _record_preview(_("Cancel {0}").format(_(doctype)), doc, note)

    def version(self, doctype: str, name: str) -> str:
        return record_version(doctype, name)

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
        return _result(amended)

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return record_version(doctype, name)


@register
class DeleteDocument(MCPTool):
    """Delete a Draft record. A submitted record is cancelled instead, and a record other records
    link to can't be deleted."""

    name = "delete_document"
    kind = "destructive"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Task".
            name: The record's name (ID).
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
        check_if_doc_is_linked(doc)
        check_if_doc_is_dynamically_linked(doc)
        note = _("A copy is kept in Deleted Documents, which undoing it restores.")
        return _record_preview(_("Delete {0}").format(_(doctype)), doc, note)

    def version(self, doctype: str, name: str) -> str:
        return record_version(doctype, name)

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
        frappe.db.set_value("Deleted Document", deleted_document, {"restored": 1, "new_name": doc.name})
        return _result(doc)


def _lifecycle_document(doctype: str, name: str, action: str) -> Document:
    """The record to submit or cancel, once the user may and it is in the state to be."""
    if not get_writable_meta(doctype).is_submittable:
        frappe.throw(_("{0} records are not submitted or cancelled.").format(_(doctype)))
    if get_workflow_name(doctype):
        frappe.throw(
            _("{0} records are submitted and cancelled through their workflow, in the ERP.").format(_(doctype))
        )
    doc = writable_document(doctype, name, action)
    if action == "submit" and not doc.docstatus.is_draft():
        frappe.throw(_("Only a Draft can be submitted."))
    if action == "cancel" and not doc.docstatus.is_submitted():
        frappe.throw(_("Only a submitted record can be cancelled."))
    return doc


def _draft_document(doctype: str, name: str) -> Document:
    doc = writable_document(doctype, name, "delete")
    if not doc.docstatus.is_draft():
        frappe.throw(_("Only a Draft can be deleted through the AI assistant."))
    return doc


def _created_draft(doctype: str, name: str, modified: str) -> Document:
    """The record the AI created, to delete it, once nothing has changed it or links to it since."""
    check_unchanged(doctype, name, modified)
    doc = _draft_document(doctype, name)
    check_if_doc_is_linked(doc)
    check_if_doc_is_dynamically_linked(doc)
    return doc


def _submitted_to_cancel(doctype: str, name: str, modified: str) -> Document:
    """The record the AI submitted, to cancel it, once nothing has changed it since."""
    check_unchanged(doctype, name, modified)
    doc = _lifecycle_document(doctype, name, "cancel")
    doc.check_no_back_links_exist()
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


def _result(doc: Document) -> dict:
    """What a tool that changed a record returns: the record, its link, and for one that can be
    submitted, whether it is a Draft, Submitted or Cancelled."""
    result = {"doctype": doc.doctype, "name": doc.name, "form_url": get_url_to_form(doc.doctype, doc.name)}
    if doc.meta.is_submittable:
        result["docstatus"] = {0: "Draft", 1: "Submitted", 2: "Cancelled"}[int(doc.docstatus)]
    return result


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
    return field


def _drop_hidden(doctype: str, data: dict) -> None:
    """Take the Hidden Fields of `doctype` in MCP Settings out of a record's or a row's data."""
    for fieldname in hidden_fields(doctype):
        data.pop(fieldname, None)
