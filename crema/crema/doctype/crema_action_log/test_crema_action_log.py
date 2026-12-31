# Copyright (c) 2026, rtCamp and Contributors
# See license.txt

"""Crema Action Log rows: who may read them, that Log Settings clears old ones, and that they never stop
a user or a record from being deleted.

Each test runs inside a savepoint that is rolled back after it.
"""

import frappe
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now
from frappe.tests import IntegrationTestCase

from crema.crema.doctype.crema_action_log.crema_action_log import CremaActionLog
from crema.install import create_mcp_roles
from crema.patches.v1_0.reduce_action_log_retention import execute as reduce_action_log_retention
from crema.tests.test_mcp import make_user
from crema.utils.contants import ACTION_LOG_DOCTYPE, MCP_MANAGER_ROLE, MCP_USER_ROLE, MCP_WRITE_ROLE

# The tests make their own users. Frappe's test records for User pull in ERPNext's Company and
# Fiscal Year, which fail on sites with data of their own.
IGNORE_TEST_RECORD_DEPENDENCIES = ["User", "DocType"]

# Makes MCP calls, which are logged as theirs, but may not read the log.
CALLER = "mcp-action-log-caller@example.com"
MANAGER = "mcp-action-log-manager@example.com"


def log_row(**values) -> CremaActionLog:
    return frappe.get_doc(
        {
            "doctype": ACTION_LOG_DOCTYPE,
            "tool": "get_document",
            "kind": "read",
            "user": "Administrator",
            "result": "Success",
        }
        | values
    ).insert(ignore_permissions=True, ignore_links=True)


class TestCremaActionLog(IntegrationTestCase):
    def setUp(self):
        create_mcp_roles()
        for user, roles in ((CALLER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_MANAGER_ROLE]), (MANAGER, ["System Manager"])):
            if not frappe.db.exists("User", user):
                make_user(user, roles)

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_only_system_managers_read_the_log(self):
        frappe.set_user(CALLER)
        row = log_row(user=CALLER)  # owned by the caller, as the rows of their calls are
        frappe.set_user("Administrator")

        self.assertTrue(frappe.has_permission(ACTION_LOG_DOCTYPE, "read", row, user=MANAGER))
        # No one adds or changes rows, and neither the caller, though the row is theirs, nor a guest
        # may read them.
        for user, ptype in [
            (MANAGER, "create"),
            (MANAGER, "write"),
            (MANAGER, "delete"),
            (CALLER, "read"),
            ("Guest", "read"),
        ]:
            self.assertFalse(frappe.has_permission(ACTION_LOG_DOCTYPE, ptype, row, user=user), (user, ptype))

    def test_log_settings_clears_old_rows(self):
        old, recent = log_row(), log_row()
        table = frappe.qb.DocType(ACTION_LOG_DOCTYPE)
        frappe.qb.update(table).set(table.creation, Now() - Interval(days=31)).where(table.name == old.name).run()

        CremaActionLog.clear_old_logs()
        self.assertFalse(frappe.db.exists(ACTION_LOG_DOCTYPE, old.name))
        self.assertTrue(frappe.db.exists(ACTION_LOG_DOCTYPE, recent.name))
        self.assertIn(ACTION_LOG_DOCTYPE, frappe.get_hooks("default_log_clearing_doctypes"))

    def test_the_patch_shortens_only_the_old_default_retention(self):
        for before, after in ((90, 30), (180, 180)):
            settings = frappe.get_doc("Log Settings")
            settings.register_doctype(ACTION_LOG_DOCTYPE, before)
            settings.save(ignore_permissions=True)
            reduce_action_log_retention()
            row = {"parent": "Log Settings", "ref_doctype": ACTION_LOG_DOCTYPE}
            self.assertEqual(frappe.db.get_value("Logs To Clear", row, "days"), after)

    def test_rows_do_not_stop_their_user_or_record_from_being_deleted(self):
        todo = frappe.get_doc({"doctype": "ToDo", "description": "crema action log test"}).insert(
            ignore_permissions=True
        )
        row = log_row(user=CALLER, ref_doctype="ToDo", ref_name=todo.name)

        frappe.delete_doc("ToDo", todo.name, ignore_permissions=True)
        frappe.delete_doc("User", CALLER, ignore_permissions=True)
        self.assertTrue(frappe.db.exists(ACTION_LOG_DOCTYPE, row.name))
