# Copyright (c) 2026, rtCamp and Contributors
# See license.txt

"""Crema Setup Plan and Crema Setup Step records: what may be saved, whoever saves them, and that applied
changes are kept until they are reverted.

The steps' changes are to Frappe's own DocTypes, so the tests need no other app. Nothing is applied:
a change is marked applied as the planner would. Each test runs inside a savepoint that is rolled
back after it.
"""

import json

import frappe
from frappe.permissions import get_doctype_roles
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from rtcamp_mcp.mcp.setup_plans import APPLIED, MANUAL, NEEDS_DEVELOPMENT, plan_sections
from rtcamp_mcp.utils.contants import MCP_PLANNER_ROLE, SETUP_CHANGE_DOCTYPE, SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE

# The sections the AI chose for the test plan, in order.
SECTIONS = ("Settings", "Masters", "Custom Fields", "Scripts")


def make_plan(**values) -> str:
    return (
        frappe.get_doc(
            {
                "doctype": SETUP_PLAN_DOCTYPE,
                # A title of its own: no two plans share one.
                "title": f"Test plan {frappe.generate_hash(length=8)}",
                "client": "Acme",
                "sections": [{"section": section} for section in SECTIONS],
                "requirements": [
                    {"requirement_id": "R-01", "requirement": "Follow up", "quote": "We follow up", "page": "2"},
                    {"requirement_id": "R-02", "requirement": "Weekly digest", "page": "3"},
                ],
            }
            | values
        )
        .insert()
        .name
    )


def change(doctype: str = "ToDo", tool: str = "create_document", requirement_id: str = "R-01", **values) -> dict:
    arguments = {"doctype": doctype, "values": values or {"description": "Follow up"}}
    return {"tool": tool, "requirement_id": requirement_id, "arguments": json.dumps(arguments)}


def step(plan: str, step_id: str = "S-01", section: str = "Masters", position: int = 1, **values):
    return frappe.get_doc(
        {
            "doctype": SETUP_STEP_DOCTYPE,
            "plan": plan,
            "step_id": step_id,
            "summary": f"Step {step_id}",
            "section": section,
            "position": position,
            "kind": "Change",
            "target_doctype": "ToDo",
            "changes": [change()],
        }
        | values
    )


