"""The tools that create, update, submit, cancel and delete records: what the user may set, what they
are shown before they confirm, and that Frappe's own permissions still decide.

They run on DocTypes of their own, made for the tests: an order that can be submitted, with a child
table, and fields of each kind the tools treat differently, and a template named by hand. Each call commits, so the fixtures are
committed in setUpClass and deleted by a class cleanup.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now
from frappe.utils.password import get_decrypted_password

from crema.install import create_mcp_roles
from crema.mcp.changes import created_note, removed_note
from crema.mcp.registry import get_server
from crema.mcp.timeline import note_on_timeline
from crema.tests.test_mcp import (
    call_tool,
    delete_call_logs,
    last_call_log,
    make_user,
    mcp_lists,
    rpc,
    tool_names,
)
from crema.tests.test_registry import planner_on
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETTINGS_LIST_DEFAULTS,
)

ORDER = "MCP Test Order"
ORDER_ITEM = "MCP Test Order Item"
# A settings page (Single DocType) the clerk may change.
SETTINGS = "MCP Test Settings"
# Named by hand, as Client Script and Print Format are.
TEMPLATE = "MCP Test Template"
CLERK_ROLE = "MCP Test Clerk"
CLERK = "mcp-docs-clerk@example.com"
NO_WRITE_ROLE = "mcp-docs-reader@example.com"
OUTSIDER = "mcp-docs-outsider@example.com"
RESTRICTED = "mcp-docs-restricted@example.com"
# A System Manager other than Administrator, who may customise DocTypes.
CUSTOMISER = "mcp-docs-customiser@example.com"
# A clerk who may use the planner too, where it is on.
PLANNER = "mcp-docs-planner@example.com"
USERS = (CLERK, NO_WRITE_ROLE, OUTSIDER, RESTRICTED, CUSTOMISER, PLANNER)
DOCUMENT_TOOLS = {"create_document", "update_document", "submit_document", "cancel_document", "delete_document"}


class TestDocumentTools(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))

        create_mcp_roles()
        frappe.get_doc({"doctype": "Role", "role_name": CLERK_ROLE}).insert(ignore_permissions=True)
        make_doctypes()
        make_user(CLERK, [MCP_USER_ROLE, MCP_WRITE_ROLE, CLERK_ROLE])
        make_user(NO_WRITE_ROLE, [MCP_USER_ROLE, CLERK_ROLE])
        make_user(OUTSIDER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(RESTRICTED, [MCP_USER_ROLE, MCP_WRITE_ROLE, CLERK_ROLE])
        make_user(CUSTOMISER, [MCP_USER_ROLE, MCP_WRITE_ROLE, "System Manager"])
        make_user(PLANNER, [MCP_USER_ROLE, MCP_WRITE_ROLE, CLERK_ROLE, MCP_PLANNER_ROLE])
        cls.mine = make_order("Mine")
        cls.other = make_order("Other")
        # RESTRICTED may only reach `mine`.
        frappe.get_doc(
            {"doctype": "User Permission", "user": RESTRICTED, "allow": ORDER, "for_value": cls.mine}
        ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        delete_test_records()

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = CLERK, **arguments) -> dict:
        frappe.set_user(as_user)
        return call_tool(tool, server=get_server(), **arguments)

    def ask(self, tool: str, as_user: str = CLERK, **arguments) -> dict:
        """Call the tool for its preview, which must succeed, and return what the AI gets back."""
        result = self.call(tool, as_user, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def confirm(self, tool: str, as_user: str = CLERK, **arguments) -> dict:
        """Call the tool, confirm its preview, and return what the change returned."""
        token = self.ask(tool, as_user, **arguments)["confirmation_token"]
        result = self.call(tool, as_user, **arguments, confirmation_token=token)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def refused(self, tool: str, *messages: str, as_user: str = CLERK, **arguments) -> str:
        result = self.call(tool, as_user, **arguments)
        self.assertTrue(result.get("isError"), result)
        text = result["content"][0]["text"]
        for message in messages:
            self.assertIn(message, text)
        return text

    def test_create_previews_then_saves_a_draft_with_its_rows(self):
        values = {
            "customer_name": "Acme",
            "amount": 120,
            "assignee": CLERK,
            "items": [{"item": "Bolt", "qty": 4}, {"item": "Nut"}],
        }
        preview = self.ask("create_document", doctype=ORDER, values=values)["preview"]
        self.assertEqual((preview["action"], preview["record"]), (f"Create {ORDER}", None))
        self.assertEqual(
            preview["details"],
            [
                {"label": "Customer Name", "value": "Acme"},
                {"label": "Amount", "value": "120"},
                {"label": "Assignee", "value": CLERK},
            ],
        )
        self.assertEqual(
            preview["tables"],
            [{"label": "Items", "columns": ["Item", "Qty"], "rows": [["Bolt", "4"], ["Nut", ""]], "total_rows": 2}],
        )
        self.assertEqual(preview["note"], "It is saved as a Draft, to be submitted later.")
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Acme"}))

        result = self.confirm("create_document", doctype=ORDER, values=values)
        doc = frappe.get_doc(ORDER, result["name"])
        self.assertEqual((doc.docstatus, doc.customer_name, doc.owner), (0, "Acme", CLERK))
        self.assertEqual([(row.item, row.qty) for row in doc.items], [("Bolt", 4), ("Nut", 0)])
        # Fetched by Frappe from the assignee, not given.
        self.assertEqual(doc.assignee_name, frappe.utils.get_fullname(CLERK))
        self.assertEqual(result["docstatus"], "Draft")
        self.assertTrue(result["form_url"].endswith(f"/{doc.name}"))
        logged = last_call_log(CLERK)
        self.assertEqual(
            (logged["tool"], logged["result"], logged["ref_doctype"]), ("create_document", "Success", ORDER)
        )

    def test_only_fields_the_user_could_fill_in_are_set(self):
        values = {
            "customer_name": "Sneaky",
            "computed": "x",  # read-only
            "assignee_name": "x",  # fetched from the assignee
            "hidden_note": "x",  # hidden
            "secret": "x",  # at a permission level the clerk can't write
            "docstatus": 1,
            "owner": "Administrator",
            "nope": "x",
            "status": "Shipped",  # not one of its options
            "amount": "lots",
            "due_date": "next friday",
            "items": [{"item": "Bolt", "price": 3}],
        }
        text = self.refused(
            "create_document",
            "You are not allowed to set Secret (secret).",
            "docstatus can't be set",
            "owner can't be set",
            f"{ORDER} has no field nope.",
            "Status must be one of: Open, Closed.",
            "Amount takes a number.",
            "Due Date takes a date, such as 2026-10-15.",
            f"Items row 1: {ORDER_ITEM} has no field price.",
            doctype=ORDER,
            values=values,
        )
        # What the form fills in itself is left out, not refused.
        for fieldname in ("computed", "assignee_name", "hidden_note"):
            self.assertNotIn(fieldname, text)
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Sneaky"}))

    def test_values_for_fields_the_form_fills_in_are_left_out(self):
        values = {"customer_name": "Filled in", "computed": "x", "assignee_name": "Someone", "hidden_note": "y"}
        preview = self.ask("create_document", doctype=ORDER, values=values)["preview"]
        self.assertEqual(
            preview["note"],
            "It is saved as a Draft, to be submitted later. Left out, as the form fills them in itself: "
            "Computed: x; Assignee Name: Someone; Hidden Note: y.",
        )
        self.assertEqual([detail["label"] for detail in preview["details"]], ["Customer Name"])
        name = self.confirm("create_document", doctype=ORDER, values=values)["name"]
        saved = frappe.db.get_value(ORDER, name, ["computed", "assignee_name", "hidden_note"], as_dict=True)
        self.assertEqual(saved, {"computed": None, "assignee_name": None, "hidden_note": None})

        # The same on an update, which changes the rest.
        update = {"doctype": ORDER, "name": name, "values": {"computed": "z", "amount": 4}}
        preview = self.ask("update_document", **update)["preview"]
        self.assertEqual(preview["note"], "Left out, as the form fills them in itself: Computed: z.")
        self.confirm("update_document", **update)
        self.assertEqual(frappe.db.get_value(ORDER, name, ["amount", "computed"]), (4, None))

    def test_the_ai_sets_a_field_the_form_fills_in_where_it_names_it(self):
        # Reference Type is hidden and read-only, as the form's script fills it in, but Reference Name
        # names a record only with it.
        row = {"item": "Bolt", "ref_name": CLERK, "ref_doctype": "User"}
        create = {
            "doctype": ORDER,
            "values": {"customer_name": "Linked", "computed": "kept", "items": [row]},
            "set_form_filled": ["ref_doctype", "computed"],
        }
        preview = self.ask("create_document", **create)["preview"]
        self.assertEqual(
            preview["note"],
            "Set, though the form fills them in itself: Computed: kept; Items row 1: Reference Type: User. "
            "It is saved as a Draft, to be submitted later.",
        )
        name = self.confirm("create_document", **create)["name"]
        self.assertEqual(frappe.db.get_value(ORDER, name, "computed"), "kept")
        self.assertEqual(
            frappe.db.get_value(ORDER_ITEM, {"parent": name}, ["ref_doctype", "ref_name"]), ("User", CLERK)
        )

        # Not named, it is left out as ever, and the link is refused, saying what to do.
        self.refused(
            "create_document",
            "Items row 1: Reference Name needs Reference Type (ref_doctype), the DocType of the record it names, "
            "which the form fills in itself: give ref_doctype with it, and name it in set_form_filled.",
            doctype=ORDER,
            values={"customer_name": "Not named", "items": [row]},
        )
        # A record that isn't of that DocType is refused, as any link to one that doesn't exist.
        wrong = {"item": "Bolt", "ref_name": "nobody@example.com", "ref_doctype": "User"}
        self.refused(
            "create_document",
            "Could not find",
            doctype=ORDER,
            values={"customer_name": "Wrong", "items": [wrong]},
            set_form_filled=["ref_doctype"],
        )

    def test_naming_a_field_never_sets_one_the_user_may_not(self):
        # A password, a field at a permission level the user can't write, and a name that isn't a field.
        self.refused(
            "create_document",
            "pin can't be set through the AI assistant.",
            "You are not allowed to set Secret (secret).",
            f"set_form_filled names nothing_here, which isn't a field of {ORDER} or its tables.",
            doctype=ORDER,
            values={"customer_name": "Sneaky", "pin": "1234", "secret": "x"},
            set_form_filled=["pin", "secret", "nothing_here"],
        )
        # Where an admin keeps these fields from the AI, naming one is refused.
        with patch("crema.mcp.changes.form_filled_allowed", return_value=False):
            self.refused(
                "create_document",
                "You are not allowed to set fields the form fills in itself through the AI assistant.",
                doctype=ORDER,
                values={"customer_name": "Kept out", "computed": "x"},
                set_form_filled=["computed"],
            )
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["in", ["Sneaky", "Kept out"]]}))

    def test_describe_doctype_says_what_the_form_fills_in(self):
        fields = {field["fieldname"]: field for field in self.ask("describe_doctype", doctype=ORDER)["fields"]}
        self.assertEqual(fields["status"]["default"], "Open")
        self.assertTrue(fields["computed"]["read_only"])
        self.assertEqual(fields["assignee_name"]["fetched_from"], "assignee.full_name")
        self.assertNotIn("default", fields["amount"])

    def test_password_fields_are_never_set_nor_logged(self):
        self.refused(
            "create_document",
            "pin can't be set through the AI assistant.",
            doctype=ORDER,
            values={"customer_name": "Locked", "pin": "4321"},
        )
        self.refused("update_document", "pin can't be set", doctype=ORDER, name=self.mine, values={"pin": "4321"})
        self.refused(
            "update_document",
            "Items row 1: lock_code can't be set",
            doctype=ORDER,
            name=self.mine,
            values={"items": [{"item": "Safe", "lock_code": "4321"}]},
        )
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Locked"}))
        self.assertIsNone(get_decrypted_password(ORDER, self.mine, "pin", raise_exception=False))
        # Masked in the log by their type, though not named like secrets.
        self.assertIn('"lock_code": "********"', last_call_log(CLERK)["arguments"])
        self.assertFalse(frappe.get_all(ACTION_LOG_DOCTYPE, {"user": CLERK, "arguments": ["like", "%4321%"]}))

    def test_create_needs_the_required_values_and_records_that_exist(self):
        self.refused(
            "create_document",
            "These required values are missing: Customer Name, Items row 1: Item.",
            doctype=ORDER,
            values={"amount": 1, "items": [{"qty": 1}]},
        )
        self.refused(
            "create_document",
            "Could not find Assignee: nobody@example.com",
            doctype=ORDER,
            values={"customer_name": "Ghost", "assignee": "nobody@example.com"},
        )

    def test_update_shows_and_makes_only_the_changes(self):
        name = make_order("Update me", items=[("Bolt", 4), ("Nut", 10)])
        first, second = (row.name for row in frappe.get_doc(ORDER, name).items)
        arguments = {
            "doctype": ORDER,
            "name": name,
            "values": {"status": "Closed", "amount": 0, "items": [{"name": first, "qty": 5}, {"item": "Washer"}]},
            "remove_rows": {"items": [second]},
        }
        preview = self.ask("update_document", **arguments)["preview"]
        self.assertEqual(preview["action"], f"Update {ORDER}")
        self.assertEqual(preview["record"]["name"], name)
        # amount is 0 already, so it isn't a change.
        self.assertEqual(preview["details"], [{"label": "Status", "value": "Open → Closed"}])
        self.assertEqual(
            preview["tables"],
            [
                {
                    "label": "Items",
                    "columns": ["Row", "Qty", "Item"],
                    "rows": [["#1", "4 → 5", ""], ["New", "—", "Washer"], ["#2 removed", "", ""]],
                    "total_rows": 3,
                }
            ],
        )

        token = self.ask("update_document", **arguments)["confirmation_token"]
        self.assertFalse(self.call("update_document", **arguments, confirmation_token=token).get("isError"))
        doc = frappe.get_doc(ORDER, name)
        self.assertEqual(doc.status, "Closed")
        # The changed row keeps the fields not given.
        self.assertEqual([(row.idx, row.item, row.qty) for row in doc.items], [(1, "Bolt", 5), (2, "Washer", 0)])

    def test_update_refuses_no_change_and_fields_set_once(self):
        name = make_order("Settled", reference="REF-1")
        self.refused(
            "update_document",
            "Nothing would change: the record already has these values.",
            doctype=ORDER,
            name=name,
            values={"customer_name": "Settled"},
        )
        self.refused(
            "update_document",
            "Reference can only be set when the record is created.",
            doctype=ORDER,
            name=name,
            values={"reference": "REF-2"},
        )
        self.refused(
            "update_document",
            "Items has no row nope.",
            doctype=ORDER,
            name=name,
            values={"items": [{"name": "nope", "qty": 1}]},
        )

    def test_a_confirmation_is_refused_once_the_record_has_changed(self):
        name = make_order("Racing")
        arguments = {"doctype": ORDER, "name": name, "values": {"amount": 5}}
        token = self.ask("update_document", **arguments)["confirmation_token"]
        # Someone else saves it meanwhile.
        frappe.set_user("Administrator")
        doc = frappe.get_doc(ORDER, name)
        doc.customer_name = "Racing, edited"
        doc.save()
        frappe.db.commit()  # nosemgrep

        self.refused(
            "update_document",
            "the record has changed since the user was shown its preview",
            **arguments,
            confirmation_token=token,
        )
        self.assertEqual(frappe.db.get_value(ORDER, name, "amount"), 0)
        logged = last_call_log(CLERK)
        self.assertEqual((logged["result"], logged["gate"]), ("Denied", "Confirmation"))

    def test_submit_then_cancel(self):
        name = make_order("Final", items=[("Bolt", 4)])
        preview = self.ask("submit_document", doctype=ORDER, name=name)["preview"]
        self.assertEqual(preview["action"], f"Submit {ORDER}")
        self.assertIn({"label": "Customer Name", "value": "Final"}, preview["details"])
        self.assertEqual(preview["tables"][0]["rows"], [["Bolt", "4"]])
        self.assertIn("Submitting makes it final", preview["note"])
        self.assertEqual(self.confirm("submit_document", doctype=ORDER, name=name)["docstatus"], "Submitted")
        self.assertEqual(frappe.db.get_value(ORDER, name, "docstatus"), 1)

        # Once submitted, only fields allowed after submission change.
        self.refused(
            "update_document",
            "Amount can't be changed once the record is submitted.",
            doctype=ORDER,
            name=name,
            values={"amount": 9},
        )
        self.confirm("update_document", doctype=ORDER, name=name, values={"remarks": "Shipped late"})
        self.assertEqual(frappe.db.get_value(ORDER, name, "remarks"), "Shipped late")
        self.refused("submit_document", "Only a Draft can be submitted.", doctype=ORDER, name=name)
        self.refused("delete_document", "Only a Draft can be deleted", doctype=ORDER, name=name)

        self.assertIn("Undoing it amends it", self.ask("cancel_document", doctype=ORDER, name=name)["preview"]["note"])
        self.assertEqual(self.confirm("cancel_document", doctype=ORDER, name=name)["docstatus"], "Cancelled")
        self.refused(
            "update_document", "A cancelled record can't be changed.", doctype=ORDER, name=name, values={"remarks": "x"}
        )
        self.refused("cancel_document", "Only a submitted record can be cancelled.", doctype=ORDER, name=name)

    def test_a_record_submitted_records_link_to_is_not_cancelled(self):
        first = make_order("First", docstatus=1)
        make_order("Second", previous_order=first, docstatus=1)
        text = self.refused("cancel_document", "Cannot delete or cancel because", doctype=ORDER, name=first)
        self.assertNotIn("<", text)  # Frappe's links to those records, as text
        self.assertEqual(frappe.db.get_value(ORDER, first, "docstatus"), 1)

    def test_what_links_to_a_record_decides_how_it_is_removed(self):
        # As the guide delete-or-cancel-records tells the AI. Cancelling waits only on the submitted
        # records that link to it: a draft that links to it doesn't stop it.
        first = make_order("Chain 1", docstatus=1)
        second = make_order("Chain 2", previous_order=first, docstatus=1)
        make_order("Chain draft", previous_order=first)
        self.refused("cancel_document", second, doctype=ORDER, name=first)
        self.confirm("cancel_document", doctype=ORDER, name=second)
        self.assertEqual(self.confirm("cancel_document", doctype=ORDER, name=first)["docstatus"], "Cancelled")

        # Deleting waits on every record that links to it, a cancelled one too.
        draft = make_order("Kept by links")
        linked_draft = make_order("Links as a draft", previous_order=draft)
        cancelled = make_order("Links once cancelled", previous_order=draft, docstatus=1)
        self.confirm("cancel_document", doctype=ORDER, name=cancelled)
        self.refused("delete_document", "Cannot delete or cancel because", doctype=ORDER, name=draft)
        self.confirm("delete_document", doctype=ORDER, name=linked_draft)
        self.refused("delete_document", cancelled, doctype=ORDER, name=draft)
        self.assertTrue(frappe.db.exists(ORDER, draft))

    def test_delete_a_draft_keeps_a_copy_in_deleted_documents(self):
        name = make_order("Doomed")
        preview = self.ask("delete_document", doctype=ORDER, name=name)["preview"]
        self.assertEqual((preview["action"], preview["record"]["name"]), (f"Delete {ORDER}", name))
        self.assertIn("Deleted Documents", preview["note"])
        result = self.confirm("delete_document", doctype=ORDER, name=name)
        self.assertEqual((result["deleted"], result["name"]), (True, name))
        self.assertTrue(result["list_url"].endswith("/mcp-test-order"))
        self.assertFalse(frappe.db.exists(ORDER, name))
        self.assertTrue(frappe.db.exists("Deleted Document", {"deleted_doctype": ORDER, "deleted_name": name}))

    # Undo

    def undo(self, result: dict, as_user: str = CLERK) -> tuple[dict, dict]:
        """Undo the change that returned `result`: the undo's preview, and what it returned."""
        change = {"change_id": result["change_id"]}
        return self.ask("undo_change", as_user, **change)["preview"], self.confirm("undo_change", as_user, **change)

    def test_each_change_is_noted_on_the_records_timeline(self):
        created = self.confirm("create_document", doctype=ORDER, values={"customer_name": "Noted"})
        name = created["name"]
        updated = self.confirm("update_document", doctype=ORDER, name=name, values={"amount": 4})
        submitted = self.confirm("submit_document", doctype=ORDER, name=name)
        cancelled = self.confirm("cancel_document", doctype=ORDER, name=name)
        modified = frappe.db.get_value(ORDER, name, "modified")
        self.assertEqual(
            timeline_notes(ORDER, name),
            [
                (CLERK, f"created this through Crema (AI), change {created['change_id']}"),
                (CLERK, f"changed this through Crema (AI), change {updated['change_id']}"),
                (CLERK, f"submitted this through Crema (AI), change {submitted['change_id']}"),
                (CLERK, f"cancelled this through Crema (AI), change {cancelled['change_id']}"),
            ],
        )

        # A note doesn't change the record, so it never stops a confirmation or an undo, and the AI
        # doesn't read it.
        frappe.set_user(CLERK)
        note_on_timeline(frappe.get_doc(ORDER, name), "looked at this")
        self.assertEqual(frappe.db.get_value(ORDER, name, "modified"), modified)
        history = self.ask("get_document_history", doctype=ORDER, name=name)
        self.assertNotIn("through Crema", str(history))

    def test_an_undo_is_noted_on_the_records_timeline(self):
        name = make_order("Undo noted", amount=1)
        updated = self.confirm("update_document", doctype=ORDER, name=name, values={"amount": 2})
        self.undo(updated)
        self.assertEqual(frappe.db.get_value(ORDER, name, "amount"), 1)
        self.assertEqual(
            [text.split(" through")[0] for _user, text in timeline_notes(ORDER, name)],
            ["changed this", "undid a change to this"],
        )

        submitted = self.confirm("submit_document", doctype=ORDER, name=name)
        self.undo(submitted)
        self.assertEqual(timeline_notes(ORDER, name)[-1][1].split(" through")[0], "cancelled this, undoing its submit")
        cancelled = self.confirm("create_document", doctype=ORDER, values={"customer_name": "Amend noted"})["name"]
        self.confirm("submit_document", doctype=ORDER, name=cancelled)
        _preview, amended = self.undo(self.confirm("cancel_document", doctype=ORDER, name=cancelled))
        self.assertEqual(
            timeline_notes(ORDER, amended["name"])[0][1].split(" through")[0],
            f"amended this from {cancelled}, undoing its cancel",
        )

        # A deleted record's notes go with it: the restored one has only its undo's.
        deleted = make_order("Restore noted")
        self.undo(self.confirm("delete_document", doctype=ORDER, name=deleted))
        restored_id = last_call_log(CLERK)["confirmation"]
        self.assertEqual(
            timeline_notes(ORDER, deleted),
            [(CLERK, f"restored this, undoing its delete through Crema (AI), change {restored_id}")],
        )

    def test_undoing_a_create_deletes_the_new_draft(self):
        result = self.confirm("create_document", doctype=ORDER, values={"customer_name": "Oops", "amount": 3})
        name = result["name"]
        self.assertEqual(result["change_id"], last_call_log(CLERK)["confirmation"])

        preview, undone = self.undo(result)
        self.assertEqual((preview["action"], preview["record"]["name"]), (f"Delete {ORDER}", name))
        self.assertEqual(preview["note"], "This undoes creating it.")
        self.assertEqual((undone["deleted"], undone["undone"]), (True, True))
        self.assertNotIn("change_id", undone)  # an undo isn't undone in turn
        self.assertFalse(frappe.db.exists(ORDER, name))

        # The change is marked undone by the undo, whose own row names the record.
        undo_row = last_call_log(CLERK)
        self.assertEqual(
            (undo_row["tool"], undo_row["ref_doctype"], undo_row["ref_name"]), ("undo_change", ORDER, name)
        )
        undone_by = frappe.db.get_value(
            ACTION_LOG_DOCTYPE, {"confirmation": result["change_id"], "result": "Success"}, "undone_by"
        )
        self.assertEqual(undone_by, undo_row["confirmation"])
        self.refused("undo_change", "This change was undone already.", change_id=result["change_id"])

    def test_undoing_an_update_puts_back_the_values_and_rows(self):
        name = make_order("Before", items=[("Bolt", 4), ("Nut", 1)], amount=10)
        bolt, nut = frappe.get_all(ORDER_ITEM, {"parent": name}, pluck="name", order_by="idx")
        values = {"amount": 50, "items": [{"name": bolt, "qty": 9}, {"item": "Washer"}]}
        result = self.confirm("update_document", doctype=ORDER, name=name, values=values, remove_rows={"items": [nut]})

        preview, undone = self.undo(result)
        self.assertEqual(preview["action"], f"Restore {ORDER}")
        self.assertIn({"label": "Amount", "value": "50 → 10"}, preview["details"])
        self.assertEqual(undone["name"], name)
        doc = frappe.get_doc(ORDER, name)
        self.assertEqual(doc.amount, 10)
        self.assertEqual(sorted((row.item, row.qty) for row in doc.items), [("Bolt", 4), ("Nut", 1)])

    def test_an_undo_puts_back_the_values_the_form_fills_in(self):
        name = make_order("Linked rows", items=[("Bolt", 1), ("Nut", 2)], amount=1)
        bolt, nut = frappe.get_all(ORDER_ITEM, {"parent": name}, pluck="name", order_by="idx")
        frappe.db.set_value(ORDER_ITEM, bolt, {"ref_doctype": "User", "ref_name": CLERK})
        frappe.db.set_value(ORDER, name, "computed", "before")
        frappe.db.commit()  # nosemgrep
        result = self.confirm(
            "update_document",
            doctype=ORDER,
            name=name,
            values={"computed": "after", "items": [{"name": nut, "ref_doctype": "User", "ref_name": CLERK}]},
            remove_rows={"items": [bolt]},
            set_form_filled=["computed", "ref_doctype"],
        )
        self.undo(result)
        # The values the update set, and the row it removed, with the DocType its link names.
        doc = frappe.get_doc(ORDER, name)
        self.assertEqual(doc.computed, "before")
        rows = sorted((row.item, row.ref_doctype, row.ref_name) for row in doc.items)
        self.assertEqual(rows, [("Bolt", "User", CLERK), ("Nut", None, None)])

    def test_nothing_is_undone_once_the_record_has_changed(self):
        name = make_order("Edited")
        result = self.confirm("update_document", doctype=ORDER, name=name, values={"amount": 5})
        frappe.db.set_value(ORDER, name, "remarks", "Edited by hand")  # updates modified
        frappe.db.commit()  # nosemgrep
        message = f"{ORDER} {name} has changed since, so nothing was undone."
        self.refused("undo_change", message, change_id=result["change_id"])
        self.assertEqual(frappe.db.get_value(ORDER, name, "amount"), 5)

    def test_undoing_a_submit_cancels_and_undoing_a_cancel_amends(self):
        name = make_order("Lifecycle")
        preview, undone = self.undo(self.confirm("submit_document", doctype=ORDER, name=name))
        self.assertEqual(preview["action"], f"Cancel {ORDER}")
        self.assertEqual(undone["docstatus"], "Cancelled")

        submitted = make_order("Cancelled by mistake", docstatus=1)
        preview, undone = self.undo(self.confirm("cancel_document", doctype=ORDER, name=submitted))
        self.assertEqual(preview["action"], f"Amend {ORDER}")
        self.assertEqual((undone["name"], undone["docstatus"]), (f"{submitted}-1", "Draft"))
        self.assertEqual(frappe.db.get_value(ORDER, undone["name"], "amended_from"), submitted)

    def test_undoing_a_delete_restores_the_draft(self):
        name = make_order("Deleted by mistake", items=[("Bolt", 2)])
        preview, undone = self.undo(self.confirm("delete_document", doctype=ORDER, name=name))
        self.assertEqual((preview["action"], preview["record"]["name"]), (f"Restore {ORDER}", name))
        self.assertEqual(undone["name"], name)
        doc = frappe.get_doc(ORDER, name)
        self.assertEqual((doc.customer_name, [row.item for row in doc.items]), ("Deleted by mistake", ["Bolt"]))
        self.assertEqual(
            frappe.db.get_value("Deleted Document", {"deleted_doctype": ORDER, "deleted_name": name}, "restored"), 1
        )

    def test_only_the_users_own_undoable_changes_are_undone(self):
        result = self.confirm("create_document", doctype=ORDER, values={"customer_name": "Mine to undo"})
        self.refused("undo_change", "There is no change", as_user=RESTRICTED, change_id=result["change_id"])
        self.refused("undo_change", "There is no change", change_id="0123456789ab")
        self.assertTrue(frappe.db.exists(ORDER, result["name"]))
        # A change that recorded nothing to undo, such as an undo.
        self.undo(result)
        undo_id = last_call_log(CLERK)["confirmation"]
        self.refused("undo_change", "This change can't be undone through the AI assistant.", change_id=undo_id)

    def test_a_record_named_by_hand_takes_the_name_the_ai_gives(self):
        self.assertTrue(self.ask("describe_doctype", doctype=TEMPLATE)["named_by_hand"])
        self.assertFalse(self.ask("describe_doctype", doctype=ORDER)["named_by_hand"])

        self.refused(
            "create_document",
            f"{TEMPLATE} records are named by hand: give the new record's name.",
            doctype=TEMPLATE,
            values={"subject": "Hello"},
        )
        self.refused(
            "create_document",
            f"{ORDER} records are named by the ERP: leave out name.",
            doctype=ORDER,
            values={"customer_name": "Acme"},
            name="Acme order",
        )
        self.refused(
            "create_document", "special characters", doctype=TEMPLATE, values={"subject": "Hello"}, name="<Welcome>"
        )

        values, name = {"subject": "Hello"}, " Welcome "
        preview = self.ask("create_document", doctype=TEMPLATE, values=values, name=name)["preview"]
        self.assertEqual((preview["action"], preview["subject"]), (f"Create {TEMPLATE}", "Welcome"))
        result = self.confirm("create_document", doctype=TEMPLATE, values=values, name=name)
        self.assertEqual((result["doctype"], result["name"]), (TEMPLATE, "Welcome"))
        self.assertEqual(frappe.db.get_value(TEMPLATE, "Welcome", "subject"), "Hello")

        self.refused(
            "create_document",
            f"There is already a {TEMPLATE} named Welcome: give the new record another name.",
            doctype=TEMPLATE,
            values={"subject": "Again"},
            name="Welcome",
        )

        _preview, undone = self.undo(result)
        self.assertTrue(undone["deleted"])
        self.assertFalse(frappe.db.exists(TEMPLATE, "Welcome"))

    def test_a_plan_checks_the_names_of_records_named_by_hand(self):
        frappe.get_doc({"doctype": TEMPLATE, "subject": "Taken"}).insert(set_name="Taken", ignore_permissions=True)
        frappe.db.commit()  # nosemgrep
        steps = [
            {
                "tool": "create_document",
                "arguments": {"doctype": TEMPLATE, "values": {"subject": "A"}, "name": "First"},
            },
            # Checked before approval without step 1's result, but with the name it gives.
            {
                "tool": "create_document",
                "arguments": {"doctype": TEMPLATE, "values": {"subject": "{{step1.name}}"}, "name": "Taken"},
            },
        ]
        self.refused("start_plan", f"There is already a {TEMPLATE} named Taken", steps=steps)
        steps[1]["arguments"]["name"] = "Second"
        self.assertEqual(len(self.ask("start_plan", steps=steps)["preview"]["steps"]), 2)

    def test_a_custom_field_says_its_column_stays_once_undone(self):
        values = {"dt": ORDER, "label": "MCP Region", "fieldtype": "Data", "insert_after": "remarks"}
        preview = self.ask("create_document", CUSTOMISER, doctype="Custom Field", values=values)["preview"]
        self.assertIn(
            f"It adds the field custom_mcp_region to {ORDER}, with a column in its table at once.", preview["note"]
        )
        result = self.confirm("create_document", CUSTOMISER, doctype="Custom Field", values=values)
        fieldname = frappe.db.get_value("Custom Field", result["name"], "fieldname")
        self.assertEqual(fieldname, "custom_mcp_region")
        self.assertTrue(frappe.db.has_column(ORDER, fieldname))

        preview, _undone = self.undo(result, CUSTOMISER)
        self.assertIn(f"Its column and data stay in the {ORDER} table", preview["note"])
        self.assertFalse(frappe.db.exists("Custom Field", result["name"]))
        self.assertTrue(frappe.db.has_column(ORDER, fieldname))

    def test_a_custom_field_is_named_from_its_label(self):
        values = {"dt": ORDER, "label": "MCP PO Date", "fieldtype": "Date"}
        # Its form fills the fieldname in, so one it wouldn't get is refused, not left out.
        self.refused(
            "create_document",
            "The ERP names this field custom_mcp_po_date, from its label, not mcp_po_date: leave out fieldname",
            as_user=CUSTOMISER,
            doctype="Custom Field",
            values={**values, "fieldname": "mcp_po_date"},
        )
        values["fieldname"] = "custom_mcp_po_date"
        preview = self.ask("create_document", CUSTOMISER, doctype="Custom Field", values=values)["preview"]
        self.assertNotIn("Left out", preview["note"])
        result = self.confirm("create_document", CUSTOMISER, doctype="Custom Field", values=values)
        self.assertEqual(result["name"], f"{ORDER}-custom_mcp_po_date")

    def test_only_administrator_deletes_a_custom_field_it_added(self):
        # As a Workflow adds its state field.
        field = frappe.get_doc(
            {"doctype": "Custom Field", "dt": ORDER, "label": "MCP Admin Field", "fieldtype": "Data"}
        )
        name = field.insert(ignore_permissions=True).name
        frappe.db.commit()  # nosemgrep
        self.refused(
            "delete_document",
            f"Custom Field {name} was added by Administrator, so only Administrator can delete it.",
            as_user=CUSTOMISER,
            doctype="Custom Field",
            name=name,
        )
        self.assertIn(
            "Its column and data stay",
            self.ask("delete_document", "Administrator", doctype="Custom Field", name=name)["preview"]["note"],
        )

    def test_a_workflow_says_the_field_it_adds_stays(self):
        workflow = frappe.get_doc(
            {"doctype": "Workflow", "document_type": ORDER, "workflow_state_field": "workflow_state"}
        )
        self.assertEqual(
            created_note(workflow),
            f"It adds a hidden workflow_state field to {ORDER}, which stays if the Workflow is undone.",
        )
        self.assertEqual(removed_note(workflow), f"The workflow_state field of {ORDER} stays.")
        workflow.workflow_state_field = "status"  # a field the DocType has already
        self.assertIsNone(created_note(workflow))

    def test_a_property_setter_never_replaces_one_set_already(self):
        values = {
            "doctype_or_field": "DocField",
            "doc_type": ORDER,
            "field_name": "remarks",
            "property": "bold",
            "property_type": "Check",
            "value": "1",
        }
        result = self.confirm("create_document", CUSTOMISER, doctype="Property Setter", values=values)
        self.refused(
            "create_document",
            f"Property Setter {result['name']} already sets this property: change it with update_document instead.",
            as_user=CUSTOMISER,
            doctype="Property Setter",
            values={**values, "value": "0"},
        )
        self.assertEqual(frappe.db.get_value("Property Setter", result["name"], "value"), "1")

    def test_settings_pages_are_changed_but_never_created_or_deleted(self):
        preview = self.ask("update_document", doctype=SETTINGS, values={"max_orders": 5})["preview"]
        self.assertEqual((preview["action"], preview["record"]["name"]), (f"Update {SETTINGS}", SETTINGS))
        self.assertTrue(preview["record"]["url"].endswith("/mcp-test-settings"))
        self.assertEqual(preview["details"][0]["label"], "Max Orders")
        self.assertTrue(preview["details"][0]["value"].endswith("→ 5"))

        result = self.confirm("update_document", doctype=SETTINGS, values={"max_orders": 5})
        self.assertEqual(frappe.db.get_single_value(SETTINGS, "max_orders"), 5)
        self.assertTrue(result["form_url"].endswith("/mcp-test-settings"))
        # Undone like any update.
        self.undo(result)
        self.assertFalse(frappe.db.get_single_value(SETTINGS, "max_orders"))

        self.refused("create_document", f"{SETTINGS} is a settings page", doctype=SETTINGS, values={"max_orders": 1})
        self.refused("delete_document", "A settings page can't be deleted.", doctype=SETTINGS, name=SETTINGS)
        # Any other record is still changed by its name.
        self.refused("update_document", f"Give the name of the {ORDER} record to change.", doctype=ORDER, values={})
        # Admins may keep a settings page from the AI.
        with mcp_lists(read_only_doctypes=[{"document_type": SETTINGS}]):
            self.refused("update_document", f"{SETTINGS} can't be changed", doctype=SETTINGS, values={"max_orders": 2})
        self.assertFalse(frappe.db.get_single_value(SETTINGS, "max_orders"))

    def test_mcp_settings_and_child_tables_are_never_written(self):
        # Not even by Administrator: the AI never loosens its own limits, nor the lists kept from it.
        self.refused(
            "update_document",
            "Crema Settings can't be changed through the AI assistant.",
            as_user="Administrator",
            doctype="Crema Settings",
            values={"max_page_length": 5000},
        )
        self.assertNotEqual(frappe.db.get_single_value("Crema Settings", "max_page_length"), 5000)
        self.refused("create_document", "is a child table", doctype=ORDER_ITEM, values={"item": "x"})

    def test_admins_choose_the_doctypes_kept_from_the_ai(self):
        update = {"doctype": ORDER, "name": self.mine, "values": {"amount": 991}}
        order = {"document_type": ORDER}
        with mcp_lists(read_only_doctypes=[order]):
            self.refused("update_document", f"{ORDER} can't be changed through the AI assistant.", **update)
            self.refused("delete_document", f"{ORDER} can't be changed", doctype=ORDER, name=self.mine)
        # Nor are the hidden DocTypes, which no tool reads.
        with mcp_lists(hidden_doctypes=[order]):
            self.refused("update_document", f"DocType {ORDER} is not available over MCP", **update)
        self.assertNotEqual(frappe.db.get_value(ORDER, self.mine, "amount"), 991)
        # Nothing else is kept from it in code: the user's own permissions decide.
        with mcp_lists():
            self.ask("update_document", **update)

    def test_only_planners_have_the_ai_write_the_planner_only_doctypes(self):
        update = {"doctype": ORDER, "name": self.mine, "values": {"amount": 992}}
        with mcp_lists(planner_only_doctypes=[{"document_type": ORDER}]):
            for tool, arguments in (
                ("create_document", {"doctype": ORDER, "values": {"customer_name": "Kept"}}),
                ("update_document", update),
                ("delete_document", {"doctype": ORDER, "name": self.mine}),
            ):
                self.refused(tool, f"{ORDER} can't be changed through the AI assistant.", **arguments)
            # They are still read.
            self.ask("get_document", doctype=ORDER, name=self.mine)
            # Planners may, only where the planner is on.
            with planner_on(False):
                self.refused("update_document", f"{ORDER} can't be changed", as_user=PLANNER, **update)
            with planner_on(True):
                self.refused("update_document", f"{ORDER} can't be changed", **update)
                self.ask("update_document", as_user=PLANNER, **update)
        self.assertNotEqual(frappe.db.get_value(ORDER, self.mine, "amount"), 992)

        # Sites start with the scripts, which a System Manager could otherwise have the AI write.
        script = {"doctype": "Client Script", "name": "MCP Docs Script", "values": {"dt": ORDER, "script": "1;"}}
        with mcp_lists(planner_only_doctypes=SETTINGS_LIST_DEFAULTS["planner_only_doctypes"]):
            self.refused("create_document", "Client Script can't be changed", as_user=CUSTOMISER, **script)
        self.assertFalse(frappe.db.exists("Client Script", "MCP Docs Script"))

    def test_hidden_fields_and_tables_are_neither_shown_nor_set(self):
        name = make_order("Hidden", items=[("Bolt", 2)], remarks="Fragile")
        record = {"doctype": ORDER, "name": name}
        with mcp_lists(
            hidden_fields=[
                {"document_type": ORDER, "fieldname": "remarks"},
                {"document_type": ORDER_ITEM, "fieldname": "qty"},
            ]
        ):
            data = self.ask("get_document", **record)["data"]
            self.assertNotIn("remarks", data)
            self.assertEqual([(row["item"], "qty" in row) for row in data["items"]], [("Bolt", False)])
            self.refused("update_document", "remarks can't be set", **record, values={"remarks": "x"})
            self.refused("update_document", "qty can't be set", **record, values={"items": [{"item": "Nut", "qty": 1}]})
        with mcp_lists(hidden_doctypes=[{"document_type": ORDER_ITEM}]):
            self.assertNotIn("items", self.ask("get_document", **record)["data"])
            fields = [field["fieldname"] for field in self.ask("describe_doctype", doctype=ORDER)["fields"]]
            self.assertIn("customer_name", fields)
            self.assertNotIn("items", fields)
            self.refused("update_document", "items can't be set", **record, values={"items": [{"item": "Nut"}]})
            self.assertEqual(self.ask("submit_document", **record)["preview"]["tables"], [])

    def test_records_with_a_workflow_are_submitted_through_its_actions(self):
        name = make_order("Workflowed")
        with patch("crema.mcp.tools.documents.get_workflow_name", return_value="Order Approval"):
            self.refused(
                "submit_document",
                "submitted and cancelled through their workflow: use get_workflow_actions and apply_workflow_action",
                doctype=ORDER,
                name=name,
            )
        self.assertEqual(frappe.db.get_value(ORDER, name, "docstatus"), 0)

    def test_only_users_who_may_write_get_the_tools(self):
        frappe.set_user(NO_WRITE_ROLE)
        self.assertFalse(DOCUMENT_TOOLS & tool_names(get_server()))
        frappe.set_user(CLERK)
        server = get_server()
        self.assertLessEqual(DOCUMENT_TOOLS, tool_names(server))

        frappe.set_user(NO_WRITE_ROLE)  # reaching the tool anyway, they are told only that they may not
        refused = call_tool("update_document", server=server, doctype=ORDER, name=self.mine, values={"amount": 1})
        self.assertIn("not allowed to create or change records", refused["content"][0]["text"])

    def test_guests_are_refused(self):
        frappe.set_user(CLERK)
        server = get_server()
        frappe.set_user("Guest")
        refused = rpc(
            server, "tools/call", {"name": "delete_document", "arguments": {"doctype": ORDER, "name": self.mine}}
        )
        self.assertIn("Login is required", refused["result"]["content"][0]["text"])
        self.assertTrue(frappe.db.exists(ORDER, self.mine))

    def test_owning_a_record_without_the_role_grants_nothing(self):
        owned = make_order("Outsider's", owner=OUTSIDER)
        self.refused(
            "create_document",
            f"You are not allowed to create {ORDER}.",
            as_user=OUTSIDER,
            doctype=ORDER,
            values={"customer_name": "x"},
        )
        self.refused("update_document", "permission", as_user=OUTSIDER, doctype=ORDER, name=owned, values={"amount": 1})
        self.refused("delete_document", "permission", as_user=OUTSIDER, doctype=ORDER, name=owned)
        self.assertEqual(frappe.db.get_value(ORDER, owned, "amount"), 0)

    def test_user_permissions_limit_the_records_changed(self):
        self.confirm("update_document", as_user=RESTRICTED, doctype=ORDER, name=self.mine, values={"amount": 7})
        self.assertEqual(frappe.db.get_value(ORDER, self.mine, "amount"), 7)
        self.refused(
            "update_document", "permission", as_user=RESTRICTED, doctype=ORDER, name=self.other, values={"amount": 7}
        )
        self.refused("delete_document", "permission", as_user=RESTRICTED, doctype=ORDER, name=self.other)
        self.assertEqual(frappe.db.get_value(ORDER, self.other, "amount"), 0)


