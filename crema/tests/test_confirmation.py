"""Confirmation of the tools that change data: a call without a confirmation_token changes nothing
and returns a preview and a token; the token then runs the call once, for the same user, tool and
arguments only.

Each call commits, so the fixtures are committed in setUpClass and deleted by a class cleanup.
"""

import json
import time

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp.confirm import KEY_PREFIX, TOKEN_LENGTH, confirmation_id, discard_confirmation
from crema.mcp.registry import build_server, get_server
from crema.mcp.tool import MCPTool
from crema.tests.test_mcp import (
    call_tool,
    delete_call_logs,
    hooked_tools,
    last_call_log,
    make_user,
    mcp_settings,
    rpc,
)
from crema.utils.contants import MCP_USER_ROLE, MCP_WRITE_ROLE

WRITER = "mcp-confirmation-writer@example.com"
OTHER_WRITER = "mcp-confirmation-other@example.com"
TODO_PREFIX = "crema confirmation test"
NOT_CONFIRMED = "its confirmation_token has expired, was already used, or is for another change"


class TestConfirmation(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (WRITER, OTHER_WRITER, "Administrator"))

        create_mcp_roles()
        make_user(WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(OTHER_WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        # Allocated to both, so both may read it and comment on it.
        cls.todo, cls.other_todo = make_todo(WRITER), make_todo(WRITER)
        frappe.share.add("ToDo", cls.todo, OTHER_WRITER, flags={"ignore_share_permission": True})
        cls.admin_todo = make_todo("Administrator")
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        todos = frappe.get_all("ToDo", {"description": ["like", f"{TODO_PREFIX}%"]}, pluck="name")
        if todos:
            frappe.db.delete("Comment", {"reference_doctype": "ToDo", "reference_name": ["in", todos]})
            frappe.db.delete("DocShare", {"share_doctype": "ToDo", "share_name": ["in", todos]})
            frappe.db.delete("ToDo", {"name": ["in", todos]})
        for email in (WRITER, OTHER_WRITER):
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = WRITER, **arguments) -> dict:
        frappe.set_user(as_user)
        return call_tool(tool, server=get_server(), **arguments)

    def ask(self, comment: str, as_user: str = WRITER) -> dict:
        """Ask to add `comment` to the ToDo, and return what the AI gets back: a preview and a token."""
        result = self.call("add_comment", as_user, doctype="ToDo", name=self.todo, comment=comment)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def comments(self, text: str) -> int:
        return frappe.db.count("Comment", {"reference_name": self.todo, "content": text})

    def assert_not_confirmed(self, result: dict) -> None:
        self.assertTrue(result.get("isError"), result)
        self.assertIn(NOT_CONFIRMED, result["content"][0]["text"])

    def test_a_call_without_a_token_changes_nothing_and_returns_a_preview(self):
        asked = self.ask("Hello")
        self.assertEqual(
            (asked["status"], asked["tool"], asked["user"]), ("awaiting_confirmation", "add_comment", WRITER)
        )
        self.assertIn("Nothing has changed yet", asked["message"])
        self.assertEqual(asked["expires_in"], 300)
        self.assertAlmostEqual(asked["expires_at"], time.time() + 300, delta=5)
        self.assertEqual(len(asked["confirmation_token"]), TOKEN_LENGTH)
        preview = asked["preview"]
        self.assertEqual((preview["action"], preview["record"]["name"]), ("Add a comment", self.todo))
        self.assertEqual(preview["details"], [{"label": "Comment", "value": "Hello"}])
        self.assertEqual((preview["tables"], preview["note"]), ([], None))
        self.assertEqual(self.comments("Hello"), 0)

        logged = last_call_log(WRITER)
        self.assertEqual((logged["tool"], logged["result"]), ("add_comment", "Preview"))
        self.assertEqual(logged["confirmation"], confirmation_id(asked["confirmation_token"]))
        self.assertNotIn(asked["confirmation_token"], logged["arguments"])

    def test_the_token_runs_the_call_once(self):
        token = self.ask("Once")["confirmation_token"]
        arguments = {"doctype": "ToDo", "name": self.todo, "comment": "Once", "confirmation_token": token}

        result = self.call("add_comment", **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        self.assertEqual(self.comments("Once"), 1)
        # With the link to what changed, for the user to open.
        self.assertTrue(result["structuredContent"]["form_url"].endswith(f"/{self.todo}"))
        logged = last_call_log(WRITER)
        self.assertEqual((logged["result"], logged["confirmation"]), ("Success", confirmation_id(token)))

        self.assert_not_confirmed(self.call("add_comment", **arguments))
        self.assertEqual(self.comments("Once"), 1)
        logged = last_call_log(WRITER)
        self.assertEqual((logged["result"], logged["gate"]), ("Denied", "Confirmation"))

    def test_only_the_approval_card_gets_the_token_when_an_admin_says_so(self):
        with mcp_settings(confirm_in_card_only=1):
            result = self.call("add_comment", doctype="ToDo", name=self.todo, comment="Card only")
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        asked = result["structuredContent"]
        token = result["_meta"]["view_only"]["confirmation_token"]
        # Neither in the text the AI reads, nor in the structured content, which some clients give it.
        self.assertNotIn("confirmation_token", asked)
        self.assertNotIn("view_only", asked)
        self.assertNotIn(token, result["content"][0]["text"])
        self.assertNotIn(token, json.dumps(asked))
        self.assertIn("You can't confirm it for them", asked["message"])
        self.assertEqual(last_call_log(WRITER)["confirmation"], confirmation_id(token))

        # The card's Confirm makes the change, once.
        arguments = {"doctype": "ToDo", "name": self.todo, "comment": "Card only", "confirmation_token": token}
        self.assertFalse(self.call("add_comment", **arguments).get("isError"))
        self.assertEqual(self.comments("Card only"), 1)

    def test_clearing_the_cache_keeps_pending_confirmations(self):
        self.assertIn(KEY_PREFIX + "*", frappe.get_hooks("persistent_cache_keys"))
        token = self.ask("After a clear-cache")["confirmation_token"]
        frappe.clear_cache()
        result = self.call(
            "add_comment",
            doctype="ToDo",
            name=self.todo,
            comment="After a clear-cache",
            confirmation_token=token,
        )
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        self.assertEqual(self.comments("After a clear-cache"), 1)

    def test_a_token_works_only_for_its_user_tool_and_arguments(self):
        record = {"doctype": "ToDo", "name": self.todo}
        attempts = (
            # Another user...
            (OTHER_WRITER, "add_comment", {**record, "comment": "Mine"}),
            # ...other arguments...
            (WRITER, "add_comment", {**record, "comment": "Something else"}),
            # ...or another tool.
            (WRITER, "add_tag", {**record, "tag": "Mine"}),
        )
        for user, tool, arguments in attempts:
            with self.subTest(user=user, tool=tool):
                token = self.ask("Mine")["confirmation_token"]
                self.assert_not_confirmed(self.call(tool, user, **arguments, confirmation_token=token))
                # The token is used up all the same, so it can't then be used as it was meant to be.
                self.assert_not_confirmed(self.call("add_comment", **record, comment="Mine", confirmation_token=token))
        self.assertEqual(self.comments("Mine"), 0)
        self.assertFalse(frappe.db.get_value("ToDo", self.todo, "_user_tags"))

    def test_unknown_and_expired_tokens_are_refused(self):
        record = {"doctype": "ToDo", "name": self.todo}
        self.assert_not_confirmed(self.call("add_comment", **record, comment="Late", confirmation_token="x" * 32))

        with mcp_settings(confirmation_seconds=7):
            token = self.ask("Late")["confirmation_token"]
        key = frappe.cache.make_key(KEY_PREFIX + token)
        self.assertTrue(0 < frappe.cache.ttl(key) <= 7)
        frappe.cache.delete(key)  # as Redis does once it expires
        self.assert_not_confirmed(self.call("add_comment", **record, comment="Late", confirmation_token=token))
        self.assertEqual(self.comments("Late"), 0)

    def test_a_preview_checks_permission_and_gives_no_token(self):
        result = self.call("add_comment", doctype="ToDo", name=self.admin_todo, comment="Hi")
        self.assertTrue(result.get("isError"), result)
        self.assertIn("permission", result["content"][0]["text"])
        logged = last_call_log(WRITER)
        self.assertEqual(
            (logged["result"], logged["gate"], logged["confirmation"]), ("Denied", "Frappe permission", None)
        )

    def test_only_tools_that_change_data_take_a_token(self):
        frappe.set_user(WRITER)
        tools = {tool["name"]: tool["inputSchema"] for tool in rpc(get_server(), "tools/list")["result"]["tools"]}
        self.assertIn("confirmation_token", tools["add_comment"]["properties"])
        self.assertNotIn("confirmation_token", tools["add_comment"].get("required", []))
        self.assertNotIn("confirmation_token", tools["get_document"]["properties"])
        result = self.call("get_current_user", confirmation_token="x")
        self.assertIn("Invalid arguments", result["content"][0]["text"])

    def test_a_preview_cannot_write(self):
        class WritingPreview(MCPTool):
            """A tool whose preview tries to write."""

            name = "writing_preview"
            kind = "write"

            def execute(self) -> dict:
                return {}

            def preview(self) -> dict:
                frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} from a preview"}).insert()
                return {}

        result = call_tool("writing_preview", server=build_server([WritingPreview()]))
        self.assertIn("read-only", result["content"][0]["text"])
        self.assertFalse(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} from a preview"}))

    def test_a_newer_preview_replaces_the_older_one(self):
        record = {"doctype": "ToDo", "name": self.todo}
        first = self.ask("First draft")["confirmation_token"]
        second = self.ask("Second draft")["confirmation_token"]
        # A preview of another change, here on another record, replaces nothing.
        elsewhere = {"doctype": "ToDo", "name": self.other_todo, "comment": "Elsewhere"}
        other = self.call("add_comment", **elsewhere)["structuredContent"]["confirmation_token"]

        refused = self.call("add_comment", **record, comment="First draft", confirmation_token=first)
        self.assertIn("the user has been shown a newer preview of it since", refused["content"][0]["text"])
        confirmed = self.call("add_comment", **record, comment="Second draft", confirmation_token=second)
        self.assertFalse(confirmed.get("isError"), confirmed)
        self.assertFalse(self.call("add_comment", **elsewhere, confirmation_token=other).get("isError"))
        self.assertEqual((self.comments("First draft"), self.comments("Second draft")), (0, 1))

    def test_a_discarded_token_is_refused(self):
        token = self.ask("Declined")["confirmation_token"]
        discard_confirmation(token)
        record = {"doctype": "ToDo", "name": self.todo}
        self.assert_not_confirmed(self.call("add_comment", **record, comment="Declined", confirmation_token=token))
        self.assertEqual(self.comments("Declined"), 0)

    def test_a_tool_without_its_own_preview_shows_its_arguments(self):
        # A plain function another app lists in crema_write_tools: it may change or delete anything.
        with hooked_tools(write=("add_todo",)):
            frappe.set_user(WRITER)
            server = get_server()
        asked = call_tool("add_todo", server=server, description=f"{TODO_PREFIX} hooked")["structuredContent"]
        self.assertEqual(
            asked["preview"],
            {
                "action": "Add Todo",
                "record": None,
                "details": [{"label": "Description", "value": f"{TODO_PREFIX} hooked"}],
                "tables": [],
                "note": "This may delete or remove data.",
            },
        )
        self.assertFalse(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} hooked"}))

        token = asked["confirmation_token"]
        call_tool("add_todo", server=server, description=f"{TODO_PREFIX} hooked", confirmation_token=token)
        self.assertTrue(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} hooked"}))


def make_todo(allocated_to: str) -> str:
    todo = frappe.get_doc(
        {"doctype": "ToDo", "description": f"{TODO_PREFIX} for {allocated_to}", "allocated_to": allocated_to}
    )
    return todo.insert(ignore_permissions=True).name