class TestCremaSetupStep(IntegrationTestCase):
    def setUp(self):
        self.plan = make_plan()

    def assertRefused(self, doc, message: str):
        with self.assertRaises(frappe.ValidationError) as refused:
            doc.save()
        self.assertIn(message, str(refused.exception))

    def test_a_step_names_only_requirements_the_plan_lists(self):
        saved = step(self.plan, requirement_ids=" R-01,R-02 ").insert()
        self.assertEqual(saved.requirement_ids, "R-01, R-02")
        self.assertRefused(
            step(self.plan, "S-02", requirement_ids="R-01, R-09"), "names requirements the plan doesn't list: R-09."
        )
        self.assertRefused(step(self.plan, "S-02", changes=[change(requirement_id="R-08")]), "R-08")

    def test_a_step_id_is_unique_in_its_plan(self):
        step(self.plan).insert()
        self.assertRefused(step(self.plan), "The plan has a step S-01 already.")
        self.assertRefused(step(self.plan, "Step 2"), "Step ID Step 2 must be S and a number, e.g. S-07.")
        step(make_plan(), "S-01").insert()  # another plan's

    def test_every_change_is_to_the_steps_doctype(self):
        self.assertRefused(
            step(self.plan, changes=[change(), change("Note", title="x")]),
            "Change 2 of step S-01 is to Note: every change of the step is to ToDo.",
        )
        self.assertRefused(
            step(self.plan, changes=[{"tool": "create_document", "arguments": "[1, 2]"}]),
            "Change 1 of step S-01: its arguments must be a JSON object.",
        )
        self.assertRefused(step(self.plan, target_doctype=None), "it needs the DocType they are to.")
        saved = step(self.plan).insert()
        # Laid out alike, whoever wrote them.
        self.assertEqual(
            saved.changes[0].arguments,
            json.dumps({"doctype": "ToDo", "values": {"description": "Follow up"}}, indent=1),
        )

    def test_a_step_is_in_one_of_its_plans_sections(self):
        self.assertRefused(step(self.plan, section="Billing"), "Step S-01: the plan has no section Billing.")
        step(self.plan, section=" Scripts ").insert()

    def test_a_settings_page_is_updated(self):
        settings = {"section": "Settings", "target_doctype": "System Settings"}
        self.assertRefused(
            step(self.plan, **settings, changes=[change("System Settings", float_precision="3")]),
            "System Settings is a settings page, changed with update_document.",
        )
        step(
            self.plan, **settings, changes=[change("System Settings", "update_document", float_precision="3")]
        ).insert()

    def test_a_new_client_script_is_enabled_unless_the_change_says_otherwise(self):
        def script(**values):
            values = {"dt": "ToDo", "script": "frappe.ui.form.on('ToDo', {});", **values}
            arguments = {"doctype": "Client Script", "values": values, "name": "ToDo - Test"}
            return {"tool": "create_document", "arguments": json.dumps(arguments)}

        saved = step(self.plan, target_doctype="Client Script", changes=[script(), script(enabled=0)]).insert()
        enabled = [json.loads(row.arguments)["values"]["enabled"] for row in saved.changes]
        self.assertEqual(enabled, [1, 0])
        # As the AI proposed it, so it isn't counted as an edit.
        self.assertEqual(saved.changes[0].edited, 0)

    def test_manual_and_development_steps_have_instructions_and_no_changes(self):
        for kind in (MANUAL, NEEDS_DEVELOPMENT):
            self.assertRefused(step(self.plan, kind=kind), "so the planner makes no changes for it")
            self.assertRefused(step(self.plan, kind=kind, changes=[]), "so it needs instructions.")
        step(self.plan, kind=MANUAL, changes=[], target_doctype=None, instructions="Set the naming series.").insert()
        self.assertRefused(step(self.plan, "S-02", changes=[]), "Step S-02 makes changes, so it needs at least one.")

    def test_changes_use_only_records_earlier_steps_make(self):
        step(self.plan, "S-01", position=1).insert()
        step(self.plan, "S-02", position=2, changes=[change(), change()]).insert()
        later = step(self.plan, "S-05", "Scripts", position=0).insert()

        def using(*references: str, step_id: str = "S-03"):
            values = {"description": " ".join(references)}
            return step(self.plan, step_id, "Custom Fields", position=3, changes=[change(**values)])

        using("{{S-01.name}}", "{{S-02.2.name}}", "{{ S-02.1.description }}", step_id="S-04").insert()
        self.assertRefused(using("{{S-02.name}}"), "S-02 makes 2 records: say which, e.g. {{S-02.1.name}}.")
        self.assertRefused(using("{{S-02.3.name}}"), "S-02 has no change 3.")
        self.assertRefused(using("{{S-09.name}}"), "S-09 isn't an earlier step of the plan.")
        # A later section is applied after, whatever the position.
        self.assertRefused(using("{{S-05.name}}"), "S-05 is applied after S-03.")
        later.set("changes", [change(description="{{S-05.name}}")])
        self.assertRefused(later, "Change 1 can use only the changes of its step before it, not S-05.")
        # A change of the step before it is made first.
        later.reload()
        later.set("changes", [change(), change(description="{{S-05.1.name}}"), change(description="{{S-05.3.name}}")])
        self.assertRefused(
            later,
            "Step S-05 uses records it can't: Change 3 can use only the changes of its step before it, not S-05.3.",
        )
        later.reload()
        later.set("changes", [change(), change(description="{{S-05.1.name}}")])
        later.save()
        step(self.plan, "S-06", kind=MANUAL, changes=[], target_doctype=None, instructions="By hand.").insert()
        self.assertRefused(using("{{S-06.name}}"), "S-06 makes no changes.")

    def test_a_step_another_uses_stays_before_it(self):
        used = step(self.plan, "S-01", position=1).insert()
        step(self.plan, "S-02", "Custom Fields", position=1, changes=[change(description="{{S-01.name}}")]).insert()

        used.section = "Scripts"
        self.assertRefused(used, "Step S-02 uses records it can't: S-01 is applied after S-02.")
        used.reload()
        used.step_id = "S-09"
        self.assertRefused(used, "S-01 isn't an earlier step of the plan.")
        used.reload()
        used.append("changes", change())
        self.assertRefused(used, "S-01 makes 2 records: say which")
        with self.assertRaises(frappe.ValidationError) as refused:
            frappe.delete_doc(SETUP_STEP_DOCTYPE, used.name)
        self.assertIn("Steps S-02 use the records of step S-01: change them first.", str(refused.exception))

        # Still applied before the step that uses it.
        used.reload()
        used.section, used.position = "Settings", 5
        used.save()

    def test_edits_to_what_the_ai_proposed_are_tracked(self):
        saved = step(self.plan).insert()
        row = saved.changes[0]
        self.assertEqual((json.loads(row.proposed_arguments), row.edited), (json.loads(row.arguments), 0))

        row.arguments = json.dumps({"doctype": "ToDo", "values": {"description": "Call back"}})
        saved.save()
        self.assertEqual(saved.changes[0].edited, 1)
        # The same arguments, laid out otherwise, aren't an edit.
        saved.changes[0].arguments = json.dumps({"values": {"description": "Follow up"}, "doctype": "ToDo"})
        saved.save()
        self.assertEqual(saved.changes[0].edited, 0)

    def test_an_applied_change_is_kept_until_it_is_reverted(self):
        saved = step(self.plan, changes=[change(), change(description="Second")]).insert()
        frappe.db.set_value(SETUP_CHANGE_DOCTYPE, saved.changes[0].name, "status", APPLIED)
        saved.reload()

        saved.changes[0].arguments = json.dumps({"doctype": "ToDo", "values": {"description": "Other"}})
        self.assertRefused(saved, "Change 1 of step S-01 is applied: revert it before changing or removing it.")
        saved.reload()
        saved.changes = saved.changes[1:]
        self.assertRefused(saved, "Change 1 of step S-01 is applied")
        saved.reload()
        saved.section = "Scripts"
        self.assertRefused(saved, "Step S-01 has changes that are applied: revert them first.")

        saved.reload()  # a change not applied may still be edited
        saved.changes[1].arguments = json.dumps({"doctype": "ToDo", "values": {"description": "Third"}})
        saved.save()

        self.assertRaises(frappe.ValidationError, frappe.delete_doc, SETUP_STEP_DOCTYPE, saved.name)
        with self.assertRaises(frappe.ValidationError) as refused:
            frappe.delete_doc(SETUP_PLAN_DOCTYPE, self.plan)
        self.assertIn("Steps S-01 are applied: revert them before deleting the plan.", str(refused.exception))


