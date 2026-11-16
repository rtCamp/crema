"""Crema Settings: the limits saved there, else their defaults, and the lists that keep data from the AI."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from crema.install import create_mcp_settings, set_settings_lists_default
from crema.mcp.settings import (
    DEFAULTS,
    disabled_tools,
    get_setting,
    hidden_doctypes,
    hidden_fields,
    plan_run_seconds,
    planner_enabled,
    planner_only_doctypes,
    read_only_doctypes,
    writes_paused,
)
from crema.migrate import after_migrate
from crema.utils.contants import SETTINGS_DOCTYPE


def saved(values):
    return patch("crema.mcp.settings.stored_settings", return_value=values)


class TestSettings(UnitTestCase):
    def test_the_fields_default_to_the_fallbacks(self):
        meta = frappe.get_meta(SETTINGS_DOCTYPE)
        for name, default in DEFAULTS.items():
            self.assertEqual(meta.get_field(name).default, str(default), name)

    def test_values_come_from_mcp_settings(self):
        settings = frappe.get_doc({"doctype": SETTINGS_DOCTYPE, **DEFAULTS, "max_page_length": 30})
        with patch("crema.mcp.settings.frappe.get_cached_doc", return_value=settings) as get_cached_doc:
            self.assertEqual(get_setting("max_page_length"), 30)
            self.assertEqual(get_setting("max_statement_seconds"), DEFAULTS["max_statement_seconds"])
        get_cached_doc.assert_called_with(SETTINGS_DOCTYPE)

    def test_defaults_apply_before_the_doctype_is_installed(self):
        with patch("crema.mcp.settings.frappe.get_cached_doc", side_effect=frappe.DoesNotExistError):
            for name, default in DEFAULTS.items():
                self.assertEqual(get_setting(name), default, name)

    def test_missing_or_invalid_values_fall_back_to_the_defaults(self):
        for value in (0, -5, "abc", True, None, [], {}):
            with saved({"max_page_length": value}):
                self.assertEqual(get_setting("max_page_length"), DEFAULTS["max_page_length"], value)
        with saved({}):
            self.assertEqual(get_setting("max_report_rows"), DEFAULTS["max_report_rows"])

    def test_lists_come_from_mcp_settings(self):
        settings = frappe.get_doc(
            {
                "doctype": SETTINGS_DOCTYPE,
                **DEFAULTS,
                "read_only_doctypes": [{"document_type": "Note"}],
                "planner_only_doctypes": [{"document_type": "Client Script"}],
                "hidden_doctypes": [{"document_type": "OAuth Client"}],
                "hidden_fields": [
                    {"document_type": "User", "fieldname": "bio"},
                    {"document_type": "ToDo", "fieldname": "description"},
                ],
            }
        )
        with patch("crema.mcp.settings.frappe.get_cached_doc", return_value=settings):
            self.assertEqual(read_only_doctypes(), {"Note"})
            self.assertEqual(planner_only_doctypes(), {"Client Script"})
            self.assertEqual(hidden_doctypes(), {"OAuth Client"})
            self.assertEqual(hidden_fields("User"), {"bio"})
            self.assertEqual(hidden_fields("Note"), set())

    def test_lists_are_empty_before_the_doctype_is_installed(self):
        with patch("crema.mcp.settings.frappe.get_cached_doc", side_effect=frappe.DoesNotExistError):
            self.assertEqual(hidden_doctypes(), set())
            self.assertEqual(hidden_fields("User"), set())

    def test_the_planner_is_off_until_an_admin_turns_it_on(self):
        self.assertEqual(frappe.get_meta(SETTINGS_DOCTYPE).get_field("enable_planner").default, "0")
        for value, enabled in ((None, False), (0, False), (1, True)):
            settings = frappe.get_doc({"doctype": SETTINGS_DOCTYPE, **DEFAULTS, "enable_planner": value})
            with patch("crema.mcp.settings.frappe.get_cached_doc", return_value=settings):
                self.assertEqual(planner_enabled(), enabled, value)
        with patch("crema.mcp.settings.frappe.get_cached_doc", side_effect=frappe.DoesNotExistError):
            self.assertFalse(planner_enabled())

    def test_writes_go_on_until_an_admin_pauses_them(self):
        self.assertEqual(frappe.get_meta(SETTINGS_DOCTYPE).get_field("pause_writes").default, "0")
        for value, paused in ((None, False), (0, False), (1, True)):
            with saved({"pause_writes": value}):
                self.assertEqual(writes_paused(), paused, value)
        with patch("crema.mcp.settings.frappe.get_cached_doc", side_effect=frappe.DoesNotExistError):
            self.assertFalse(writes_paused())

    def test_the_tools_switched_off_come_from_mcp_settings(self):
        settings = frappe.get_doc(
            {"doctype": SETTINGS_DOCTYPE, **DEFAULTS, "disabled_tools": [{"tool": "delete_document"}]}
        )
        with patch("crema.mcp.settings.frappe.get_cached_doc", return_value=settings):
            self.assertEqual(disabled_tools(), {"delete_document"})
        # None on a site not yet migrated since the list was added.
        with patch("crema.mcp.settings.frappe.get_cached_doc", side_effect=frappe.DoesNotExistError):
            self.assertEqual(disabled_tools(), set())

    def test_a_section_runs_for_most_of_the_request_timeout_and_the_clients_cut_off(self):
        for http_timeout, seconds in ((None, 90), (60, 45), (600, 180)):
            with patch.dict(frappe.conf, {"http_timeout": http_timeout}):
                self.assertEqual(plan_run_seconds(), seconds, http_timeout)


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

    def test_migrate_gives_settings_added_since_install_their_defaults(self):
        frappe.db.delete("Singles", {"doctype": SETTINGS_DOCTYPE, "field": "max_section_changes"})
        frappe.db.set_single_value(SETTINGS_DOCTYPE, "max_report_rows", 30)
        after_migrate()
        self.assertEqual(
            frappe.db.get_single_value(SETTINGS_DOCTYPE, "max_section_changes"), DEFAULTS["max_section_changes"]
        )
        self.assertEqual(frappe.db.get_single_value(SETTINGS_DOCTYPE, "max_report_rows"), 30)

    def test_lists_start_with_their_defaults_and_keep_the_admins_rows(self):
        settings = frappe.get_single(SETTINGS_DOCTYPE)
        for fieldname in ("planner_only_doctypes", "hidden_doctypes", "hidden_fields"):
            settings.set(fieldname, [])
        settings.set("read_only_doctypes", [{"document_type": "Note"}])
        settings.save(ignore_permissions=True)

        # A list added since install gets its defaults on its own, as its patch adds them.
        set_settings_lists_default("planner_only_doctypes")
        settings = frappe.get_single(SETTINGS_DOCTYPE)
        self.assertEqual(
            [row.document_type for row in settings.planner_only_doctypes], ["Client Script", "Server Script"]
        )
        self.assertEqual((settings.hidden_doctypes, len(settings.read_only_doctypes)), ([], 1))

        set_settings_lists_default()
        set_settings_lists_default()  # adds nothing twice
        settings = frappe.get_single(SETTINGS_DOCTYPE)
        self.assertEqual(
            [row.document_type for row in settings.hidden_doctypes],
            ["OAuth Bearer Token", "OAuth Authorization Code", "OAuth Client"],
        )
        self.assertEqual(
            [(row.document_type, row.fieldname) for row in settings.hidden_fields], [("User", "reset_password_key")]
        )
        # The admin's own row is kept, and only the defaults the site has are added.
        read_only = [row.document_type for row in settings.read_only_doctypes]
        self.assertEqual(read_only[0], "Note")
        self.assertEqual(
            read_only[1:],
            [d for d in ("Salary Slip", "Payroll Entry", "Journal Entry") if frappe.db.exists("DocType", d)],
        )
