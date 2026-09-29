"""Report helpers that need no database: reading filters from report JS, checking filter values,
and shaping report output."""

import frappe
from frappe.tests import UnitTestCase

from rtcamp_mcp.mcp.analytics_tools import _kpi_filters
from rtcamp_mcp.mcp.defaults import UNRESOLVED, resolve_js_default
from rtcamp_mcp.mcp.reports import (
    SHARED_FILTERS,
    extract_js_filters,
    parse_report_filters,
    prepare_report_filters,
    shape_report_result,
)

BILLABILITY_JS = """
frappe.query_reports["Employee Billability"] = {
  filters: [
    {
      fieldname: "status",
      label: __("Employee Status"),
      fieldtype: "Select",
      options: [{ value: "", description: "" }, { value: "Active", description: "" }, { value: "Left" }],
    },
    // dates, as in the desk
    {
      fieldname: "from",
      label: __("From Date"),
      fieldtype: "Date",
      reqd: 1,
      default: frappe.datetime.add_months(frappe.datetime.get_today(), -1),
    },
    {
      fieldname: "designation",
      label: __("Designation, or role"),
      fieldtype: "MultiSelectList",
      get_data: function (txt) {
        return frappe.db.get_link_options("Designation", txt);
      },
    },
  ],
  formatter(value, row, column, data, default_formatter) {
    return default_formatter(value, row, column, data);
  },
};
"""

PUSHED_JS = """
frappe.query_reports[BS_REPORT_NAME] = $.extend({}, erpnext.financial_statements);
frappe.query_reports[BS_REPORT_NAME]["filters"].push(
  { fieldname: "selected_view", fieldtype: "Select", options: ["Report", "Growth"], default: "Report", reqd: 1 },
  { fieldname: "accumulated_values", label: "Accumulated Values", fieldtype: "Check", default: 1 }
);
"""

REPORT_OUTPUT = {
    "columns": ["Employee:Link/Employee:120", {"label": "Hours", "fieldname": "hours", "fieldtype": "Float"}],
    "result": [["EMP-1", 5], ["EMP-2", 7], ["Total", 12]],
    "add_total_row": True,
    "report_summary": [{"label": "Hours", "value": 12}],
}


class TestReportFilters(UnitTestCase):
    def test_reads_filter_array(self):
        filters = {f["fieldname"]: f for f in extract_js_filters(BILLABILITY_JS)}
        self.assertEqual(list(filters), ["status", "from", "designation"])
        self.assertEqual(filters["status"]["options"], ["Active", "Left"])
        self.assertEqual(filters["from"]["label"], "From Date")
        self.assertTrue(filters["from"]["required"])
        self.assertIn("get_today", filters["from"]["default_expression"])
        self.assertEqual(filters["designation"]["label"], "Designation, or role")
        self.assertFalse(SHARED_FILTERS.search(BILLABILITY_JS))

    def test_reads_pushed_filters_and_flags_shared_ones(self):
        filters = {f["fieldname"]: f for f in extract_js_filters(PUSHED_JS)}
        self.assertEqual(filters["selected_view"]["default"], "Report")
        self.assertEqual(filters["selected_view"]["options"], ["Report", "Growth"])
        self.assertEqual(filters["accumulated_values"]["default"], 1)
        self.assertTrue(SHARED_FILTERS.search(PUSHED_JS))

    def test_rejects_filter_values_that_could_inject_sql(self):
        for value in ("x' or '1'='1", 'a"b', "a;b", "a -- b", "a /* b", ["ok", "no'"]):
            with self.assertRaises(frappe.ValidationError, msg=value):
                parse_report_filters({"employee": value})
        self.assertRaises(frappe.ValidationError, parse_report_filters, {"bad name": "x"})
        self.assertRaises(frappe.ValidationError, parse_report_filters, {"employee": {"nested": 1}})
        self.assertEqual(parse_report_filters({"from": "2026-09-01", "ids": ["A", "B"]})["ids"], ["A", "B"])

    def test_fills_fixed_defaults_and_requires_the_rest(self):
        definitions = [
            {"fieldname": "view", "default": "Report", "required": True},
            {"fieldname": "from", "required": True, "default_expression": "frappe.datetime.get_today()"},
        ]
        self.assertEqual(
            prepare_report_filters(definitions, {"from": "2026-09-01"}, True), {"view": "Report", "from": "2026-09-01"}
        )
        with self.assertRaises(frappe.ValidationError) as error:
            prepare_report_filters(definitions, {}, True)
        self.assertIn("get_today", str(error.exception))

    def test_unknown_filters_are_refused_when_all_filters_are_known(self):
        definitions = [{"fieldname": "business_unit", "fieldtype": "MultiSelectList"}]
        with self.assertRaises(frappe.ValidationError) as error:
            prepare_report_filters(definitions, {"bu": ["Jupiter"]}, True)
        self.assertIn("business_unit", str(error.exception))
        # Filters inherited from shared JS cannot be listed, so unknown names are let through.
        # The empty multi-select is sent as [], as the desk sends it.
        self.assertEqual(
            prepare_report_filters(definitions, {"company": "X"}, False), {"company": "X", "business_unit": []}
        )

    def test_single_value_for_multi_select_filter_becomes_a_list(self):
        definitions = [{"fieldname": "business_unit", "fieldtype": "MultiSelectList"}]
        self.assertEqual(
            prepare_report_filters(definitions, {"business_unit": "Jupiter"}, True)["business_unit"], ["Jupiter"]
        )
        self.assertEqual(prepare_report_filters(definitions, {"business_unit": ""}, True)["business_unit"], [])


