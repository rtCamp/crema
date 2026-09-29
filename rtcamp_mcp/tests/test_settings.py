"""Site-configurable limits: values under "rtcamp_mcp" in the site config, else the defaults."""

from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from rtcamp_mcp.mcp.settings import DEFAULTS, get_setting


def site_config(section):
    return patch.dict(frappe.local.conf, {"rtcamp_mcp": section})


class TestSettings(UnitTestCase):
    def test_defaults_apply_without_a_config_section(self):
        with patch.dict(frappe.local.conf):
            frappe.local.conf.pop("rtcamp_mcp", None)
            for name, default in DEFAULTS.items():
                self.assertEqual(get_setting(name), default, name)

    def test_site_values_override_the_defaults(self):
        with site_config({"max_page_length": 30, "default_report_rows": "10", "call_log": "mcp_audit"}):
            self.assertEqual(get_setting("max_page_length"), 30)
            self.assertEqual(get_setting("default_report_rows"), 10)
            self.assertEqual(get_setting("call_log"), "mcp_audit")
            self.assertEqual(get_setting("max_statement_seconds"), DEFAULTS["max_statement_seconds"])

    def test_invalid_values_fall_back_to_the_defaults(self):
        for value in (0, -5, "abc", True, None, [], {}):
            with site_config({"max_page_length": value, "call_log": value if isinstance(value, str) else ""}):
                self.assertEqual(get_setting("max_page_length"), DEFAULTS["max_page_length"], value)
                if not isinstance(value, str) or not value.strip():
                    self.assertEqual(get_setting("call_log"), DEFAULTS["call_log"], value)
        with site_config("not a dict"):
            self.assertEqual(get_setting("max_page_length"), DEFAULTS["max_page_length"])
