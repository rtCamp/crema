"""Plans: two or more changes the user approves at once with start_plan, which run_plan then runs, as
far as the steps go.

They run on the record tools' test DocTypes (see test_document_tools). Each call commits, so the
fixtures are committed in setUpClass and deleted by a class cleanup.
"""

from unittest.mock import patch

import frappe
from frappe.model.meta import Meta
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp.plans import KEY_PREFIX, get_plan, plan_steps, save_plan
from crema.mcp.registry import get_server
from crema.mcp.tools.documents import CreateDocument
from crema.tests.test_document_tools import (
    CLERK,
    CLERK_ROLE,
    NO_WRITE_ROLE,
    ORDER,
    ORDER_ITEM,
    OUTSIDER,
    delete_test_records,
    make_doctypes,
    make_order,
)
from crema.tests.test_mcp import (
    call_tool,
    delete_call_logs,
    make_user,
    mcp_settings,
    rpc,
    tool_names,
    tools_switched_off,
)
from crema.utils.contants import ACTION_LOG_DOCTYPE, MCP_USER_ROLE, MCP_WRITE_ROLE

USERS = (CLERK, NO_WRITE_ROLE, OUTSIDER)
PLAN_TOOLS = {"start_plan", "run_plan"}


def create(customer_name: str, **values) -> dict:
    """A step that creates an order."""
    return {
        "tool": "create_document",
        "arguments": {"doctype": ORDER, "values": {"customer_name": customer_name, **values}},
    }


def update(name: str, **values) -> dict:
    return {"tool": "update_document", "arguments": {"doctype": ORDER, "name": name, "values": values}}


def submit(name: str) -> dict:
    return {"tool": "submit_document", "arguments": {"doctype": ORDER, "name": name}}


def cancel(name: str) -> dict:
    return {"tool": "cancel_document", "arguments": {"doctype": ORDER, "name": name}}


def delete(name: str) -> dict:
    return {"tool": "delete_document", "arguments": {"doctype": ORDER, "name": name}}


