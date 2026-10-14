"""
Document tools: the DocTypes the user can read, what fields they have, and the records in them.

Every tool runs as the authenticated user, so results are limited to what their roles, user
permissions, shared documents and field permission levels allow. Each is an MCPTool class
(see rtcamp_mcp/mcp/tool.py), run as `rtcamp_mcp.mcp.access` describes.
"""

import frappe
from frappe import _
from frappe.model import table_fields
from frappe.query_builder.functions import Count
from frappe.utils import get_url_to_form

from rtcamp_mcp.mcp.query import (
    get_listable_meta,
    get_meta_for_mcp,
    get_readable_doc,
    get_readable_fieldnames,
    parse_fields,
    parse_filters,
    parse_order_by,
    parse_page,
)
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.utils.contants import (
    BLOCKED_DOCTYPES,
    BLOCKED_FIELDS,
)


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
        readable = [dt for dt in frappe.get_user().get_can_read() if dt not in BLOCKED_DOCTYPES]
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
        can_read_tables = not frappe.only_has_select_perm(doctype)
        permlevels = meta.get_permlevel_access("read")

        fields = []
        for df in meta.fields:
            if df.fieldtype in table_fields:
                if can_read_tables and df.permlevel in permlevels:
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
        for fieldname in BLOCKED_FIELDS.get(doctype, ()):
            data.pop(fieldname, None)
        return {
            "doctype": doc.doctype,
            "name": doc.name,
            "form_url": get_url_to_form(doc.doctype, None if doc.meta.issingle else doc.name),
            "data": data,
        }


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
