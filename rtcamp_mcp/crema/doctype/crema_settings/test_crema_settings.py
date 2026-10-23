# Copyright (c) 2026, rtCamp and Contributors
# See license.txt

import frappe
from frappe.tests import UnitTestCase

from rtcamp_mcp.utils.contants import SETTINGS_DEFAULTS, SETTINGS_DOCTYPE


def settings(**values):
    return frappe.get_doc({"doctype": SETTINGS_DOCTYPE, **SETTINGS_DEFAULTS, **values})


class TestCremaSettings(UnitTestCase):
    def test_the_defaults_are_valid(self):
        settings().validate()

    def test_limits_must_be_greater_than_zero(self):
        for fieldname in (
            "max_statement_seconds",
            "default_page_length",
            "max_page_length",
            "max_report_rows",
            "max_client_registrations_per_hour",
            "confirmation_seconds",
        ):
            with self.assertRaises(frappe.ValidationError, msg=fieldname):
                settings(**{fieldname: 0}).validate()

    def test_the_default_rows_cannot_exceed_the_maximum(self):
        with self.assertRaises(frappe.ValidationError):
            settings(default_page_length=600).validate()

    def test_hidden_fields_must_be_fields_of_their_doctype(self):
        settings(
            hidden_fields=[
                {"document_type": "User", "fieldname": "reset_password_key"},
                {"document_type": "User", "fieldname": "owner"},  # a standard field
            ]
        ).validate()
        with self.assertRaises(frappe.ValidationError):
            settings(hidden_fields=[{"document_type": "User", "fieldname": "nope"}]).validate()
