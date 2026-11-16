"""What installing the app does to a site: here, renaming the roles rtcamp_mcp left behind."""

import frappe
from frappe.tests import IntegrationTestCase

from crema.install import OLD_ROLES, rename_old_roles
from crema.utils.contants import MCP_MANAGER_ROLE, MCP_PLANNER_ROLE, MCP_USER_ROLE, MCP_WRITE_ROLE

PREFIX = "_Test Crema Install"
OLD = f"{PREFIX} Old Role"
NEW = f"{PREFIX} New Role"
USER = "test-crema-install@example.com"
OTHER = f"other-{USER}"


def delete_fixtures() -> None:
    """Renaming a role commits, so the per-test rollback can't undo these."""
    frappe.set_user("Administrator")
    for user in (USER, OTHER):
        frappe.delete_doc_if_exists("User", user, force=True)
    for role in (OLD, NEW):
        frappe.delete_doc_if_exists("Role", role, force=True)
    frappe.db.commit()  # nosemgrep: reason — test cleanup after rename_doc, which commits itself


class TestRenameOldRoles(IntegrationTestCase):
    def setUp(self):
        delete_fixtures()
        self.addCleanup(delete_fixtures)
        frappe.get_doc({"doctype": "Role", "role_name": OLD, "desk_access": 0}).insert()
        self.user = frappe.get_doc(
            {"doctype": "User", "email": USER, "first_name": "Install", "roles": [{"role": OLD}]}
        ).insert()

    def roles_of_user(self) -> list[str]:
        """The user's roles among those under test, as rows: a role listed twice is there twice."""
        return frappe.get_all(
            "Has Role", filters={"parenttype": "User", "parent": USER, "role": ["in", [OLD, NEW]]}, pluck="role"
        )

    def test_every_old_role_becomes_a_crema_role(self):
        self.assertEqual(
            OLD_ROLES,
            {
                "MCP User": MCP_USER_ROLE,
                "MCP Write User": MCP_WRITE_ROLE,
                "MCP Prefill User": MCP_WRITE_ROLE,
                "MCP Manager": MCP_MANAGER_ROLE,
                "MCP Planner": MCP_PLANNER_ROLE,
            },
        )

    def test_an_old_role_is_renamed_and_its_users_keep_it(self):
        rename_old_roles({OLD: NEW})

        self.assertFalse(frappe.db.exists("Role", OLD))
        self.assertTrue(frappe.db.exists("Role", NEW))
        self.assertEqual(self.roles_of_user(), [NEW])

    def test_an_old_role_merges_into_its_new_one_without_listing_it_twice(self):
        frappe.get_doc({"doctype": "Role", "role_name": NEW, "desk_access": 0}).insert()
        self.user.append("roles", {"role": NEW})
        self.user.save()
        frappe.get_doc({"doctype": "User", "email": OTHER, "first_name": "Other", "roles": [{"role": NEW}]}).insert()

        rename_old_roles({OLD: NEW})

        self.assertFalse(frappe.db.exists("Role", OLD))
        self.assertEqual(self.roles_of_user(), [NEW])
        self.assertEqual(frappe.get_roles(OTHER).count(NEW), 1)

    def test_running_it_again_changes_nothing(self):
        rename_old_roles({OLD: NEW})
        rename_old_roles({OLD: NEW})

        self.assertEqual(self.roles_of_user(), [NEW])