class TestPlans(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        delete_test_records()
        cls.plans = []
        cls.addClassCleanup(delete_test_records)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))
        cls.addClassCleanup(lambda: [frappe.cache.delete_value(KEY_PREFIX + plan_id) for plan_id in cls.plans])

        create_mcp_roles()
        frappe.get_doc({"doctype": "Role", "role_name": CLERK_ROLE}).insert(ignore_permissions=True)
        make_doctypes()
        make_user(CLERK, [MCP_USER_ROLE, MCP_WRITE_ROLE, CLERK_ROLE])
        make_user(NO_WRITE_ROLE, [MCP_USER_ROLE, CLERK_ROLE])
        make_user(OUTSIDER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = CLERK, **arguments) -> dict:
        frappe.set_user(as_user)
        return call_tool(tool, server=get_server(), **arguments)

    def ask(self, tool: str, as_user: str = CLERK, **arguments) -> dict:
        result = self.call(tool, as_user, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def refused(self, tool: str, *messages: str, as_user: str = CLERK, **arguments) -> str:
        result = self.call(tool, as_user, **arguments)
        self.assertTrue(result.get("isError"), result)
        text = result["content"][0]["text"]
        for message in messages:
            self.assertIn(message, text)
        return text

    def approve(self, steps: list[dict], as_user: str = CLERK, **arguments) -> dict:
        """Preview the plan and confirm it, as the user does: what start_plan returns once approved."""
        token = self.ask("start_plan", as_user, steps=steps, **arguments)["confirmation_token"]
        approved = self.ask("start_plan", as_user, steps=steps, **arguments, confirmation_token=token)
        self.plans.append(approved["plan_id"])
        return approved

    def run_plan(self, plan: dict, as_user: str = CLERK, **arguments) -> dict:
        return self.ask("run_plan", as_user, plan_id=plan["plan_id"], **arguments)

    def log_row(self, confirmation: str) -> dict:
        """The one row of the change `confirmation`, which undo_change finds it by."""
        [row] = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            filters={"confirmation": confirmation, "result": "Success"},
            fields=["tool", "ref_doctype", "ref_name", "plan", "plan_step"],
        )
        return row

    def test_the_plan_previews_every_step_and_changes_nothing(self):
        existing = make_order("Planned", amount=1)
        steps = [
            create("Plan A", amount=5),
            update(existing, amount=9),
            {
                **create("Plan B", previous_order="{{step1.name}}", items=[{"item": "{{step1.name}}", "qty": 2}]),
                "summary": "Create the follow-up order",
            },
            submit("{{step1.name}}"),
        ]
        preview = self.ask("start_plan", steps=steps, title="Two orders")["preview"]
        self.assertEqual((preview["action"], preview["title"]), ("Approve the plan", "Two orders"))
        self.assertIn("ask you to confirm them again when they're reached: 4.", preview["note"])

        first, second, third, fourth = preview["steps"]
        self.assertEqual((first["number"], first["action"], first["asks_again"]), (1, f"Create {ORDER}", False))
        self.assertIn({"label": "Customer Name", "value": "Plan A"}, first["details"])
        self.assertEqual((second["action"], second["record"]["name"]), (f"Update {ORDER}", existing))
        self.assertIn({"label": "Amount", "value": "1 → 9"}, second["details"])
        # Checked only when it runs: step 1's record doesn't exist yet.
        self.assertEqual((third["action"], third["uses"]), ("Create the follow-up order", [1]))
        self.assertIn({"label": "Previous Order", "value": "name from step 1"}, third["details"])
        self.assertEqual(third["note"], "Checked in full when it runs, since it uses the result of step 1.")
        # Child rows as a table, as in any other preview, not as their JSON.
        table = {"label": "Items", "columns": ["Item", "Qty"], "rows": [["name from step 1", "2"]], "total_rows": 1}
        self.assertEqual(third["tables"], [table])
        self.assertNotIn("Items", [detail["label"] for detail in third["details"]])
        self.assertEqual((fourth["asks_again"], fourth["uses"]), (True, [1]))

        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["in", ["Plan A", "Plan B"]]}))
        self.assertEqual(frappe.db.get_value(ORDER, existing, "amount"), 1)

    def test_a_step_that_creates_a_record_says_its_title(self):
        title_field = Meta.get_title_field
        steps = [
            create("Plan C"),
            create("Plan D", previous_order="{{step1.name}}"),
            update("{{step1.name}}", amount=1),
        ]
        with patch.object(
            Meta, "get_title_field", lambda meta: "customer_name" if meta.name == ORDER else title_field(meta)
        ):
            preview = self.ask("start_plan", steps=steps)["preview"]
        self.assertEqual([step.get("subject") for step in preview["steps"]], ["Plan C", "Plan D", None])

    def test_problems_in_every_step_are_listed_at_once(self):
        steps = [
            {"tool": "get_document", "arguments": {"doctype": ORDER}},
            create("Bad", amount="lots"),
            {"tool": "start_plan", "arguments": {}},
            update("{{step5.name}}", amount=1),
            {"tool": "create_document", "arguments": {"doctype": ORDER}},
        ]
        self.refused(
            "start_plan",
            "Step 1: get_document is not a tool that changes data",
            "Step 2: Amount takes a number.",
            "Step 3: start_plan is not a tool that changes data",
            "Step 4: A step can only use the results of the steps before it, not of step 5.",
            "Step 5: Invalid arguments: 'values' is a required property",
            steps=steps,
        )
        # A single change isn't a plan, and a plan has a most steps.
        self.refused("start_plan", "Invalid arguments", steps=[create("Alone")])
        with mcp_settings(max_plan_steps=2):
            self.refused("start_plan", "A plan takes at most 2 steps.", steps=[create("1"), create("2"), create("3")])
            # The planner gives its own limit, for a section's longer runs.
            self.assertEqual(len(plan_steps([create("1"), create("2"), create("3")], limit=3)), 3)

    def test_steps_that_use_earlier_results_are_checked_before_approval(self):
        # As far as they can be without those results: the fields they set, and the other values.
        existing = make_order("Checked early")
        steps = [
            create("Parent"),
            create("Child", previous_order="{{step1.name}}", computed="x", status="Shipped"),
            update("{{step1.name}}", hidden_note="x", amount="lots"),
            update(existing, remarks="Follows {{step1.name}}", secret="x"),
            create("Rows", items=[{"item": "{{step1.name}}", "lock_code": "1"}]),
        ]
        text = self.refused(
            "start_plan",
            "Step 2: Status must be one of: Open, Closed.",
            "Step 3: Amount takes a number.",
            "Step 4: You are not allowed to set Secret (secret).",
            "Step 5: Items row 1: lock_code can't be set through the AI assistant.",
            steps=steps,
        )
        # What the form fills in itself is left out, not refused.
        for fieldname in ("Step 1", "computed", "hidden_note"):
            self.assertNotIn(fieldname, text)
        # A value from an earlier step isn't checked until it runs: step 1's record doesn't exist yet.
        steps = [create("Parent"), update("{{step1.name}}", amount=2, computed="x")]
        second = self.ask("start_plan", steps=steps)["preview"]["steps"][1]
        self.assertEqual(second["uses"], [1])
        self.assertEqual(
            second["note"],
            "Checked in full when it runs, since it uses the result of step 1. Left out, as the form fills them "
            "in itself: Computed: x.",
        )
        self.assertNotIn("Computed", [detail["label"] for detail in second["details"]])

    def test_a_step_sets_a_field_the_form_fills_in_where_it_names_it(self):
        # Named in the step's arguments, as for create_document, where its link is to an earlier
        # step's record.
        child = create("Linked child", items=[{"item": "Bolt", "ref_doctype": ORDER, "ref_name": "{{step1.name}}"}])
        child["arguments"]["set_form_filled"] = ["ref_doctype"]
        steps = [create("Linked parent"), child]
        second = self.ask("start_plan", steps=steps)["preview"]["steps"][1]
        self.assertEqual(
            second["note"],
            f"Set, though the form fills them in itself: Items row 1: Reference Type: {ORDER}. Checked in full "
            "when it runs, since it uses the result of step 1.",
        )
        self.assertNotIn("Set Form Filled", [detail["label"] for detail in second["details"]])
        ran = self.run_plan(self.approve(steps))
        self.assertEqual(ran["status"], "finished", ran.get("message"))
        parent, made = (step["result"]["name"] for step in ran["steps"])
        self.assertEqual(
            frappe.db.get_value(ORDER_ITEM, {"parent": made}, ["ref_doctype", "ref_name"]), (ORDER, parent)
        )

    def test_a_plan_removes_what_links_to_a_record_before_the_record(self):
        # Each step is checked before approval as it will be when it's reached: after the steps before it.
        target = make_order("Target")
        linked = make_order("Links to the target", previous_order=target)
        self.confirm_each(self.approve([delete(linked), delete(target)]))
        self.assertFalse(frappe.db.exists(ORDER, {"name": ["in", [target, linked]]}))

        # Cancelling waits on the submitted records that link to it, cancelled before it.
        first = make_order("Cancelled last", docstatus=1)
        second = make_order("Cancelled first", previous_order=first, docstatus=1)
        self.confirm_each(self.approve([cancel(second), cancel(first)]))
        self.assertEqual(frappe.db.get_value(ORDER, first, "docstatus"), 2)

        # A record a step only cancels still links to the record, which can't be deleted then.
        kept = make_order("Kept")
        linker = make_order("Links once cancelled", previous_order=kept, docstatus=1)
        steps = [cancel(linker), delete(kept)]
        self.refused("start_plan", "Step 2: Cannot delete or cancel because", linker, steps=steps)
        # Nor is a record deleted before what links to it.
        other = make_order("Other target")
        steps = [delete(other), delete(make_order("Links to the other", previous_order=other))]
        self.refused("start_plan", "Step 1: Cannot delete or cancel because", steps=steps)

    def confirm_each(self, plan: dict) -> dict:
        """Run the plan, confirming each step that asks again, as the user would."""
        ran = self.run_plan(plan)
        while ran.get("status") in ("awaiting_confirmation", "running"):
            if ran.get("status") == "running":
                ran = self.run_plan(plan)
                continue
            ran = self.run_plan(plan, confirmation_token=ran["confirmation_token"])
        self.assertEqual(ran["status"], "finished", ran)
        return ran

    def test_an_approved_plan_runs_in_one_call_up_to_a_step_that_asks_again(self):
        existing = make_order("Existing")
        steps = [
            create("Parent", amount=1),
            create("Child", previous_order="{{step1.name}}", remarks="Follows {{step1.name}}"),
            update(existing, amount=7),
            submit("{{step2.name}}"),
            create("After the submit", previous_order="{{step2.name}}"),
        ]
        plan = self.approve(steps, title="Parent and child")
        self.assertEqual((plan["status"], plan["next_step"]), ("running", 1))
        self.assertEqual([step["status"] for step in plan["steps"]], ["pending"] * 5)
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Parent"}))
        approval = frappe.get_all(ACTION_LOG_DOCTYPE, {"plan": plan["plan_id"], "tool": "start_plan"}, pluck="result")
        self.assertEqual(approval, ["Success"])

        # Creates and updates run on the plan's approval, in one call, each with its own change_id.
        ran = self.run_plan(plan)
        self.assertEqual([step["status"] for step in ran["steps"]], ["done", "done", "done", "pending", "pending"])
        self.assertEqual((ran["status"], ran["next_step"]), ("running", 4))
        self.assertEqual(ran["message"], "Step 4 asks the user to confirm it: call run_plan again for its preview.")
        parent, child, updated = (step["result"] for step in ran["steps"][:3])
        self.assertEqual(frappe.db.get_value(ORDER, parent["name"], "customer_name"), "Parent")
        self.assertIn(parent["name"], parent["form_url"])
        values = frappe.db.get_value(ORDER, child["name"], ["previous_order", "remarks"], as_dict=True)
        self.assertEqual((values.previous_order, values.remarks), (parent["name"], f"Follows {parent['name']}"))
        self.assertEqual(frappe.db.get_value(ORDER, existing, "amount"), 7)
        row = self.log_row(parent["change_id"])
        self.assertEqual(
            (row["tool"], row["ref_doctype"], row["plan"], row["plan_step"]),
            ("create_document", ORDER, plan["plan_id"], 1),
        )

        # The submit asks again, with its own preview, and once confirmed, the plan goes on.
        asked = self.run_plan(plan)
        self.assertEqual(asked["status"], "awaiting_confirmation")
        self.assertEqual(
            (asked["preview"]["action"], asked["preview"]["record"]["name"]), (f"Submit {ORDER}", child["name"])
        )
        self.assertEqual(asked["preview"]["step"], {"number": 4, "of": 5})
        self.assertEqual(frappe.db.get_value(ORDER, child["name"], "docstatus"), 0)
        finished = self.run_plan(plan, confirmation_token=asked["confirmation_token"])
        self.assertEqual((finished["status"], finished["message"]), ("finished", "Every step of the plan is done."))
        self.assertEqual(frappe.db.get_value(ORDER, child["name"], "docstatus"), 1)
        after = finished["steps"][4]["result"]
        self.assertEqual(frappe.db.get_value(ORDER, after["name"], "previous_order"), child["name"])
        self.refused("run_plan", "Every step of this plan is done.", plan_id=plan["plan_id"])

        # Each step is logged as its tool's call, and run_plan's calls as calls of their own.
        rows = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            {"plan": plan["plan_id"], "result": "Success"},
            ["tool", "plan_step"],
            order_by="creation, plan_step",
        )
        self.assertEqual(
            [row["tool"] for row in rows if row["plan_step"]],
            ["create_document", "create_document", "update_document", "submit_document", "create_document"],
        )
        self.assertEqual([row["tool"] for row in rows if not row["plan_step"]], ["start_plan", "run_plan", "run_plan"])

        # Each step is undone on its own, like any change: the confirmed submit by its confirmation.
        self.assertEqual(self.log_row(finished["steps"][3]["result"]["change_id"])["tool"], "submit_document")
        undo = {"change_id": updated["change_id"]}
        token = self.ask("undo_change", **undo)["confirmation_token"]
        self.ask("undo_change", **undo, confirmation_token=token)
        self.assertEqual(frappe.db.get_value(ORDER, existing, "amount"), 0)

    def test_a_plan_runs_once_and_only_for_its_user(self):
        plan = self.approve([create("First"), create("Second")])
        plan_id = plan["plan_id"]
        self.refused("run_plan", f"There is no plan {plan_id} of yours.", as_user=OUTSIDER, plan_id=plan_id)
        # Nor does a confirmation_token stand in for the plan's approval.
        self.refused("run_plan", "confirmation_token has expired", plan_id=plan_id, confirmation_token="x" * 32)
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "First"}))

        self.run_plan(plan)
        self.refused("run_plan", "Every step of this plan is done.", plan_id=plan_id)
        self.assertEqual(frappe.db.count(ORDER, {"customer_name": ["in", ["First", "Second"]]}), 2)

    def test_a_failed_step_stops_the_plan_and_keeps_the_done_ones(self):
        existing = make_order("Deleted midway")
        plan = self.approve([create("Kept"), update(existing, amount=3), create("Never")])
        frappe.delete_doc(ORDER, existing, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

        stopped = self.run_plan(plan)
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual([step["status"] for step in stopped["steps"]], ["done", "failed", "pending"])
        self.assertIn(existing, stopped["steps"][1]["error"])
        for message in (
            "Step 2 was not done, so the plan stopped:",
            "Steps done: 1.",
            "Steps not done: 2, 3. If the user still wants them, propose them as a new plan.",
        ):
            self.assertIn(message, stopped["message"])
        self.assertTrue(frappe.db.exists(ORDER, stopped["steps"][0]["result"]["name"]))
        self.refused("run_plan", "This plan stopped at step 2", plan_id=plan["plan_id"])
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Never"}))
        failed = frappe.get_all(ACTION_LOG_DOCTYPE, {"plan": plan["plan_id"], "plan_step": 2}, ["tool", "result"])
        self.assertEqual(failed, [{"tool": "update_document", "result": "Error"}])

    def test_a_plan_with_a_tool_switched_off_is_refused(self):
        existing = make_order("Switched off")
        with tools_switched_off("update_document"):
            self.refused(
                "start_plan",
                "Step 2: You are not allowed to use update_document",
                steps=[create("Before the switch"), update(existing, amount=2)],
            )
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Before the switch"}))

    def test_a_tool_switched_off_after_the_approval_stops_the_plan(self):
        plan = self.approve([create("Approved before"), create("Switched off after")])
        with tools_switched_off("create_document"):
            stopped = self.run_plan(plan)
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual([step["status"] for step in stopped["steps"]], ["failed", "pending"])
        self.assertIn("not allowed to use create_document", stopped["steps"][0]["error"])
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["in", ["Approved before", "Switched off after"]]}))
        # Logged as a call of the step's own tool, refused at the Tool gate.
        refused = frappe.get_all(
            ACTION_LOG_DOCTYPE, {"plan": plan["plan_id"], "plan_step": 1}, ["tool", "result", "gate"]
        )
        self.assertEqual(refused, [{"tool": "create_document", "result": "Denied", "gate": "Tool"}])

    def test_a_record_changed_since_the_approval_stops_its_step(self):
        existing = make_order("Edited by hand")
        plan = self.approve([update(existing, amount=4), create("After the edit")])
        frappe.db.set_value(ORDER, existing, "remarks", "Edited by hand")  # updates modified
        frappe.db.commit()  # nosemgrep
        stopped = self.run_plan(plan)
        self.assertEqual(
            stopped["steps"][0]["error"], f"{ORDER} {existing} has changed since the user approved the plan."
        )
        self.assertEqual(frappe.db.get_value(ORDER, existing, "amount"), 0)
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "After the edit"}))

        # Unless an earlier step of the plan changed it.
        twice = make_order("Changed twice")
        plan = self.approve([update(twice, amount=5), update(twice, remarks="Then this")])
        self.assertEqual(self.run_plan(plan)["status"], "finished")
        self.assertEqual(frappe.db.get_value(ORDER, twice, ["amount", "remarks"]), (5, "Then this"))

    def test_an_idle_plan_expires(self):
        plan = self.approve([create("Too late"), create("Also too late")])
        frappe.set_user(CLERK)
        stored = get_plan(plan["plan_id"])
        stored.last_run -= 31 * 60
        save_plan(stored)
        self.refused(
            "run_plan",
            "This plan expired, as no step of it ran for 30 minutes.",
            "Steps not done: 1, 2.",
            plan_id=plan["plan_id"],
        )
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Too late"}))
        self.assertEqual(self.ask("get_plan_progress", plan_id=plan["plan_id"])["status"], "expired")

    def test_clearing_the_cache_keeps_running_plans(self):
        self.assertIn(KEY_PREFIX + "*", frappe.get_hooks("persistent_cache_keys"))
        plan = self.approve([create("Before the clear-cache"), submit("{{step1.name}}")])
        self.run_plan(plan)
        frappe.clear_cache()
        # Still there, with step 1 done, so the user can go on with step 2.
        progress = self.ask("get_plan_progress", plan_id=plan["plan_id"])
        self.assertEqual([step["status"] for step in progress["steps"]], ["done", "pending"])
        self.assertEqual(self.run_plan(plan)["preview"]["step"], {"number": 2, "of": 2})

    def test_the_card_sees_each_step_as_it_runs_without_logging_each_look(self):
        plan = self.approve([create("Watched 1"), create("Watched 2"), submit("{{step2.name}}")])
        plan_id = plan["plan_id"]
        original, seen = CreateDocument.execute, []

        def watched(tool, **arguments):
            # What the card is told while the step runs: each step is kept as soon as it is done.
            seen.append([step.status for step in get_plan(plan_id).steps])
            return original(tool, **arguments)

        with patch.object(CreateDocument, "execute", watched):
            self.run_plan(plan)
        self.assertEqual(seen, [["running", "pending", "pending"], ["done", "running", "pending"]])

        looks = {"tool": "get_plan_progress"}
        logged = frappe.db.count(ACTION_LOG_DOCTYPE, looks)
        progress = self.ask("get_plan_progress", plan_id=plan_id)
        self.assertEqual([step["status"] for step in progress["steps"]], ["done", "done", "pending"])
        self.assertEqual((progress["status"], progress["next_step"]), ("running", 3))
        self.assertEqual(set(progress["steps"][0]["result"]), {"doctype", "name", "form_url", "change_id"})
        # The card asks every few seconds: the looks that succeed aren't logged, the others are.
        self.assertEqual(frappe.db.count(ACTION_LOG_DOCTYPE, looks), logged)
        self.refused("get_plan_progress", f"There is no plan {plan_id} of yours.", as_user=OUTSIDER, plan_id=plan_id)
        self.assertEqual(frappe.db.count(ACTION_LOG_DOCTYPE, {**looks, "user": OUTSIDER, "result": "Error"}), 1)

        # Only the card calls it: MCP Apps clients hide it from the AI.
        tools = {tool["name"]: tool for tool in rpc(get_server(), "tools/list")["result"]["tools"]}
        self.assertEqual(tools["get_plan_progress"]["_meta"], {"ui": {"visibility": ["app"]}})

    def test_approving_a_new_plan_ends_the_earlier_one(self):
        earlier = self.approve([create("Old 1"), create("Old 2")])
        later = self.approve([create("New 1"), create("New 2")])
        self.refused("run_plan", "replaced by a newer one", plan_id=earlier["plan_id"])
        self.run_plan(later)
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Old 1"}))

    def test_a_plan_undoes_earlier_changes(self):
        made = []
        for customer in ("Undo me 1", "Undo me 2"):
            preview = self.ask("create_document", doctype=ORDER, values={"customer_name": customer})
            token = preview["confirmation_token"]
            made.append(
                self.ask("create_document", doctype=ORDER, values={"customer_name": customer}, confirmation_token=token)
            )
        submitted_order = make_order("Undo the submit")
        token = self.ask("submit_document", doctype=ORDER, name=submitted_order)["confirmation_token"]
        submitted = self.ask("submit_document", doctype=ORDER, name=submitted_order, confirmation_token=token)

        undo_all = [
            {"tool": "undo_change", "arguments": {"change_id": result["change_id"]}} for result in reversed(made)
        ]
        steps = self.ask(
            "start_plan", steps=[*undo_all, {"tool": "undo_change", "arguments": {"change_id": submitted["change_id"]}}]
        )
        # Undoing a create runs on the approval; undoing a submit asks again.
        self.assertEqual([step["asks_again"] for step in steps["preview"]["steps"]], [False, False, True])

        plan = self.approve(undo_all)
        self.assertEqual(self.run_plan(plan)["status"], "finished")
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["like", "Undo me%"]}))

    def test_undoing_a_plan_deletes_what_links_to_a_record_first(self):
        made = self.run_plan(
            self.approve([create("Undo parent"), create("Undo child", previous_order="{{step1.name}}")])
        )
        parent, child = (step["result"] for step in made["steps"])
        # The child links to the parent: undone first, the parent's undo is checked as it will be then.
        undo_all = [{"tool": "undo_change", "arguments": {"change_id": step["change_id"]}} for step in (child, parent)]
        self.assertEqual(self.run_plan(self.approve(undo_all))["status"], "finished")
        self.assertFalse(frappe.db.exists(ORDER, {"name": ["in", [parent["name"], child["name"]]]}))

    def test_only_users_who_may_write_get_the_plan_tools(self):
        frappe.set_user(NO_WRITE_ROLE)
        self.assertFalse(PLAN_TOOLS & tool_names(get_server()))
        frappe.set_user(CLERK)
        server = get_server()
        self.assertLessEqual(PLAN_TOOLS, tool_names(server))

        plan = self.approve([create("Not theirs"), create("Nor this")])
        frappe.set_user(NO_WRITE_ROLE)  # reaching the tool anyway, they are told only that they may not
        refused = call_tool("run_plan", server=server, plan_id=plan["plan_id"])
        self.assertIn("not allowed to create or change records", refused["content"][0]["text"])

        frappe.set_user("Guest")
        refused = rpc(server, "tools/call", {"name": "start_plan", "arguments": {"steps": [create("a"), create("b")]}})
        self.assertIn("Login is required", refused["result"]["content"][0]["text"])
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["in", ["Not theirs", "a"]]}))
