"""The approval card: the MCP Apps view in which the user confirms or declines a change, which every
tool that changes data names, and discard_confirmation, which the card calls on Decline.

What the card does in the browser is tested by hand in an MCP Apps client; these tests cover what
the server sends it. Each call commits, so the fixtures are committed in setUpClass and deleted by a
class cleanup.
"""

import json
import re
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import now

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.mcp.card import CARD_URI, LABELS_PLACEHOLDER, TOOL_META, card_labels
from rtcamp_mcp.mcp.confirm import confirmation_id
from rtcamp_mcp.mcp.registry import get_server
from rtcamp_mcp.mcp.server import RESOURCE_NOT_FOUND
from rtcamp_mcp.tests.test_confirmation import NOT_CONFIRMED, make_todo
from rtcamp_mcp.tests.test_mcp import call_tool, delete_call_logs, last_call_log, make_user, rpc
from rtcamp_mcp.utils.contants import APPROVAL_CARD_URI, MCP_APP_MIME_TYPE, MCP_USER_ROLE, MCP_WRITE_ROLE

READER = "mcp-card-reader@example.com"
WRITER = "mcp-card-writer@example.com"
OTHER_WRITER = "mcp-card-other@example.com"
TODO_PREFIX = "rtcamp_mcp confirmation test"  # make_todo's, so its class cleanup matches them too


class TestApprovalCard(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (READER, WRITER, OTHER_WRITER))

        create_mcp_roles()
        make_user(READER, [MCP_USER_ROLE])
        make_user(WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(OTHER_WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        cls.todo = make_todo(WRITER)
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        todos = frappe.get_all(
            "ToDo", {"allocated_to": WRITER, "description": ["like", f"{TODO_PREFIX}%"]}, pluck="name"
        )
        if todos:
            frappe.db.delete("Comment", {"reference_doctype": "ToDo", "reference_name": ["in", todos]})
            frappe.db.delete("ToDo", {"name": ["in", todos]})
        for email in (READER, WRITER, OTHER_WRITER):
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def server(self, user: str):
        frappe.set_user(user)
        return get_server()

    def read_card(self, user: str = WRITER, uri: str = CARD_URI) -> dict:
        return rpc(self.server(user), "resources/read", {"uri": uri})

    def test_tools_that_change_data_are_shown_in_the_card(self):
        tools = {tool["name"]: tool for tool in rpc(self.server(WRITER), "tools/list")["result"]["tools"]}
        self.assertEqual(tools["add_comment"]["_meta"], TOOL_META)
        self.assertEqual(TOOL_META["ui"]["resourceUri"], CARD_URI)
        self.assertRegex(CARD_URI, rf"^{re.escape(APPROVAL_CARD_URI)}/[0-9a-f]{{12}}$")
        self.assertNotIn("_meta", tools["get_document"])
        # The card's own tool, which MCP Apps clients hide from the AI.
        discard = tools["discard_confirmation"]
        self.assertEqual(discard["_meta"], {"ui": {"visibility": ["app"]}})
        self.assertTrue(discard["annotations"]["readOnlyHint"])

    def test_the_card_is_read_by_its_uri_with_the_users_text(self):
        with patch("rtcamp_mcp.mcp.card._", lambda text: f"[{text}]"):
            [card] = self.read_card()["result"]["contents"]
        self.assertEqual((card["uri"], card["mimeType"]), (CARD_URI, MCP_APP_MIME_TYPE))
        self.assertEqual(card["_meta"], {"ui": {"prefersBorder": False}})
        self.assertTrue(card["text"].startswith("<!doctype html>"))
        self.assertNotIn(LABELS_PLACEHOLDER, card["text"])
        labels = json.loads(re.search(r"const L = (\{.*\});", card["text"]).group(1))
        self.assertEqual(set(labels), set(card_labels()))
        self.assertEqual(labels["pending"], "[Needs your confirmation]")
        # Read by the URI the tools name, not listed for the user to pick.
        resources = rpc(self.server(WRITER), "resources/list")["result"]["resources"]
        self.assertNotIn(CARD_URI, [resource["uri"] for resource in resources])

    def test_the_cards_older_uris_read_the_card(self):
        # Clients keep a card by its URI, so a changed card gets a new one; cards in older chats
        # still ask for theirs, from before the URI named the version or from an earlier version.
        card = self.read_card()["result"]["contents"][0]
        for uri in (APPROVAL_CARD_URI, f"{APPROVAL_CARD_URI}/0123456789ab"):
            [older] = self.read_card(uri=uri)["result"]["contents"]
            self.assertEqual((older["uri"], older["text"]), (uri, card["text"]))
        self.assertEqual(self.read_card(uri="ui://rtcamp/other")["error"]["code"], RESOURCE_NOT_FOUND)

    def test_no_text_can_close_the_cards_script(self):
        with patch("rtcamp_mcp.mcp.card._", lambda text: "</script><img src=x onerror=alert(1)>"):
            text = self.read_card()["result"]["contents"][0]["text"]
        self.assertEqual(text.count("</script>"), 1)
        self.assertIn("\\u003c/script>\\u003cimg", text)

    def test_users_who_may_only_read_get_no_card(self):
        self.assertEqual(self.read_card(READER)["error"]["code"], RESOURCE_NOT_FOUND)
        self.assertEqual(self.read_card(READER, APPROVAL_CARD_URI)["error"]["code"], RESOURCE_NOT_FOUND)
        tools = rpc(self.server(READER), "tools/list")["result"]["tools"]
        self.assertFalse([tool["name"] for tool in tools if "resourceUri" in tool.get("_meta", {}).get("ui", {})])

    def test_decline_drops_the_users_own_token_only(self):
        record = {"doctype": "ToDo", "name": self.todo, "comment": "Cancelled"}
        frappe.set_user(WRITER)
        token = call_tool("add_comment", server=get_server(), **record)["structuredContent"]["confirmation_token"]

        frappe.set_user(OTHER_WRITER)
        theirs = call_tool("discard_confirmation", server=get_server(), confirmation_token=token)
        self.assertEqual(theirs["structuredContent"], {"discarded": False})

        frappe.set_user(WRITER)
        mine = call_tool("discard_confirmation", server=get_server(), confirmation_token=token)
        self.assertEqual(mine["structuredContent"], {"discarded": True})
        logged = last_call_log(WRITER)
        self.assertEqual(
            (logged["tool"], logged["result"], logged["confirmation"]),
            ("discard_confirmation", "Success", confirmation_id(token)),
        )
        self.assertNotIn(token, logged["arguments"])

        refused = call_tool("add_comment", server=get_server(), **record, confirmation_token=token)
        self.assertIn(NOT_CONFIRMED, refused["content"][0]["text"])
        self.assertFalse(frappe.db.exists("Comment", {"reference_name": self.todo, "content": "Cancelled"}))
