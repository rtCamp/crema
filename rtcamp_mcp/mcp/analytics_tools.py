"""Analytics tools: ad-hoc aggregation and the user's defaults."""

import frappe
from frappe import _

from rtcamp_mcp.mcp.defaults import get_user_defaults as build_user_defaults
from rtcamp_mcp.mcp.query import (
    FIELDNAME,
    check_readable_field,
    get_listable_meta,
    get_readable_fieldnames,
    parse_filters,
    parse_page,
)
from rtcamp_mcp.mcp.tool import MCPTool, register

METRIC_FUNCTIONS = {"sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX"}
NUMERIC_FIELDTYPES = frozenset({"Int", "Float", "Currency", "Percent", "Duration", "Rating"})
DATE_FIELDTYPES = frozenset({"Date", "Datetime"})
INTERVALS = {"year": ("YEAR",), "quarter": ("YEAR", "QUARTER"), "month": ("YEAR", "MONTH")}
MAX_GROUP_BY = 3


@register
class GetUserDefaults(MCPTool):
    """Return the current user's defaults: today, company, currency, fiscal year, employee.

    Use these to fill report filters such as company or dates the way the ERP would.
    """

    name = "get_user_defaults"
    title = "Get my defaults"

    def execute(self) -> dict:
        return build_user_defaults()


@register
class AggregateDocuments(MCPTool):
    """Count, sum, average, min or max records of a DocType, grouped by fields and/or time.

    Use this for totals and trends that no saved report covers, e.g. hours by project per month
    or open tasks by status. Only records and fields the user can read are included.
    """

    name = "aggregate_documents"
    title = "Aggregate documents"

    def execute(
        self,
        doctype: str,
        metrics: list[str] | None = None,
        group_by: list[str] | None = None,
        filters: list | dict | None = None,
        date_field: str | None = None,
        interval: str | None = None,
        order_by: str | None = None,
        limit: int = 50,
    ) -> dict:
        """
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
