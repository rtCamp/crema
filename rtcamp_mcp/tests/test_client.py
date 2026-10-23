"""The local launcher (public/client/rtcamp_erp_mcp.py), run against a stub of the ERP endpoint."""

import importlib.util
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from frappe.tests import UnitTestCase

import rtcamp_mcp

CLIENT = Path(rtcamp_mcp.__file__).parent / "public" / "client" / "rtcamp_erp_mcp.py"
_spec = importlib.util.spec_from_file_location("rtcamp_erp_mcp", CLIENT)
client = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(client)


class StubERP(BaseHTTPRequestHandler):
    """Answers requests as the ERP does, echoing the method; `reply` overrides the answer."""

    reply = None  # (status, body) to send instead
    received: ClassVar[list[dict]] = []

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).received.append({"path": self.path, "headers": dict(self.headers), "message": message})
        if self.reply:
            status, body = self.reply
        elif message.get("method", "").startswith("notifications/"):
            status, body = 202, b""
        else:
            status = 200
            body = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {"method": message["method"]}})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode() if isinstance(body, str) else body)

    def log_message(self, *args):
        pass


def frappe_error(message: str) -> str:
    return json.dumps(
        {"exc_type": "PermissionError", "_server_messages": json.dumps([json.dumps({"message": message})])}
    )


class TestClient(UnitTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), StubERP)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.env = {
            "RTCAMP_ERP_URL": f"http://127.0.0.1:{cls.server.server_port}/",
            "RTCAMP_ERP_API_KEY": "key",
            "RTCAMP_ERP_API_SECRET": "secret",
        }
        cls.settings = client.read_settings(cls.env)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        super().tearDownClass()

    def setUp(self):
        StubERP.reply = None
        StubERP.received = []

    def forward(self, message, settings=None):
        with patch.object(client, "log"):
            return client.forward(message, settings or self.settings)

    def test_settings_come_from_the_environment(self):
        self.assertEqual(self.settings["url"], f"{self.env['RTCAMP_ERP_URL'].rstrip('/')}{client.ENDPOINT}")
        self.assertEqual(self.settings["authorization"], "token key:secret")
        self.assertEqual(self.settings["timeout"], client.DEFAULT_TIMEOUT)

        endpoint = f"https://erp.example.com{client.ENDPOINT}"
        settings = client.read_settings({**self.env, "RTCAMP_ERP_URL": endpoint, "RTCAMP_ERP_TIMEOUT": "30"})
        self.assertEqual(settings["url"], endpoint)
        self.assertEqual(settings["timeout"], 30)
        method_url = "https://erp.example.com/api/method/rtcamp_mcp.mcp.handle_mcp"
        self.assertEqual(client.read_settings({**self.env, "RTCAMP_ERP_URL": method_url})["url"], method_url)

        with self.assertRaisesRegex(ValueError, "RTCAMP_ERP_API_KEY, RTCAMP_ERP_API_SECRET"):
            client.read_settings({"RTCAMP_ERP_URL": "https://erp.example.com", "RTCAMP_ERP_API_KEY": " "})
        with self.assertRaisesRegex(ValueError, "https://"):
            client.read_settings({**self.env, "RTCAMP_ERP_URL": "erp.example.com"})
        with self.assertRaisesRegex(ValueError, "RTCAMP_ERP_TIMEOUT"):
            client.read_settings({**self.env, "RTCAMP_ERP_TIMEOUT": "soon"})

    def test_requests_are_posted_with_the_api_key(self):
        reply = self.forward({"jsonrpc": "2.0", "id": 7, "method": "tools/list"})

        self.assertEqual(reply, {"jsonrpc": "2.0", "id": 7, "result": {"method": "tools/list"}})
        (received,) = StubERP.received
        self.assertEqual(received["path"], client.ENDPOINT)
        self.assertEqual(received["headers"]["Authorization"], "token key:secret")

    def test_notifications_get_no_reply(self):
        self.assertIsNone(self.forward({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(len(StubERP.received), 1)

    def test_messages_without_a_method_are_not_sent(self):
        self.assertIsNone(self.forward({"jsonrpc": "2.0", "id": 1, "result": {}}))
        self.assertEqual(StubERP.received, [])

    def test_mcp_errors_are_passed_back(self):
        error = {"jsonrpc": "2.0", "id": 3, "error": {"code": -32601, "message": "Method not found"}}
        StubERP.reply = (400, json.dumps(error))
        self.assertEqual(self.forward({"jsonrpc": "2.0", "id": 3, "method": "nope"}), error)

    def test_refusals_become_errors_that_say_what_to_fix(self):
        for status, body, expected in (
            (401, json.dumps({"exc_type": "AuthenticationError"}), "Check RTCAMP_ERP_API_KEY"),
            (403, frappe_error("The 'Crema User' role is <b>required</b>."), "The 'Crema User' role is required."),
            (417, frappe_error("Failed to get method for command x"), "Check RTCAMP_ERP_URL"),
            (502, "<html>Bad Gateway</html>", "HTTP 502"),
        ):
            StubERP.reply = (status, body)
            reply = self.forward({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
            self.assertEqual(reply["id"], 5, status)
            self.assertEqual(reply["error"]["code"], client.SERVER_ERROR, status)
            self.assertIn(f"HTTP {status}", reply["error"]["message"])
            self.assertIn(expected, reply["error"]["message"])

    def test_a_site_that_is_not_mcp_is_reported(self):
        StubERP.reply = (200, "<html>Login</html>")
        reply = self.forward({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertIn("did not answer with MCP", reply["error"]["message"])

    def test_an_unreachable_erp_is_reported(self):
        closed = client.read_settings({**self.env, "RTCAMP_ERP_URL": "http://127.0.0.1:9"})
        reply = self.forward({"jsonrpc": "2.0", "id": 4, "method": "ping"}, closed)
        self.assertIn("Could not reach the ERP at http://127.0.0.1:9", reply["error"]["message"])
        self.assertIsNone(self.forward({"jsonrpc": "2.0", "method": "notifications/initialized"}, closed))

    def test_the_script_relays_stdin_to_stdout(self):
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            [{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": "b", "method": "ping"}],
        ]
        stdin = "\n".join([*(json.dumps(line) for line in lines), "", "not json"]) + "\n"
        run = subprocess.run(
            [sys.executable, str(CLIENT)],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=30,
            env={**os.environ, **self.env},
        )

        self.assertEqual(run.returncode, 0, run.stderr)
        replies = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual(len(replies), 3, run.stdout)
        self.assertIn({"jsonrpc": "2.0", "id": 1, "result": {"method": "initialize"}}, replies)
        self.assertIn({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, replies)
        (batch,) = [reply for reply in replies if isinstance(reply, list)]
        self.assertEqual(sorted(str(reply["id"]) for reply in batch), ["2", "b"])

    def test_the_script_stops_when_settings_are_missing(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("RTCAMP_ERP_")}
        run = subprocess.run([sys.executable, str(CLIENT)], input="", capture_output=True, text=True, env=env)
        self.assertEqual(run.returncode, 1)
        self.assertIn("set RTCAMP_ERP_URL, RTCAMP_ERP_API_KEY, RTCAMP_ERP_API_SECRET", run.stderr)
