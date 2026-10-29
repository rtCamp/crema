"""Applying a setup plan one section at a time (mcp/setup_runs.py): prerequisites, the order of
sections, and running a section's changes as far as each call goes.

The changes are to the document tools' test DocTypes: orders, named by the ERP, and templates, named
by hand. Each change runs and commits in a call of its own, so the fixtures are committed in
setUpClass and deleted by a class cleanup.
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp import plans
from crema.mcp.settings import request_timeout
from crema.mcp.setup_plans import APPLIED, FAILED, PARTLY_APPLIED, SKIPPED
from crema.mcp.setup_runs import (
    DONE,
    READY,
    WAITING,
    check_section_ready,
    plan_prerequisites,
    run_section,
    running_approval,
    section_plan,
    section_run,
    section_states,
    skip_section,
    start_section_run,
)
from crema.mcp.tools.documents import CreateDocument
from crema.tests.test_document_tools import (
    CLERK_ROLE,
    ORDER,
    TEMPLATE,
    delete_test_records,
    make_doctypes,
)
from crema.tests.test_mcp import delete_call_logs, make_user, mcp_settings
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETUP_CHANGE_DOCTYPE,
    SETUP_PLAN_DOCTYPE,
    SETUP_REQUIREMENT_DOCTYPE,
    SETUP_SECTION_DOCTYPE,
    SETUP_STEP_DOCTYPE,
)

PLANNER = "mcp-runs-planner@example.com"
# A planner without the role that may create orders and templates.
NEWCOMER = "mcp-runs-newcomer@example.com"
USERS = (PLANNER, NEWCOMER)
PLAN_TITLE = "crema runs test"
SECTIONS = ("Orders", "Templates", "Follow-ups")


def change(doctype: str, values: dict, **arguments) -> dict:
    return {"tool": "create_document", "arguments": json.dumps({"doctype": doctype, "values": values, **arguments})}


def make_plan(*steps: tuple) -> str:
    """A plan with the test sections, and these steps: (step ID, section, DocType, changes)."""
    plan = frappe.get_doc(
        {
            "doctype": SETUP_PLAN_DOCTYPE,
            # A title of its own: no two plans share one.
            "title": f"{PLAN_TITLE} {frappe.generate_hash(length=8)}",
            "sections": [{"section": section} for section in SECTIONS],
            "requirements": [{"requirement_id": "R-01", "requirement": "Orders and templates"}],
        }
    ).insert(ignore_permissions=True)
    for position, (step_id, section, doctype, changes) in enumerate(steps, 1):
        frappe.get_doc(
            {
                "doctype": SETUP_STEP_DOCTYPE,
                "plan": plan.name,
                "step_id": step_id,
                "summary": f"{doctype}: {len(changes)}",
                "section": section,
                "position": position,
                "target_doctype": doctype,
                "changes": changes,
            }
        ).insert(ignore_permissions=True)
    frappe.db.commit()  # nosemgrep
    return plan.name


def rows(plan: str, step_id: str) -> list:
    step = frappe.get_doc(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": step_id})
    return [step, *step.changes]


class TestSetupRuns(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))

        create_mcp_roles()
        frappe.get_doc({"doctype": "Role", "role_name": CLERK_ROLE}).insert(ignore_permissions=True)
        make_doctypes()
        make_user(PLANNER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE, CLERK_ROLE])
        make_user(NEWCOMER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE])
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        plans_made = frappe.get_all(SETUP_PLAN_DOCTYPE, {"title": ["like", f"{PLAN_TITLE}%"]}, pluck="name")
        if plans_made:
            steps = frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": ("in", plans_made)}, pluck="name")
            if steps:
                frappe.db.delete(SETUP_CHANGE_DOCTYPE, {"parent": ("in", steps)})
                frappe.db.delete(SETUP_STEP_DOCTYPE, {"name": ("in", steps)})
            for doctype in (SETUP_SECTION_DOCTYPE, SETUP_REQUIREMENT_DOCTYPE):
                frappe.db.delete(doctype, {"parent": ("in", plans_made)})
            frappe.db.delete(SETUP_PLAN_DOCTYPE, {"name": ("in", plans_made)})
            frappe.db.delete("DocShare", {"share_doctype": SETUP_PLAN_DOCTYPE, "share_name": ("in", plans_made)})
        for email in USERS:
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        delete_test_records()

    def setUp(self):
        frappe.set_user(PLANNER)

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def approve(self, plan: str, section: str) -> plans.Plan:
        """Approve the section's changes, as the user does on its preview."""
        check_section_ready(plan, section)
        return start_section_run(plan, section, *section_plan(plan, section))

    def apply(self, plan: str, section: str) -> dict:
        self.approve(plan, section)
        return run_section(CreateDocument(), plan, section)

    def test_prerequisites_name_the_roles_and_site_settings_the_plan_needs(self):
        script = {"doctype": "Server Script", "values": {"script_type": "API", "api_method": "ping", "script": "x"}}
        plan = make_plan(
            ("S-01", "Orders", ORDER, [change(ORDER, {"customer_name": "Acme"})]),
            ("S-02", "Templates", "Server Script", [{"tool": "create_document", "arguments": json.dumps(script)}]),
        )
        # A planner the plan is shared with, without the roles its changes need.
        frappe.share.add(SETUP_PLAN_DOCTYPE, plan, NEWCOMER, write=1)
        frappe.set_user(NEWCOMER)
        with patch("crema.mcp.setup_runs.is_safe_exec_enabled", return_value=False):
            needs = plan_prerequisites(plan)
        self.assertFalse(needs["met"])
        self.assertIn(
            {"doctype": ORDER, "permission": "create", "roles": [CLERK_ROLE, "System Manager"]}, needs["roles"]
        )
        self.assertIn({"doctype": "Server Script", "permission": "create", "roles": ["Script Manager"]}, needs["roles"])
        self.assertEqual([item["setting"] for item in needs["site_settings"]], ["server_script_enabled"])
        with self.assertRaises(frappe.PermissionError) as refused:
            check_section_ready(plan, "Orders")
        self.assertIn(f"To create {ORDER}, one of these roles: {CLERK_ROLE}, System Manager.", str(refused.exception))

        frappe.set_user(PLANNER)
        with patch("crema.mcp.setup_runs.is_safe_exec_enabled", return_value=True):
            self.assertEqual(
                plan_prerequisites(plan)["roles"],
                [{"doctype": "Server Script", "permission": "create", "roles": ["Script Manager"]}],
            )

    def test_sections_are_applied_in_order_and_may_be_skipped(self):
        plan = make_plan(
            ("S-01", "Orders", ORDER, [change(ORDER, {"customer_name": "A"}), change(ORDER, {"customer_name": "B"})]),
            ("S-02", "Templates", TEMPLATE, [change(TEMPLATE, {"subject": "Hi"}, name="Skip test")]),
        )
        states = {item["section"]: item["state"] for item in section_states(plan)}
        self.assertEqual(states, {"Orders": READY, "Templates": WAITING, "Follow-ups": DONE})
        with self.assertRaises(frappe.ValidationError) as refused:
            check_section_ready(plan, "Templates")
        self.assertIn("Apply or skip Orders first", str(refused.exception))

        skipped = skip_section(plan, "Orders")
        self.assertEqual(
            [(item["change"], item["status"]) for item in skipped], [("S-01.1", "Proposed"), ("S-01.2", "Proposed")]
        )
        step, *changes = rows(plan, "S-01")
        self.assertEqual((step.status, {row.status for row in changes}), (SKIPPED, {SKIPPED}))
        states = {item["section"]: item["state"] for item in section_states(plan)}
        self.assertEqual((states["Orders"], states["Templates"]), (DONE, READY))
        self.assertRaises(frappe.ValidationError, check_section_ready, plan, "Orders")

    def test_a_section_runs_its_changes_and_records_each(self):
        plan = make_plan(
            ("S-01", "Orders", ORDER, [change(ORDER, {"customer_name": "A"}), change(ORDER, {"customer_name": "B"})]),
            # An earlier section's record, once applied, and one of the same run.
            ("S-02", "Templates", TEMPLATE, [change(TEMPLATE, {"subject": "{{S-01.2.name}}"}, name="Runs test")]),
            ("S-03", "Follow-ups", ORDER, [change(ORDER, {"customer_name": "C", "previous_order": "{{S-01.1.name}}"})]),
            ("S-04", "Follow-ups", ORDER, [change(ORDER, {"customer_name": "D", "previous_order": "{{S-03.name}}"})]),
        )
        # More changes than a plan made with start_plan may hold.
        with mcp_settings(max_plan_steps=1):
            progress = self.apply(plan, "Orders")
        self.assertEqual((progress["status"], progress["done"], progress["of"]), (plans.FINISHED, 2, 2))
        step, first, second = rows(plan, "S-01")
        self.assertEqual((step.status, first.status, second.status), (APPLIED, APPLIED, APPLIED))
        self.assertEqual(frappe.db.get_value(ORDER, second.result_name, "customer_name"), "B")
        # Each change is a call of its tool, with its own change_id to undo it by.
        logged = frappe.get_all(
            ACTION_LOG_DOCTYPE, {"confirmation": first.change_id}, ["tool", "result", "ref_doctype", "undo"]
        )
        self.assertEqual(
            (logged[0].tool, logged[0].result, logged[0].ref_doctype), ("create_document", "Success", ORDER)
        )
        self.assertTrue(logged[0].undo)

        self.apply(plan, "Templates")
        self.assertEqual(frappe.db.get_value(TEMPLATE, "Runs test", "subject"), second.result_name)

        self.apply(plan, "Follow-ups")
        third, fourth = rows(plan, "S-03")[1], rows(plan, "S-04")[1]
        self.assertEqual(frappe.db.get_value(ORDER, third.result_name, "previous_order"), first.result_name)
        self.assertEqual(frappe.db.get_value(ORDER, fourth.result_name, "previous_order"), third.result_name)
        self.assertEqual({item["state"] for item in section_states(plan)}, {DONE})

    def test_what_a_change_cant_do_is_named_by_its_step(self):
        plan = make_plan(
            ("S-01", "Orders", ORDER, [change(ORDER, {"customer_name": "A"}), change(ORDER, {"amount": "lots"})]),
            ("S-02", "Templates", TEMPLATE, [change(TEMPLATE, {"subject": "{{S-01.1.name}}"}, name="Not yet")]),
        )
        with self.assertRaises(frappe.ValidationError) as refused:
            section_plan(plan, "Orders")
        self.assertIn("S-01.2: Amount takes a number.", str(refused.exception))
        with self.assertRaises(frappe.ValidationError) as refused:
            section_plan(plan, "Templates")
        self.assertIn("S-01.1 isn't applied, so its record's name isn't known yet.", str(refused.exception))

    def test_a_run_stops_at_a_failure_and_a_new_approval_goes_on(self):
        changes = [
            change(TEMPLATE, {"subject": "One"}, name="Fail one"),
            change(TEMPLATE, {"subject": "Two"}, name="Fail two"),
        ]
        plan = make_plan(("S-01", "Orders", TEMPLATE, changes))
        self.approve(plan, "Orders")
        # Taken between approval and run.
        frappe.get_doc({"doctype": TEMPLATE, "subject": "Taken"}).insert(set_name="Fail two", ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

        progress = run_section(CreateDocument(), plan, "Orders")
        self.assertEqual((progress["status"], progress["done"]), (plans.STOPPED, 1))
        step, first, second = rows(plan, "S-01")
        self.assertEqual((step.status, first.status, second.status), (PARTLY_APPLIED, APPLIED, FAILED))
        self.assertTrue(second.error)

        frappe.delete_doc(TEMPLATE, "Fail two", ignore_permissions=True)
        frappe.db.commit()  # nosemgrep
        self.assertEqual(section_plan(plan, "Orders")[2], ["S-01.2"])
        self.assertEqual(self.apply(plan, "Orders")["status"], plans.FINISHED)
        self.assertEqual(rows(plan, "S-01")[0].status, APPLIED)
        self.assertEqual(frappe.db.get_value(TEMPLATE, "Fail two", "subject"), "Two")

    def test_a_call_stops_once_its_time_is_up_and_the_next_goes_on(self):
        values = [{"customer_name": name} for name in ("A", "B", "C")]
        plan = make_plan(("S-01", "Orders", ORDER, [change(ORDER, value) for value in values]))
        self.approve(plan, "Orders")
        with patch("crema.mcp.setup_runs.plan_run_seconds", return_value=0):
            progress = run_section(CreateDocument(), plan, "Orders")
            # At least one change a call, so each call gets somewhere.
            self.assertEqual((progress["status"], progress["done"]), ("running", 1))
            self.assertTrue(running_approval(plan, "Orders"))

            # While it runs, its steps wait.
            step = frappe.get_doc(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": "S-01"})
            step.summary = "Changed"
            with self.assertRaises(frappe.ValidationError) as refused:
                step.save()
            self.assertIn("Section Orders is being applied", str(refused.exception))

            self.assertEqual(run_section(CreateDocument(), plan, "Orders")["done"], 2)
            self.assertEqual(run_section(CreateDocument(), plan, "Orders")["status"], plans.FINISHED)
        self.assertIsNone(running_approval(plan, "Orders"))
        self.assertEqual(rows(plan, "S-01")[0].status, APPLIED)

    def test_a_change_a_killed_call_left_runs_again_once_that_call_is_over(self):
        plan = make_plan(("S-01", "Orders", ORDER, [change(ORDER, {"customer_name": "Killed"})]))
        run = self.approve(plan, "Orders")
        # As a call ended by the web server mid-change leaves it: claimed, and rolled back.
        plans.claim(run, run.steps[0])
        with self.assertRaises(frappe.ValidationError) as refused:
            run_section(CreateDocument(), plan, "Orders")
        self.assertIn("S-01 is being applied by another call already.", str(refused.exception))

        key = plans.claim_key(run, run.steps[0])
        frappe.cache.expire(key, plans.CLAIM_SECONDS - request_timeout() - 1)
        self.assertEqual(run_section(CreateDocument(), plan, "Orders")["status"], plans.FINISHED)
        self.assertEqual(frappe.db.count(ORDER, {"customer_name": "Killed"}), 1)
        self.assertEqual(section_run(plan, "Orders")[0].status, plans.FINISHED)
