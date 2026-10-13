"""Patches that change existing data, run against data set up the way a site has it.

Nothing here commits, and each test's changes are rolled back after it.
"""

import frappe
from frappe.tests import IntegrationTestCase

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.patches.v1_0 import rename_prefill_role
from rtcamp_mcp.utils.contants import MCP_WRITE_ROLE

USER = "mcp-patch-user@example.com"
OLD_ROLE = rename_prefill_role.OLD_ROLE


class TestRenamePrefillRole(IntegrationTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        if not frappe.db.exists("Role", OLD_ROLE):
            frappe.get_doc({"doctype": "Role", "role_name": OLD_ROLE, "desk_access": 0}).insert()
        frappe.get_doc(
            {
                "doctype": "User",
                "email": USER,
                "first_name": "MCP Patch",
                "send_welcome_email": 0,
                "roles": [{"role": OLD_ROLE}],
            }
        ).insert()

    def tearDown(self):
        frappe.db.rollback()

    def assert_renamed(self):
        self.assertFalse(frappe.db.exists("Role", OLD_ROLE))
        self.assertEqual(frappe.db.get_value("Role", MCP_WRITE_ROLE, "desk_access"), 0)
        # The role rows themselves: frappe.get_roles is cached.
        roles = frappe.get_all("Has Role", {"parenttype": "User", "parent": USER}, pluck="role")
        self.assertIn(MCP_WRITE_ROLE, roles)
        self.assertNotIn(OLD_ROLE, roles)

    def test_the_prefill_role_becomes_the_write_role(self):
        frappe.db.delete("Role", MCP_WRITE_ROLE)
        rename_prefill_role.execute()
        self.assert_renamed()

    def test_the_prefill_role_is_merged_into_an_existing_write_role(self):
        create_mcp_roles()
        rename_prefill_role.execute()
        self.assert_renamed()

    def test_nothing_happens_without_the_prefill_role(self):
        frappe.db.delete("Role", OLD_ROLE)
        create_mcp_roles()
        rename_prefill_role.execute()
        self.assertTrue(frappe.db.exists("Role", MCP_WRITE_ROLE))
