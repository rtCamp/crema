"""
MCP tools as classes: subclass MCPTool, mark the class with @register, and list its module in the
rtcamp_mcp_tools hook (see registry.py).

    @register
    class OpenTodos(MCPTool):
        '''ToDos the user may see that are still open.'''

        name = "my_app_open_todos"

        def execute(self, limit: int = 5) -> dict:
            '''
            Args:
                limit: Most ToDos to return.
            '''
            return {"todos": frappe.get_list("ToDo", filters={"status": "Open"}, pluck="name", limit=limit)}

The class docstring is the description the AI reads. execute()'s type hints and the Args section of
its docstring give the input schema (see schema.py); a tool that needs more than type hints can
express, such as enums or nested objects, sets input_schema instead. `kind` says what the tool
does to data, which decides its annotations and how it runs (see access.py):

- read: only reads. Runs in a read-only transaction.
- write: creates or changes records.
- irreversible: does something that can't be taken back, such as submitting a record.
- destructive: deletes or removes something.

Every kind but read is offered only to users who may write, and runs in a transaction of its own.
A tool never commits: access.py does, once the call succeeds. It also runs only once the user has
confirmed what preview() says it will do (see confirm.py and preview.py), or approved it as a step
of a plan (see plans.py).
"""

import inspect
import re
from copy import deepcopy
from typing import Any, ClassVar

import frappe

from rtcamp_mcp.mcp.preview import arguments_preview
from rtcamp_mcp.mcp.schema import describe_function, parse_docstring

READ = "read"
# Each kind's MCP annotations, which clients use to decide how careful to be with a tool.
KINDS: dict[str, dict[str, bool]] = {
    READ: {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "write": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "irreversible": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "destructive": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False},
}
TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

# Classes marked with @register, by the module that defines them.
_registered: dict[str, dict[str, type["MCPTool"]]] = {}


class MCPTool:
    """Base class of every MCP tool. The subclass's own docstring describes the tool to the AI."""

    # The tool's name, lower_snake_case. Tools from other apps start with the app's name.
    name: ClassVar[str] = ""
    # Shown by clients that display tools to people. Defaults to the name in words.
    title: ClassVar[str] = ""
    kind: ClassVar[str] = READ
    # The JSON Schema of the arguments, when execute()'s type hints can't express it.
    input_schema: ClassVar[dict[str, Any] | None] = None
    # Annotations that differ from the kind's, e.g. {"readOnlyHint": False} for a read tool that
    # starts background work.
    annotations: ClassVar[dict[str, bool] | None] = None
    # The tool's MCP _meta, e.g. {"ui": {"resourceUri": "ui://..."}} for the MCP Apps view that shows
    # its results. A tool that changes data is shown in the approval card unless it names its own.
    meta: ClassVar[dict[str, Any] | None] = None
    # Whether a call that succeeds is logged in the Crema Action Log. Only a tool the approval card
    # calls over and over to refresh what it shows turns this off; calls that are refused or fail
    # are logged whatever it says.
    log_success: ClassVar[bool] = True
    # Whether the tool is one of the planner's, which plan and apply a site's setup: served only to
    # users who may use the planner, on sites where it is on (see access.may_use_planner).
    planner: ClassVar[bool] = False
    # The permission a call needs on the DocType it names, e.g. "submit" (see permissions_needed).
    permission_type: ClassVar[str] = "write"

    def execute(self, **arguments: Any) -> Any:
        """Do what the tool does, as the session user, and return a JSON-able result."""
        raise NotImplementedError

    def preview(self, **arguments: Any) -> dict:
        """For a tool that changes data, what the user confirms before it runs: a preview from
        preview.make_preview(). It takes execute()'s arguments and runs in a read-only transaction.
        Check the permission execute() will need, as preview.record_preview() does, so the user is
        never asked to confirm a change that would be refused.

        This default, for tools that don't describe their own changes, shows the arguments as they are.
        """
        return arguments_preview(self.title or frappe.unscrub(self.name), self.kind, arguments)

    def version(self, **arguments: Any) -> str | None:
        """For a tool that changes data, the version of what its preview showed, such as the record's
        modified timestamp, or None. It is taken with the preview and again before execute(), and
        the confirmation is refused if it changed in between, so the user never confirms one thing
        and gets another."""
        return None

    def approval(self, **arguments: Any) -> str | None:
        """For a tool that changes data, the ID of an approval the user has already given for this
        call, such as a plan they approved (see plans.py), or None. A call with one runs without a
        confirmation_token, and its change is undone by this ID."""
        return None

    def check_planned(self, **arguments: Any) -> None:
        """For a step of a plan whose arguments use earlier steps' results, raise, saying what is
        wrong, if the call can't work whatever those results are, so the user isn't asked to approve
        a plan that would stop at it. A value that comes from an earlier step is given as None. The
        step's own preview checks it in full when it runs."""

    def planned_removal(self, **arguments: Any) -> tuple[str, str, str] | None:
        """For a call that deletes or cancels a record: its DocType, its name and "Delete" or
        "Cancel", so the steps after it in a plan are checked before approval as they will be once
        it is done: a record it deletes or cancels no longer stops them (see plans.removed_before)."""
        return None

    def permissions_needed(self, **arguments: Any) -> list[tuple[str, str]]:
        """For a tool that changes data, the permissions a call needs, as (DocType, permission type),
        e.g. [("Sales Invoice", "submit")]: a setup plan lists the roles that give them among what
        the user needs before its sections are applied (setup_runs.plan_prerequisites). By default,
        permission_type on the DocType the call names, if it names one."""
        doctype = arguments.get("doctype")
        return [(doctype, self.permission_type)] if isinstance(doctype, str) and doctype else []

    def undo_removal(self, **undo: Any) -> tuple[str, str, str] | None:
        """For a tool whose undo deletes or cancels a record, as planned_removal() says it of the undo
        (see undo_change)."""
        return None

    def asks_again_in_plan(self, **arguments: Any) -> bool:
        """Whether this call, as a step of a plan the user approved, still asks them to confirm it
        when the step is reached. Creates and updates (kind write) run on the plan's approval; what
        can't be taken back, or deletes or removes something, asks again."""
        return self.kind != "write"

    def undo_preview(self, **undo: Any) -> dict:
        """For a tool whose execute() records how to undo its change (undo.remember_undo), the
        preview of undoing it, from what it recorded. Like preview(), it runs read-only and should
        check what undo() needs: raise, saying why, if the record has changed since or the user may
        not, so the user is never asked to confirm an undo that would be refused."""
        raise NotImplementedError

    def undo(self, **undo: Any) -> dict:
        """Revert one of the tool's changes, from what execute() recorded, once the user has
        confirmed undo_preview(). It runs as the user, in a transaction of its own."""
        raise NotImplementedError

    def undo_version(self, **undo: Any) -> str | None:
        """What version() is to preview(), for undo_preview()."""
        return None

    @property
    def writes(self) -> bool:
        return self.kind != READ

    def describe(self) -> tuple[str, dict[str, Any]]:
        """The tool's description and input schema."""
        description = parse_docstring(self.__class__.__doc__ or "")[0]
        if self.input_schema is not None:
            return description, deepcopy(self.input_schema)
        return description, describe_function(self.execute)[1]

    def get_annotations(self) -> dict[str, Any]:
        return {"title": self.title or frappe.unscrub(self.name), **KINDS[self.kind], **(self.annotations or {})}


