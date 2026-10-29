"""The MCP protocol layer (mcp/server.py and mcp/schema.py), on a server of its own: JSON-RPC
messages and errors, version negotiation, tools, prompts, resources, and how functions become tool
schemas.

What the app's own tools do, and who may call them, is tested in test_mcp.py.
"""

import json
from typing import Any

from frappe.tests import UnitTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

from crema.mcp.schema import describe_function
from crema.mcp.server import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PROTOCOL_VERSIONS,
    RESOURCE_NOT_FOUND,
    MCPServer,
    Prompt,
    Resource,
    Tool,
)


def make_server() -> MCPServer:
    server = MCPServer("test-server", instructions="Use the tools.")

    def add(a: int, b: int = 0) -> dict:
        """Add two numbers."""
        return {"sum": a + b}

    def fail() -> dict:
        """Always fails."""
        raise ValueError("no luck")

    def greet() -> str:
        """Say hello."""
        return "hello"

    for fn in (add, fail, greet):
        description, schema = describe_function(fn)
        server.add_tool(Tool(fn.__name__, description, schema, fn, {"title": fn.__name__.title()}))

    @server.prompt(arguments=[{"name": "topic", "description": "What to review", "required": True}])
    def review(topic: str):
        """Review a topic.

        Indented lines are dedented.
        """
        return [{"role": "user", "content": {"type": "text", "text": f"Review {topic}"}}]

    return server


def send(
    server: MCPServer,
    body: Any = None,
    *,
    method: str = "POST",
    raw: str | None = None,
    headers: dict[str, str] | None = None,
) -> Response:
    if raw is not None:
        builder = EnvironBuilder(method=method, data=raw, content_type="application/json", headers=headers)
    else:
        builder = EnvironBuilder(method=method, json=body, headers=headers)
    return server.handle(Request(builder.get_environ()), Response())


def rpc(server: MCPServer, method: str, params: dict | None = None, request_id: Any = 1) -> dict:
    body = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        body["params"] = params
    return json.loads(send(server, body).get_data())


