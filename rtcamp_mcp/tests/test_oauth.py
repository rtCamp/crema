"""Dynamic client registration with Claude Code's http://localhost sign-in callback.

Registrations run through Frappe's handler, so the override hook applies, with developer mode
off unless a test says otherwise. Created clients are rolled back with the class. Each test starts
with a fresh rate-limit count for the client's (documentation-range) IP address.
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

from rtcamp_mcp.mcp import oauth

REGISTER = "frappe.integrations.oauth2.register_client"
CALLBACK = "http://localhost:41234/callback"
CLIENT_IP = "192.0.2.10"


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


# Frappe's rate limiter names the counter after the requested method in Frappe 16, and after the
# decorated function in newer Frappe (its module and name), so both are cleared.
RATE_LIMIT_COUNTERS = (REGISTER, f"{oauth.register_client.__module__}.{oauth.register_client.__qualname__}")


def reset_rate_limit(ip: str = CLIENT_IP) -> None:
    for counter in RATE_LIMIT_COUNTERS:
        frappe.cache.delete_keys(f"rl:{counter}:{ip}")


class TestLocalhostRegistration(IntegrationTestCase):
    def setUp(self):
        reset_rate_limit()
        self.addCleanup(reset_rate_limit)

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

    def register(self, metadata: dict, ip: str = CLIENT_IP, **site) -> tuple[int, dict]:
        request = Request(EnvironBuilder(method="POST", json=metadata).get_environ())
        with (
            self.site(**site),
            patch.object(frappe.local, "request", request, create=True),
            patch.object(frappe.local, "request_ip", ip),
            patch.dict(frappe.local.form_dict, {"cmd": REGISTER}),
        ):
            response = execute_cmd(REGISTER)
        return response.status_code, json.loads(response.get_data())

    def test_the_override_is_registered(self):
        self.assertEqual(frappe.override_whitelisted_method(REGISTER), "rtcamp_mcp.mcp.oauth.register_client")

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

    def test_registrations_are_rate_limited_per_ip_address_as_set_in_mcp_settings(self):
        frappes_reply = Response("{}", status=201, mimetype="application/json")
        https_client = claude_code(redirect_uris=["https://claude.ai/api/mcp/auth_callback"])
        other_ip = "192.0.2.11"
        reset_rate_limit(other_ip)
        self.addCleanup(reset_rate_limit, other_ip)
        limit = 3

        with (
            patch("rtcamp_mcp.mcp.settings.stored_settings", return_value={"max_client_registrations_per_hour": limit}),
            patch("frappe.integrations.oauth2.register_client", return_value=frappes_reply),
        ):
            for _ in range(limit):
                self.assertEqual(self.register(https_client)[0], 201)
            with self.assertRaises(frappe.RateLimitExceededError):  # answered with HTTP 429
                self.register(https_client)
            self.assertEqual(self.register(https_client, ip=other_ip)[0], 201)

            with self.assertRaises(frappe.RateLimitExceededError):  # localhost callbacks count too
                self.register(claude_code())