def delete_test_records() -> None:
    """Delete the test DocTypes, their records and the users, which tool calls have committed."""
    frappe.set_user("Administrator")
    # Customisations of the order, which deleting the DocType leaves.
    frappe.db.delete("Custom Field", {"dt": ORDER})
    frappe.db.delete("Property Setter", {"doc_type": ORDER})
    for doctype in (ORDER, ORDER_ITEM):
        frappe.db.delete("Version", {"ref_doctype": doctype})
        frappe.db.delete("Comment", {"reference_doctype": doctype})
        frappe.db.delete("Deleted Document", {"deleted_doctype": doctype})
        frappe.db.delete("User Permission", {"allow": doctype})
        # Deleting a custom DocType keeps its table.
        if frappe.db.table_exists(doctype):
            frappe.db.delete(doctype)
    if frappe.db.exists("DocType", ORDER):
        frappe.delete_doc("DocType", ORDER, force=True, ignore_permissions=True)
    if frappe.db.exists("DocType", ORDER_ITEM):
        frappe.delete_doc("DocType", ORDER_ITEM, force=True, ignore_permissions=True)
    frappe.db.delete("Version", {"ref_doctype": SETTINGS})
    frappe.db.delete("Singles", {"doctype": SETTINGS})
    if frappe.db.exists("DocType", SETTINGS):
        frappe.delete_doc("DocType", SETTINGS, force=True, ignore_permissions=True)
    frappe.db.delete("Deleted Document", {"deleted_doctype": TEMPLATE})
    if frappe.db.table_exists(TEMPLATE):
        frappe.db.delete(TEMPLATE)
    if frappe.db.exists("DocType", TEMPLATE):
        frappe.delete_doc("DocType", TEMPLATE, force=True, ignore_permissions=True)
    for email in USERS:
        if frappe.db.exists("User", email):
            frappe.delete_doc("User", email, force=True, ignore_permissions=True)
    if frappe.db.exists("Role", CLERK_ROLE):
        frappe.delete_doc("Role", CLERK_ROLE, force=True, ignore_permissions=True)
    frappe.db.commit()  # nosemgrep