class TestServer(UnitTestCase):
    def setUp(self):
        self.server = make_server()

    def error(self, method: str, params: dict | None = None) -> dict:
        response = rpc(self.server, method, params)
        self.assertNotIn("result", response)
        return response["error"]

    # Messages

    def test_initialize_agrees_on_a_version_the_client_asked_for(self):
        for version in PROTOCOL_VERSIONS:
            result = rpc(self.server, "initialize", {"protocolVersion": version})["result"]
            self.assertEqual(result["protocolVersion"], version)
        for asked in ("2099-01-01", None):
            result = rpc(self.server, "initialize", {"protocolVersion": asked})["result"]
            self.assertEqual(result["protocolVersion"], PROTOCOL_VERSIONS[0])

    def test_initialize_sends_capabilities_name_and_instructions(self):
        result = rpc(self.server, "initialize", {"protocolVersion": "2025-06-18"})["result"]
        self.assertEqual(set(result["capabilities"]), {"tools", "prompts", "resources"})
        self.assertEqual(result["serverInfo"]["name"], "test-server")
        self.assertEqual(result["instructions"], "Use the tools.")
        self.assertNotIn("instructions", rpc(MCPServer("bare"), "initialize")["result"])

    def test_ids_are_echoed(self):
        self.assertEqual(rpc(self.server, "ping", request_id="abc"), {"jsonrpc": "2.0", "id": "abc", "result": {}})

    def test_notifications_are_accepted_without_a_body(self):
        response = send(self.server, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual((response.status_code, response.get_data()), (202, b""))

    def test_only_post_is_served(self):
        response = send(self.server, method="GET")
        self.assertEqual((response.status_code, response.headers["Allow"]), (405, "POST"))

    def test_malformed_messages_get_json_rpc_errors(self):
        cases = {
            "parse error": (dict(raw="{not json"), PARSE_ERROR),
            "batch": (dict(body=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}]), INVALID_REQUEST),
            "no id": (dict(body={"jsonrpc": "2.0", "method": "ping"}), INVALID_REQUEST),
            "no method": (dict(body={"jsonrpc": "2.0", "id": 1}), INVALID_REQUEST),
            "params not an object": (
                dict(body={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1]}),
                INVALID_PARAMS,
            ),
        }
        for case, (message, code) in cases.items():
            response = send(self.server, **message)
            body = json.loads(response.get_data())
            self.assertEqual((response.status_code, body["error"]["code"]), (400, code), case)

    def test_unsupported_protocol_version_header_is_refused(self):
        body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        refused = send(self.server, body, headers={"MCP-Protocol-Version": "1999-01-01"})
        self.assertEqual(refused.status_code, 400)
        accepted = send(self.server, body, headers={"MCP-Protocol-Version": PROTOCOL_VERSIONS[0]})
        self.assertEqual(accepted.status_code, 200)

    def test_unknown_methods_are_not_found(self):
        for method in ("does/not/exist", "completion/complete", "resources/subscribe"):
            self.assertEqual(self.error(method)["code"], METHOD_NOT_FOUND, method)

    def test_resources_are_listed_empty(self):
        self.assertEqual(rpc(self.server, "resources/list")["result"], {"resources": []})
        self.assertEqual(rpc(self.server, "resources/templates/list")["result"], {"resourceTemplates": []})

    # Tools

    def test_tools_are_listed_in_order_with_schema_and_annotations(self):
        tools = rpc(self.server, "tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["add", "fail", "greet"])
        self.assertEqual(
            tools[0],
            {
                "name": "add",
                "description": "Add two numbers.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                    "required": ["a"],
                },
                "annotations": {"title": "Add"},
            },
        )

    def test_an_object_result_is_sent_as_text_and_structured_content(self):
        result = rpc(self.server, "tools/call", {"name": "add", "arguments": {"a": 2, "b": 3}})["result"]
        self.assertEqual(result["structuredContent"], {"sum": 5})
        self.assertEqual(json.loads(result["content"][0]["text"]), {"sum": 5})
        self.assertFalse(result["isError"])

    def test_a_text_result_is_sent_as_is(self):
        result = rpc(self.server, "tools/call", {"name": "greet"})["result"]
        self.assertEqual(result["content"], [{"type": "text", "text": "hello"}])
        self.assertNotIn("structuredContent", result)

    def test_tool_errors_are_results_the_ai_can_read(self):
        result = rpc(self.server, "tools/call", {"name": "fail", "arguments": {}})["result"]
        self.assertTrue(result["isError"])
        self.assertEqual(result["content"][0]["text"], "Error calling tool 'fail': no luck")

        missing = rpc(self.server, "tools/call", {"name": "nope"})["result"]
        self.assertTrue(missing["isError"])
        self.assertEqual(missing["content"][0]["text"], "Tool 'nope' not found.")

    def test_tool_calls_need_a_name_and_object_arguments(self):
        self.assertEqual(self.error("tools/call", {"arguments": {}})["code"], INVALID_PARAMS)
        self.assertEqual(self.error("tools/call", {"name": "add", "arguments": [1]})["code"], INVALID_PARAMS)

    def test_a_copy_keeps_the_tools_prompts_and_resources_and_has_its_own_instructions(self):
        self.server.add_resource(Resource("erp://test/guide", "guide", "Read me."))
        copy = self.server.copy(instructions="Other instructions.")
        self.assertEqual(rpc(copy, "tools/list"), rpc(self.server, "tools/list"))
        self.assertEqual(rpc(copy, "prompts/list"), rpc(self.server, "prompts/list"))
        self.assertEqual(rpc(copy, "resources/list"), rpc(self.server, "resources/list"))
        self.assertEqual(rpc(copy, "initialize")["result"]["instructions"], "Other instructions.")

        copy.add_tool(Tool("extra", "Only in the copy.", {"type": "object", "properties": {}}, dict))
        self.assertNotIn("extra", self.server.tools)

    # Prompts

    def test_prompts_are_listed_and_filled_in(self):
        prompts = rpc(self.server, "prompts/list")["result"]["prompts"]
        self.assertEqual(
            prompts,
            [
                {
                    "name": "review",
                    "description": "Review a topic.\n\nIndented lines are dedented.",
                    "arguments": [{"name": "topic", "description": "What to review", "required": True}],
                }
            ],
        )
        result = rpc(self.server, "prompts/get", {"name": "review", "arguments": {"topic": "Q3"}})["result"]
        self.assertEqual(result["messages"][0]["content"]["text"], "Review Q3")
        self.assertEqual(result["description"], prompts[0]["description"])

    def test_prompt_arguments_are_checked(self):
        cases = {
            "unknown prompt": {"name": "nope"},
            "missing argument": {"name": "review", "arguments": {}},
            "unknown argument": {"name": "review", "arguments": {"topic": "Q3", "extra": "x"}},
            "not a string": {"name": "review", "arguments": {"topic": 3}},
        }
        for case, params in cases.items():
            self.assertEqual(self.error("prompts/get", params)["code"], INVALID_PARAMS, case)

    def test_an_added_prompt_is_listed_with_its_title(self):
        self.server.add_prompt(Prompt("plan", "Plan a week.", lambda: [], title="Weekly plan"))
        listed = rpc(self.server, "prompts/list")["result"]["prompts"][-1]
        self.assertEqual(listed, {"name": "plan", "title": "Weekly plan", "description": "Plan a week."})

    # Resources

    def test_resources_are_listed_and_read(self):
        self.server.add_resource(
            Resource("erp://test/guide", "guide", "# Guide\n", title="The guide", description="How to work.")
        )
        self.assertEqual(
            rpc(self.server, "resources/list")["result"]["resources"],
            [
                {
                    "uri": "erp://test/guide",
                    "name": "guide",
                    "mimeType": "text/markdown",
                    "title": "The guide",
                    "description": "How to work.",
                }
            ],
        )
        self.assertEqual(
            rpc(self.server, "resources/read", {"uri": "erp://test/guide"})["result"],
            {"contents": [{"uri": "erp://test/guide", "mimeType": "text/markdown", "text": "# Guide\n"}]},
        )

    def test_reading_a_resource_needs_a_known_uri(self):
        self.assertEqual(self.error("resources/read", {"uri": "erp://test/nope"})["code"], RESOURCE_NOT_FOUND)
        self.assertEqual(self.error("resources/read", {})["code"], INVALID_PARAMS)

    # MCP Apps

    def test_what_a_tool_returns_for_its_view_is_kept_from_the_model(self):
        shown = {"sum": 5, "view_only": {"detail": "long"}}
        self.server.add_tool(Tool("draw", "Draw it.", {"type": "object"}, lambda: shown))
        result = rpc(self.server, "tools/call", {"name": "draw", "arguments": {}})["result"]
        # MCP Apps clients give the view the result's _meta, which no client gives the model. Some
        # clients give the model the structured content, so it is left out of that as well as the text.
        self.assertEqual(result["_meta"], {"view_only": {"detail": "long"}})
        self.assertEqual(result["structuredContent"], {"sum": 5})
        self.assertEqual(json.loads(result["content"][0]["text"]), {"sum": 5})

    def test_a_result_without_anything_for_its_view_has_no_meta(self):
        self.server.add_tool(Tool("plain", "Plain.", {"type": "object"}, lambda: {"sum": 5}))
        result = rpc(self.server, "tools/call", {"name": "plain", "arguments": {}})["result"]
        self.assertEqual(result["structuredContent"], {"sum": 5})
        self.assertNotIn("_meta", result)

    def test_a_tool_names_its_view_in_its_meta(self):
        meta = {"ui": {"resourceUri": "ui://test/view"}}
        self.server.add_tool(Tool("show", "Show it.", {"type": "object"}, lambda: {}, meta=meta))
        tools = {tool["name"]: tool for tool in rpc(self.server, "tools/list")["result"]["tools"]}
        self.assertEqual(tools["show"]["_meta"], meta)
        self.assertNotIn("_meta", tools["add"])

    def test_a_view_is_rendered_when_read_and_not_listed(self):
        texts = iter(("<p>First</p>", "<p>Second</p>"))
        view = Resource(
            "ui://test/view",
            "view",
            "",
            mime_type="text/html;profile=mcp-app",
            meta={"ui": {"prefersBorder": False}},
            listed_in_resources=False,
            render=lambda: next(texts),
        )
        self.server.add_resource(view)
        self.assertEqual(rpc(self.server, "resources/list")["result"], {"resources": []})
        read = rpc(self.server, "resources/read", {"uri": "ui://test/view"})["result"]
        self.assertEqual(
            read,
            {
                "contents": [
                    {
                        "uri": "ui://test/view",
                        "mimeType": "text/html;profile=mcp-app",
                        "text": "<p>First</p>",
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            },
        )
        # Made again on each read, e.g. in the reader's language.
        second = rpc(self.server, "resources/read", {"uri": "ui://test/view"})["result"]["contents"][0]["text"]
        self.assertEqual(second, "<p>Second</p>")

    def test_a_view_is_read_by_its_older_uris_too(self):
        self.server.add_resource(Resource("ui://test/view/v2", "view", "<p>V2</p>", read_older="ui://test/view"))
        for uri in ("ui://test/view/v2", "ui://test/view", "ui://test/view/v1"):
            [contents] = rpc(self.server, "resources/read", {"uri": uri})["result"]["contents"]
            self.assertEqual((contents["uri"], contents["text"]), (uri, "<p>V2</p>"))
        self.assertEqual(self.error("resources/read", {"uri": "ui://test/other"})["code"], RESOURCE_NOT_FOUND)


class TestSchema(UnitTestCase):
    def test_type_hints_become_json_schema(self):
        def fn(
            text: str,
            count: int,
            ratio: float,
            flag: bool,
            maybe: int | None,
            either: int | str,
            names: list[str],
            totals: dict[str, int],
            anything: list,
            mapping: dict,
            untyped,
            optional_list: list[str] | None = None,
        ):
            """Every kind of argument."""

        properties = describe_function(fn)[1]["properties"]
        self.assertEqual(
            properties,
            {
                "text": {"type": "string"},
                "count": {"type": "integer"},
                "ratio": {"type": "number"},
                "flag": {"type": "boolean"},
                "maybe": {"type": ["integer", "null"]},
                "either": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
                "names": {"type": "array", "items": {"type": "string"}},
                "totals": {"type": "object", "additionalProperties": {"type": "integer"}},
                "anything": {"type": "array"},
                "mapping": {"type": "object"},
                "untyped": {},
                "optional_list": {"type": ["array", "null"], "items": {"type": "string"}},
            },
        )

    def test_arguments_without_a_default_are_required(self):
        def fn(a: str, b: int = 1, *args, c: str, d: str = "", **kwargs):
            """Keyword-only too; *args and **kwargs are left out."""

        schema = describe_function(fn)[1]
        self.assertEqual(list(schema["properties"]), ["a", "b", "c", "d"])
        self.assertEqual(schema["required"], ["a", "c"])

    def test_the_docstring_describes_the_tool_and_its_arguments(self):
        def fn(doctype: str, limit: int = 20):
            """List records.

            Only those the user may read.

            Args:
                doctype: The DocType to list,
                    e.g. "ToDo".
                limit (int): Most records to return.
            """

        description, schema = describe_function(fn)
        self.assertEqual(description, "List records.\n\nOnly those the user may read.")
        self.assertEqual(schema["properties"]["doctype"]["description"], 'The DocType to list, e.g. "ToDo".')
        self.assertEqual(schema["properties"]["limit"]["description"], "Most records to return.")

    def test_a_function_without_arguments_or_docstring(self):
        def fn():
            pass

        self.assertEqual(describe_function(fn), ("", {"type": "object", "properties": {}}))
