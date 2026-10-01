# Copyright (c) 2026, rtCamp and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

from rtcamp_mcp.utils.contants import SETTINGS_DEFAULTS, SETTINGS_DOCTYPE


def settings(**values):
    return frappe.get_doc({"doctype": SETTINGS_DOCTYPE, **SETTINGS_DEFAULTS, **values})


class TestMCPSettings(UnitTestCase):
    def test_the_defaults_are_valid(self):
        settings().validate()

    def test_limits_must_be_greater_than_zero(self):
        for fieldname in (
            "max_statement_seconds",
            "default_page_length",
            "max_page_length",
            "max_report_rows",
            "max_client_registrations_per_hour",
        ):
            with self.assertRaises(frappe.ValidationError, msg=fieldname):
                settings(**{fieldname: 0}).validate()

    def test_the_default_rows_cannot_exceed_the_maximum(self):
        with self.assertRaises(frappe.ValidationError):
            settings(default_page_length=600).validate()

    def test_the_call_log_name_must_stay_inside_the_logs_folder(self):
        for name in ("../secrets", "logs/mcp", "mcp audit", "mcp.log", "  "):
            with self.assertRaises(frappe.ValidationError, msg=name):
                settings(call_log=name).validate()

        doc = settings(call_log=" mcp_audit-2 ")
        doc.validate()
        self.assertEqual(doc.call_log, "mcp_audit-2")