class TestCremaSetupPlan(IntegrationTestCase):
    def test_no_two_plans_share_a_title(self):
        title = frappe.get_doc(SETUP_PLAN_DOCTYPE, make_plan()).title
        with self.assertRaises(frappe.ValidationError) as refused:
            make_plan(title=f" {title} ")
        self.assertIn(f"There is already a setup plan titled {title}", str(refused.exception))
        other = frappe.get_doc(SETUP_PLAN_DOCTYPE, make_plan())
        other.title = title
        self.assertRaises(frappe.ValidationError, other.save)

        # Plans that shared a title before it was checked may still be revised.
        other.reload()
        frappe.db.set_value(SETUP_PLAN_DOCTYPE, other.name, "title", title)
        other.reload()
        other.summary = "Revised"
        other.save()

    def test_sections_are_unique(self):
        with self.assertRaises(frappe.ValidationError) as refused:
            make_plan(sections=[{"section": "Masters"}, {"section": "Masters "}])
        self.assertIn("Section Masters is listed twice.", str(refused.exception))

    def test_a_section_with_steps_stays_and_its_steps_stay_in_order(self):
        plan = make_plan()
        step(plan, "S-01", "Masters").insert()
        step(plan, "S-02", "Custom Fields", changes=[change(description="{{S-01.name}}")]).insert()
        doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, plan)
        doc.sections = [row for row in doc.sections if row.section != "Masters"]
        with self.assertRaises(frappe.ValidationError) as refused:
            doc.save()
        self.assertIn("Steps are in sections Masters, so they stay in the plan.", str(refused.exception))

        # Custom Fields first would apply S-02 before the record of S-01 it uses.
        doc.reload()
        doc.sections = sorted(doc.sections, key=lambda row: row.section != "Custom Fields")
        with self.assertRaises(frappe.ValidationError) as refused:
            doc.save()
        self.assertIn("S-01 is applied after S-02.", str(refused.exception))
        doc.reload()
        doc.sections = sorted(doc.sections, key=lambda row: row.section != "Scripts")  # moves no step it uses
        doc.save()
        self.assertEqual(plan_sections(plan), ["Scripts", "Settings", "Masters", "Custom Fields"])

    def test_planners_and_system_managers_keep_plans(self):
        for doctype in (SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE):
            for ptype in ("read", "create", "write", "delete"):
                self.assertEqual(set(get_doctype_roles(doctype, ptype)), {"System Manager", MCP_PLANNER_ROLE})

    def test_requirement_ids_are_unique(self):
        with self.assertRaises(frappe.ValidationError) as refused:
            make_plan(requirements=[{"requirement_id": "R-01", "requirement": "A"}] * 2)
        self.assertIn("Requirement R-01 is listed twice.", str(refused.exception))

    def test_a_requirement_a_step_meets_stays_in_the_plan(self):
        plan = make_plan()
        step(plan, changes=[change(requirement_id="R-02")]).insert()
        doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, plan)
        doc.requirements = doc.requirements[:1]
        with self.assertRaises(frappe.ValidationError) as refused:
            doc.save()
        self.assertIn("Steps meet requirements R-02, so they stay in the plan.", str(refused.exception))

    def test_deleting_a_plan_deletes_its_steps(self):
        plan = make_plan()
        used = step(plan).insert()
        name = used.name
        step(plan, "S-02", "Custom Fields", changes=[change(description="{{S-01.name}}")]).insert()
        # Whichever goes first, the step another uses or the one that uses it.
        frappe.db.set_value(SETUP_STEP_DOCTYPE, name, "creation", add_days(now_datetime(), 1), update_modified=False)
        frappe.delete_doc(SETUP_PLAN_DOCTYPE, plan)
        self.assertFalse(frappe.db.exists(SETUP_STEP_DOCTYPE, {"plan": plan}))
        self.assertFalse(frappe.db.exists(SETUP_STEP_DOCTYPE, name))
