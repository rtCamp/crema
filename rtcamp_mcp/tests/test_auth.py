"""Logging in to the MCP endpoint with the X-API-Key and X-API-Secret headers.

The user is created without committing, and rolled back with the class.
"""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from rtcamp_mcp.mcp.auth import authenticate_mcp_request
from rtcamp_mcp.utils.contants import MCP_METHOD, MCP_USER_ROLE

EMAIL = "mcp-header-auth@example.com"
MCP_PATH = f"/api/method/{MCP_METHOD}"


class TestHeaderAuth(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        user = frappe.get_doc(
            {
                "doctype": "User",
                "email": EMAIL,
                "first_name": "MCP Header Auth",
                "send_welcome_email": 0,
                "roles": [{"role": MCP_USER_ROLE}],
            }
        ).insert(ignore_permissions=True)
        cls.key, cls.secret = frappe.generate_hash(length=15), frappe.generate_hash(length=15)
        user.api_key, user.api_secret = cls.key, cls.secret
        user.save(ignore_permissions=True)

    @contextmanager
    def request(self, headers: dict, path: str = MCP_PATH, user: str = "Guest"):
        """Run the block as Frappe runs auth hooks: for a request to `path`, logged in as `user`."""
        request = Request(EnvironBuilder(path=path, method="POST", headers=headers).get_environ())
        with (
            patch.object(frappe.local, "request", request, create=True),
            patch.object(frappe.local, "login_manager", SimpleNamespace(user=user), create=True),
        ):
            frappe.set_user(user)
            try:
                yield
            finally:
                frappe.set_user("Administrator")

    def headers(self, key=None, secret=None) -> dict:
        return {"X-API-Key": key or self.key, "X-API-Secret": secret or self.secret}

    def test_the_hook_is_registered(self):
        self.assertIn("rtcamp_mcp.mcp.auth.authenticate_mcp_request", frappe.get_hooks("auth_hooks"))

    def test_headers_log_the_request_in(self):
        for path in (MCP_PATH, f"{MCP_PATH}/", f"/api/v2/method/{MCP_METHOD}"):
            with self.request(self.headers(), path):
                authenticate_mcp_request()
                self.assertEqual(frappe.session.user, EMAIL, path)

    def test_wrong_or_missing_credentials_are_refused(self):
        for headers in (
            self.headers(secret="wrong"),
            self.headers(key="wrong"),
            {"X-API-Key": self.key},
            {"X-API-Secret": self.secret},
        ):
            with self.request(headers), self.assertRaises(frappe.AuthenticationError, msg=headers):
                authenticate_mcp_request()

    def test_without_the_headers_the_request_stays_guest(self):
        with self.request({}):
            authenticate_mcp_request()
            self.assertEqual(frappe.session.user, "Guest")

    def test_other_urls_ignore_the_headers(self):
        with self.request(self.headers(), "/api/method/frappe.auth.get_logged_user"):
            authenticate_mcp_request()
            self.assertEqual(frappe.session.user, "Guest")

    def test_a_logged_in_request_is_left_alone(self):
        with self.request(self.headers(secret="wrong"), user="Administrator"):
            authenticate_mcp_request()
            self.assertEqual(frappe.session.user, "Administrator")
