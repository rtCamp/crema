"""
Analytics tools: ad-hoc aggregation, the user's defaults, and the ERP's existing KPIs
(dashboards, number cards and dashboard charts).

KPIs are computed fresh as the calling user. The desk caches chart results per chart for all
users, which would hand one user numbers computed with another user's permissions.
"""

import copy
import inspect
import re

import frappe
from frappe import _
from frappe.desk.desk_views import DeskViews
from frappe.desk.doctype.dashboard.dashboard import get_permitted_cards, get_permitted_charts
from frappe.desk.doctype.dashboard_chart import dashboard_chart
from frappe.desk.doctype.number_card.number_card import get_percentage_difference
from frappe.desk.doctype.number_card.number_card import get_result as get_number_card_result
from frappe.utils import flt

from rtcamp_mcp.mcp import mcp
from rtcamp_mcp.mcp.access import read_only_tool
from rtcamp_mcp.mcp.defaults import UNRESOLVED, resolve_js_default
from rtcamp_mcp.mcp.defaults import get_user_defaults as build_user_defaults
from rtcamp_mcp.mcp.query import (
    FIELDNAME,
    check_readable_field,
    get_listable_meta,
    get_readable_fieldnames,
    parse_filters,
    parse_page,
)
from rtcamp_mcp.mcp.reports import execute_report, split_report_rows

METRIC_FUNCTIONS = {"sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX"}
NUMERIC_FIELDTYPES = frozenset({"Int", "Float", "Currency", "Percent", "Duration", "Rating"})
DATE_FIELDTYPES = frozenset({"Date", "Datetime"})
INTERVALS = {"year": ("YEAR",), "quarter": ("YEAR", "QUARTER"), "month": ("YEAR", "MONTH")}
MAX_GROUP_BY = 3
STATS_PERIODS = {"Daily": "1 day ago", "Weekly": "1 week ago", "Monthly": "1 month ago", "Yearly": "1 year ago"}
REPORT_FUNCTIONS = {
    "Sum": sum,
    "Average": lambda values: sum(values) / len(values) if values else 0,
    "Minimum": lambda values: min(values, default=0),
    "Maximum": lambda values: max(values, default=0),
    "Count": len,
}


@read_only_tool(mcp, title="Get my defaults")
def get_user_defaults() -> dict:
    """Return the current user's defaults: today, company, currency, fiscal year, employee.

    Use these to fill report filters such as company or dates the way the ERP would.
    """
    return build_user_defaults()


@read_only_tool(mcp, title="Aggregate documents")
def aggregate_documents(
    doctype: str,
    metrics: list[str] | None = None,
    group_by: list[str] | None = None,
    filters: list | dict | None = None,
    date_field: str | None = None,
    interval: str | None = None,
    order_by: str | None = None,
    limit: int = 50,
) -> dict:
    """Count, sum, average, min or max records of a DocType, grouped by fields and/or time.

    Use this for totals and trends that no saved report covers, e.g. hours by project per month
    or open tasks by status. Only records and fields the user can read are included.

    Args:
        doctype: DocType name, e.g. "Task" or "Timesheet".
        metrics: What to compute per group: "count", or "sum:<field>", "avg:<field>",
            "min:<field>", "max:<field>". Defaults to ["count"]. Results use the names count,
            sum_<field>, avg_<field>, and so on.
        group_by: Fieldnames to group by, e.g. ["status"] or ["project", "status"] (at most 3).
        filters: Same format as list_documents, e.g. {"status": ["!=", "Cancelled"]}.
        date_field: A Date or Datetime field to group by time, e.g. "posting_date" or "creation".
        interval: Time bucket for date_field: "year", "quarter" or "month".
        order_by: A group field or result name with asc/desc, e.g. "count desc" or
            "sum_total_hours desc". Defaults to time order, else the first metric, largest first.
        limit: Maximum number of groups to return (capped at the site's max_page_length, 500 by default).
    """
    meta = get_listable_meta(doctype)
    limit, _offset = parse_page(limit, 0)
    readable = get_readable_fieldnames(meta)

    group_by = list(dict.fromkeys(group_by or []))
    if len(group_by) > MAX_GROUP_BY:
        frappe.throw(_("Group by at most {0} fields").format(MAX_GROUP_BY))
    for fieldname in group_by:
        check_readable_field(meta, fieldname, readable)

    metric_fields, metric_names = _parse_metrics(meta, metrics or ["count"], readable)
    time_fields, time_names = _parse_interval(meta, date_field, interval, readable)

    group_names = [*group_by, *time_names]
    order = _parse_aggregate_order(order_by, group_names, metric_names, time_names)

    rows = frappe.get_list(
        doctype,
        fields=[*group_by, *time_fields, *metric_fields],
        filters=parse_filters(meta, filters),
        group_by=", ".join(group_names) or None,
        order_by=order,
        limit=limit + 1,
    )
    for row in rows:
        if time_names:
            row["period"] = _period_label(row, interval)
    return {
        "doctype": doctype,
        "group_by": group_by,
        "interval": interval,
        "metrics": metric_names,
        "groups": rows[:limit],
        "has_more": len(rows) > limit,
    }


