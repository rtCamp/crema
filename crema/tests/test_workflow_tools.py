"""The workflow tools: the records waiting for the user's workflow action, the actions a record's
workflow offers the user, and taking one, through Frappe's own workflow, with its roles, conditions
and self-approval rule, and the permission each change of docstatus needs.

They run on a DocType of their own, made for the tests, with a Workflow of its own, so the other
document tools' tests run on DocTypes without one. Each call commits, so the fixtures are committed
in setUpClass and deleted by a class cleanup.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import frappe
from frappe.model.workflow import apply_workflow
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp.registry import get_server
from crema.tests.test_mcp import call_tool, delete_call_logs, make_user, rpc
from crema.utils.contants import ACTION_LOG_DOCTYPE, MCP_USER_ROLE, MCP_WRITE_ROLE

REQUEST = "MCP Test Request"
WORKFLOW = "MCP Test Request Approval"
STATE_FIELD = "workflow_state"
DRAFT, PENDING, APPROVED, REJECTED, CANCELLED = (
    "MCP Draft",
    "MCP Pending",
    "MCP Approved",
    "MCP Rejected",
    "MCP Cancelled",
)
SEND, APPROVE, REJECT, ESCALATE, CANCEL = "MCP Send", "MCP Approve", "MCP Reject", "MCP Escalate", "MCP Cancel"
REQUESTER_ROLE = "MCP Test Requester"
APPROVER_ROLE = "MCP Test Approver"
# May take the approve action too, but not submit what it submits.
CHECKER_ROLE = "MCP Test Checker"
ROLES = (REQUESTER_ROLE, APPROVER_ROLE, CHECKER_ROLE)

REQUESTER = "mcp-flow-requester@example.com"
APPROVER = "mcp-flow-approver@example.com"
# An approver without Crema Write User.
READER = "mcp-flow-reader@example.com"
CHECKER = "mcp-flow-checker@example.com"
OUTSIDER = "mcp-flow-outsider@example.com"
RESTRICTED = "mcp-flow-restricted@example.com"
USERS = (REQUESTER, APPROVER, READER, CHECKER, OUTSIDER, RESTRICTED)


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
        make_user(REQUESTER, [MCP_USER_ROLE, MCP_WRITE_ROLE, REQUESTER_ROLE])
        make_user(APPROVER, [MCP_USER_ROLE, MCP_WRITE_ROLE, REQUESTER_ROLE, APPROVER_ROLE])
        make_user(READER, [MCP_USER_ROLE, APPROVER_ROLE])
        make_user(CHECKER, [MCP_USER_ROLE, MCP_WRITE_ROLE, CHECKER_ROLE])
        make_user(OUTSIDER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(RESTRICTED, [MCP_USER_ROLE, MCP_WRITE_ROLE, APPROVER_ROLE])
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

        # Each action is noted on the record's timeline, by whoever took it.
        notes = frappe.get_all(
            "Comment",
            filters={"reference_doctype": REQUEST, "reference_name": name, "comment_type": "Info"},
            fields=["owner", "content"],
            order_by="creation asc",
        )
        self.assertEqual(
            [(note.owner, note.content.split(", change ")[0]) for note in notes],
            [
                (REQUESTER, f"took the action {SEND} through Crema (AI)"),
                (APPROVER, f"took the action {APPROVE} through Crema (AI)"),
                (APPROVER, f"took the action {CANCEL} through Crema (AI)"),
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
        # The checker may take Approve, but not submit what it submits.
        pending = make_request("Checked", PENDING)
        self.assertIn(APPROVE, [action["action"] for action in self.actions(pending, as_user=CHECKER)])
        self.refused(
            "apply_workflow_action", "permission", as_user=CHECKER, doctype=REQUEST, name=pending, action=APPROVE
        )
        self.assertEqual(frappe.db.get_value(REQUEST, pending, "docstatus"), 0)

    def test_who_may_not(self):
        pending = make_request("Guarded", PENDING)
        arguments = {"doctype": REQUEST, "name": pending, "action": APPROVE}
        self.refused("get_workflow_actions", "permission", as_user=OUTSIDER, doctype=REQUEST, name=pending)
        self.refused("apply_workflow_action", "permission", as_user=OUTSIDER, **arguments)
        # Owning the record without the role grants nothing.
        owned = make_request("Outsider's", PENDING, owner=OUTSIDER)
        self.refused("apply_workflow_action", as_user=OUTSIDER, doctype=REQUEST, name=owned, action=REJECT)
        # An approver without Crema Write User, reaching the tool anyway, is told only that they may not.
        frappe.set_user(APPROVER)
        server = get_server()
        frappe.set_user(READER)
        refused = call_tool("apply_workflow_action", server=server, **arguments)
        self.assertIn("not allowed to create or change records", refused["content"][0]["text"])
        self.refused("apply_workflow_action", "permission", as_user=RESTRICTED, **arguments)
        self.assertEqual(self.actions(self.reachable, as_user=RESTRICTED)[0]["action"], APPROVE)

        frappe.set_user("Guest")
        refused = rpc(server, "tools/call", {"name": "apply_workflow_action", "arguments": arguments})
        self.assertIn("Login is required", refused["result"]["content"][0]["text"])
        self.assertEqual(frappe.db.get_value(REQUEST, pending, STATE_FIELD), PENDING)

    def test_a_read_only_doctype_is_refused(self):
        pending = make_request("Read only", PENDING)
        with listed_in_settings("read_only_doctypes"):
            self.refused(
                "apply_workflow_action",
                f"{REQUEST} can't be changed through the AI assistant.",
                doctype=REQUEST,
                name=pending,
                action=APPROVE,
            )

    def test_a_doctype_without_a_workflow(self):
        self.refused("get_workflow_actions", "User records have no workflow.", doctype="User", name=APPROVER)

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

    def test_pending_approvals_page(self):
        make_request("Page one", PENDING), make_request("Page two", PENDING)
        first = self.ask("get_pending_approvals", doctype=REQUEST, limit=1)
        self.assertEqual((len(first["data"]), first["has_more"]), (1, True))
        second = self.ask("get_pending_approvals", doctype=REQUEST, limit=1, offset=1)
        self.assertNotEqual(first["data"][0]["name"], second["data"][0]["name"])

        frappe.set_user("Guest")
        refused = rpc(get_server(), "tools/call", {"name": "get_pending_approvals", "arguments": {}})
        self.assertIn("Login is required", refused["result"]["content"][0]["text"])


def delete_test_records() -> None:
    """Delete the Workflow, the test DocType, its records and the users, which tool calls have
    committed."""
    frappe.set_user("Administrator")
    if frappe.db.exists("Workflow", WORKFLOW):
        frappe.delete_doc("Workflow", WORKFLOW, force=True, ignore_permissions=True)
    # The state field the Workflow added, which deleting it leaves.
    frappe.db.delete("Custom Field", {"dt": REQUEST})
    frappe.db.delete("Property Setter", {"doc_type": REQUEST})
    for doctype in ("Workflow Action", "Comment", "Version"):
        field = "reference_doctype" if doctype != "Version" else "ref_doctype"
        frappe.db.delete(doctype, {field: REQUEST})
    frappe.db.delete("User Permission", {"allow": REQUEST})
    if frappe.db.table_exists(REQUEST):
        frappe.db.delete(REQUEST)
    if frappe.db.exists("DocType", REQUEST):
        frappe.delete_doc("DocType", REQUEST, force=True, ignore_permissions=True)
    for state in (DRAFT, PENDING, APPROVED, REJECTED, CANCELLED):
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
    on their own request, or Rejected; Escalate only for amounts over 1000; and Approved → Cancelled."""
    for state in (DRAFT, PENDING, APPROVED, REJECTED, CANCELLED):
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
            ],
            "transitions": [
                transition(DRAFT, SEND, PENDING, REQUESTER_ROLE),
                transition(PENDING, APPROVE, APPROVED, APPROVER_ROLE, allow_self_approval=0),
                transition(PENDING, REJECT, REJECTED, APPROVER_ROLE),
                transition(PENDING, ESCALATE, REJECTED, APPROVER_ROLE, condition="doc.amount > 1000"),
                transition(PENDING, APPROVE, APPROVED, CHECKER_ROLE),
                transition(APPROVED, CANCEL, CANCELLED, APPROVER_ROLE),
            ],
        }
    ).insert(ignore_permissions=True)


def make_request(title: str, state: str = DRAFT, owner: str | None = None) -> str:
    """A Draft request, in `state`, made by Administrator unless `owner` is given. One sent on, to
    Pending, waits for the approvers' action as Frappe records it (its Workflow Actions)."""
    frappe.set_user("Administrator")
    doc = frappe.get_doc({"doctype": REQUEST, "title": title}).insert(ignore_permissions=True)
    if state == PENDING:
        apply_workflow(doc, SEND)
    elif state != DRAFT:
        frappe.db.set_value(REQUEST, doc.name, STATE_FIELD, state, update_modified=False)
    if owner:
        frappe.db.set_value(REQUEST, doc.name, "owner", owner, update_modified=False)
    frappe.db.commit()  # nosemgrep
    return doc.name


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
