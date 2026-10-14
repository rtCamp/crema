"""
Read-only MCP tools.

Every tool runs as the authenticated user, so results are limited to what their roles, user
permissions, shared documents and field permission levels allow. Each is an MCPTool class
(see tool.py), run as `rtcamp_mcp.mcp.access` describes.
"""

from typing import ClassVar

import frappe
from frappe import _
from frappe.model import table_fields
from frappe.query_builder.functions import Count
from frappe.utils import get_url_to_form

from rtcamp_mcp.mcp.access import can_write
from rtcamp_mcp.mcp.prefill import fields_to_ask_for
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
from rtcamp_mcp.mcp.reports import (
    execute_report,
    get_permitted_report,
    get_report_filters,
    get_report_runs,
    get_runnable_reports,
    read_stored_run,
    resolve_report_call,
    shape_report_result,
    start_stored_run,
)
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.utils.contants import (
    BLOCKED_DOCTYPES,
    BLOCKED_FIELDS,
    PREFILL_BLOCKED_DOCTYPES,
)


@register
class GetCurrentUser(MCPTool):
    """Return the authenticated user and their roles, which decide what the other tools return."""

    name = "get_current_user"
    title = "Get current user"

    def execute(self) -> dict:
        user = frappe.session.user
        return {
            "user": user,
            "full_name": frappe.utils.get_fullname(user),
            "user_type": frappe.get_cached_value("User", user, "user_type"),
            "roles": sorted(frappe.get_roles(user)),
        }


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

    Call this before list_documents to learn valid fieldnames for fields, filters and order_by,
    and before prefill_form to learn which fields to fill in. Fields marked `fetched_from`,
    `read_only` or `hidden` are filled in by the form itself.

    can_create says whether the user may prepare a new record with prefill_form. If so,
    ask_user_for lists the fields of a new record that only the user can fill in: ask them for the
    ones they haven't given before calling prefill_form (see its description for the entries).
    When the request takes several records, describe and ask about each when you get to it, not
    all up front.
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

        may_create = frappe.has_permission(doctype, "create")
        # New records are only ever prepared with prefill_form, which needs the MCP Write User role too.
        can_create = bool(
            may_create
            and not meta.issingle
            and not meta.istable
            and meta.name not in PREFILL_BLOCKED_DOCTYPES
            and can_write()
        )
        description = {
            "doctype": meta.name,
            "module": meta.module,
            "description": meta.description,
            "is_single": bool(meta.issingle),
            "is_submittable": bool(meta.is_submittable),
            "can_create": can_create,
            "title_field": meta.title_field,
            "search_fields": [f for f in meta.get_search_fields() if f in readable],
            "standard_fields": [f for f in meta.default_fields if f in readable],
            "fields": fields,
        }
        if can_create:
            description["ask_user_for"] = fields_to_ask_for(meta)
        return description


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
    stays in data and never stands in for the link. can_change says whether the user may prepare
    changes to it with prefill_form.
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
        may_write = frappe.has_permission(doc.doctype, "write", doc=doc)
        # Changes are only ever prepared with prefill_form, which needs the MCP Write User role too.
        can_change = bool(
            may_write and doc.docstatus != 2 and doc.doctype not in PREFILL_BLOCKED_DOCTYPES and can_write()
        )
        return {
            "doctype": doc.doctype,
            "name": doc.name,
            "form_url": get_url_to_form(doc.doctype, None if doc.meta.issingle else doc.name),
            "can_change": can_change,
            "data": data,
        }


@register
class ListReports(MCPTool):
    """List the saved ERP reports (analytics, summaries, registers) the current user can run.

    Prefer a report over list_documents for totals, trends and cross-DocType analysis: reports
    carry the business logic their owners built into them.
    """

    name = "list_reports"
    title = "List reports"

    def execute(
        self,
        search: str | None = None,
        module: str | None = None,
        doctype: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """
        Args:
            search: Only reports whose name contains this text, e.g. "Billability" or "Ledger".
            module: Only reports in this module, e.g. "Accounts", "HR" or "Resource Management".
            doctype: Only reports built on this DocType, e.g. "Timesheet".
            limit: Maximum number of reports to return (capped at the site's max_page_length, 500 by default).
            offset: Number of reports to skip, for paging.
        """
        limit, offset = parse_page(limit, offset)
        reports = [
            r
            for r in get_runnable_reports()
            if (not search or search.lower() in r.name.lower())
            and (not module or r.module == module)
            and (not doctype or r.ref_doctype == doctype)
        ]
        page = [
            {
                "report": r.name,
                "report_type": r.report_type,
                "module": r.module,
                "doctype": r.ref_doctype,
                "prepared_in_background": bool(r.prepared_report),
            }
            for r in reports[offset : offset + limit]
        ]
        return {"reports": page, "has_more": offset + limit < len(reports)}


@register
class DescribeReport(MCPTool):
    """Describe a report's filters, so run_report can be called with the right values."""

    name = "describe_report"
    title = "Describe report"

    def execute(self, report: str) -> dict:
        """
        Args:
            report: Report name as returned by list_reports, e.g. "Employee Billability".
        """
        report_doc = get_permitted_report(report)
        filters, may_be_incomplete = get_report_filters(report)

        description = {
            "report": report,
            "report_type": report_doc.report_type,
            "module": report_doc.module,
            "doctype": report_doc.ref_doctype,
            "prepared_in_background": bool(report_doc.prepared_report),
            "adds_total_row": bool(report_doc.add_total_row),
            "filters": filters,
        }
        if may_be_incomplete:
            description["note"] = _(
                "Some filters are defined in shared code and are not listed. If run_report says a "
                "filter is required, pass it."
            )
        if report_doc.get("custom_filters"):
            description["saved_filters"] = report_doc.custom_filters
        return description


@register
class RunReport(MCPTool):
    """Run a saved report as the current user and return its rows, totals, summary and chart.

    Call describe_report first to learn the filters. Filters left out get the same defaults the
    ERP would use; required ones without a default must be passed. Dates are "YYYY-MM-DD", check
    filters are 0 or 1, and multi-select filters take a list. The result echoes the filters used.

    Some reports take long, so the ERP prepares them in the background. For those, the result
    comes from the user's latest stored run with the same filters (see stored_run and prepared_at
    in the result). When there is none, a background run is started automatically and no rows
    are returned: status "queued" (just started), "preparing" (already on its way), "failed" or
    "busy" comes with a message. Tell the user to wait a few minutes, then call run_report again
    with the same filters.
    """

    name = "run_report"
    title = "Run report"
    # It can start a background run of a report, though its own database access is read-only.
    annotations: ClassVar[dict[str, bool]] = {"readOnlyHint": False}

    def execute(
        self,
        report: str,
        filters: dict | None = None,
        columns: list[str] | None = None,
        limit: int | None = None,
        offset: int = 0,
        run_now: bool = False,
        refresh: bool = False,
        stored_run: str | None = None,
    ) -> dict:
        """
        Args:
            report: Report name as returned by list_reports.
            filters: Filter values keyed by filter fieldname, e.g. {"from_date": "2026-09-01"}.
            columns: Only return these column fieldnames, to keep wide reports small.
            limit: Maximum number of rows to return. Defaults to, and is capped at, the site's
                max_report_rows (1000).
            offset: Number of rows to skip, for paging through a large result.
            run_now: For a report prepared in the background, run it now, during this call, instead.
                Only for ones that finish quickly: the call is stopped after about two minutes.
            refresh: For a report prepared in the background, start a new background run even if a
                stored one exists, e.g. when it is out of date or the last run failed.
            stored_run: Read this stored run of a background report (an id from list_report_runs),
                with the filters it was run with. Only the user's own runs can be read. Do not pass
                filters with it.
        """
        limit, offset = parse_page(limit, offset, reports=True)

        if stored_run:
            applied_filters, data = read_stored_run(report, filters, stored_run)
        else:
            call = resolve_report_call(report, filters)
            if call.runs_in_background and refresh and not run_now:
                return {"report": report, "filters": call.applied, **start_stored_run(call, refresh=True)}
            data = execute_report(call, run_now=run_now)
            if data.get("prepared_report") and not data.get("doc"):
                return {"report": report, "filters": call.applied, **start_stored_run(call)}
            applied_filters = call.applied

        result = {"report": report, "filters": applied_filters, **shape_report_result(data, columns, limit, offset)}
        if data.get("prepared_report"):
            result["stored_run"] = data["doc"].name
            result["prepared_at"] = data["doc"].modified
        return result


@register
class ListReportRuns(MCPTool):
    """List the user's own stored runs of a report prepared in the background, newest first.

    Each run shows the filters it was run with. Pass a run's id as stored_run to run_report to
    read exactly that result, e.g. one the user generated in the ERP. Runs started by other people
    are not listed: their output reflects those people's permissions.
    """

    name = "list_report_runs"
    title = "List stored report runs"

    def execute(self, report: str, limit: int = 20) -> dict:
        """
        Args:
            report: Report name as returned by list_reports.
            limit: Maximum number of runs to return (capped at the site's max_page_length, 500 by default).
        """
        limit, _offset = parse_page(limit, 0)
        report_doc = get_permitted_report(report)
        if not report_doc.prepared_report:
            return {"report": report, "runs": [], "message": _("This report runs live, so it has no stored runs.")}
        return {"report": report, "runs": get_report_runs(report, limit)}


def _describe_field(df) -> dict:
    field = {"fieldname": df.fieldname, "label": df.label, "fieldtype": df.fieldtype}
    if df.options:
        field["options"] = df.options
    if df.reqd:
        field["required"] = True
    # Filled in by the form rather than the user; prefill_form refuses values for them.
    if df.fetch_from and not df.fetch_if_empty:
        field["fetched_from"] = df.fetch_from
    if df.read_only:
        field["read_only"] = True
    if df.hidden:
        field["hidden"] = True
    return field