def timeline_notes(doctype: str, name: str) -> list[tuple[str, str]]:
    """The notes on a record's timeline, oldest first, as (who, what)."""
    notes = frappe.get_all(
        "Comment",
        filters={"reference_doctype": doctype, "reference_name": name, "comment_type": "Info"},
        fields=["owner", "content"],
        order_by="creation asc",
    )
    return [(note.owner, note.content) for note in notes]


def make_doctypes() -> None:
    """The order and its items, as custom DocTypes in a module the tools may write."""
    frappe.get_doc(
        {
            "doctype": "DocType",
            "name": ORDER_ITEM,
            "module": "Contacts",
            "custom": 1,
            "istable": 1,
            "fields": [
                {"fieldname": "item", "label": "Item", "fieldtype": "Data", "reqd": 1, "in_list_view": 1},
                {"fieldname": "qty", "label": "Qty", "fieldtype": "Int", "in_list_view": 1},
                {"fieldname": "lock_code", "label": "Lock Code", "fieldtype": "Password"},
                # A Dynamic Link whose DocType the form's script fills in, as Accounting Dimension's
                # Dimension Defaults rows' is.
                {
                    "fieldname": "ref_doctype",
                    "label": "Reference Type",
                    "fieldtype": "Link",
                    "options": "DocType",
                    "hidden": 1,
                    "read_only": 1,
                },
                {
                    "fieldname": "ref_name",
                    "label": "Reference Name",
                    "fieldtype": "Dynamic Link",
                    "options": "ref_doctype",
                },
            ],
        }
    ).insert(ignore_permissions=True)
    clerk = {"role": CLERK_ROLE, "read": 1, "write": 1, "create": 1, "submit": 1, "cancel": 1, "amend": 1, "delete": 1}
    frappe.get_doc(
        {
            "doctype": "DocType",
            "name": ORDER,
            "module": "Contacts",
            "custom": 1,
            "is_submittable": 1,
            "autoname": "hash",
            "fields": [
                {
                    "fieldname": "customer_name",
                    "label": "Customer Name",
                    "fieldtype": "Data",
                    "reqd": 1,
                    "in_list_view": 1,
                },
                {
                    "fieldname": "status",
                    "label": "Status",
                    "fieldtype": "Select",
                    "options": "Open\nClosed",
                    "default": "Open",
                },
                {"fieldname": "amount", "label": "Amount", "fieldtype": "Int"},
                {"fieldname": "due_date", "label": "Due Date", "fieldtype": "Date"},
                {"fieldname": "assignee", "label": "Assignee", "fieldtype": "Link", "options": "User"},
                {
                    "fieldname": "assignee_name",
                    "label": "Assignee Name",
                    "fieldtype": "Data",
                    "fetch_from": "assignee.full_name",
                },
                {"fieldname": "previous_order", "label": "Previous Order", "fieldtype": "Link", "options": ORDER},
                {"fieldname": "computed", "label": "Computed", "fieldtype": "Data", "read_only": 1},
                {"fieldname": "hidden_note", "label": "Hidden Note", "fieldtype": "Data", "hidden": 1},
                {"fieldname": "secret", "label": "Secret", "fieldtype": "Data", "permlevel": 1},
                {"fieldname": "pin", "label": "PIN", "fieldtype": "Password"},
                {"fieldname": "reference", "label": "Reference", "fieldtype": "Data", "set_only_once": 1},
                {"fieldname": "remarks", "label": "Remarks", "fieldtype": "Small Text", "allow_on_submit": 1},
                {"fieldname": "items", "label": "Items", "fieldtype": "Table", "options": ORDER_ITEM},
                {
                    "fieldname": "amended_from",
                    "label": "Amended From",
                    "fieldtype": "Link",
                    "options": ORDER,
                    "read_only": 1,
                    "no_copy": 1,
                },
            ],
            "permissions": [
                {**clerk, "role": "System Manager"},
                clerk,
                # The clerk only reads level 1.
                {"role": CLERK_ROLE, "permlevel": 1, "read": 1, "write": 0, "create": 0},
            ],
        }
    ).insert(ignore_permissions=True)
    frappe.get_doc(
        {
            "doctype": "DocType",
            "name": SETTINGS,
            "module": "Contacts",
            "custom": 1,
            "issingle": 1,
            "fields": [{"fieldname": "max_orders", "label": "Max Orders", "fieldtype": "Int"}],
            "permissions": [
                {"role": "System Manager", "read": 1, "write": 1, "create": 1},
                {"role": CLERK_ROLE, "read": 1, "write": 1, "create": 1, "delete": 1},
            ],
        }
    ).insert(ignore_permissions=True)
    frappe.get_doc(
        {
            "doctype": "DocType",
            "name": TEMPLATE,
            "module": "Contacts",
            "custom": 1,
            "autoname": "Prompt",
            "fields": [{"fieldname": "subject", "label": "Subject", "fieldtype": "Data"}],
            "permissions": [
                {"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1},
                {"role": CLERK_ROLE, "read": 1, "write": 1, "create": 1, "delete": 1},
            ],
        }
    ).insert(ignore_permissions=True)


def make_order(customer_name: str, items: list[tuple[str, int]] = (), docstatus: int = 0, **values) -> str:
    doc = frappe.get_doc(
        {
            "doctype": ORDER,
            "customer_name": customer_name,
            "items": [{"item": item, "qty": qty} for item, qty in items],
            **values,
        }
    ).insert(ignore_permissions=True)
    if docstatus:
        doc.flags.ignore_permissions = True
        doc.submit()
    frappe.db.commit()  # nosemgrep
    return doc.name
