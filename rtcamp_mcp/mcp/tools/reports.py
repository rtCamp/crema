"""
Report tools: find the saved ERP reports the user can run, see their filters, and run them, live
or in the background (see rtcamp_mcp/mcp/reports.py).
"""

from typing import ClassVar

from frappe import _

from rtcamp_mcp.mcp.query import parse_page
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
