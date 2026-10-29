"""
The MCP server: JSON-RPC 2.0 over HTTP POST, MCP's Streamable HTTP transport without streaming or
sessions. Each POST carries one message. A request gets its JSON response, a notification gets
HTTP 202, and a GET gets HTTP 405, since the server never opens a stream to send messages of its own.

It serves tools, prompts and resources:

- initialize: the protocol version, capabilities and server instructions.
- tools/list and tools/call. A tool that raises is answered with a result marked isError, carrying
  the error's message, so the AI can read why and try again.
- prompts/list and prompts/get.
- resources/list and resources/read, for text resources, including the HTML of MCP Apps views
  (ui:// resources, which a tool names in its _meta and clients that support MCP Apps show with its
  result). resources/templates/list answers an empty list.
- ping.

Who may call it, and how each tool runs, are up to the endpoint and the tools (see access.py).
"""

import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import frappe
from werkzeug.wrappers import Request, Response

from crema import __version__
from crema.utils.contants import VIEW_ONLY

# Newest first. A client asking for another version is offered the newest, as the spec says.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
PROTOCOL_VERSION_HEADER = "MCP-Protocol-Version"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
RESOURCE_NOT_FOUND = -32002


class RPCError(Exception):
    """Answer the request with this JSON-RPC error instead of a result."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable
    annotations: dict[str, Any] | None = None
    # The tool's _meta, e.g. {"ui": {"resourceUri": "ui://..."}} for the view that shows its results.
    meta: dict[str, Any] | None = None

    def listed(self) -> dict[str, Any]:
        tool = {"name": self.name, "description": self.description, "inputSchema": self.input_schema}
        if self.annotations:
            tool["annotations"] = self.annotations
        if self.meta:
            tool["_meta"] = self.meta
        return tool


@dataclass
class Prompt:
    """A prompt template. `fn` takes the arguments as strings and returns the messages."""

    name: str
    description: str | None
    fn: Callable
    # Each {"name": ..., "description": ..., "required": bool}.
    arguments: list[dict[str, Any]] = field(default_factory=list)
    title: str | None = None

    def listed(self) -> dict[str, Any]:
        prompt = {"name": self.name}
        if self.title:
            prompt["title"] = self.title
        if self.description:
            prompt["description"] = self.description
        if self.arguments:
            prompt["arguments"] = self.arguments
        return prompt


@dataclass
class Resource:
    """A text resource the client can read."""

    uri: str
    name: str
    text: str
    title: str | None = None
    description: str | None = None
    mime_type: str = "text/markdown"
    # The _meta of its contents, e.g. {"ui": {"prefersBorder": False}} for an MCP Apps view.
    meta: dict[str, Any] | None = None
    # Whether resources/list lists it. A view is read by the URI its tools name, so it needn't be.
    listed_in_resources: bool = True
    # Makes the text when the resource is read, instead of `text`, e.g. in the user's language.
    render: Callable[[], str] | None = None
    # A prefix of other URIs it is read by too: those an MCP Apps view had before its URI named its
    # current version. Clients keep a view by its URI, and ask for the old one for older chats.
    read_older: str | None = None

    def reads(self, uri: str) -> bool:
        return uri == self.uri or bool(self.read_older and uri.startswith(self.read_older))

    def read(self, uri: str | None = None) -> dict[str, Any]:
        text = self.render() if self.render else self.text
        contents = {"uri": uri or self.uri, "mimeType": self.mime_type, "text": text}
        if self.meta:
            contents["_meta"] = self.meta
        return contents

    def listed(self) -> dict[str, Any]:
        resource = {"uri": self.uri, "name": self.name, "mimeType": self.mime_type}
        if self.title:
            resource["title"] = self.title
        if self.description:
            resource["description"] = self.description
        return resource


class MCPServer:
    def __init__(self, name: str, instructions: str | None = None):
        """
        Args:
            name: The server name sent to clients.
            instructions: How to use the server's tools, sent to clients when they connect. Clients
                such as Claude add them to the model's context.
        """
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, Tool] = {}
        self.prompts: dict[str, Prompt] = {}
        self.resources: dict[str, Resource] = {}

    def copy(self, instructions: str | None) -> "MCPServer":
        """A new server with this one's tools, prompts and resources, and these instructions.
        Any added to either afterwards are not added to the other."""
        server = MCPServer(self.name, instructions)
        server.tools = dict(self.tools)
        server.prompts = dict(self.prompts)
        server.resources = dict(self.resources)
        return server

    def add_tool(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def add_prompt(self, prompt: Prompt) -> None:
        self.prompts[prompt.name] = prompt

    def add_resource(self, resource: Resource) -> None:
        self.resources[resource.uri] = resource

    def prompt(self, *, arguments: list[dict[str, Any]] | None = None) -> Callable:
        """Register the decorated function as a prompt, named after it and described by its
        docstring. It is called with the arguments as keyword strings and returns its messages, e.g.
        `[{"role": "user", "content": {"type": "text", "text": "..."}}]`."""

        def decorator(fn: Callable) -> Callable:
            description = inspect.getdoc(fn) or None
            self.prompts[fn.__name__] = Prompt(fn.__name__, description, fn, arguments or [])
            return fn

        return decorator

    def handle(self, request: Request, response: Response) -> Response:
        """Answer one HTTP request to the MCP endpoint."""
        if request.method != "POST":
            response.status_code = 405
            response.headers["Allow"] = "POST"
            return response

        version = request.headers.get(PROTOCOL_VERSION_HEADER)
        if version and version not in PROTOCOL_VERSIONS:
            return error_response(response, None, INVALID_REQUEST, f"Unsupported protocol version: {version}")

        try:
            message = json.loads(request.get_data())
        except ValueError:
            return error_response(response, None, PARSE_ERROR, "Parse error")
        if not isinstance(message, dict):
            # Batches were dropped from MCP in 2025-06-18; no client sends them.
            return error_response(response, None, INVALID_REQUEST, "Invalid Request")

        method, request_id = message.get("method"), message.get("id")
        if isinstance(method, str) and method.startswith("notifications/"):
            response.status_code = 202
            return response
        if request_id is None or not isinstance(method, str):
            return error_response(response, request_id, INVALID_REQUEST, "Invalid Request")

        try:
            params = message.get("params") or {}
            if not isinstance(params, dict):
                raise RPCError(INVALID_PARAMS, "params must be an object")
            result = self.dispatch(method, params)
        except RPCError as e:
            return error_response(response, request_id, e.code, e.message)
        except Exception as e:
            frappe.log_error(f"MCP {method} failed")
            return error_response(response, request_id, INTERNAL_ERROR, f"Internal error: {e}")

        return json_response(response, 200, {"jsonrpc": "2.0", "id": request_id, "result": result})

    def dispatch(self, method: str, params: dict) -> dict:
        match method:
            case "initialize":
                return self.initialize(params)
            case "ping":
                return {}
            case "tools/list":
                return {"tools": [tool.listed() for tool in self.tools.values()]}
            case "tools/call":
                return self.call_tool(params)
            case "prompts/list":
                return {"prompts": [prompt.listed() for prompt in self.prompts.values()]}
            case "prompts/get":
                return self.get_prompt(params)
            case "resources/list":
                return {
                    "resources": [
                        resource.listed() for resource in self.resources.values() if resource.listed_in_resources
                    ]
                }
            case "resources/read":
                return self.read_resource(params)
            case "resources/templates/list":
                return {"resourceTemplates": []}
        raise RPCError(METHOD_NOT_FOUND, "Method not found")

    def initialize(self, params: dict) -> dict:
        requested = params.get("protocolVersion")
        result = {
            "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {
                "tools": {"listChanged": False},
                "prompts": {"listChanged": False},
                "resources": {"listChanged": False, "subscribe": False},
            },
            "serverInfo": {"name": self.name, "version": __version__},
        }
        if self.instructions:
            result["instructions"] = self.instructions
        return result

    def call_tool(self, params: dict) -> dict:
        name, arguments = params.get("name"), params.get("arguments") or {}
        if not isinstance(name, str):
            raise RPCError(INVALID_PARAMS, "name is required")
        if not isinstance(arguments, dict):
            raise RPCError(INVALID_PARAMS, "arguments must be an object")

        tool = self.tools.get(name)
        if not tool:
            return tool_error(f"Tool '{name}' not found.")
        try:
            output = tool.fn(**arguments)
        except Exception as e:
            return tool_error(f"Error calling tool '{name}': {e}")
        return tool_result(output)

    def get_prompt(self, params: dict) -> dict:
        name, arguments = params.get("name"), params.get("arguments") or {}
        prompt = self.prompts.get(name)
        if not prompt:
            raise RPCError(INVALID_PARAMS, f"Prompt '{name}' not found.")
        if not isinstance(arguments, dict) or not all(isinstance(v, str) for v in arguments.values()):
            raise RPCError(INVALID_PARAMS, "arguments must be an object of strings")

        known = {argument["name"] for argument in prompt.arguments}
        if unknown := sorted(set(arguments) - known):
            raise RPCError(INVALID_PARAMS, f"Unknown arguments: {', '.join(unknown)}")
        missing = [a["name"] for a in prompt.arguments if a.get("required") and a["name"] not in arguments]
        if missing:
            raise RPCError(INVALID_PARAMS, f"Missing required arguments: {', '.join(missing)}")

        result = {"messages": prompt.fn(**arguments)}
        if prompt.description:
            result = {"description": prompt.description, **result}
        return result

    def read_resource(self, params: dict) -> dict:
        uri = params.get("uri")
        if not isinstance(uri, str):
            raise RPCError(INVALID_PARAMS, "uri is required")
        resource = self.resources.get(uri) or next((r for r in self.resources.values() if r.reads(uri)), None)
        if not resource:
            raise RPCError(RESOURCE_NOT_FOUND, f"Resource not found: {uri}")
        return {"contents": [resource.read(uri)]}


def tool_result(output: Any) -> dict:
    """A tools/call result: the output as text for the model and, for an object, as structured
    content too. What an object holds under VIEW_ONLY is in neither, but in the result's _meta, which
    MCP Apps clients give the tool's view and no client gives the model. Some clients without MCP
    Apps pass the structured content to the model, so it can't hold what the model mustn't read,
    such as a token only the approval card may use (see confirm.py)."""
    if isinstance(output, str):
        text = output
    else:
        shown = {k: v for k, v in output.items() if k != VIEW_ONLY} if isinstance(output, dict) else output
        try:
            text = json.dumps(shown)
        except (TypeError, ValueError):
            text = str(shown)
    result = {"content": [{"type": "text", "text": text}], "isError": False}
    if isinstance(output, dict):
        result["structuredContent"] = shown
        if VIEW_ONLY in output:
            result["_meta"] = {VIEW_ONLY: output[VIEW_ONLY]}
    return result


def tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def error_response(response: Response, request_id: Any, code: int, message: str) -> Response:
    body = {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
    return json_response(response, 400, body)


def json_response(response: Response, status: int, body: dict) -> Response:
    response.data = json.dumps(body, ensure_ascii=False, separators=(",", ":"), default=str)
    response.mimetype = "application/json"
    response.status_code = status
    return response
