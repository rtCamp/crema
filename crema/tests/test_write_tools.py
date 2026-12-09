"""Crema's own write tools: only users with the Crema Write User role get or may call them, and
Frappe's own permission checks then apply, as on the desk.

Each call commits, so the fixtures are committed in setUpClass and deleted by a class cleanup.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp import get_server
from crema.tests.test_mcp import call_tool, confirmed_call, delete_call_logs, make_user, rpc
from crema.utils.contants import MCP_USER_ROLE, MCP_WRITE_ROLE

READER = "mcp-write-tools-reader@example.com"
WRITER = "mcp-write-tools-writer@example.com"
TODO_PREFIX = "crema write tools test"
TAG = "crema test tag"
WRITE_TOOLS = {
    "add_comment",
    "assign_to",
    "remove_assignment",
    "complete_assignment",
    "add_tag",
    "remove_tag",
    "mark_notifications_read",
}


class TestWriteTools(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (READER, WRITER, "Administrator"))

        create_mcp_roles()
        make_user(READER, [MCP_USER_ROLE])
        make_user(WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        # WRITER may read their own ToDo, and not Administrator's. Whether they may also change or
        # share it depends on the site's ToDo permissions, so tests that need that run as
        # Administrator.
        cls.own_todo = make_todo(WRITER)
        cls.admin_todo = make_todo("Administrator")
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        todos = frappe.get_all("ToDo", {"description": ["like", f"{TODO_PREFIX}%"]}, pluck="name")
        if todos:
            assignments = frappe.get_all(
                "ToDo", {"reference_type": "ToDo", "reference_name": ["in", todos]}, pluck="name"
            )
            for doctype, filters in (
                ("Comment", {"reference_doctype": "ToDo", "reference_name": ["in", todos]}),
                ("DocShare", {"share_doctype": "ToDo", "share_name": ["in", todos]}),
                ("Tag Link", {"document_type": "ToDo", "document_name": ["in", todos]}),
                ("Version", {"ref_doctype": "ToDo", "docname": ["in", todos + assignments]}),
                ("ToDo", {"name": ["in", todos + assignments]}),
            ):
                frappe.db.delete(doctype, filters)
        frappe.db.delete("Tag", {"name": TAG})
        frappe.db.delete("Notification Log", {"for_user": ["in", [READER, WRITER]]})
        for email in (READER, WRITER):
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = WRITER, **arguments) -> dict:
        """Call the tool as `as_user`, who confirms its preview."""
        frappe.set_user(as_user)
        return confirmed_call(tool, server=get_server(), **arguments)

    def preview(self, tool: str, as_user: str = WRITER, **arguments) -> dict:
        frappe.set_user(as_user)
        result = call_tool(tool, server=get_server(), **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]["preview"]

    def data(self, tool: str, as_user: str = WRITER, **arguments) -> dict:
        result = self.call(tool, as_user, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def assert_refused(self, result: dict, message: str) -> None:
        self.assertTrue(result.get("isError"), result)
        self.assertIn(message, result["content"][0]["text"])

    # The Crema Write User role first

    def test_only_users_who_may_write_get_the_tools(self):
        def tool_names(user):
            frappe.set_user(user)
            return {tool["name"] for tool in rpc(get_server(), "tools/list")["result"]["tools"]}

        self.assertFalse(WRITE_TOOLS & tool_names(READER))
        self.assertLessEqual(WRITE_TOOLS, tool_names(WRITER))

    def test_the_role_is_checked_before_frappe_is_asked(self):
        frappe.set_user(WRITER)
        server = get_server()
        # READER reaches a server that has the tools, and is still refused before Frappe's code runs.
        frappe.set_user(READER)
        with patch("crema.mcp.tools.collaboration.add_desk_comment") as add_desk_comment:
            result = call_tool("add_comment", server=server, doctype="ToDo", name=self.own_todo, comment="Hi")
        self.assert_refused(result, "You are not allowed to create or change records through the AI assistant.")
        add_desk_comment.assert_not_called()

    # Then Frappe's permission checks

    def test_records_the_user_may_not_read_or_change_are_refused_and_nothing_is_written(self):
        record = {"doctype": "ToDo", "name": self.admin_todo}
        for tool, arguments in (
            ("add_comment", {"comment": "Hi"}),
            ("assign_to", {"users": [WRITER]}),
            ("remove_assignment", {"user": "Administrator"}),
            ("complete_assignment", {}),
            ("add_tag", {"tag": TAG}),
            ("remove_tag", {"tag": TAG}),
        ):
            with self.subTest(tool):
                self.assert_refused(self.call(tool, **record, **arguments), "permission")

        self.assertFalse(frappe.db.exists("Comment", {"reference_name": self.admin_todo, "comment_type": "Comment"}))
        self.assertFalse(frappe.db.exists("ToDo", {"reference_type": "ToDo", "reference_name": self.admin_todo}))
        # Frappe sets the tag before its write check: the failed call's transaction undoes it.
        self.assertFalse(frappe.db.get_value("ToDo", self.admin_todo, "_user_tags"))

    def test_the_write_role_grants_nothing_frappe_does_not(self):
        # Tagging needs write permission on the record, which the site's ToDo permissions decide.
        may_write = frappe.has_permission("ToDo", "write", doc=self.own_todo, user=WRITER)
        result = self.call("add_tag", doctype="ToDo", name=self.own_todo, tag=TAG)
        self.assertEqual(not result.get("isError"), may_write, result["content"][0]["text"])
        self.assertEqual(bool(frappe.db.get_value("ToDo", self.own_todo, "_user_tags")), may_write)
        if may_write:
            self.data("remove_tag", doctype="ToDo", name=self.own_todo, tag=TAG)

    def test_only_the_assignee_completes_an_assignment(self):
        self.call("assign_to", as_user="Administrator", doctype="ToDo", name=self.own_todo, users=["Administrator"])
        result = self.call("complete_assignment", doctype="ToDo", name=self.own_todo)
        self.assert_refused(result, "You have no open assignment on this record.")
        self.assertEqual(
            frappe.db.get_value("ToDo", {"reference_name": self.own_todo, "allocated_to": "Administrator"}, "status"),
            "Open",
        )

    # What each tool does

    def test_add_comment_comments_as_the_user_with_the_text_as_written(self):
        result = self.call("add_comment", doctype="ToDo", name=self.own_todo, comment="Approved <b>today</b>\nThanks")
        comment = frappe.get_doc("Comment", result["structuredContent"]["comment"])
        self.assertEqual((comment.owner, comment.reference_name), (WRITER, self.own_todo))
        # Frappe fills in the author's address, which from v17 is not the user ID
        self.assertEqual(comment.comment_email, frappe.db.get_value("User", WRITER, "email"))
        self.assertEqual(comment.content, "Approved &lt;b&gt;today&lt;/b&gt;<br>Thanks")

    def test_assignments_are_added_removed_and_completed(self):
        record = {"doctype": "ToDo", "name": self.own_todo}
        added = self.data("assign_to", as_user="Administrator", **record, users=[WRITER, READER], description="Check")
        self.assertEqual(added["assigned_to"], sorted([WRITER, READER]))
        # READER couldn't read the ToDo, so Frappe shares it with them, as on the desk, and says so.
        self.assertTrue(frappe.db.exists("DocShare", {"share_name": self.own_todo, "user": READER}))
        self.assertTrue(any(READER in note for note in added["notes"]))

        # Reading the record is enough to remove an assignment and complete one's own, as on the desk.
        removed = self.data("remove_assignment", **record, user=READER)
        self.assertEqual(removed["assigned_to"], [WRITER])

        completed = self.data("complete_assignment", **record)
        self.assertEqual(completed["assigned_to"], [])
        self.assertEqual(
            frappe.db.get_value("ToDo", {"reference_name": self.own_todo, "allocated_to": WRITER}, "status"),
            "Closed",
        )

    def test_previews_say_what_will_change(self):
        record = {"doctype": "ToDo", "name": self.own_todo}
        comments = {"reference_name": self.own_todo, "comment_type": "Comment"}
        assignments = {"reference_name": self.admin_todo, "allocated_to": READER}
        before = frappe.db.count("Comment", comments), frappe.db.count("ToDo", assignments)

        preview = self.preview("add_comment", **record, comment="Looks good")
        self.assertEqual(preview["action"], "Add a comment")
        self.assertEqual(preview["record"]["name"], self.own_todo)
        self.assertTrue(preview["record"]["url"].endswith(f"/{self.own_todo}"))
        self.assertEqual(preview["details"], [{"label": "Comment", "value": "Looks good"}])

        # READER can't read Administrator's ToDo, so assigning them shares it with them, and the preview
        # says so.
        admin_record = {"doctype": "ToDo", "name": self.admin_todo}
        preview = self.preview("assign_to", as_user="Administrator", **admin_record, users=[READER], priority="High")
        self.assertIn(READER, preview["details"][0]["value"])
        self.assertIn({"label": "Priority", "value": "High"}, preview["details"])
        self.assertIn("will be given read access", preview["note"])

        self.assertIn("is a new tag", self.preview("add_tag", as_user="Administrator", **record, tag=TAG)["note"])
        self.assertIn(
            "isn't assigned",
            self.call("remove_assignment", **record, user=READER)["content"][0]["text"],
        )
        # None of them changed anything.
        self.assertEqual((frappe.db.count("Comment", comments), frappe.db.count("ToDo", assignments)), before)

    def test_tags_are_added_and_removed(self):
        record = {"doctype": "ToDo", "name": self.own_todo}
        self.assertEqual(self.data("add_tag", as_user="Administrator", **record, tag=TAG)["tags"], [TAG])
        self.assertEqual(self.data("remove_tag", as_user="Administrator", **record, tag=TAG)["tags"], [])

    def test_only_the_users_own_notifications_are_marked_read(self):
        def notify(user):
            log = frappe.get_doc(
                {"doctype": "Notification Log", "for_user": user, "subject": f"{TODO_PREFIX} note", "type": "Alert"}
            ).insert(ignore_permissions=True)
            frappe.db.commit()  # nosemgrep
            return log.name

        own, readers = notify(WRITER), notify(READER)
        self.assert_refused(
            self.call("mark_notifications_read", notification=readers), "You have no unread notification"
        )
        # Other tests' assignments notify WRITER too.
        unread = frappe.db.count("Notification Log", {"for_user": WRITER, "read": 0})
        self.assertEqual(self.data("mark_notifications_read")["marked_read"], unread)
        self.assertEqual(frappe.db.get_value("Notification Log", own, "read"), 1)
        self.assertEqual(frappe.db.get_value("Notification Log", readers, "read"), 0)

    # Undo, through undo_change and the change's change_id

    def undo(self, result: dict, as_user: str = WRITER) -> dict:
        return self.call("undo_change", as_user, change_id=result["structuredContent"]["change_id"])

    def test_undoing_a_comment_deletes_it_for_users_who_may_delete_comments(self):
        record = {"doctype": "ToDo", "name": self.own_todo}
        # Like most users, WRITER may add a comment but not delete one.
        mine = self.call("add_comment", **record, comment="Posted by mistake")
        self.assert_refused(self.undo(mine), "You are not allowed to delete comments.")
        self.assertTrue(frappe.db.exists("Comment", mine["structuredContent"]["comment"]))

        admins = self.call("add_comment", as_user="Administrator", **record, comment="Also a mistake")
        self.assertFalse(self.undo(admins, "Administrator").get("isError"))
        self.assertFalse(frappe.db.exists("Comment", admins["structuredContent"]["comment"]))

    def test_undoing_assignments(self):
        record = {"doctype": "ToDo", "name": self.admin_todo}
        assigned = self.call("assign_to", as_user="Administrator", **record, users=[WRITER])
        self.assertEqual(self.undo(assigned, "Administrator")["structuredContent"]["assigned_to"], [])

        self.data("assign_to", as_user="Administrator", **record, users=[WRITER])
        removed = self.call("remove_assignment", as_user="Administrator", **record, user=WRITER)
        self.assertEqual(self.undo(removed, "Administrator")["structuredContent"]["assigned_to"], [WRITER])

        # Assigning WRITER shared the ToDo with them, so they may complete their assignment.
        completed = self.call("complete_assignment", **record)
        self.assertEqual(self.undo(completed)["structuredContent"]["assigned_to"], [WRITER])

        # Once the assignment has changed again, nothing is undone.
        removed = self.call("remove_assignment", **record, user=WRITER)
        self.data("assign_to", as_user="Administrator", **record, users=[WRITER])
        self.assert_refused(self.undo(removed), "is assigned to it again, so nothing was undone.")
        self.data("remove_assignment", as_user="Administrator", **record, user=WRITER)

    def test_undoing_tags(self):
        record = {"doctype": "ToDo", "name": self.own_todo}
        added = self.call("add_tag", as_user="Administrator", **record, tag=TAG)
        self.assertEqual(self.undo(added, "Administrator")["structuredContent"]["tags"], [])
        self.data("add_tag", as_user="Administrator", **record, tag=TAG)
        removed = self.call("remove_tag", as_user="Administrator", **record, tag=TAG)
        self.assertEqual(self.undo(removed, "Administrator")["structuredContent"]["tags"], [TAG])
        self.data("remove_tag", as_user="Administrator", **record, tag=TAG)

    def test_undoing_marking_notifications_read(self):
        log = frappe.get_doc(
            {"doctype": "Notification Log", "for_user": WRITER, "subject": f"{TODO_PREFIX} undo", "type": "Alert"}
        ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep
        marked = self.call("mark_notifications_read", notification=log.name)
        self.assertEqual(self.undo(marked)["structuredContent"]["marked_unread"], 1)
        self.assertEqual(frappe.db.get_value("Notification Log", log.name, "read"), 0)


def make_todo(allocated_to: str) -> str:
    return (
        frappe.get_doc(
            {"doctype": "ToDo", "description": f"{TODO_PREFIX} for {allocated_to}", "allocated_to": allocated_to}
        )
        .insert(ignore_permissions=True)
        .name
    )
