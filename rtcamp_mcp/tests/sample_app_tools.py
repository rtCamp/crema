"""Stands in for another app's MCP tools, which that app would list in its hooks.py: plain functions,
e.g. rtcamp_mcp_tools = ["rtcamp_mcp.tests.sample_app_tools.open_todos", ...] for tools that only
read and rtcamp_mcp_write_tools for tools that change data, and MCPTool classes, listed by module or
by class. See test_mcp.py and test_registry.py.
"""

from typing import ClassVar

import frappe
from frappe import _

from rtcamp_mcp.mcp.preview import make_preview
from rtcamp_mcp.mcp.tool import MCPTool, register

NOT_A_TOOL = "only functions can be tools"


def open_todos(limit: int = 5) -> dict:
    """ToDos the user may see that are still open.

    Args:
        limit: Most ToDos to return.
    """
    return {"todos": frappe.get_list("ToDo", filters={"status": "Open"}, pluck="name", limit=limit)}


def add_todo(description: str) -> dict:
    """Add a ToDo.

    Skips permission checks, which a real tool must not do, so that the tests don't depend on who
    may create ToDos on the site.
    """
    todo = frappe.get_doc({"doctype": "ToDo", "description": description})
    return {"name": todo.insert(ignore_permissions=True).name}


class AddTodo(MCPTool):
    """Add a ToDo.

    The same as add_todo, as a class, which can describe the change in its own preview.
    """

    name = "add_todo"
    kind = "write"

    def execute(self, description: str) -> dict:
        """
        Args:
            description: What is to be done.
        """
        return add_todo(description)

    def preview(self, description: str) -> dict:
        return make_preview("Add a ToDo", details=[("Description", description)])


class AddTodoThenFail(AddTodo):
    """Add a ToDo, then fail."""

    name = "add_todo_then_fail"

    def execute(self, description: str) -> dict:
        add_todo(description)
        frappe.throw(_("Something went wrong after the ToDo was added"))


def get_document(doctype: str, name: str) -> dict:
    """Has the name of one of rtcamp_mcp's own tools, so it must not replace it."""
    return {"doctype": doctype, "name": name}


def undocumented() -> dict:
    return {}


# Tools as MCPTool classes. Listing this module in rtcamp_mcp_tools serves the classes marked with
# @register; listing a class's own path serves that class, marked or not.


@register
class ClosedTodos(MCPTool):
    """ToDos the user may see that are closed."""

    name = "closed_todos"

    def execute(self, limit: int = 5) -> dict:
        """
        Args:
            limit: Most ToDos to return.
        """
        return {"todos": frappe.get_list("ToDo", filters={"status": "Closed"}, pluck="name", limit=limit)}


@register
class CloseTodo(MCPTool):
    """Close a ToDo."""

    name = "close_todo"
    kind = "write"

    def execute(self, todo: str) -> dict:
        """
        Args:
            todo: The ToDo's ID.
        """
        doc = frappe.get_doc("ToDo", todo)
        doc.status = "Closed"
        # Skips permission checks, as add_todo does, so the tests don't depend on the site's ToDo rules.
        doc.save(ignore_permissions=True)
        return {"todo": todo, "status": doc.status}

    def preview(self, todo: str) -> dict:
        return make_preview("Close a ToDo", details=[("ToDo", todo)])


@register
class CountTodos(MCPTool):
    """Count the ToDos the user may see with a status."""

    name = "count_todos"
    input_schema: ClassVar[dict] = {
        "type": "object",
        "properties": {"status": {"type": "string", "enum": ["Open", "Closed", "Cancelled"]}},
        "required": ["status"],
    }

    def execute(self, **arguments) -> dict:
        return {"count": len(frappe.get_list("ToDo", filters={"status": arguments["status"]}, pluck="name"))}


@register
class AdminOnly(MCPTool):
    """Has a kind the server doesn't serve, so it is left out."""

    name = "admin_only"
    kind = "admin"

    def execute(self) -> dict:
        return {}


class NotRegistered(MCPTool):
    """Served only when a hook lists this class itself."""

    name = "not_registered"

    def execute(self) -> dict:
        return {}


# The planner's tools, served only to users who may use the planner. Unmarked, so listing this
# module doesn't serve them: a test lists their own paths.


class PlannedTodos(MCPTool):
    """ToDos the user may see, as one of the planner's tools."""

    name = "planned_todos"
    planner = True

    def execute(self) -> dict:
        return {"todos": frappe.get_list("ToDo", pluck="name", limit=5)}


class PlanTodo(AddTodo):
    """Add a ToDo, as one of the planner's tools."""

    name = "plan_todo"
    planner = True
