"""The user's defaults that come from other apps' DocTypes (mcp/defaults.py), read from the site's
data without importing those apps.

Each test runs inside a savepoint that is rolled back after it.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from rtcamp_mcp.mcp.defaults import _fiscal_year, resolve_js_default

COMPANY = "MCP Test Company"


class TestFiscalYearDefault(IntegrationTestCase):
    def setUp(self):
        if not frappe.db.exists("DocType", "Fiscal Year"):
            self.skipTest("This site has no Fiscal Year DocType")
        frappe.db.savepoint("fiscal_year_test")
        self.addCleanup(frappe.db.rollback, save_point="fiscal_year_test")
        user_default = patch("frappe.defaults.get_user_default", return_value=COMPANY)
        user_default.start()
        self.addCleanup(user_default.stop)

    def add_year(self, year: str, start: str, end: str, companies: tuple[str, ...] = ()):
        doc = frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": year,
                "year_start_date": start,
                "year_end_date": end,
                "companies": [{"company": company} for company in companies],
            }
        )
        # Only the rows matter here, not the app's own checks (overlaps, existing companies).
        doc.flags.ignore_validate = doc.flags.ignore_links = True
        doc.insert()

    def test_the_year_that_covers_the_date_for_the_users_company(self):
        self.add_year("MCP 2098 Theirs", "2098-01-01", "2098-12-31", ("Another Company",))
        self.assertIsNone(_fiscal_year("2098-06-01"))

        self.add_year("MCP 2098", "2098-01-01", "2098-12-31")  # no companies: covers them all
        self.assertEqual(_fiscal_year("2098-06-01", with_dates=True), ["MCP 2098", "2098-01-01", "2098-12-31"])

        self.add_year("MCP 2098 Ours", "2098-04-01", "2099-03-31", (COMPANY,))
        self.assertEqual(_fiscal_year("2098-06-01"), "MCP 2098 Ours")  # the latest one that covers it
        self.assertEqual(resolve_js_default('erpnext.utils.get_fiscal_year("2098-06-01")'), "MCP 2098 Ours")
        self.assertIsNone(_fiscal_year("2097-06-01"))
