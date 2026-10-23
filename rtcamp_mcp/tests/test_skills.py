"""Skills (mcp/skills.py): standard skill files and their sync to Crema Skill records, and how skills
reach each user as server instructions, resources and prompts.

Nothing here commits: each test runs inside a savepoint that is rolled back after it.
"""

import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.mcp.instructions import instructions_for
from rtcamp_mcp.mcp.registry import get_server
from rtcamp_mcp.mcp.skills import (
    INSTRUCTIONS,
    PROMPT,
    RESOURCE,
    Skill,
    find_standard_skill,
    guide_parts,
    load_skills,
    parse_skill_file,
    read_standard_skills,
    skill_folders,
    sync_standard_skills,
)
from rtcamp_mcp.mcp.tools.skills import GetSkill
from rtcamp_mcp.tests.test_mcp import make_user, rpc
from rtcamp_mcp.utils.contants import APP_SKILLS_HOOK, MCP_USER_ROLE, MCP_WRITE_ROLE, SKILL_DOCTYPE

READER = "mcp-skill-reader@example.com"
WRITER = "mcp-skill-writer@example.com"
APP = "rtcamp_mcp"

GUIDE = """---
title: Timesheet guide
type: resource
description: How to log time.
---
# Timesheets

Log time daily.
"""
SUMMARY = """---
title: Weekly summary
type: prompt
description: Summarise a project's week.
roles: [Crema Write User]
arguments:
  - name: project
    description: The project's name
    required: true
  - name: week
---
Summarise {{ project }} for the week of {{week}}.
"""
# A part of GUIDE, read only when a request needs it.
GUIDE_PART = """---
title: Overtime
type: resource
description: Use when logging overtime.
part_of: test-guide
---
Log overtime separately.
"""
RULES = """---
title: House rules
type: instructions
---
Answer in British English.
"""


def write_files(folder: Path, files: dict[str, str]) -> list[tuple[str, Path]]:
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return [(APP, folder)]


@contextmanager
def skill_folder(files: dict[str, str]):
    """A folder holding these skill files, as this app's only standard skill folder."""
    with tempfile.TemporaryDirectory() as tmp:
        folders = write_files(Path(tmp), files)
        with patch("rtcamp_mcp.mcp.skills.skill_folders", return_value=folders):
            yield folders


def server_as(user: str):
    """The server `user` gets, with the skills loaded afresh."""
    frappe.set_user(user)
    with patch.dict("rtcamp_mcp.mcp.registry._registries", clear=True):
        return get_server()


def make_skill(**values):
    return frappe.get_doc(
        {"doctype": SKILL_DOCTYPE, "description": "Use when testing.", "content": "Text.", **values}
    ).insert()


