"""Stands in for another app's MCP tools, which that app would list in its hooks.py:
rtcamp_mcp_tools = ["rtcamp_mcp.tests.sample_app_tools.open_todos", ...]. See test_mcp.py.
"""

import frappe

NOT_A_TOOL = "only functions can be tools"


def open_todos(limit: int = 5) -> dict:
    """ToDos the user may see that are still open.

    Args:
        limit: Most ToDos to return.
    """
    return {"todos": frappe.get_list("ToDo", filters={"status": "Open"}, pluck="name", limit=limit)}


def add_todo(description: str) -> dict:
    """Add a ToDo, skipping permission checks, which the read-only transaction refuses all the same."""
    todo = frappe.get_doc({"doctype": "ToDo", "description": description})
    return {"name": todo.insert(ignore_permissions=True).name}


def get_document(doctype: str, name: str) -> dict:
    """Has the name of one of rtcamp_mcp's own tools, so it must not replace it."""
    return {"doctype": doctype, "name": name}


def undocumented() -> dict:
    return {}
