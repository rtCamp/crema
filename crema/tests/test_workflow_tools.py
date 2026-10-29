"""The workflow tools: the records waiting for the user's workflow action, the actions a record's
workflow offers the user, and taking one, through Frappe's own workflow, with its roles, conditions
and self-approval rule, and the permission each change of docstatus needs.

They run on a DocType of their own, made for the tests, with a Workflow of its own, so the other
document tools' tests run on DocTypes without one, and a second one named by autoincrement. Each call
commits, so the fixtures are committed in setUpClass and deleted by a class cleanup.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.model.workflow import apply_workflow
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp.registry import get_server
from crema.mcp.tools.workflows import ApplyWorkflowAction
from crema.tests.test_mcp import call_tool, delete_call_logs, make_user, mcp_lists, rpc
from crema.tests.test_registry import planner_on
from crema.utils.contants import ACTION_LOG_DOCTYPE, MCP_PLANNER_ROLE, MCP_USER_ROLE, MCP_WRITE_ROLE

REQUEST = "MCP Test Request"
WORKFLOW = "MCP Test Request Approval"
# Named by autoincrement, so its records' names are numbers.
NUMBERED = "MCP Test Numbered Request"
NUMBERED_WORKFLOW = "MCP Test Numbered Request Approval"
STATE_FIELD = "workflow_state"
DRAFT, PENDING, APPROVED, REJECTED, CANCELLED, REVIEWED = (
    "MCP Draft",
    "MCP Pending",
    "MCP Approved",
    "MCP Rejected",
    "MCP Cancelled",
    "MCP Reviewed",
)
SEND, APPROVE, REJECT, ESCALATE, CANCEL = "MCP Send", "MCP Approve", "MCP Reject", "MCP Escalate", "MCP Cancel"
REQUESTER_ROLE = "MCP Test Requester"
APPROVER_ROLE = "MCP Test Approver"
# May take the approve and cancel actions too, but not submit or cancel what they move.
CHECKER_ROLE = "MCP Test Checker"
# Takes an approve action of its own, to another state, and may approve their own requests.
REVIEWER_ROLE = "MCP Test Reviewer"
ROLES = (REQUESTER_ROLE, APPROVER_ROLE, CHECKER_ROLE, REVIEWER_ROLE)

REQUESTER = "mcp-flow-requester@example.com"
APPROVER = "mcp-flow-approver@example.com"
# An approver without Crema Write User.
READER = "mcp-flow-reader@example.com"
CHECKER = "mcp-flow-checker@example.com"
OUTSIDER = "mcp-flow-outsider@example.com"
RESTRICTED = "mcp-flow-restricted@example.com"
# An approver and a reviewer both.
REVIEWER = "mcp-flow-reviewer@example.com"
# An approver without Crema User.
NOT_CREMA = "mcp-flow-not-crema@example.com"
# A requester who may use the planner, and so import records.
IMPORTER = "mcp-flow-importer@example.com"
USERS = (REQUESTER, APPROVER, READER, CHECKER, OUTSIDER, RESTRICTED, REVIEWER, NOT_CREMA, IMPORTER)


class TestWorkflowTools(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        delete_test_records()
        cls.addClassCleanup(delete_test_records)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))

        create_mcp_roles()
        for role in ROLES:
            frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)
        make_doctype()
        make_workflow()
        make_numbered_doctype()
        make_user(REQUESTER, [MCP_USER_ROLE, MCP_WRITE_ROLE, REQUESTER_ROLE])
        make_user(APPROVER, [MCP_USER_ROLE, MCP_WRITE_ROLE, REQUESTER_ROLE, APPROVER_ROLE])
        make_user(READER, [MCP_USER_ROLE, APPROVER_ROLE])
        make_user(CHECKER, [MCP_USER_ROLE, MCP_WRITE_ROLE, CHECKER_ROLE])
        make_user(OUTSIDER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(RESTRICTED, [MCP_USER_ROLE, MCP_WRITE_ROLE, APPROVER_ROLE])
        make_user(REVIEWER, [MCP_USER_ROLE, MCP_WRITE_ROLE, APPROVER_ROLE, REVIEWER_ROLE])
        make_user(NOT_CREMA, [APPROVER_ROLE])
        make_user(IMPORTER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE, REQUESTER_ROLE])
        cls.reachable = make_request("Reachable", PENDING)
        # RESTRICTED may only reach `reachable`.
        frappe.get_doc(
            {"doctype": "User Permission", "user": RESTRICTED, "allow": REQUEST, "for_value": cls.reachable}
        ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = APPROVER, **arguments) -> dict:
        frappe.set_user(as_user)
        return call_tool(tool, server=get_server(), **arguments)

    def ask(self, tool: str, as_user: str = APPROVER, **arguments) -> dict:
        """Call the tool, which must succeed, and return what the AI gets back."""
        result = self.call(tool, as_user, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def confirm(self, tool: str, as_user: str = APPROVER, **arguments) -> dict:
        """Call the tool, confirm its preview, and return what the change returned."""
        token = self.ask(tool, as_user, **arguments)["confirmation_token"]
        return self.ask(tool, as_user, **arguments, confirmation_token=token)

    def refused(self, tool: str, *messages: str, as_user: str = APPROVER, **arguments) -> str:
        result = self.call(tool, as_user, **arguments)
        self.assertTrue(result.get("isError"), result)
        text = result["content"][0]["text"]
        for message in messages:
            self.assertIn(message, text)
        return text

    def actions(self, name: str, as_user: str = APPROVER) -> list[dict]:
        return self.ask("get_workflow_actions", as_user, doctype=REQUEST, name=name)["actions"]

    def test_actions_follow_roles_conditions_and_self_approval(self):
        draft, pending = make_request("Draft"), make_request("Pending", PENDING)
        result = self.ask("get_workflow_actions", as_user=REQUESTER, doctype=REQUEST, name=draft)
        self.assertEqual((result["workflow"], result["state"]), (WORKFLOW, DRAFT))
        self.assertEqual(result["actions"], [{"action": SEND, "next_state": PENDING}])

        # Escalate's condition (an amount over 1000) leaves it out.
        self.assertEqual(
            self.actions(pending),
            [
                {"action": APPROVE, "next_state": APPROVED, "docstatus": "Submitted"},
                {"action": REJECT, "next_state": REJECTED},
            ],
        )
        frappe.db.set_value(REQUEST, pending, "amount", 5000)
        frappe.db.commit()  # nosemgrep
        self.assertIn(ESCALATE, [action["action"] for action in self.actions(pending)])

        # Approve doesn't allow self-approval, which Frappe's get_transitions doesn't check.
        own = make_request("Own", PENDING, owner=APPROVER)
        self.assertEqual([action["action"] for action in self.actions(own)], [REJECT])
        self.refused("apply_workflow_action", "Self approval is not allowed", doctype=REQUEST, name=own, action=APPROVE)

    def test_an_action_two_transitions_share_is_the_one_frappe_takes(self):
        # The reviewer's two roles each take Approve from Pending, to different states: Frappe takes
        # the last of them, the approver's, which submits it.
        pending = make_request("Two ways", PENDING)
        self.assertEqual(
            self.actions(pending, as_user=REVIEWER),
            [
                {"action": APPROVE, "next_state": APPROVED, "docstatus": "Submitted"},
                {"action": REJECT, "next_state": REJECTED},
            ],
        )
        preview = self.ask("apply_workflow_action", as_user=REVIEWER, doctype=REQUEST, name=pending, action=APPROVE)
        self.assertIn({"label": "State", "value": f"{PENDING} → {APPROVED}"}, preview["preview"]["details"])
        approved = self.confirm(
            "apply_workflow_action", as_user=REVIEWER, doctype=REQUEST, name=pending, action=APPROVE
        )
        self.assertEqual((approved["state"], approved["docstatus"]), (APPROVED, "Submitted"))

        # The last doesn't allow self-approval, though the first does: Frappe refuses it on their own.
        own = make_request("Reviewer's own", PENDING, owner=REVIEWER)
        self.assertEqual([action["action"] for action in self.actions(own, as_user=REVIEWER)], [REJECT])
        self.refused(
            "apply_workflow_action",
            "Self approval is not allowed",
            as_user=REVIEWER,
            doctype=REQUEST,
            name=own,
            action=APPROVE,
        )
        self.assertEqual(frappe.db.get_value(REQUEST, own, STATE_FIELD), PENDING)

    def test_actions_move_the_record_through_its_states(self):
        name = make_request("Through")
        sent = self.confirm("apply_workflow_action", as_user=REQUESTER, doctype=REQUEST, name=name, action=SEND)
        self.assertEqual((sent["state"], sent["docstatus"]), (PENDING, "Draft"))
        self.assertNotIn("change_id", sent)

        preview = self.ask("apply_workflow_action", doctype=REQUEST, name=name, action=APPROVE)["preview"]
        self.assertEqual(preview["action"], f"{APPROVE} {REQUEST}")
        self.assertEqual(preview["record"]["name"], name)
        self.assertIn({"label": "State", "value": f"{PENDING} → {APPROVED}"}, preview["details"])
        self.assertIn("It submits the record", preview["note"])
        self.assertIn("can't be undone through the AI assistant", preview["note"])

        approved = self.confirm("apply_workflow_action", doctype=REQUEST, name=name, action=APPROVE)
        self.assertEqual((approved["state"], approved["docstatus"]), (APPROVED, "Submitted"))
        self.assertEqual(frappe.db.get_value(REQUEST, name, [STATE_FIELD, "docstatus"]), (APPROVED, 1))

        preview = self.ask("apply_workflow_action", doctype=REQUEST, name=name, action=CANCEL)["preview"]
        self.assertIn("It cancels the record", preview["note"])
        cancelled = self.confirm("apply_workflow_action", doctype=REQUEST, name=name, action=CANCEL)
        self.assertEqual((cancelled["state"], cancelled["docstatus"]), (CANCELLED, "Cancelled"))

        # Each action is noted on the record's timeline, by whoever took it, with its change ID.
        notes = frappe.get_all(
            "Comment",
            filters={"reference_doctype": REQUEST, "reference_name": name, "comment_type": "Info"},
            fields=["owner", "content"],
            order_by="creation asc",
        )
        sent_id, approved_id, cancelled_id = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            filters={"tool": "apply_workflow_action", "result": "Success", "ref_name": name},
            order_by="creation asc",
            pluck="confirmation",
        )
        self.assertEqual(
            [(note.owner, note.content) for note in notes],
            [
                (REQUESTER, f"took the action {SEND} through Crema (AI), change {sent_id}"),
                (APPROVER, f"took the action {APPROVE} through Crema (AI), change {approved_id}"),
                (APPROVER, f"took the action {CANCEL} through Crema (AI), change {cancelled_id}"),
            ],
        )

    def test_an_action_cant_be_undone(self):
        name = make_request("No undo")
        self.confirm("apply_workflow_action", as_user=REQUESTER, doctype=REQUEST, name=name, action=SEND)
        [change_id] = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            filters={"tool": "apply_workflow_action", "result": "Success", "ref_name": name},
            pluck="confirmation",
        )
        self.refused(
            "undo_change",
            "This change can't be undone through the AI assistant.",
            as_user=REQUESTER,
            change_id=change_id,
        )

    def test_only_the_actions_the_user_can_take(self):
        draft = make_request("Not yet")
        self.refused(
            "apply_workflow_action",
            f"{APPROVE} is not an action you can take on {REQUEST} {draft} now.",
            f"You can take: {SEND}.",
            as_user=REQUESTER,
            doctype=REQUEST,
            name=draft,
            action=APPROVE,
        )
        self.refused(
            "apply_workflow_action",
            "You can take none.",
            doctype=REQUEST,
            name=draft,
            action=SEND,
            as_user=CHECKER,
        )
        self.assertEqual(frappe.db.get_value(REQUEST, draft, STATE_FIELD), DRAFT)

    def test_an_action_needs_the_permission_its_docstatus_change_does(self):
        # The checker's role takes Approve and Cancel, but the checker may neither submit nor cancel
        # what they move: neither is listed, and each is refused.
        pending, approved = make_request("Checked", PENDING), make_request("Checked and approved", APPROVED)
        self.assertEqual(self.actions(pending, as_user=CHECKER), [])
        self.refused(
            "apply_workflow_action", "permission", as_user=CHECKER, doctype=REQUEST, name=pending, action=APPROVE
        )
        self.assertEqual(self.actions(approved, as_user=CHECKER), [])
        self.refused(
            "apply_workflow_action", "permission", as_user=CHECKER, doctype=REQUEST, name=approved, action=CANCEL
        )
        self.assertEqual(frappe.db.get_value(REQUEST, pending, "docstatus"), 0)
        self.assertEqual(frappe.db.get_value(REQUEST, approved, "docstatus"), 1)

    def test_a_setup_plan_is_told_the_permission_an_action_needs(self):
        # Called directly, as a setup plan's prerequisites and checks do: they name the permission the
        # action's move needs, though the checker doesn't have it.
        tool = ApplyWorkflowAction()
        pending, approved = make_request("Needs submit", PENDING), make_request("Needs cancel", APPROVED)
        frappe.set_user(CHECKER)
        submit = {"doctype": REQUEST, "name": pending, "action": APPROVE}
        self.assertEqual(tool.permissions_needed(**submit), [(REQUEST, "submit")])
        self.assertIsNone(tool.planned_removal(**submit))
        cancel = {"doctype": REQUEST, "name": approved, "action": CANCEL}
        self.assertEqual(tool.permissions_needed(**cancel), [(REQUEST, "cancel")])
        self.assertEqual(tool.planned_removal(**cancel), (REQUEST, approved, "Cancel"))
        # A record an earlier step makes isn't known yet.
        later = {"doctype": REQUEST, "name": "{{step1.name}}", "action": APPROVE}
        self.assertEqual(tool.permissions_needed(**later), [(REQUEST, "write")])
        self.assertIsNone(tool.planned_removal(**later))

    def test_a_submit_already_queued_is_refused(self):
        pending = make_request("Queued", PENDING)
        submitted_in_the_background(True)
        self.addCleanup(submitted_in_the_background, False)
        # As Frappe queues it: a submit already queued, while the scheduler runs.
        frappe.get_doc(
            {
                "doctype": "Submission Queue",
                "name": frappe.generate_hash(length=10),
                "ref_doctype": REQUEST,
                "ref_docname": pending,
                "status": "Queued",
            }
        ).db_insert()
        frappe.db.commit()  # nosemgrep
        with patch("crema.mcp.tools.workflows.is_scheduler_inactive", return_value=False):
            self.refused(
                "apply_workflow_action",
                f"{REQUEST} {pending} is already queued for submission.",
                doctype=REQUEST,
                name=pending,
                action=APPROVE,
            )
            # An action that doesn't submit it is taken as ever.
            self.assertIn("preview", self.ask("apply_workflow_action", doctype=REQUEST, name=pending, action=REJECT))
        self.assertEqual(frappe.db.get_value(REQUEST, pending, [STATE_FIELD, "docstatus"]), (PENDING, 0))

    def test_a_submit_in_the_background_says_so(self):
        pending = make_request("In the background", PENDING)
        submitted_in_the_background(True)
        self.addCleanup(submitted_in_the_background, False)
        arguments = {"doctype": REQUEST, "name": pending, "action": APPROVE}
        with (
            patch("crema.mcp.tools.workflows.is_scheduler_inactive", return_value=False),
            patch("frappe.utils.scheduler.is_scheduler_inactive", return_value=False),
            # Frappe's queueing itself, so no job runs and the record isn't locked.
            patch("frappe.core.doctype.submission_queue.submission_queue.queue_submission") as queue_submission,
        ):
            preview = self.ask("apply_workflow_action", **arguments)["preview"]
            self.assertIn("It submits the record in the background", preview["note"])
            self.assertIn("can't be undone", preview["note"])
            result = self.confirm("apply_workflow_action", **arguments)
        queue_submission.assert_called_once()
        self.assertTrue(result["queued"])
        self.assertIn("check it later with get_workflow_actions", result["note"])
        self.assertEqual(frappe.db.get_value(REQUEST, pending, [STATE_FIELD, "docstatus"]), (PENDING, 0))

    def test_who_may_not(self):
        pending = make_request("Guarded", PENDING)
        arguments = {"doctype": REQUEST, "name": pending, "action": APPROVE}
        self.refused("get_workflow_actions", "permission", as_user=OUTSIDER, doctype=REQUEST, name=pending)
        self.refused("apply_workflow_action", "permission", as_user=OUTSIDER, **arguments)
        # Owning the record without the role grants nothing.
        owned = make_request("Outsider's", PENDING, owner=OUTSIDER)
        self.refused(
            "apply_workflow_action",
            f"No permission for {REQUEST}",
            as_user=OUTSIDER,
            doctype=REQUEST,
            name=owned,
            action=REJECT,
        )
        # An approver without Crema Write User, reaching the tool anyway, is told only that they may not.
        frappe.set_user(APPROVER)
        server = get_server()
        frappe.set_user(READER)
        refused = call_tool("apply_workflow_action", server=server, **arguments)
        self.assertIn("not allowed to create or change records", refused["content"][0]["text"])
        # A user without Crema User at all is refused every tool.
        frappe.set_user(NOT_CREMA)
        for tool, tool_arguments in (
            ("get_pending_approvals", {}),
            ("get_workflow_actions", {"doctype": REQUEST, "name": pending}),
            ("apply_workflow_action", arguments),
        ):
            refused = call_tool(tool, server=server, **tool_arguments)
            self.assertIn("The 'Crema User' role is required", refused["content"][0]["text"])
        self.refused("apply_workflow_action", "permission", as_user=RESTRICTED, **arguments)
        self.assertEqual(self.actions(self.reachable, as_user=RESTRICTED)[0]["action"], APPROVE)

        frappe.set_user("Guest")
        refused = rpc(server, "tools/call", {"name": "apply_workflow_action", "arguments": arguments})
        self.assertIn("Login is required", refused["result"]["content"][0]["text"])
        self.assertEqual(frappe.db.get_value(REQUEST, pending, STATE_FIELD), PENDING)

    def test_a_read_only_doctype_is_refused(self):
        pending = make_request("Read only", PENDING)
        with listed_in_settings("read_only_doctypes"):
            result = self.ask("get_workflow_actions", doctype=REQUEST, name=pending)
            self.assertEqual(
                (result["actions"], result["note"]), ([], f"{REQUEST} can't be changed through the AI assistant.")
            )
            self.refused(
                "apply_workflow_action",
                f"{REQUEST} can't be changed through the AI assistant.",
                doctype=REQUEST,
                name=pending,
                action=APPROVE,
            )

    def test_a_hidden_state_field_is_left_out(self):
        pending = make_request("Hidden state", PENDING)
        with mcp_lists(hidden_fields=[{"document_type": REQUEST, "fieldname": STATE_FIELD}]):
            result = self.ask("get_workflow_actions", doctype=REQUEST, name=pending)
            self.assertNotIn("state", result)
            # The actions and where they lead are the workflow's, not the record's.
            self.assertIn({"action": REJECT, "next_state": REJECTED}, result["actions"])
            [row] = [row for row in self.pending() if row["name"] == pending]
            self.assertNotIn("state", row)
            preview = self.ask("apply_workflow_action", doctype=REQUEST, name=pending, action=REJECT)["preview"]
            self.assertNotIn("State", [detail["label"] for detail in preview["details"]])
            self.assertNotIn(
                "state", self.confirm("apply_workflow_action", doctype=REQUEST, name=pending, action=REJECT)
            )
            refused = self.refused(
                "update_document",
                f"{STATE_FIELD} can't be set through the AI assistant.",
                doctype=REQUEST,
                name=pending,
                values={STATE_FIELD: APPROVED},
            )
            self.assertNotIn("workflow's actions", refused)
        self.assertEqual(frappe.db.get_value(REQUEST, pending, STATE_FIELD), REJECTED)

    def test_a_doctype_without_a_workflow(self):
        self.refused("get_workflow_actions", "User records have no workflow.", doctype="User", name=APPROVER)

    def test_a_record_is_changed_only_by_its_states_editors(self):
        # Draft lets the requester edit, and Pending only the approver, as the form does.
        draft, pending = make_request("Editable"), make_request("Locked", PENDING)
        changed = self.confirm("update_document", as_user=REQUESTER, doctype=REQUEST, name=draft, values={"amount": 5})
        self.assertEqual(changed["name"], draft)
        locked = f"You are not allowed to change {REQUEST} {pending} in its workflow state."
        self.refused("update_document", locked, as_user=REQUESTER, doctype=REQUEST, name=pending, values={"amount": 5})
        self.assertEqual(frappe.db.get_value(REQUEST, pending, "amount"), 0)
        self.confirm("update_document", doctype=REQUEST, name=pending, values={"amount": 7})
        self.assertEqual(frappe.db.get_value(REQUEST, pending, "amount"), 7)

        # A plan is refused before approval, even where a value comes from an earlier step.
        steps = [
            {"tool": "create_document", "arguments": {"doctype": REQUEST, "values": {"title": "Planned"}}},
            {
                "tool": "update_document",
                "arguments": {"doctype": REQUEST, "name": pending, "values": {"title": "{{step1.name}}"}},
            },
        ]
        self.refused("start_plan", locked, as_user=REQUESTER, steps=steps)

    def test_an_update_is_undone_only_where_the_record_may_be_edited(self):
        name = make_request("Undo locked")
        changed = self.confirm("update_document", as_user=REQUESTER, doctype=REQUEST, name=name, values={"amount": 3})
        # Taking an action changes modified, which alone stops the undo. Moved on as a script might,
        # without changing it, the record's state still does.
        frappe.db.set_value(REQUEST, name, STATE_FIELD, PENDING, update_modified=False)
        frappe.db.commit()  # nosemgrep
        self.refused(
            "undo_change",
            f"You are not allowed to change {REQUEST} {name} in its workflow state.",
            as_user=REQUESTER,
            change_id=changed["change_id"],
        )
        self.assertEqual(frappe.db.get_value(REQUEST, name, "amount"), 3)

    def test_an_import_updates_only_records_the_user_may_edit(self):
        pending = make_request("Imported locked", PENDING)
        rows = [{"name": pending, "amount": 9}]
        with planner_on():
            self.refused(
                "import_documents",
                f"You are not allowed to change {REQUEST} {pending} in its workflow state.",
                as_user=IMPORTER,
                doctype=REQUEST,
                rows=rows,
                match_on="name",
            )
        self.assertEqual(frappe.db.get_value(REQUEST, pending, "amount"), 0)

    def test_submit_cancel_and_the_state_field_go_through_the_workflow(self):
        pending = make_request("Side door", PENDING)
        self.refused(
            "submit_document",
            "submitted and cancelled through their workflow: use get_workflow_actions and apply_workflow_action",
            doctype=REQUEST,
            name=pending,
        )
        self.refused(
            "update_document",
            f"{STATE_FIELD} changes only through its workflow's actions",
            doctype=REQUEST,
            name=pending,
            values={STATE_FIELD: APPROVED},
            set_form_filled=[STATE_FIELD],
        )
        self.assertEqual(frappe.db.get_value(REQUEST, pending, STATE_FIELD), PENDING)

    def test_each_action_in_a_plan_asks_again(self):
        first, second = make_request("Plan one", PENDING), make_request("Plan two", PENDING)
        steps = [
            {"tool": "apply_workflow_action", "arguments": {"doctype": REQUEST, "name": name, "action": REJECT}}
            for name in (first, second)
        ]
        preview = self.ask("start_plan", steps=steps)["preview"]
        self.assertEqual([step["asks_again"] for step in preview["steps"]], [True, True])
        self.assertEqual(preview["steps"][0]["action"], f"{REJECT} {REQUEST}")

    def pending(self, as_user: str = APPROVER, **arguments) -> list[dict]:
        return self.ask("get_pending_approvals", as_user, doctype=REQUEST, **arguments)["data"]

    def every_pending(self, as_user: str = APPROVER, limit: int = 2) -> list[str]:
        """The requests get_pending_approvals lists, page after page, following its next_offset."""
        names, offset = [], 0
        for _page in range(100):
            page = self.ask("get_pending_approvals", as_user, doctype=REQUEST, limit=limit, offset=offset)
            names += [row["name"] for row in page["data"]]
            if not page["has_more"]:
                return names
            offset = page["next_offset"]
        self.fail("get_pending_approvals still has more after 100 pages")

    def test_pending_approvals_are_those_for_the_users_roles(self):
        waiting, draft = make_request("Waiting", PENDING), make_request("Not sent")
        [row] = [row for row in self.pending() if row["name"] == waiting]
        self.assertEqual((row["doctype"], row["title"], row["state"]), (REQUEST, "Waiting", PENDING))
        self.assertTrue(row["form_url"].endswith(waiting))
        self.assertIn("waiting_since", row)
        # The checker's role acts only on pending requests.
        names = [row["name"] for row in self.pending(as_user=CHECKER)]
        self.assertIn(waiting, names)
        self.assertNotIn(draft, names)

        # The requester's role sends drafts on, and doesn't approve.
        names = [row["name"] for row in self.pending(as_user=REQUESTER)]
        self.assertIn(draft, names)
        self.assertNotIn(waiting, names)
        self.assertEqual(self.ask("get_pending_approvals", as_user=OUTSIDER)["data"], [])

        # Once acted on, it no longer waits.
        self.confirm("apply_workflow_action", doctype=REQUEST, name=waiting, action=REJECT)
        self.assertNotIn(waiting, [row["name"] for row in self.pending()])

    def test_pending_approvals_only_of_records_the_user_may_read(self):
        waiting = make_request("Out of reach", PENDING)
        names = [row["name"] for row in self.pending(as_user=RESTRICTED)]
        self.assertIn(self.reachable, names)
        self.assertNotIn(waiting, names)

        with listed_in_settings("hidden_doctypes"):
            self.assertNotIn(REQUEST, {row["doctype"] for row in self.ask("get_pending_approvals")["data"]})
            self.refused("get_pending_approvals", "not available over MCP", doctype=REQUEST)

    def test_pending_approvals_past_a_page_out_of_reach(self):
        # The restricted approver's own request is older than a whole page of requests out of their
        # reach, which they still get to on that page.
        theirs = make_request("Restricted's", PENDING)
        make_request("Out of reach one", PENDING), make_request("Out of reach two", PENDING)
        allowed = frappe.get_doc(
            {"doctype": "User Permission", "user": RESTRICTED, "allow": REQUEST, "for_value": theirs}
        ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep
        self.addCleanup(delete_user_permission, allowed.name)
        page = self.ask("get_pending_approvals", as_user=RESTRICTED, doctype=REQUEST, limit=1)
        self.assertEqual(([row["name"] for row in page["data"]], page["has_more"]), ([theirs], True))
        self.assertEqual(self.every_pending(as_user=RESTRICTED), [theirs, self.reachable])

    def test_pending_approvals_leave_out_records_that_moved_on(self):
        moved, twice = make_request("Moved on", PENDING), make_request("Waiting twice", PENDING)
        # A script moved it on, leaving its Workflow Action open.
        frappe.db.set_value(REQUEST, moved, STATE_FIELD, REJECTED, update_modified=False)
        # A second open Workflow Action for the same record and state.
        frappe.get_doc(
            {
                "doctype": "Workflow Action",
                "reference_doctype": REQUEST,
                "reference_name": twice,
                "workflow_state": PENDING,
                "status": "Open",
                "permitted_roles": [{"role": APPROVER_ROLE}],
            }
        ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep
        names = [row["name"] for row in self.pending()]
        self.assertNotIn(moved, names)
        self.assertEqual(names.count(twice), 1)

    def test_pending_approvals_of_records_named_by_number(self):
        name = make_numbered("Numbered")
        [row] = self.ask("get_pending_approvals", doctype=NUMBERED)["data"]
        self.assertEqual((row["name"], row["title"], row["state"]), (str(name), "Numbered", PENDING))

    def test_pending_approvals_page(self):
        make_request("Page one", PENDING), make_request("Page two", PENDING)
        first = self.ask("get_pending_approvals", doctype=REQUEST, limit=1)
        self.assertEqual((len(first["data"]), first["has_more"]), (1, True))
        second = self.ask("get_pending_approvals", doctype=REQUEST, limit=1, offset=first["next_offset"])
        self.assertNotEqual(first["data"][0]["name"], second["data"][0]["name"])
        # Page after page, every record once, in the order of one long page.
        everything = [row["name"] for row in self.pending(limit=500)]
        self.assertEqual(self.every_pending(), everything)
        self.assertEqual(len(set(everything)), len(everything))

        frappe.set_user("Guest")
        refused = rpc(get_server(), "tools/call", {"name": "get_pending_approvals", "arguments": {}})
        self.assertIn("Login is required", refused["result"]["content"][0]["text"])


def delete_test_records() -> None:
    """Delete the Workflows, the test DocTypes, their records and the users, which tool calls have
    committed."""
    frappe.set_user("Administrator")
    for workflow, doctype in ((WORKFLOW, REQUEST), (NUMBERED_WORKFLOW, NUMBERED)):
        if frappe.db.exists("Workflow", workflow):
            frappe.delete_doc("Workflow", workflow, force=True, ignore_permissions=True)
        # The state field the Workflow added, which deleting it leaves.
        frappe.db.delete("Custom Field", {"dt": doctype})
        frappe.db.delete("Property Setter", {"doc_type": doctype})
        actions = frappe.get_all("Workflow Action", filters={"reference_doctype": doctype}, pluck="name")
        if actions:
            frappe.db.delete("Workflow Action Permitted Role", {"parent": ("in", actions)})
        for log in ("Workflow Action", "Comment", "Version", "Submission Queue"):
            field = {"Version": "ref_doctype", "Submission Queue": "ref_doctype"}.get(log, "reference_doctype")
            frappe.db.delete(log, {field: doctype})
        frappe.db.delete("User Permission", {"allow": doctype})
        if frappe.db.table_exists(doctype):
            frappe.db.delete(doctype)
        if frappe.db.exists("DocType", doctype):
            frappe.delete_doc("DocType", doctype, force=True, ignore_permissions=True)
    for state in (DRAFT, PENDING, APPROVED, REJECTED, CANCELLED, REVIEWED):
        frappe.db.delete("Workflow State", {"name": state})
    for action in (SEND, APPROVE, REJECT, ESCALATE, CANCEL):
        frappe.db.delete("Workflow Action Master", {"name": action})
    for email in USERS:
        if frappe.db.exists("User", email):
            frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    for role in ROLES:
        if frappe.db.exists("Role", role):
            frappe.delete_doc("Role", role, force=True, ignore_permissions=True)
    frappe.db.commit()  # nosemgrep


def make_doctype() -> None:
    """A request that can be submitted, which requesters make and approvers submit and cancel."""
    every = {"read": 1, "write": 1, "create": 1, "submit": 1, "cancel": 1, "amend": 1, "delete": 1}
    frappe.get_doc(
        {
            "doctype": "DocType",
            "name": REQUEST,
            "module": "Contacts",
            "custom": 1,
            "is_submittable": 1,
            "autoname": "hash",
            "fields": [
                {"fieldname": "title", "label": "Title", "fieldtype": "Data", "reqd": 1, "in_list_view": 1},
                {"fieldname": "amount", "label": "Amount", "fieldtype": "Int"},
                {
                    "fieldname": "amended_from",
                    "label": "Amended From",
                    "fieldtype": "Link",
                    "options": REQUEST,
                    "read_only": 1,
                    "no_copy": 1,
                },
            ],
            "permissions": [
                {"role": "System Manager", **every},
                {"role": REQUESTER_ROLE, "read": 1, "write": 1, "create": 1},
                {"role": APPROVER_ROLE, "read": 1, "write": 1, "submit": 1, "cancel": 1},
                {"role": CHECKER_ROLE, "read": 1, "write": 1},
            ],
        }
    ).insert(ignore_permissions=True)


def make_workflow() -> None:
    """Draft → Pending (sent by the requester) → Approved, a submit that the approver may not take
    on their own request, or Rejected; Escalate only for amounts over 1000; and Approved → Cancelled.
    The checker's role may take Approve and Cancel too, and the reviewer's Approve, to Reviewed."""
    for state in (DRAFT, PENDING, APPROVED, REJECTED, CANCELLED, REVIEWED):
        frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert(ignore_permissions=True)
    for action in (SEND, APPROVE, REJECT, ESCALATE, CANCEL):
        frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
            ignore_permissions=True
        )

    def transition(state, action, next_state, allowed, **values):
        return {"state": state, "action": action, "next_state": next_state, "allowed": allowed, **values}

    frappe.get_doc(
        {
            "doctype": "Workflow",
            "workflow_name": WORKFLOW,
            "document_type": REQUEST,
            "is_active": 1,
            "send_email_alert": 0,
            "workflow_state_field": STATE_FIELD,
            "states": [
                {"state": DRAFT, "doc_status": "0", "allow_edit": REQUESTER_ROLE},
                {"state": PENDING, "doc_status": "0", "allow_edit": APPROVER_ROLE},
                {"state": APPROVED, "doc_status": "1", "allow_edit": APPROVER_ROLE},
                {"state": REJECTED, "doc_status": "0", "allow_edit": APPROVER_ROLE},
                {"state": CANCELLED, "doc_status": "2", "allow_edit": APPROVER_ROLE},
                {"state": REVIEWED, "doc_status": "0", "allow_edit": APPROVER_ROLE},
            ],
            "transitions": [
                transition(DRAFT, SEND, PENDING, REQUESTER_ROLE),
                # Before the approver's Approve, which Frappe takes for a user with both roles.
                transition(PENDING, APPROVE, REVIEWED, REVIEWER_ROLE),
                transition(PENDING, APPROVE, APPROVED, APPROVER_ROLE, allow_self_approval=0),
                transition(PENDING, REJECT, REJECTED, APPROVER_ROLE),
                transition(PENDING, ESCALATE, REJECTED, APPROVER_ROLE, condition="doc.amount > 1000"),
                transition(PENDING, APPROVE, APPROVED, CHECKER_ROLE),
                transition(APPROVED, CANCEL, CANCELLED, APPROVER_ROLE),
                transition(APPROVED, CANCEL, CANCELLED, CHECKER_ROLE),
            ],
        }
    ).insert(ignore_permissions=True)


def make_numbered_doctype() -> None:
    """A request named by autoincrement, which isn't submitted, with a Workflow that takes it from
    Draft to Pending, where it waits for the approvers' action, and on to Rejected."""
    frappe.get_doc(
        {
            "doctype": "DocType",
            "name": NUMBERED,
            "module": "Contacts",
            "custom": 1,
            "autoname": "autoincrement",
            "title_field": "title",
            "fields": [{"fieldname": "title", "label": "Title", "fieldtype": "Data", "reqd": 1}],
            "permissions": [
                {"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1},
                {"role": APPROVER_ROLE, "read": 1, "write": 1},
            ],
        }
    ).insert(ignore_permissions=True)
    frappe.get_doc(
        {
            "doctype": "Workflow",
            "workflow_name": NUMBERED_WORKFLOW,
            "document_type": NUMBERED,
            "is_active": 1,
            "send_email_alert": 0,
            "workflow_state_field": STATE_FIELD,
            "states": [
                {"state": state, "doc_status": "0", "allow_edit": APPROVER_ROLE} for state in (DRAFT, PENDING, REJECTED)
            ],
            "transitions": [
                {"state": DRAFT, "action": SEND, "next_state": PENDING, "allowed": "System Manager"},
                {"state": PENDING, "action": REJECT, "next_state": REJECTED, "allowed": APPROVER_ROLE},
            ],
        }
    ).insert(ignore_permissions=True)


def make_request(title: str, state: str = DRAFT, owner: str | None = None) -> str:
    """A Draft request, in `state`, made by Administrator unless `owner` is given. One sent on, to
    Pending, waits for the approvers' action as Frappe records it (its Workflow Actions), and one
    Approved is submitted."""
    frappe.set_user("Administrator")
    doc = frappe.get_doc({"doctype": REQUEST, "title": title}).insert(ignore_permissions=True)
    if state in (PENDING, APPROVED):
        apply_workflow(doc, SEND)
    if state == APPROVED:
        apply_workflow(doc, APPROVE)
    elif state not in (DRAFT, PENDING):
        frappe.db.set_value(REQUEST, doc.name, STATE_FIELD, state, update_modified=False)
    if owner:
        frappe.db.set_value(REQUEST, doc.name, "owner", owner, update_modified=False)
    frappe.db.commit()  # nosemgrep
    return doc.name


def make_numbered(title: str) -> int:
    """A numbered request, sent on to Pending by Administrator, where it waits for the approvers."""
    frappe.set_user("Administrator")
    doc = frappe.get_doc({"doctype": NUMBERED, "title": title}).insert(ignore_permissions=True)
    apply_workflow(doc, SEND)
    frappe.db.commit()  # nosemgrep
    return doc.name


def submitted_in_the_background(queued: bool) -> None:
    """Have the request's submits queued in the background, or not."""
    frappe.set_user("Administrator")
    frappe.db.set_value("DocType", REQUEST, "queue_in_background", int(queued))
    frappe.clear_cache(doctype=REQUEST)
    frappe.db.commit()  # nosemgrep


def delete_user_permission(name: str) -> None:
    frappe.set_user("Administrator")
    frappe.delete_doc("User Permission", name, ignore_permissions=True)
    frappe.db.commit()  # nosemgrep


@contextmanager
def listed_in_settings(fieldname: str) -> Iterator[None]:
    """The request listed in one of Crema Settings' DocType lists, such as Read-only DocTypes,
    while the block runs."""
    settings = frappe.get_single("Crema Settings")
    settings.append(fieldname, {"document_type": REQUEST})
    settings.save(ignore_permissions=True)
    frappe.db.commit()  # nosemgrep
    try:
        yield
    finally:
        frappe.set_user("Administrator")
        settings.reload()
        settings.set(fieldname, [row for row in settings.get(fieldname) if row.document_type != REQUEST])
        settings.save(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep
