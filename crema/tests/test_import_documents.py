"""import_documents, the planner's tool that creates or updates many records of one DocType at once:
every row checked before the user confirms, problems named by the file's rows, the rows saved
together or none, and an undo that deletes what it created and puts back what it updated. It runs
on the DocTypes test_document_tools makes, and each call commits, so the fixtures are committed in
setUpClass and deleted by a class cleanup.
"""

from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp.registry import get_server
from crema.tests.test_document_tools import (
    CLERK,
    CLERK_ROLE,
    ORDER,
    ORDER_ITEM,
    PLANNER,
    TEMPLATE,
    USERS,
    delete_test_records,
    make_doctypes,
    make_order,
    timeline_notes,
)
from crema.tests.test_mcp import call_tool, delete_call_logs, make_user, tool_names
from crema.tests.test_registry import planner_on
from crema.utils.contants import MCP_PLANNER_ROLE, MCP_USER_ROLE, MCP_WRITE_ROLE

IMPORT = "import_documents"
SAVED_TOGETHER = "The rows are saved together: if one fails, none is."


class TestImportDocuments(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        delete_test_records()
        cls.addClassCleanup(delete_test_records)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))
        cls.enterClassContext(planner_on())
        create_mcp_roles()
        frappe.get_doc({"doctype": "Role", "role_name": CLERK_ROLE}).insert(ignore_permissions=True)
        make_doctypes()
        make_user(CLERK, [MCP_USER_ROLE, MCP_WRITE_ROLE, CLERK_ROLE])
        make_user(PLANNER, [MCP_USER_ROLE, MCP_WRITE_ROLE, CLERK_ROLE, MCP_PLANNER_ROLE])
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = PLANNER, **arguments) -> dict:
        frappe.set_user(as_user)
        return call_tool(tool, server=get_server(), **arguments)

    def ask(self, tool: str, as_user: str = PLANNER, **arguments) -> dict:
        result = self.call(tool, as_user, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def confirm(self, tool: str, as_user: str = PLANNER, **arguments) -> dict:
        token = self.ask(tool, as_user, **arguments)["confirmation_token"]
        return self.ask(tool, as_user, **arguments, confirmation_token=token)

    def refused(self, tool: str, *messages: str, as_user: str = PLANNER, **arguments) -> str:
        result = self.call(tool, as_user, **arguments)
        self.assertTrue(result.get("isError"), result)
        text = result["content"][0]["text"]
        for message in messages:
            self.assertIn(message, text)
        return text

    def undo(self, result: dict) -> tuple[dict, dict]:
        """Undo the change that returned `result`: the undo's preview, and what it returned."""
        change = {"change_id": result["change_id"]}
        return self.ask("undo_change", **change)["preview"], self.confirm("undo_change", **change)

    def test_every_row_is_checked_then_the_rows_are_created_and_updated_together(self):
        kept = make_order("Import kept", amount=1)
        make_order("Import same", amount=2)
        rows = [
            {"customer_name": "Import kept", "amount": 10},
            {"customer_name": "Import new one", "amount": 3},
            {"customer_name": "Import same", "amount": 2},
            {"customer_name": "Import new two", "items": [{"item": "Bolt", "qty": 2}]},
        ]
        arguments = {"doctype": ORDER, "rows": rows, "match_on": "customer_name", "first_row": 2}
        preview = self.ask(IMPORT, **arguments)["preview"]
        self.assertEqual(preview["action"], f"Import {ORDER}")
        self.assertEqual(
            {detail["label"]: detail["value"] for detail in preview["details"]},
            {"Rows": "4", "To create": "2", "To update": "1", "Unchanged, left as they are": "1"},
        )
        created, updated = preview["tables"]
        # The file's rows, with the values given; a table's rows aren't a column.
        # The file's rows, a column for each field given; a table's cell counts its rows.
        self.assertEqual(created["columns"], ["Row", "Customer Name", "Amount", "Items"])
        self.assertEqual(created["rows"], [["3", "Import new one", "3", ""], ["5", "Import new two", "", "1 row"]])
        self.assertEqual((updated["columns"], updated["rows"]), (["Row", "Record", "Amount"], [["2", kept, "1 → 10"]]))
        self.assertIn("New records are saved as Drafts", preview["note"])
        self.assertTrue(preview["note"].endswith(SAVED_TOGETHER))
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": "Import new one"}))

        # The result names at most MAX_NAMES records, and counts them all.
        with patch("crema.mcp.imports.MAX_NAMES", 1):
            result = self.confirm(IMPORT, **arguments)
        self.assertEqual((len(result["created"]), result["created_count"]), (1, 2))
        self.assertEqual((result["updated"], result["updated_count"], result["unchanged"]), ([kept], 1, 1))
        self.assertEqual(frappe.db.get_value(ORDER, kept, "amount"), 10)
        two = frappe.get_doc(ORDER, {"customer_name": "Import new two"})
        self.assertEqual((two.owner, two.docstatus, [row.item for row in two.items]), (PLANNER, 0, ["Bolt"]))
        # Each record the import created or updated says so on its timeline.
        for name, done in ((two.name, "created this"), (kept, "changed this")):
            self.assertEqual(
                timeline_notes(ORDER, name), [(PLANNER, f"{done} through Crema (AI), change {result['change_id']}")]
            )

    def test_the_preview_shows_every_column_and_the_first_rows(self):
        rows = [
            {
                "customer_name": f"Import wide {number}",
                "status": "Closed",
                "amount": number,
                "remarks": "From the file",
                "reference": f"REF-{number}",
                "assignee": CLERK,
            }
            for number in range(25)
        ]
        [created] = self.ask(IMPORT, doctype=ORDER, rows=rows)["preview"]["tables"]
        self.assertEqual(
            created["columns"], ["Row", "Customer Name", "Status", "Amount", "Remarks", "Reference", "Assignee"]
        )
        self.assertEqual((len(created["rows"]), created["total_rows"]), (20, 25))
        self.assertEqual(created["rows"][0], ["1", "Import wide 0", "Closed", "0", "From the file", "REF-0", CLERK])

        # Updates have a column for each field any of them changes, empty where a row leaves it.
        first, second = make_order("Import change one", amount=1), make_order("Import change two", status="Open")
        changes = [
            {"customer_name": "Import change one", "amount": 2},
            {"customer_name": "Import change two", "status": "Closed"},
        ]
        [updated] = self.ask(IMPORT, doctype=ORDER, rows=changes, match_on="customer_name")["preview"]["tables"]
        self.assertEqual(updated["columns"], ["Row", "Record", "Amount", "Status"])
        self.assertEqual(updated["rows"], [["1", first, "1 → 2", ""], ["2", second, "", "Open → Closed"]])

    def test_problems_are_listed_by_the_files_rows(self):
        rows = [
            {"amount": 1},
            {"customer_name": "Import bad status", "status": "Pending"},
            {"amount": 2},
            {"customer_name": "Import no field", "nosuch": 1},
        ]
        text = self.refused(IMPORT, doctype=ORDER, rows=rows, first_row=2)
        lines = text.split("\n")
        # The same problem once, with every row that has it.
        self.assertIn("Rows 2 and 4: These required values are missing: Customer Name.", lines[0])
        self.assertIn("Row 3: Status must be one of: Open, Closed.", text)
        self.assertIn("Row 5: ", text)
        self.assertIn("nosuch", text)

        make_order("Import twice", amount=1)
        make_order("Import twice", amount=2)
        rows = [{"customer_name": "Import twice"}, {"customer_name": "Import twin"}, {"customer_name": "Import twin"}]
        self.refused(
            IMPORT,
            f"Row 1: 2 {ORDER} records have Customer Name Import twice: match on a field that tells them apart.",
            "Rows 2 and 3: They have the same Customer Name, Import twin.",
            doctype=ORDER,
            rows=rows,
            match_on="customer_name",
        )
        self.refused(
            IMPORT, f"{ORDER} has no field nosuch to match records on.", doctype=ORDER, rows=rows, match_on="nosuch"
        )
        self.refused(
            IMPORT,
            f"Row 1: There is no {ORDER} nosuch-order to update, and the ERP names new ones",
            doctype=ORDER,
            rows=[{"name": "nosuch-order", "amount": 1}],
            match_on="name",
        )
        with patch("crema.mcp.imports.get_setting", return_value=2):
            self.refused(IMPORT, "An import takes at most 2 rows: import the file in parts", doctype=ORDER, rows=rows)

    def test_a_row_that_fails_when_saved_saves_no_row(self):
        insert = Document.insert

        def failing_insert(doc, *args, **kwargs):
            if doc.doctype == ORDER and doc.customer_name == "Import fails":
                frappe.throw("No good.")
            return insert(doc, *args, **kwargs)

        rows = [
            {"customer_name": "Import before"},
            {"customer_name": "Import fails"},
            {"customer_name": "Import after"},
        ]
        token = self.ask(IMPORT, doctype=ORDER, rows=rows, first_row=2)["confirmation_token"]
        with patch.object(Document, "insert", failing_insert):
            self.refused(IMPORT, "Row 3: No good.", doctype=ORDER, rows=rows, first_row=2, confirmation_token=token)
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["like", "Import before"]}))

    def test_undoing_an_import_deletes_what_it_created_and_puts_back_what_it_updated(self):
        kept = make_order("Import restore", amount=5)
        rows = [{"customer_name": "Import restore", "amount": 50}, {"customer_name": "Import undone"}]
        result = self.confirm(IMPORT, doctype=ORDER, rows=rows, match_on="customer_name")
        [new] = result["created"]

        preview, undone = self.undo(result)
        self.assertEqual(preview["action"], f"Undo the import of {ORDER}")
        deleted, restored = preview["tables"]
        self.assertEqual(deleted["rows"], [[new]])
        self.assertEqual((restored["columns"], restored["rows"]), (["Record", "Amount"], [[kept, "50 → 5"]]))
        self.assertEqual(
            (undone["deleted"], undone["deleted_count"], undone["restored"], undone["restored_count"]),
            ([new], 1, [kept], 1),
        )
        self.assertFalse(frappe.db.exists(ORDER, new))
        self.assertEqual(frappe.db.get_value(ORDER, kept, "amount"), 5)
        self.assertEqual(timeline_notes(ORDER, kept)[-1][1].split(" through")[0], "undid a change to this")

        # Nothing is undone once a record the import made has changed since.
        result = self.confirm(IMPORT, doctype=ORDER, rows=[{"customer_name": "Import edited"}])
        [edited] = result["created"]
        frappe.db.set_value(ORDER, edited, "remarks", "Edited by hand")
        frappe.db.commit()  # nosemgrep
        self.refused("undo_change", f"{ORDER} {edited} has changed since", change_id=result["change_id"])
        self.assertTrue(frappe.db.exists(ORDER, edited))

    def test_a_confirmation_is_refused_once_a_record_it_updates_has_changed(self):
        kept = make_order("Import raced", amount=1)
        arguments = {
            "doctype": ORDER,
            "rows": [{"customer_name": "Import raced", "amount": 2}],
            "match_on": "customer_name",
        }
        token = self.ask(IMPORT, **arguments)["confirmation_token"]
        frappe.db.set_value(ORDER, kept, "remarks", "Edited by hand")
        frappe.db.commit()  # nosemgrep
        self.refused(IMPORT, "has changed since the user was shown its preview", **arguments, confirmation_token=token)
        self.assertEqual(frappe.db.get_value(ORDER, kept, "amount"), 1)

    def test_records_named_by_hand_are_created_and_matched_by_their_names(self):
        frappe.get_doc({"doctype": TEMPLATE, "subject": "Old"}).insert(set_name="Import template A")
        frappe.db.commit()  # nosemgrep
        rows = [{"name": "Import template A", "subject": "New"}, {"name": "Import template B", "subject": "B"}]
        result = self.confirm(IMPORT, doctype=TEMPLATE, rows=rows, match_on="name")
        self.assertEqual((result["created"], result["updated"]), (["Import template B"], ["Import template A"]))
        self.assertEqual(frappe.db.get_value(TEMPLATE, "Import template A", "subject"), "New")
        # Without match_on, the same name twice is caught before the user confirms.
        twice = [{"name": "Import template C", "subject": "1"}, {"name": "Import template C", "subject": "2"}]
        self.refused(IMPORT, "Rows 1 and 2: They have the same ID, Import template C.", doctype=TEMPLATE, rows=twice)

    def test_only_planners_import(self):
        frappe.set_user(CLERK)
        self.assertNotIn(IMPORT, tool_names(get_server()))
        frappe.set_user(PLANNER)
        self.assertIn(IMPORT, tool_names(get_server()))
        with planner_on(False):
            self.assertNotIn(IMPORT, tool_names(get_server()))
        # Never a child table's rows on their own.
        self.refused(IMPORT, doctype=ORDER_ITEM, rows=[{"item": "Bolt"}])