class TestReportResult(UnitTestCase):
    def test_rows_become_dicts_and_total_row_is_separate(self):
        shaped = shape_report_result(REPORT_OUTPUT, None, limit=1, offset=1)
        self.assertEqual(shaped["rows"], [{"employee": "EMP-2", "hours": 7}])
        self.assertEqual(shaped["total_row"], {"employee": "Total", "hours": 12})
        self.assertEqual((shaped["total_rows"], shaped["has_more"]), (2, False))
        self.assertEqual(
            shaped["columns"][0],
            {"fieldname": "employee", "label": "Employee", "fieldtype": "Link", "options": "Employee"},
        )
        self.assertIn("report_summary", shaped)

    def test_stored_result_without_total_row_keeps_its_last_row(self):
        # A prepared report's stored data may lack the total row even though the report adds one.
        stored = {**REPORT_OUTPUT, "result": REPORT_OUTPUT["result"][:2], "prepared_report": True}
        shaped = shape_report_result(stored, None, limit=10, offset=0)
        self.assertNotIn("total_row", shaped)
        self.assertEqual(shaped["total_rows"], 2)

        shaped = shape_report_result({**REPORT_OUTPUT, "prepared_report": True}, None, limit=10, offset=0)
        self.assertEqual(shaped["total_row"], {"employee": "Total", "hours": 12})

    def test_total_row_is_found_before_columns_are_narrowed(self):
        stored = {**REPORT_OUTPUT, "prepared_report": True}
        shaped = shape_report_result(stored, ["hours"], limit=10, offset=0)
        self.assertEqual(shaped["total_row"], {"hours": 12})
        self.assertEqual(shaped["rows"], [{"hours": 5}, {"hours": 7}])

    def test_columns_can_be_narrowed(self):
        shaped = shape_report_result(REPORT_OUTPUT, ["hours"], limit=10, offset=0)
        self.assertEqual(shaped["rows"], [{"hours": 5}, {"hours": 7}])
        self.assertEqual([c["fieldname"] for c in shaped["columns"]], ["hours"])
        self.assertRaises(frappe.ValidationError, shape_report_result, REPORT_OUTPUT, ["salary"], 10, 0)


class TestDefaults(UnitTestCase):
    def test_resolves_the_desk_date_and_default_expressions(self):
        today = frappe.utils.today()
        self.assertEqual(resolve_js_default("frappe.datetime.get_today()"), today)
        self.assertEqual(
            resolve_js_default("frappe.datetime.add_months(frappe.datetime.get_today(), -1)"),
            str(frappe.utils.add_months(today, -1)),
        )
        self.assertEqual(resolve_js_default("frappe.datetime.month_start()"), str(frappe.utils.get_first_day(today)))
        self.assertEqual(
            resolve_js_default('frappe.defaults.get_user_default("Company")'),
            frappe.defaults.get_user_default("Company"),
        )
        self.assertEqual(resolve_js_default("frappe.session.user"), frappe.session.user)

    def test_anything_else_is_left_unresolved(self):
        for expression in (
            'moment().format("YYYY")',
            "frappe.datetime.get_today() + 1",
            "window.alert(1)",
            "eval('1')",
            "",
        ):
            self.assertIs(resolve_js_default(expression), UNRESOLVED, expression)

    def test_filters_are_sent_like_the_desk_sends_them(self):
        definitions = [
            {"fieldname": "company", "fieldtype": "Link", "default": "rtCamp"},
            {"fieldname": "show_zero", "fieldtype": "Check"},
            {"fieldname": "units", "fieldtype": "MultiSelectList"},
            {"fieldname": "name_like", "fieldtype": "Data", "wildcard": True},
        ]
        prepared = prepare_report_filters(definitions, {"show_zero": 0, "name_like": "abc"}, True)
        self.assertEqual(prepared, {"company": "rtCamp", "units": [], "name_like": "%abc%"})

    def test_dynamic_kpi_filters_are_resolved(self):
        card = frappe._dict(
            filters_json='[["ToDo", "status", "=", "Open"]]',
            dynamic_filters_json='[["ToDo", "date", "<=", "frappe.datetime.get_today()"], ["ToDo", "x", "=", "moment()"]]',
        )
        filters, unresolved = _kpi_filters(card)
        self.assertEqual(filters, [["ToDo", "status", "=", "Open"], ["ToDo", "date", "<=", frappe.utils.today()]])
        self.assertEqual(unresolved, [["ToDo", "x", "=", "moment()"]])