def register(cls: type[MCPTool]) -> type[MCPTool]:
    """Mark an MCPTool subclass as a tool of the module that defines it.

    The registry takes the marked classes of each module listed in the rtcamp_mcp_tools hook, so
    helper classes in the same module are never served. Registering a class again, as a module
    reload does, replaces it.
    """
    if not (inspect.isclass(cls) and issubclass(cls, MCPTool)):
        raise TypeError(f"@register is for MCPTool subclasses, not {cls!r}.")
    _registered.setdefault(cls.__module__, {})[cls.__qualname__] = cls
    return cls


def registered_in(module: str) -> list[type[MCPTool]]:
    """The classes marked with @register in `module`, in the order they are defined."""
    return list(_registered.get(module, {}).values())


def check_tool(tool: MCPTool) -> None:
    """Raise TypeError if `tool` can't be served: the registry then leaves it out."""
    if not TOOL_NAME.match(tool.name or ""):
        raise TypeError(f"{tool.__class__.__qualname__}: name must be lower_snake_case, not {tool.name!r}.")
    if tool.kind not in KINDS:
        raise TypeError(f"{tool.name}: kind must be one of {', '.join(KINDS)}, not {tool.kind!r}.")
    if type(tool).execute is MCPTool.execute:
        raise TypeError(f"{tool.name}: a tool must implement execute().")
    if not tool.describe()[0]:
        raise TypeError(f"{tool.name}: a tool needs a docstring, which tells the AI what it does.")


def function_tool(fn: Any, kind: str) -> MCPTool:
    """An MCPTool that runs the plain function `fn`, for apps that list functions in their hooks.

    The function's name is the tool's name, and its docstring and type hints describe the tool,
    as for execute(). One that changes data gets the default preview, which shows its arguments.
    """
    if not inspect.isfunction(fn):
        raise TypeError(f"{fn!r} is not a function, an MCPTool subclass or a module of them.")
    attributes = {"__doc__": fn.__doc__, "__module__": fn.__module__, "name": fn.__name__, "kind": kind}
    cls = type(f"FunctionTool[{fn.__name__}]", (MCPTool,), {**attributes, "execute": staticmethod(fn)})
    return cls()
