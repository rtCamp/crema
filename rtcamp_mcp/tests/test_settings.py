"""MCP limits: the values saved in MCP Settings, else the defaults."""

from unittest.mock import patch

import frappe
from frappe.modules.patch_handler import PatchType, get_patches_from_app
from frappe.tests import IntegrationTestCase, UnitTestCase

from rtcamp_mcp import migrate
from rtcamp_mcp.install import create_mcp_settings
from rtcamp_mcp.mcp.settings import DEFAULTS, get_setting
from rtcamp_mcp.patches.v1_0 import set_client_registration_limit_default, set_mcp_settings_defaults
from rtcamp_mcp.utils.contants import SETTINGS_DOCTYPE

PATCH = "rtcamp_mcp.patches.v1_0.set_mcp_settings_defaults"
REGISTRATION_LIMIT_PATCH = "rtcamp_mcp.patches.v1_0.set_client_registration_limit_default"


def saved(values):
    return patch("rtcamp_mcp.mcp.settings.stored_settings", return_value=values)


class TestSettings(UnitTestCase):
    def test_the_fields_default_to_the_fallbacks(self):
        meta = frappe.get_meta(SETTINGS_DOCTYPE)
        for name, default in DEFAULTS.items():
            self.assertEqual(meta.get_field(name).default, str(default), name)

    def test_values_come_from_mcp_settings(self):
        settings = frappe.get_doc({"doctype": SETTINGS_DOCTYPE, **DEFAULTS, "max_page_length": 30, "call_log": "audit"})
        with patch("rtcamp_mcp.mcp.settings.frappe.get_cached_doc", return_value=settings) as get_cached_doc:
            self.assertEqual(get_setting("max_page_length"), 30)
            self.assertEqual(get_setting("call_log"), "audit")
            self.assertEqual(get_setting("max_statement_seconds"), DEFAULTS["max_statement_seconds"])
        get_cached_doc.assert_called_with(SETTINGS_DOCTYPE)

    def test_defaults_apply_before_the_doctype_is_installed(self):
        with patch("rtcamp_mcp.mcp.settings.frappe.get_cached_doc", side_effect=frappe.DoesNotExistError):
            for name, default in DEFAULTS.items():
                self.assertEqual(get_setting(name), default, name)

    def test_missing_or_invalid_values_fall_back_to_the_defaults(self):
        for value in (0, -5, "abc", True, None, [], {}):
            with saved({"max_page_length": value, "call_log": value if isinstance(value, str) else ""}):
                self.assertEqual(get_setting("max_page_length"), DEFAULTS["max_page_length"], value)
                if not isinstance(value, str) or not value.strip():
                    self.assertEqual(get_setting("call_log"), DEFAULTS["call_log"], value)
        with saved({}):
            self.assertEqual(get_setting("max_report_rows"), DEFAULTS["max_report_rows"])


class TestCreateMCPSettings(IntegrationTestCase):
    def tearDown(self):
        frappe.db.rollback()
        frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)

    def test_defaults_are_stored_and_saved_values_are_kept(self):
        frappe.db.delete("Singles", {"doctype": SETTINGS_DOCTYPE})
        create_mcp_settings()
        stored = frappe.db.get_singles_dict(SETTINGS_DOCTYPE, cast=True)
        self.assertEqual({name: stored.get(name) for name in DEFAULTS}, DEFAULTS)

        frappe.db.set_single_value(SETTINGS_DOCTYPE, "max_page_length", 30)
        create_mcp_settings()
        self.assertEqual(frappe.db.get_single_value(SETTINGS_DOCTYPE, "max_page_length"), 30)

    def test_existing_sites_get_the_defaults_from_a_patch_not_on_every_migrate(self):
        # After the DocType is synced, since the patch saves it.
        self.assertIn(PATCH, get_patches_from_app("rtcamp_mcp", PatchType.post_model_sync))

        frappe.db.delete("Singles", {"doctype": SETTINGS_DOCTYPE})
        migrate.after_migrate()
        self.assertEqual(frappe.db.get_singles_dict(SETTINGS_DOCTYPE), {})

        set_mcp_settings_defaults.execute()
        self.assertEqual(frappe.db.get_single_value(SETTINGS_DOCTYPE, "max_statement_seconds"), 120)

    def test_sites_with_mcp_settings_get_the_registration_limit_from_a_patch(self):
        self.assertIn(REGISTRATION_LIMIT_PATCH, get_patches_from_app("rtcamp_mcp", PatchType.post_model_sync))

        create_mcp_settings()
        frappe.db.set_single_value(SETTINGS_DOCTYPE, "max_report_rows", 300)
        frappe.db.delete("Singles", {"doctype": SETTINGS_DOCTYPE, "field": "max_client_registrations_per_hour"})

        set_client_registration_limit_default.execute()
        self.assertEqual(frappe.db.get_single_value(SETTINGS_DOCTYPE, "max_client_registrations_per_hour"), 20)
        self.assertEqual(frappe.db.get_single_value(SETTINGS_DOCTYPE, "max_report_rows"), 300)
