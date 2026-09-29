"""Dynamic client registration with Claude Code's http://localhost sign-in callback.

Registrations run through Frappe's handler, so the override hook applies, with developer mode
off unless a test says otherwise. Created clients are rolled back with the class.
"""

import json
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.handler import execute_cmd
from frappe.tests import IntegrationTestCase
from werkzeug.exceptions import NotFound
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

REGISTER = "frappe.integrations.oauth2.register_client"
CALLBACK = "http://localhost:41234/callback"


def claude_code(**metadata) -> dict:
    """Registration metadata like the one Claude Code sends."""
    return {
        "client_name": "Claude Code (rtcamp-erp)",
        "redirect_uris": [CALLBACK],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        **metadata,
    }


class TestLocalhostRegistration(IntegrationTestCase):
    @contextmanager
    def site(self, registration_enabled=True, developer_mode=False):
        get_cached_value = frappe.get_cached_value

        def cached_value(doctype, name, fieldname, *args, **kwargs):
            if (doctype, fieldname) == ("OAuth Settings", "enable_dynamic_client_registration"):
                return int(registration_enabled)
            return get_cached_value(doctype, name, fieldname, *args, **kwargs)

        with (
            patch.dict(frappe.local.conf, {"developer_mode": int(developer_mode)}),
            patch("frappe.get_cached_value", cached_value),
        ):
            yield

    def register(self, metadata: dict, **site) -> tuple[int, dict]:
        request = Request(EnvironBuilder(method="POST", json=metadata).get_environ())
        with self.site(**site), patch.object(frappe.local, "request", request, create=True):
            response = execute_cmd(REGISTER)
        return response.status_code, json.loads(response.get_data())

    def test_the_override_is_registered(self):
        self.assertEqual(frappe.override_whitelisted_method(REGISTER), "rtcamp_mcp.oauth.register_client")

    def test_a_localhost_callback_is_registered_with_or_without_developer_mode(self):
        for developer_mode in (False, True):
            with patch("frappe.integrations.oauth2.register_client") as frappe_register:
                status, body = self.register(claude_code(), developer_mode=developer_mode)

            frappe_register.assert_not_called()  # handled here in both modes
            self.assertEqual(status, 201, body)
            self.assertEqual(body["redirect_uris"], [CALLBACK])
            self.assertNotIn("client_secret", body)  # a public client, which signs in with PKCE
            client = frappe.get_doc("OAuth Client", body["client_id"])
            self.assertEqual((client.redirect_uris, client.default_redirect_uri), (CALLBACK, CALLBACK))

    def test_other_http_callbacks_are_still_refused(self):
        for uris in (
            ["http://example.com/callback"],
            [CALLBACK, "http://example.com/callback"],
            ["http://erp.localhost/callback"],
        ):
            status, body = self.register(claude_code(redirect_uris=uris))
            self.assertEqual(status, 400, uris)
            self.assertIn("https", body["error_description"], uris)

    def test_frappes_other_checks_still_apply(self):
        status, body = self.register(claude_code(grant_types=["client_credentials"]))
        self.assertEqual(status, 400)
        self.assertIn("grant types", body["error_description"])

    def test_other_registrations_are_left_to_frappe(self):
        frappes_reply = Response("{}", status=201, mimetype="application/json")
        with patch("frappe.integrations.oauth2.register_client", return_value=frappes_reply) as frappe_register:
            self.register(claude_code(redirect_uris=["https://claude.ai/api/mcp/auth_callback"]))
            self.register(claude_code(redirect_uris=["http://127.0.0.1:41234/callback"]))
        self.assertEqual(frappe_register.call_count, 2)

    def test_nothing_is_registered_when_registration_is_off(self):
        with self.assertRaises(NotFound):
            self.register(claude_code(), registration_enabled=False)