@read_only_tool(mcp, title="List dashboards")
def list_dashboards() -> dict:
    """List the ERP dashboards the user can see, with their number cards and charts.

    Use get_number_card and get_dashboard_chart to read a card's value or a chart's data.
    """
    dashboards = []
    for dashboard in DeskViews.get_allowed_dashboards():
        name = dashboard["name"]
        dashboards.append(
            {
                "dashboard": name,
                "number_cards": [card.card for card in get_permitted_cards(name)],
                "charts": [chart.chart for chart in get_permitted_charts(name)],
            }
        )
    return {"dashboards": dashboards}


@read_only_tool(mcp, title="Get number card")
def get_number_card(card: str) -> dict:
    """Return the current value of a KPI number card, as the user would see it on a dashboard.

    Args:
        card: Number card name, as listed by list_dashboards, e.g. "Total Employees".
    """
    doc = _get_permitted_kpi("Number Card", card)
    filters, unresolved = _kpi_filters(doc)
    result = {"card": card, "label": doc.label, "type": doc.type or "Document Type", "filters": filters}

    if doc.type == "Report":
        # Like the desk, report cards always run the report live.
        applied, data = execute_report(doc.report_name, filters or None, run_now=True)
        _columns, rows, _total = split_report_rows(data)
        values = [flt(row.get(doc.report_field)) for row in rows]
        result |= {"filters": applied, "report": doc.report_name}
        result["value"] = REPORT_FUNCTIONS[doc.report_function or "Sum"](values)
    elif doc.type == "Custom":
        result["value"] = _call_whitelisted(doc.method, filters=filters)
    else:
        result["value"] = get_number_card_result(doc.as_dict(), filters)
        if doc.show_percentage_stats:
            # Frappe appends a date condition to the filters it is given, so pass a copy.
            result["change_percent"] = get_percentage_difference(doc.as_dict(), copy.deepcopy(filters), result["value"])
            result["compared_with"] = STATS_PERIODS.get(doc.stats_time_interval, doc.stats_time_interval)

    if unresolved:
        result["unresolved_dynamic_filters"] = unresolved
    return result


@read_only_tool(mcp, title="Get dashboard chart")
def get_dashboard_chart(
    chart: str,
    timespan: str | None = None,
    time_interval: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict:
    """Return the data behind a dashboard chart: its labels and one or more series of values.

    Args:
        chart: Dashboard chart name, as listed by list_dashboards, e.g. "Department Wise Openings".
        timespan: Override the chart's period: "Last Year", "Last Quarter", "Last Month",
            "Last Week" or "Select Date Range" (then pass from_date and to_date).
        time_interval: Override the grouping: "Yearly", "Quarterly", "Monthly", "Weekly", "Daily".
        from_date: Start date "YYYY-MM-DD", with timespan "Select Date Range".
        to_date: End date "YYYY-MM-DD", with timespan "Select Date Range".
    """
    doc = _get_permitted_kpi("Dashboard Chart", chart)
    if doc.type == "Heatmap":
        # The desk builds heatmaps with a query that skips permissions.
        frappe.throw(_("Heatmap charts are not available over MCP"))

    filters, unresolved = _kpi_filters(doc)
    result = {"chart": chart, "label": doc.chart_name, "chart_type": doc.chart_type, "style": doc.type}

    if doc.chart_type == "Report":
        # The desk always runs report charts live.
        applied, data = execute_report(doc.report_name, filters or None, run_now=True)
        result |= {"report": doc.report_name, "filters": applied, **_report_chart_data(doc, data)}
    elif doc.chart_type == "Custom":
        data = _call_whitelisted(
            _chart_source_method(doc.source),
            unwrap=True,
            chart_name=chart,
            filters=filters,
            from_date=from_date,
            to_date=to_date,
            time_interval=time_interval,
            timespan=timespan,
        )
        result |= {"filters": filters, **_chart_series(data)}
    else:
        # Called without its per-chart cache, so the data is computed with this user's permissions.
        data = inspect.unwrap(dashboard_chart.get)(
            chart_name=chart,
            filters=filters,
            from_date=from_date,
            to_date=to_date,
            timespan=timespan,
            time_interval=time_interval,
        )
        result |= {"filters": filters, **_chart_series(data)}

    if unresolved:
        result["unresolved_dynamic_filters"] = unresolved
    return result


def _parse_metrics(meta, metrics: list[str], readable: list[str]) -> tuple[list, list[str]]:
    fields, names = [], []
    for metric in dict.fromkeys(metrics):
        if metric == "count":
            fields.append({"COUNT": "*", "as": "count"})
            names.append("count")
            continue

        function, _sep, fieldname = metric.partition(":")
        if function not in METRIC_FUNCTIONS or not fieldname:
            frappe.throw(
                _("Unknown metric {0}. Use count, sum:<field>, avg:<field>, min:<field> or max:<field>").format(metric)
            )
        check_readable_field(meta, fieldname, readable)

        fieldtype = _fieldtype(meta, fieldname)
        allowed = NUMERIC_FIELDTYPES | (DATE_FIELDTYPES if function in ("min", "max") else frozenset())
        if fieldtype not in allowed:
            frappe.throw(_("{0} needs a numeric field; {1} is {2}").format(function, fieldname, fieldtype))

        name = f"{function}_{fieldname}"
        fields.append({METRIC_FUNCTIONS[function]: fieldname, "as": name})
        names.append(name)
    return fields, names


def _parse_interval(meta, date_field: str | None, interval: str | None, readable: list[str]):
    if not date_field and not interval:
        return [], []
    if not (date_field and interval):
        frappe.throw(_("Pass date_field and interval together"))
    if interval not in INTERVALS:
        frappe.throw(_("interval must be one of: {0}").format(", ".join(INTERVALS)))
    check_readable_field(meta, date_field, readable)
    if _fieldtype(meta, date_field) not in DATE_FIELDTYPES:
        frappe.throw(_("{0} is not a Date or Datetime field").format(date_field))

    names = [part.lower() for part in INTERVALS[interval]]
    return [{part: date_field, "as": part.lower()} for part in INTERVALS[interval]], names


def _parse_aggregate_order(order_by: str | None, group_names, metric_names, time_names) -> str | None:
    allowed = {*group_names, *metric_names}
    if not order_by:
        if time_names:
            return ", ".join(f"{name} asc" for name in time_names)
        return f"{metric_names[0]} desc"

    clauses = []
    for item in order_by.split(","):
        name, _sep, direction = item.strip().partition(" ")
        direction = direction.strip().lower() or "asc"
        if name not in allowed or direction not in ("asc", "desc") or not FIELDNAME.match(name):
            frappe.throw(_("order_by must use one of: {0}, with asc or desc").format(", ".join(sorted(allowed))))
        clauses.append(f"{name} {direction}")
    return ", ".join(clauses)


def _period_label(row: dict, interval: str) -> str:
    if interval == "quarter":
        return f"{row.get('year')}-Q{row.get('quarter')}"
    if interval == "month":
        return f"{row.get('year')}-{int(row.get('month') or 0):02d}"
    return str(row.get("year"))


def _fieldtype(meta, fieldname: str) -> str | None:
    if fieldname in ("creation", "modified"):
        return "Datetime"
    if fieldname in ("idx", "docstatus"):
        return "Int"
    field = meta.get_field(fieldname)
    return field.fieldtype if field else None


def _get_permitted_kpi(doctype: str, name: str):
    if not frappe.db.exists(doctype, name):
        frappe.throw(_("{0} {1} not found").format(doctype, name), frappe.DoesNotExistError)
    doc = frappe.get_doc(doctype, name)
    if not frappe.has_permission(doctype, "read", doc=doc):
        frappe.throw(_("You do not have permission to read {0} {1}").format(doctype, name), frappe.PermissionError)
    return doc


def _kpi_filters(doc) -> tuple[list | dict, list]:
    """Combine a card's or chart's fixed filters with its dynamic ones, resolved server-side."""
    dynamic = frappe.parse_json(doc.dynamic_filters_json) or []
    filters = frappe.parse_json(doc.filters_json) or ({} if isinstance(dynamic, dict) else [])
    unresolved = []

    # Report cards and charts use {fieldname: expression}; DocType ones [doctype, field, op, expression].
    if isinstance(dynamic, dict):
        for fieldname, expression in dynamic.items():
            value = resolve_js_default(expression)
            if value is UNRESOLVED or not isinstance(filters, dict):
                unresolved.append({fieldname: expression})
            else:
                filters[fieldname] = value
    else:
        for condition in dynamic:
            value = resolve_js_default(condition[3]) if len(condition) > 3 else UNRESOLVED
            if value is UNRESOLVED or not isinstance(filters, list):
                unresolved.append(condition)
            else:
                filters.append([*condition[:3], value])
    return filters, unresolved


def _call_whitelisted(method: str, *, unwrap: bool = False, **kwargs):
    """Call a whitelisted method as the user, like the desk does for custom cards and charts."""
    function = frappe.get_attr(method)
    if function not in frappe.whitelisted:
        frappe.throw(_("{0} is not a whitelisted method").format(method), frappe.PermissionError)
    if unwrap:
        # Custom chart sources cache their data per chart for all users; compute it for this one.
        function = inspect.unwrap(function)
    return frappe.call(function, **kwargs)


def _chart_source_method(source: str) -> str:
    from frappe.desk.doctype.dashboard_chart_source.dashboard_chart_source import get_config

    match = re.search(r"""\bmethod\s*:\s*["']([\w.]+)["']""", get_config(source) or "")
    if not match:
        frappe.throw(_("Chart source {0} does not declare a method").format(source))
    return match.group(1)


def _chart_series(data: dict | None) -> dict:
    data = data or {}
    return {"labels": data.get("labels") or [], "datasets": data.get("datasets") or []}


def _report_chart_data(doc, data: dict) -> dict:
    """Build a report chart the way the desk's chart widget does."""
    if doc.use_report_chart and data.get("chart"):
        return _chart_series(data["chart"].get("data"))

    columns, rows, _total = split_report_rows(data)
    labels_by_field = {c.get("fieldname"): c.get("label") for c in columns}
    datasets = [
        {
            "name": labels_by_field.get(axis.y_field, axis.y_field),
            "values": [flt(row.get(axis.y_field)) for row in rows],
        }
        for axis in doc.y_axis
    ]
    return {"labels": [row.get(doc.x_field) for row in rows], "datasets": datasets}
