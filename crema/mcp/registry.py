"""
The tools the MCP server offers on a site, and the server each user gets.

Tools come from this app's own modules (OWN_TOOL_MODULES), then from what installed apps list in
their hooks.py:

    crema_tools = [
        "my_app.mcp.tools",            # a module: the MCPTool classes in it marked with @register
        "my_app.mcp.tools.OpenTodos",  # one MCPTool subclass
        "my_app.mcp.open_todos",       # a plain function: a tool that only reads
    ]
    crema_write_tools = [
        "my_app.mcp.add_todo",         # a plain function that changes data (kind destructive)
    ]

A class says itself what kind of tool it is (see tool.py), whichever hook lists it. A plain
function in crema_write_tools can't describe its changes, so the user confirms its arguments
as they are (the default preview). A tool whose
name is already taken, or that can't be served, is left out and recorded in the Error Log, so one
app's mistake can't break the server; this app's own tools come first, so no app can replace them.

The site's enabled skills (skills.py) are loaded with the tools. Each user gets the server
instructions, resources and prompts of the skills meant for their roles, and a guide's parts only
with the guide. The planner's tools (MCPTool.planner) go only to users who may use the planner, and
so do skills for the Crema Planner role: a site with the planner off doesn't list its guides. A tool
an admin has switched off in Crema Settings goes to no one.

Loading the tools imports their modules and works out their schemas, so it is done once per site
in each worker and kept. It is done again when the site's hooks change, or when the registry
version in Redis changes: bump_registry_version() changes it (after_migrate calls it, and so does
saving a skill), and each worker sees the change on its next request.
"""

import importlib
import inspect
from dataclasses import dataclass, field
from types import ModuleType

import frappe

from crema.mcp.access import as_server_tool, can_write, may_use_planner
from crema.mcp.card import approval_card
from crema.mcp.instructions import instructions_for
from crema.mcp.plan_view import plan_view
from crema.mcp.server import MCPServer, Prompt, Resource
from crema.mcp.settings import disabled_tools
from crema.mcp.skills import INSTRUCTIONS, PROMPT, RESOURCE, Skill, load_skills, served_skills
from crema.mcp.tool import READ, MCPTool, check_tool, function_tool, registered_in
from crema.utils.contants import (
    APP_TOOLS_HOOK,
    APP_WRITE_TOOLS_HOOK,
    MCP_PLANNER_ROLE,
    SKILL_URI_PREFIX,
    TOOL_DOCTYPE,
)

SERVER_NAME = "crema"
OWN_TOOL_MODULES = (
    "crema.mcp.tools.user",
    "crema.mcp.tools.documents",
    "crema.mcp.tools.workflows",
    "crema.mcp.tools.context",
    "crema.mcp.tools.analytics",
    "crema.mcp.tools.reports",
    "crema.mcp.tools.skills",
    "crema.mcp.tools.collaboration",
    "crema.mcp.tools.confirmation",
    "crema.mcp.tools.undo",
    "crema.mcp.tools.plans",
    "crema.mcp.tools.setup",
)
# The kind of a plain function listed in crema_write_tools: it may change or delete anything.
WRITE_FUNCTION_KIND = "destructive"
REGISTRY_VERSION_KEY = "crema:registry_version"


@dataclass
class Registry:
    """A site's tools and skills, and the servers built from them: one for each combination of
    whether the user may write, whether they may use the planner, which skills they get, and which
    tools an admin has switched off."""

    key: tuple
    tools: list[MCPTool]
    skills: list[Skill] = field(default_factory=list)
    servers: dict[tuple, MCPServer] = field(default_factory=dict)

    def server(
        self, may_write: bool, roles: set[str], may_plan: bool = False, disabled: frozenset[str] = frozenset()
    ) -> MCPServer:
        skills = self.skills_for(roles, may_plan)
        key = (may_write, may_plan, tuple(skill.slug for skill in skills), tuple(sorted(disabled)))
        if key not in self.servers:
            tools = [
                tool
                for tool in self.tools
                if (may_write or not tool.writes) and (may_plan or not tool.planner) and tool.name not in disabled
            ]
            self.servers[key] = build_server(tools, skills)
        return self.servers[key]

    def skills_for(self, roles: set[str], may_plan: bool) -> list[Skill]:
        """The skills a user with `roles` gets. The planner's guides go only to those who get its
        tools, wherever the role is held."""
        return served_skills(self.skills, roles if may_plan else roles - {MCP_PLANNER_ROLE})


# Each site's registry, in this worker.
_registries: dict[str, Registry] = {}