class TestSkillFiles(UnitTestCase):
    def parse(self, text: str, name: str = "a-skill.md"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            return parse_skill_file(APP, path)

    def test_front_matter_and_content_make_the_skill(self):
        skill = self.parse(SUMMARY, "weekly-summary.md")
        self.assertEqual((skill.slug, skill.title, skill.type), ("weekly-summary", "Weekly summary", PROMPT))
        self.assertEqual(skill.description, "Summarise a project's week.")
        self.assertEqual(skill.roles, [MCP_WRITE_ROLE])
        self.assertEqual(
            skill.arguments,
            [
                {"name": "project", "description": "The project's name", "required": True},
                {"name": "week", "description": "", "required": False},
            ],
        )
        self.assertEqual(skill.content, "Summarise {{ project }} for the week of {{week}}.\n")

    def test_a_part_names_the_guide_it_is_a_part_of(self):
        part = self.parse(GUIDE_PART, "test-guide-overtime.md")
        self.assertEqual(
            (part.type, part.part_of, part.description), (RESOURCE, "test-guide", "Use when logging overtime.")
        )
        self.assertEqual(self.parse(GUIDE).part_of, "")

    def test_invalid_files_are_refused(self):
        cases = {
            "no front matter": ("# Just text\n", "a.md"),
            "no title": ("---\ntype: resource\n---\nText\n", "a.md"),
            "unknown type": ("---\ntitle: A\ntype: script\n---\nText\n", "a.md"),
            "roles not a list": ("---\ntitle: A\ntype: resource\nroles: Admin\n---\nText\n", "a.md"),
            "argument without a name": ("---\ntitle: A\ntype: prompt\narguments: [{}]\n---\nText\n", "a.md"),
            "a prompt as a part": ("---\ntitle: A\ntype: prompt\npart_of: guide\n---\nText\n", "a.md"),
            "part_of not a slug": ("---\ntitle: A\ntype: resource\npart_of: The Guide\n---\nText\n", "a.md"),
            "bad file name": (GUIDE, "Timesheet Guide.md"),
        }
        for case, (text, name) in cases.items():
            with self.assertRaises(ValueError, msg=case):
                self.parse(text, name)

    def test_this_apps_hook_ships_the_server_instructions_guides_and_prompts(self):
        self.assertIn((APP, Path(frappe.get_app_path(APP, "mcp_skills")).resolve()), skill_folders())
        with patch("frappe.log_error") as log_error:
            skills = {s.slug: s for s in read_standard_skills(skill_folders()).values() if s.app == APP}
        log_error.assert_not_called()
        self.assertEqual((skills["erp-tools"].type, skills["search-records"].type), (INSTRUCTIONS, RESOURCE))
        self.assertIn("call get_user_defaults first", skills["erp-tools"].content)
        self.assertEqual(skills["explain-record"].type, PROMPT)
        for skill in skills.values():
            if skill.type != INSTRUCTIONS:
                self.assertTrue(skill.description, skill.slug)

    def test_a_hooked_folder_outside_the_app_is_ignored(self):
        get_hooks = frappe.get_hooks

        def hooks(hook=None, *args, **kwargs):
            if hook == APP_SKILLS_HOOK:
                return ["../outside"] if kwargs.get("app_name") == APP else []
            return get_hooks(hook, *args, **kwargs)

        with patch("frappe.get_hooks", side_effect=hooks), patch("frappe.log_error") as log_error:
            self.assertEqual(skill_folders(), [])
        log_error.assert_called_once()

    def test_a_slug_two_files_share_is_added_once(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            folders = [*write_files(Path(one), {"guide.md": GUIDE}), ("other_app", Path(two))]
            write_files(Path(two), {"guide.md": RULES})
            with patch("frappe.log_error") as log_error:
                skills = read_standard_skills(folders)
        self.assertEqual(skills["guide"].type, RESOURCE)
        log_error.assert_called_once()


class TestSkill(UnitTestCase):
    def test_a_prompt_fills_in_its_arguments(self):
        skill = Skill(
            "weekly-summary",
            "Weekly summary",
            PROMPT,
            "",
            "Summarise {{ project }} for {{week}}; keep {{ other }}.",
            ({"name": "project", "required": True}, {"name": "week", "required": False}),
        )
        [message] = skill.prompt_messages(project="Atlas")
        self.assertEqual(message["content"]["text"], "Summarise Atlas for ; keep {{ other }}.")

    def test_roles_limit_who_gets_a_skill(self):
        everyone = Skill("a", "A", RESOURCE, "", "Text")
        writers = Skill("b", "B", RESOURCE, "", "Text", roles=frozenset({MCP_WRITE_ROLE}))
        self.assertTrue(everyone.visible_to({MCP_USER_ROLE}))
        self.assertFalse(writers.visible_to({MCP_USER_ROLE}))
        self.assertTrue(writers.visible_to({MCP_USER_ROLE, MCP_WRITE_ROLE}))

    def test_instructions_join_the_skills_then_name_the_write_tools(self):
        text = instructions_for(["First.\n", "  ", "Second."], ["add_comment"])
        self.assertTrue(text.startswith("First.\n\nSecond.\n\nTools that change data: add_comment."))
        self.assertEqual(instructions_for(["Only."], []), "Only.\n")
        self.assertIsNone(instructions_for([], []))

    def test_planners_are_told_which_kind_of_plan_a_request_takes(self):
        text = instructions_for([], ["start_plan", "save_setup_plan"])
        told = text.index("There are two kinds of plan. A setup plan (save_setup_plan) sets up or customises the site")
        # After what they are told of start_plan, which it narrows.
        self.assertLess(text.index("propose them all as one plan with start_plan"), told)
        self.assertIn("always take a setup plan, never start_plan. When it isn't clear which", text)
        self.assertNotIn("two kinds of plan", instructions_for([], ["start_plan"]))


class SkillTestCase(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        create_mcp_roles()
        for email, roles in ((READER, [MCP_USER_ROLE]), (WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])):
            if not frappe.db.exists("User", email):
                make_user(email, roles)

    def setUp(self):
        frappe.set_user("Administrator")
        frappe.db.savepoint("skill_test")

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="skill_test")
        super().tearDown()


class TestServingSkills(SkillTestCase):
    def test_each_type_reaches_the_client(self):
        make_skill(title="House rules", slug="test-house-rules", skill_type=INSTRUCTIONS, content="Be brief.")
        make_skill(
            title="Timesheet guide",
            slug="test-timesheet-guide",
            skill_type=RESOURCE,
            description="How to log time.",
            content="# Timesheets\n",
        )
        make_skill(
            title="Weekly summary",
            slug="test-weekly-summary",
            skill_type=PROMPT,
            content="Summarise {{project}}.",
            arguments=[{"argument_name": "project", "description": "The project", "required": 1}],
        )
        server = server_as(READER)

        instructions = rpc(server, "initialize")["result"]["instructions"]
        self.assertIn("call get_user_defaults first", instructions)  # the standard skill, first
        self.assertLess(instructions.index("call get_user_defaults first"), instructions.index("Be brief."))
        # The guides are listed by slug, with when to use each, for get_skill.
        self.assertIn("- test-timesheet-guide: How to log time.", instructions)

        [resource] = [r for r in rpc(server, "resources/list")["result"]["resources"] if r["name"].startswith("test-")]
        self.assertEqual(resource["uri"], "erp://rtcamp/skills/test-timesheet-guide")
        self.assertEqual(resource["description"], "How to log time.")
        contents = rpc(server, "resources/read", {"uri": resource["uri"]})["result"]["contents"]
        self.assertEqual(contents[0]["text"], "# Timesheets\n")

        prompts = {p["name"]: p for p in rpc(server, "prompts/list")["result"]["prompts"]}
        self.assertEqual(
            prompts["test-weekly-summary"]["arguments"],
            [{"name": "project", "required": True, "description": "The project"}],
        )
        result = rpc(server, "prompts/get", {"name": "test-weekly-summary", "arguments": {"project": "Atlas"}})
        self.assertEqual(result["result"]["messages"][0]["content"]["text"], "Summarise Atlas.")

    def test_get_skill_reads_a_guide_the_user_gets(self):
        make_skill(title="Guide", slug="test-guide", skill_type=RESOURCE, content="# Guide\n")
        make_skill(title="Writers", slug="test-writers", skill_type=RESOURCE, roles=[{"role": MCP_WRITE_ROLE}])
        # Called directly: a call through the server commits, and this test's records must not be.
        frappe.set_user(READER)
        with patch.dict("rtcamp_mcp.mcp.registry._registries", clear=True):
            self.assertEqual(
                GetSkill().execute(slug="test-guide"), {"slug": "test-guide", "title": "Guide", "content": "# Guide\n"}
            )
            for slug in ("test-writers", "no-such-guide"):
                with self.assertRaisesRegex(frappe.ValidationError, f"There is no guide named {slug}.*test-guide"):
                    GetSkill().execute(slug=slug)

    def test_a_guides_parts_are_offered_with_it_and_not_listed(self):
        guide = make_skill(title="Guide", slug="test-guide", skill_type=RESOURCE, content="# Guide\n")
        make_skill(title="Fields", slug="test-guide-fields", skill_type=RESOURCE, part_of=guide.name)
        make_skill(
            title="Writers",
            slug="test-guide-writers",
            skill_type=RESOURCE,
            part_of=guide.name,
            roles=[{"role": MCP_WRITE_ROLE}],
        )
        server = server_as(READER)
        # Only the guide is listed, in every conversation; a part is a resource like any guide.
        instructions = rpc(server, "initialize")["result"]["instructions"]
        self.assertIn("- test-guide: Use when testing.", instructions)
        self.assertNotIn("test-guide-fields", instructions)
        uris = [r["uri"] for r in rpc(server, "resources/list")["result"]["resources"]]
        self.assertIn("erp://rtcamp/skills/test-guide-fields", uris)

        # Called directly: a call through the server commits, and this test's records must not be.
        with patch.dict("rtcamp_mcp.mcp.registry._registries", clear=True):
            self.assertEqual(
                GetSkill().execute(slug="test-guide")["parts"],
                [{"slug": "test-guide-fields", "description": "Use when testing."}],
            )
            self.assertEqual(GetSkill().execute(slug="test-guide-fields")["part_of"], "test-guide")
            frappe.set_user(WRITER)
            self.assertEqual(len(GetSkill().execute(slug="test-guide")["parts"]), 2)

        # A part goes only with its guide.
        frappe.set_user("Administrator")
        guide.enabled = 0
        guide.save()
        self.assertNotIn(
            "erp://rtcamp/skills/test-guide-fields",
            [r["uri"] for r in rpc(server_as(READER), "resources/list")["result"]["resources"]],
        )
        with patch.dict("rtcamp_mcp.mcp.registry._registries", clear=True):
            with self.assertRaisesRegex(frappe.ValidationError, "There is no guide named test-guide-fields"):
                GetSkill().execute(slug="test-guide-fields")

    def test_a_part_belongs_to_a_guide_that_stays_one(self):
        guide = make_skill(title="Guide", slug="test-guide", skill_type=RESOURCE)
        prompt = make_skill(title="Prompt", slug="test-prompt", skill_type=PROMPT)
        part = make_skill(title="Part", slug="test-guide-part", skill_type=RESOURCE, part_of=guide.name)
        other = make_skill(title="Other", slug="test-other", skill_type=RESOURCE)
        with self.assertRaises(frappe.ValidationError):
            make_skill(title="Lost", slug="test-lost", skill_type=RESOURCE, part_of="no-such-guide")
        for part_of in (prompt.name, part.name, other.name):
            other.reload()
            other.part_of = part_of
            with self.assertRaisesRegex(frappe.ValidationError, "Part of must be a guide"):
                other.save()
        # Only a guide has parts; a prompt's Part of is dropped.
        self.assertIsNone(make_skill(title="P", slug="test-p", skill_type=PROMPT, part_of=guide.name).part_of)

        # A guide with parts may change its slug, but stays a guide, not a part, and is kept.
        guide.slug = "test-renamed"
        guide.save()
        self.assertEqual([skill.slug for skill in guide_parts(load_skills(), "test-renamed")], ["test-guide-part"])
        guide.skill_type = PROMPT
        with self.assertRaisesRegex(frappe.ValidationError, "test-guide-part are parts of this guide"):
            guide.save()
        guide.reload()
        guide.part_of = make_skill(title="Second", slug="test-second", skill_type=RESOURCE).name
        with self.assertRaisesRegex(frappe.ValidationError, "has parts of its own"):
            guide.save()
        guide.reload()
        with self.assertRaises(frappe.LinkExistsError):
            guide.delete()

    def test_disabled_skills_are_not_served(self):
        make_skill(title="Guide", slug="test-off", skill_type=RESOURCE, enabled=0)
        uris = [r["uri"] for r in rpc(server_as(READER), "resources/list")["result"]["resources"]]
        self.assertNotIn("erp://rtcamp/skills/test-off", uris)

    def test_a_skill_with_roles_goes_only_to_users_with_them(self):
        make_skill(title="Writers", slug="test-writers", skill_type=RESOURCE, roles=[{"role": MCP_WRITE_ROLE}])
        uri = "erp://rtcamp/skills/test-writers"

        reader = server_as(READER)
        self.assertNotIn(uri, [r["uri"] for r in rpc(reader, "resources/list")["result"]["resources"]])
        self.assertEqual(rpc(reader, "resources/read", {"uri": uri})["error"]["code"], -32002)

        writer = server_as(WRITER)
        self.assertEqual(rpc(writer, "resources/read", {"uri": uri})["result"]["contents"][0]["text"], "Text.")

    def test_saving_a_skill_has_every_worker_load_the_skills_again(self):
        frappe.db.after_commit.reset()  # what earlier tests left, as a savepoint rollback keeps it
        with patch("rtcamp_mcp.crema.doctype.crema_skill.crema_skill.bump_registry_version") as bump:
            skill = make_skill(title="Guide", slug="test-bump", skill_type=RESOURCE)
            skill.delete()
            bump.assert_not_called()  # only once the change is committed
            frappe.db.after_commit.run()
        self.assertEqual(bump.call_count, 2)


class TestStandardSkills(SkillTestCase):
    def standard(self, slug: str):
        return frappe.get_doc(SKILL_DOCTYPE, {"slug": slug})

    def test_sync_adds_and_updates_standard_skills(self):
        with skill_folder({"test-guide.md": GUIDE, "test-summary.md": SUMMARY}) as folders:
            sync_standard_skills(folders)
            guide = self.standard("test-guide")
            self.assertEqual((guide.is_standard, guide.app, guide.customised, guide.version), (1, APP, 0, 1))
            summary = self.standard("test-summary")
            self.assertEqual([row.role for row in summary.roles], [MCP_WRITE_ROLE])
            self.assertEqual([row.argument_name for row in summary.arguments], ["project", "week"])

            write_files(folders[0][1], {"test-guide.md": GUIDE.replace("Log time daily.", "Log time hourly.")})
            sync_standard_skills(folders)
            guide = self.standard("test-guide")
            self.assertIn("Log time hourly.", guide.content)
            self.assertEqual(guide.version, 2)

            sync_standard_skills(folders)  # nothing changed: nothing saved
            self.assertEqual(self.standard("test-guide").version, 2)

    def test_a_part_is_synced_after_its_guide_and_deleted_before_it(self):
        # Its file comes first by name, but names a guide that must be there.
        with skill_folder({"test-a-part.md": GUIDE_PART, "test-guide.md": GUIDE}) as folders:
            sync_standard_skills(folders)
            self.assertEqual(self.standard("test-a-part").part_of, self.standard("test-guide").name)
            # The files are gone: the guide can be deleted once its part is.
            for name in ("test-a-part.md", "test-guide.md"):
                (folders[0][1] / name).unlink()
            sync_standard_skills(folders)
        self.assertFalse(frappe.db.exists(SKILL_DOCTYPE, {"slug": ["in", ["test-a-part", "test-guide"]]}))

    def test_disabling_or_changing_roles_is_kept_by_the_sync(self):
        with skill_folder({"test-guide.md": GUIDE}) as folders:
            sync_standard_skills(folders)
            guide = self.standard("test-guide")
            guide.enabled = 0
            guide.append("roles", {"role": MCP_WRITE_ROLE})
            guide.save()
            self.assertEqual((guide.customised, guide.version), (0, 1))

            write_files(folders[0][1], {"test-guide.md": GUIDE.replace("daily", "hourly")})
            sync_standard_skills(folders)
            guide = self.standard("test-guide")
            self.assertIn("hourly", guide.content)
            self.assertEqual((guide.enabled, [row.role for row in guide.roles]), (0, [MCP_WRITE_ROLE]))

    def test_an_edited_standard_skill_is_customised_until_reset(self):
        with skill_folder({"test-guide.md": GUIDE}) as folders:
            sync_standard_skills(folders)
            guide = self.standard("test-guide")
            guide.content = "Our own rules."
            guide.save()
            self.assertEqual((guide.customised, guide.version), (1, 2))

            write_files(folders[0][1], {"test-guide.md": GUIDE.replace("daily", "hourly")})
            sync_standard_skills(folders)
            self.assertEqual(self.standard("test-guide").content, "Our own rules.")

            guide = self.standard("test-guide")
            guide.reset_to_standard()
            guide = self.standard("test-guide")
            self.assertIn("Log time hourly.", guide.content)
            self.assertEqual(guide.customised, 0)

    def test_a_skill_whose_file_is_gone_is_deleted_unless_customised(self):
        with skill_folder({"test-guide.md": GUIDE, "test-rules.md": RULES}) as folders:
            sync_standard_skills(folders)
            rules = self.standard("test-rules")
            rules.content = "Our own rules."
            rules.save()

            (folders[0][1] / "test-guide.md").unlink()
            (folders[0][1] / "test-rules.md").unlink()
            sync_standard_skills(folders)

        self.assertFalse(frappe.db.exists(SKILL_DOCTYPE, {"slug": "test-guide"}))
        rules = self.standard("test-rules")
        self.assertEqual((rules.is_standard, rules.app, rules.customised), (0, None, 0))
        self.assertEqual(rules.content, "Our own rules.")

    def test_an_admins_skill_keeps_its_slug(self):
        make_skill(title="Mine", slug="test-guide", skill_type=RESOURCE, content="Mine.")
        with skill_folder({"test-guide.md": GUIDE}) as folders, patch("frappe.log_error") as log_error:
            sync_standard_skills(folders)
        self.assertEqual(self.standard("test-guide").content, "Mine.")
        log_error.assert_called_once()

    def test_a_skill_that_fails_validation_is_logged_and_the_rest_synced(self):
        bad = "---\ntitle: Bad\ntype: prompt\n---\nUses {{missing}}.\n"
        with skill_folder({"test-bad.md": bad, "test-guide.md": GUIDE}) as folders, patch("frappe.log_error") as log:
            sync_standard_skills(folders)
        self.assertFalse(frappe.db.exists(SKILL_DOCTYPE, {"slug": "test-bad"}))
        self.assertTrue(frappe.db.exists(SKILL_DOCTYPE, {"slug": "test-guide"}))
        log.assert_called_once_with("MCP skill test-bad was not added")

    def test_find_standard_skill_reads_the_apps_file(self):
        with skill_folder({"test-guide.md": GUIDE}):
            self.assertEqual(find_standard_skill("test-guide", APP).title, "Timesheet guide")
            self.assertIsNone(find_standard_skill("test-guide", "other_app"))
