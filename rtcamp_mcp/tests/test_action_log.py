"""What a tool call's Crema Action Log row records: its result and gate, the record it was about, the
client that made it, and its arguments with secrets masked. How rows are written for real calls is
tested through the server in test_mcp.py and test_write_tools.py.
"""

import json
from contextlib import contextmanager

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from rtcamp_mcp.mcp.log import (
    DENIED,
    ERROR,
    FRAPPE_PERMISSION,
    MASK,
    MAX_ARGUMENTS,
    MAX_TEXT,
    PREVIEW,
    SUCCESS,
    WRITE_ACCESS,
    Call,
    arguments_json,
    call_client,
    call_record,
)
from rtcamp_mcp.mcp.tool import MCPTool


class TestActionLogValues(UnitTestCase):
    def test_secrets_are_masked_and_long_text_is_cut(self):
        arguments = {
            "doctype": "User",
            "values": {"new_password": "hunter2", "api_key": "k", "nested": [{"client_secret": "s"}]},
            "confirmation_token": "abc",
            "comment": "x" * (MAX_TEXT + 10),
        }
        logged = json.loads(arguments_json(arguments))
        self.assertEqual(logged["doctype"], "User")
        self.assertEqual(logged["values"], {"new_password": MASK, "api_key": MASK, "nested": [{"client_secret": MASK}]})
        self.assertEqual(logged["confirmation_token"], MASK)
        self.assertEqual(logged["comment"], "x" * MAX_TEXT + "…")

    def test_the_arguments_are_cut_to_fit(self):
        logged = arguments_json({f"field_{i}": "x" * MAX_TEXT for i in range(100)})
        self.assertEqual(len(logged), MAX_ARGUMENTS + 1)
        self.assertTrue(logged.endswith("…"))

    def test_the_record_comes_from_the_arguments(self):
        self.assertEqual(call_record({"doctype": "ToDo", "name": "abc"}), ("ToDo", "abc"))
        self.assertEqual(call_record({"doctype": "ToDo", "filters": {}}), ("ToDo", None))
        self.assertEqual(call_record({"report": "General Ledger"}), ("Report", "General Ledger"))
        self.assertEqual(call_record({"query": "tasks"}), (None, None))
        # Only text: the arguments come from the AI and are checked against the schema afterwards.
        self.assertEqual(call_record({"doctype": ["ToDo"], "name": 1}), (None, None))
        self.assertEqual(call_record({"doctype": "x" * 200}), ("x" * 140, None))

    def test_only_refusals_at_a_gate_are_denied(self):
        def result(error=None, gate=FRAPPE_PERMISSION, previewed=False) -> str:
            return Call(MCPTool(), {}, gate=gate, error=error, previewed=previewed).result

        self.assertEqual(result(), SUCCESS)
        self.assertEqual(result(previewed=True), PREVIEW)
        self.assertEqual(result(frappe.PermissionError("no"), WRITE_ACCESS), DENIED)
        self.assertEqual(result(frappe.PermissionError("no"), None), ERROR)
        self.assertEqual(result(frappe.ValidationError("bad")), ERROR)


class TestActionLogClient(IntegrationTestCase):
    def test_an_oauth_client_is_logged_by_its_name(self):
        client = frappe.get_doc(
            {
                "doctype": "OAuth Client",
                "app_name": "rtcamp_mcp test client",
                "scopes": "all",
                "default_redirect_uri": "https://example.com/callback",
                "redirect_uris": "https://example.com/callback",
            }
        ).insert(ignore_permissions=True)
        frappe.get_doc(
            {
                "doctype": "OAuth Bearer Token",
                "access_token": "rtcamp-mcp-test-token",
                "client": client.name,
                "user": "Administrator",
                "scopes": "all",
                "expires_in": 3600,
                "status": "Active",
            }
        ).insert(ignore_permissions=True)

        with request_headers({"Authorization": "Bearer rtcamp-mcp-test-token"}):
            self.assertEqual(call_client(), ("rtcamp_mcp test client", client.name))
        with request_headers({"Authorization": "Bearer unknown"}):
            self.assertEqual(call_client(), ("OAuth", None))

    def test_api_keys_and_sessions_are_logged_by_how_they_signed_in(self):
        for headers in (
            {"Authorization": "token key:secret"},
            {"Authorization": "Basic a2V5OnNlY3JldA=="},
            {"X-API-Key": "key"},
        ):
            with request_headers(headers):
                self.assertEqual(call_client(), ("API key", None), headers)
        with request_headers({}):
            self.assertEqual(call_client(), ("Session", None))
        # A call made outside a request, from a script or a test.
        self.assertEqual(call_client(), (None, None))


@contextmanager
def request_headers(headers: dict):
    """Run the block as if inside an HTTP request with these headers."""
    frappe.local.request = Request(EnvironBuilder(method="POST", headers=headers).get_environ())
    try:
        yield
    finally:
        frappe.local.request = None
