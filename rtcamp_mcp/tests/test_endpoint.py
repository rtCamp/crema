"""Serving the MCP server at <site>/mcp."""

from unittest.mock import patch

import frappe
from frappe.api import API_URL_MAP
from frappe.tests import UnitTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from rtcamp_mcp.mcp.endpoint import MCP_METHOD_PATH, route_mcp_requests
from rtcamp_mcp.utils.contants import MCP_METHOD


def routed(path: str) -> Request:
    """A request for `path`, after the before_request hook has seen it."""
    request = Request(EnvironBuilder(path=path, method="POST").get_environ())
    with patch.object(frappe.local, "request", request, create=True):
        route_mcp_requests()
    return request


class TestMCPRoute(UnitTestCase):
    def test_the_hook_is_registered(self):
        self.assertIn("rtcamp_mcp.mcp.endpoint.route_mcp_requests", frappe.get_hooks("before_request"))

    def test_mcp_is_handed_to_the_mcp_method(self):
        for path in ("/mcp", "/mcp/"):
            request = routed(path)
            self.assertEqual(request.path, MCP_METHOD_PATH, path)
            _endpoint, arguments = API_URL_MAP.bind_to_environ(request.environ).match()
            self.assertEqual(arguments["method"], MCP_METHOD, path)

    def test_other_paths_are_left_alone(self):
        for path in ("/", "/mcpx", "/app/mcp", "/mcp/tools", MCP_METHOD_PATH):
            request = routed(path)
            self.assertEqual((request.path, request.environ["PATH_INFO"]), (path, path))