def get_server() -> MCPServer:
    """The MCP server for this site and the session user. Only users who may write (can_write) get
    the tools that change data, and only users who may use the planner (may_use_planner) get its
    tools, so no one is offered a tool they may not call, and each user gets only the skills meant
    for their roles. A tool an admin has switched off is offered to no one. The planner's switch,
    the pause on writes and the tools switched off are read on each request, so changing them in
    Crema Settings takes effect from the next one, without loading the tools again."""
    return get_registry().server(can_write(), set(frappe.get_roles()), may_use_planner(), disabled_tools())


def get_registry() -> Registry:
    """This site's registry, loaded again if its hooks or the registry version have changed."""
    key = (frappe.cache.get_value(REGISTRY_VERSION_KEY), hook_entries())
    registry = _registries.get(frappe.local.site)
    if registry is None or registry.key != key:
        registry = Registry(key, load_tools(*key[1]), load_skills())
        _registries[frappe.local.site] = registry
    return registry


def bump_registry_version() -> None:
    """Have every worker load this site's tools again on its next request."""
    frappe.cache.set_value(REGISTRY_VERSION_KEY, frappe.generate_hash(length=12))


def hook_entries() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What the site's apps list in crema_tools and crema_write_tools."""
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


def sync_tool_records() -> None:
    """Keep a Crema Tool record for each tool the site serves, for Crema Settings' Disabled Tools to
    link to. A tool no longer served loses its record, unless it is listed there: a tool switched off
    stays off through its app's tools failing to load for a while, or the app being reinstalled,
    until an admin takes it off the list. A tool listed there without a record, as on a site that
    switched it off before the list linked to Crema Tool, or whose app is gone, gets one, so the list
    stays valid and Crema Settings can be saved. Runs as Administrator, on install, migrate and app
    changes, before Crema Settings is saved there."""
    tools = {tool.name: tool for tool in load_tools(*hook_entries())}
    existing = {row.name: row for row in frappe.get_all(TOOL_DOCTYPE, fields=["name", "title", "kind", "planner"])}
    disabled = disabled_tools()

    for name, tool in tools.items():
        values = {"title": tool.title or frappe.unscrub(name), "kind": tool.kind, "planner": int(tool.planner)}
        row = existing.get(name)
        if row is None:
            frappe.get_doc({"doctype": TOOL_DOCTYPE, "tool_name": name, **values}).insert()
        elif any(row[key] != value for key, value in values.items()):
            frappe.db.set_value(TOOL_DOCTYPE, name, values)

    # What a tool no longer served is, its kind included, isn't known: only its name is kept.
    for name in sorted(disabled - tools.keys() - existing.keys()):
        frappe.get_doc({"doctype": TOOL_DOCTYPE, "tool_name": name, "title": frappe.unscrub(name)}).insert()

    for name in existing.keys() - tools.keys() - disabled:
        frappe.delete_doc(TOOL_DOCTYPE, name)


def after_app_change(app_name: str) -> None:
    """Sync the tool records after an app is installed or uninstalled."""
    sync_tool_records()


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


def build_server(tools: list[MCPTool], skills: list[Skill] = ()) -> MCPServer:
    """A server offering `tools`, and `skills` as its instructions, resources and prompts. The
    instructions also name the tools that change data, since clients show the AI a tool's name,
    description and arguments, but not its annotations. They list the guides but not their parts,
    which get_skill offers with each guide. A server with tools that change data also
    serves the approval card they are shown in (see card.py), and one with the planner's tools the
    plan view theirs are (see plan_view.py)."""
    instructions = instructions_for(
        [skill.content for skill in skills if skill.type == INSTRUCTIONS],
        [tool.name for tool in tools if tool.writes],
        [(skill.slug, skill.description) for skill in skills if skill.type == RESOURCE and not skill.part_of],
    )
    server = MCPServer(SERVER_NAME, instructions)
    for tool in tools:
        server.add_tool(as_server_tool(tool))
    if any(tool.writes for tool in tools):
        server.add_resource(approval_card())
    if any(tool.planner for tool in tools):
        server.add_resource(plan_view())
    for skill in skills:
        if skill.type == RESOURCE:
            server.add_resource(
                Resource(
                    uri=f"{SKILL_URI_PREFIX}{skill.slug}",
                    name=skill.slug,
                    title=skill.title,
                    description=skill.description or None,
                    text=skill.content,
                )
            )
        elif skill.type == PROMPT:
            server.add_prompt(
                Prompt(
                    name=skill.slug,
                    title=skill.title,
                    description=skill.description or None,
                    fn=skill.prompt_messages,
                    arguments=list(skill.arguments),
                )
            )
    return server
