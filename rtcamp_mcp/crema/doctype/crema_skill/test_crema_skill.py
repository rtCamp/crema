# Copyright (c) 2026, rtCamp and Contributors
# See license.txt

"""Crema Skill records: what may be saved, versions, standard skills, and who may edit them in Desk.

Each test runs inside a savepoint that is rolled back after it.
"""

import frappe
from frappe.tests import IntegrationTestCase

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.mcp.skills import INSTRUCTIONS, PROMPT, RESOURCE
from rtcamp_mcp.tests.test_mcp import make_user
from rtcamp_mcp.utils.contants import (
    MAX_INSTRUCTIONS_BYTES,
    MAX_SKILL_BYTES,
    MAX_SKILL_DESCRIPTION,
    MCP_MANAGER_ROLE,
    SKILL_DOCTYPE,
)

MANAGER = "mcp-skill-manager@example.com"
# Has the Crema roles, but not Crema Manager.
USER = "mcp-skill-user@example.com"


def skill(**values):
    return frappe.get_doc(
        {
            "doctype": SKILL_DOCTYPE,
            "title": "Guide",
            "slug": "test-guide",
            "skill_type": RESOURCE,
            "description": "Use when testing.",
            "content": "Text.",
        }
        | values
    )


class TestCremaSkill(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        create_mcp_roles()
        for email, roles in ((MANAGER, [MCP_MANAGER_ROLE]), (USER, ["Crema User", "Crema Write User"])):
            if not frappe.db.exists("User", email):
                make_user(email, roles)

    def setUp(self):
        frappe.set_user("Administrator")
        frappe.db.savepoint("mcp_skill_test")

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="mcp_skill_test")
        super().tearDown()

    # What may be saved

    def test_the_slug_is_checked(self):
        for slug in ("Guide", "time sheet", "-guide", "guide--rules", "guide_rules"):
            with self.assertRaises(frappe.ValidationError, msg=slug):
                skill(slug=slug).insert()
        skill().insert()
        with self.assertRaises(frappe.DuplicateEntryError):
            skill(title="Another").insert()

    def test_a_guide_or_prompt_says_when_to_use_it(self):
        for skill_type in (RESOURCE, PROMPT):
            with self.assertRaises(frappe.ValidationError, msg=skill_type):
                skill(skill_type=skill_type, description="  ").insert()
        with self.assertRaises(frappe.ValidationError):
            skill(description="x" * (MAX_SKILL_DESCRIPTION + 1)).insert()
        # Server instructions are never listed, so they keep no description.
        self.assertEqual(skill(skill_type=INSTRUCTIONS, description="Unused.").insert().description, "")

    def test_the_content_is_capped(self):
        with self.assertRaises(frappe.ValidationError):
            skill(content="x" * (MAX_SKILL_BYTES + 1)).insert()

    def test_all_enabled_server_instructions_together_are_capped(self):
        half = "x" * (MAX_INSTRUCTIONS_BYTES // 2)
        skill(slug="test-one", skill_type=INSTRUCTIONS, content=half).insert()
        with self.assertRaises(frappe.ValidationError):
            skill(slug="test-two", skill_type=INSTRUCTIONS, content=half).insert()
        skill(slug="test-two", skill_type=INSTRUCTIONS, content=half, enabled=0).insert()  # disabled: fine

    def test_a_prompts_arguments_must_match_its_content(self):
        cases = {
            "bad name": ([{"argument_name": "Project"}], "{{Project}}"),
            "twice": ([{"argument_name": "project"}, {"argument_name": "project"}], "{{project}}"),
            "undeclared": ([{"argument_name": "project"}], "{{project}} in {{month}}"),
        }
        for case, (arguments, content) in cases.items():
            with self.assertRaises(frappe.ValidationError, msg=case):
                skill(skill_type=PROMPT, arguments=arguments, content=content).insert()

        prompt = skill(skill_type=PROMPT, arguments=[{"argument_name": "project"}], content="{{ project }}").insert()
        self.assertEqual(len(prompt.arguments), 1)

    def test_only_prompts_keep_arguments(self):
        resource = skill(arguments=[{"argument_name": "project"}]).insert()
        self.assertEqual(resource.arguments, [])

    def test_the_version_goes_up_when_what_the_ai_reads_changes(self):
        doc = skill().insert()
        self.assertEqual(doc.version, 1)
        doc.enabled = 0
        doc.save()
        self.assertEqual(doc.version, 1)
        doc.content = "New text."
        doc.save()
        self.assertEqual(doc.version, 2)
        doc.version = 40  # read-only: ignored
        doc.title = "New title"
        doc.save()
        self.assertEqual(doc.version, 3)

    # Standard skills

    def test_only_the_sync_makes_a_skill_standard(self):
        doc = skill(is_standard=1, app="rtcamp_mcp", customised=1).insert()
        self.assertEqual((doc.is_standard, doc.app, doc.customised), (0, None, 0))

    def test_a_standard_skill_cant_be_deleted_or_reset_once_its_app_drops_it(self):
        doc = skill()
        doc.flags.from_standard_file = True
        doc.update({"is_standard": 1, "app": "rtcamp_mcp"})
        doc.insert()
        doc.flags.from_standard_file = False
        self.assertRaises(frappe.ValidationError, doc.delete)
        self.assertRaises(frappe.ValidationError, doc.reset_to_standard)  # no test-guide.md in the app

    def test_only_a_standard_skill_can_be_reset(self):
        self.assertRaises(frappe.ValidationError, skill().insert().reset_to_standard)

    # Who may edit skills

    def test_an_mcp_manager_may_add_and_edit_skills(self):
        frappe.set_user(MANAGER)
        doc = skill().insert()
        doc.content = "Edited."
        doc.save()
        doc.delete()

    def test_owning_a_skill_without_the_role_gives_no_access(self):
        doc = skill().insert()
        doc.db_set("owner", USER)
        frappe.set_user(USER)
        for ptype in ("read", "write", "delete"):
            self.assertFalse(frappe.has_permission(SKILL_DOCTYPE, ptype, doc=doc.name), ptype)
        self.assertRaises(frappe.PermissionError, skill(slug="test-mine").insert)
        self.assertRaises(frappe.PermissionError, frappe.get_doc(SKILL_DOCTYPE, doc.name).reset_to_standard)

    def test_guests_have_no_access(self):
        doc = skill().insert()
        frappe.set_user("Guest")
        for ptype in ("read", "write", "create", "delete"):
            self.assertFalse(frappe.has_permission(SKILL_DOCTYPE, ptype, doc=doc.name), ptype)
        self.assertRaises(frappe.PermissionError, frappe.get_list, SKILL_DOCTYPE)

    def test_user_permissions_limit_an_mcp_manager(self):
        allowed, other = skill().insert(), skill(slug="test-other").insert()
        frappe.get_doc(
            {"doctype": "User Permission", "user": MANAGER, "allow": SKILL_DOCTYPE, "for_value": allowed.name}
        ).insert()
        frappe.set_user(MANAGER)
        self.assertTrue(frappe.has_permission(SKILL_DOCTYPE, "write", doc=allowed.name))
        self.assertFalse(frappe.has_permission(SKILL_DOCTYPE, "read", doc=other.name))
        self.assertEqual(frappe.get_list(SKILL_DOCTYPE, pluck="name"), [allowed.name])
