"""
The tools the MCP server offers on a site, and the server each user gets.

Tools come from this app's own modules (OWN_TOOL_MODULES), then from what installed apps list in
their hooks.py:

    rtcamp_mcp_tools = [
        "my_app.mcp.tools",            # a module: the MCPTool classes in it marked with @register
        "my_app.mcp.tools.OpenTodos",  # one MCPTool subclass
        "my_app.mcp.open_todos",       # a plain function: a tool that only reads
    ]
    rtcamp_mcp_write_tools = [
        "my_app.mcp.add_todo",         # a plain function that changes data (kind destructive)
    ]

A class says itself what kind of tool it is (see tool.py), whichever hook lists it. A tool whose
name is already taken, or that can't be served, is left out and recorded in the Error Log, so one
app's mistake can't break the server; this app's own tools come first, so no app can replace them.

Loading the tools imports their modules and works out their schemas, so it is done once per site
in each worker and kept. It is done again when the site's hooks change, or when the registry
version in Redis changes: bump_registry_version() changes it (after_migrate calls it), and each
worker sees the change on its next request.
"""

import importlib
import inspect
from dataclasses import dataclass, field
from types import ModuleType

import frappe

from rtcamp_mcp.mcp.access import as_server_tool, can_write
from rtcamp_mcp.mcp.instructions import instructions_for
from rtcamp_mcp.mcp.server import MCPServer
from rtcamp_mcp.mcp.tool import READ, MCPTool, check_tool, function_tool, registered_in
from rtcamp_mcp.utils.contants import APP_TOOLS_HOOK, APP_WRITE_TOOLS_HOOK

SERVER_NAME = "rtcamp-mcp"
OWN_TOOL_MODULES = (
    "rtcamp_mcp.mcp.tools.user",
    "rtcamp_mcp.mcp.tools.documents",
    "rtcamp_mcp.mcp.tools.context",
    "rtcamp_mcp.mcp.tools.analytics",
    "rtcamp_mcp.mcp.tools.reports",
    "rtcamp_mcp.mcp.tools.rtcamp",
    "rtcamp_mcp.mcp.tools.collaboration",
)
# The kind of a plain function listed in rtcamp_mcp_write_tools: it may change or delete anything.
WRITE_FUNCTION_KIND = "destructive"
REGISTRY_VERSION_KEY = "rtcamp_mcp:registry_version"


@dataclass
class Registry:
    """A site's tools, and the server built from them for users who may write and for those who
    may only read."""

    key: tuple
    tools: list[MCPTool]
    servers: dict[bool, MCPServer] = field(default_factory=dict)

    def server(self, may_write: bool) -> MCPServer:
        if may_write not in self.servers:
            self.servers[may_write] = build_server([tool for tool in self.tools if may_write or not tool.writes])
        return self.servers[may_write]


# Each site's registry, in this worker.
_registries: dict[str, Registry] = {}


def get_server() -> MCPServer:
    """The MCP server for this site and the session user. Only users who may write (can_write) get
    the tools that change data, so no one is offered a tool they may not call."""
    return get_registry().server(can_write())


def get_registry() -> Registry:
    """This site's registry, loaded again if its hooks or the registry version have changed."""
    key = (frappe.cache.get_value(REGISTRY_VERSION_KEY), hook_entries())
    registry = _registries.get(frappe.local.site)
    if registry is None or registry.key != key:
        registry = Registry(key, load_tools(*key[1]))
        _registries[frappe.local.site] = registry
    return registry


def bump_registry_version() -> None:
    """Have every worker load this site's tools again on its next request."""
    frappe.cache.set_value(REGISTRY_VERSION_KEY, frappe.generate_hash(length=12))


def hook_entries() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What the site's apps list in rtcamp_mcp_tools and rtcamp_mcp_write_tools."""
    return tuple(dict.fromkeys(frappe.get_hooks(APP_TOOLS_HOOK))), tuple(
        dict.fromkeys(frappe.get_hooks(APP_WRITE_TOOLS_HOOK))
    )


def load_tools(read_entries: tuple[str, ...], write_entries: tuple[str, ...]) -> list[MCPTool]:
    """This app's tools, then the ones the hook entries name, without any that can't be served."""
    sources = [
        *((path, READ) for path in OWN_TOOL_MODULES),
        *((path, READ) for path in read_entries),
        *((path, WRITE_FUNCTION_KIND) for path in write_entries),
    ]
    tools: dict[str, MCPTool] = {}
    for path, function_kind in sources:
        try:
            found = resolve(path, function_kind)
        except Exception:
            frappe.log_error(f"MCP tool {path} was not added")
            continue
        for tool_path, tool in found:
            try:
                check_tool(tool)
                if tool.name in tools:
                    raise ValueError(f"There is already a tool named {tool.name}.")
            except Exception:
                frappe.log_error(f"MCP tool {tool_path} was not added")
                continue
            tools[tool.name] = tool
    return list(tools.values())


def resolve(path: str, function_kind: str) -> list[tuple[str, MCPTool]]:
    """The tools a hook entry names, each with its dotted path: a module's registered classes, one
    MCPTool subclass, or a plain function of `function_kind`."""
    if module := import_module(path):
        classes = registered_in(module.__name__)
        if not classes:
            raise TypeError(f"{path} has no MCPTool classes marked with @register.")
        return [(f"{path}.{cls.__qualname__}", cls()) for cls in classes]

    target = frappe.get_attr(path)
    if inspect.isclass(target) and issubclass(target, MCPTool):
        return [(path, target())]
    return [(path, function_tool(target, function_kind))]


def import_module(path: str) -> ModuleType | None:
    """The module at `path`, or None if `path` names something inside a module."""
    try:
        return importlib.import_module(path)
    except ModuleNotFoundError as e:
        if e.name == path:
            return None
        raise


def build_server(tools: list[MCPTool]) -> MCPServer:
    """A server offering `tools`. Its instructions name the ones that change data, since clients
    show the AI a tool's name, description and arguments, but not its annotations."""
    server = MCPServer(SERVER_NAME, instructions_for([tool.name for tool in tools if tool.writes]))
    for tool in tools:
        server.add_tool(as_server_tool(tool))
    return server
