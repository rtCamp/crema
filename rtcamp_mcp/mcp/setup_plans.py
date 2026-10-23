"""
The planner: setup plans the AI makes from a client's requirements, which a consultant applies to a
site one section at a time (see the Crema Setup Plan and Crema Setup Step DocTypes).

A plan lists the client's requirements, each with the quote and page it comes from, its sections,
and the steps that meet the requirements. The AI chooses the sections, by type of change or by area
of the business, and their order. A step makes changes to records of one DocType in one section,
such as four Custom Fields of Sales Invoice, each change a call of a tool that changes data
(change_tools): create_document and update_document mostly, but also submit_document for opening
entries, import_documents for records from a file the user shares, and so on. A step may also be
one the consultant does by hand (Manual) or a developer builds (Needs development), which the
planner shows but never runs.

Sections are applied in the plan's order, the steps of a section by position, and a step's changes
in order, so each change finds what the ones before it made. A change may use what an earlier step
made: "{{S-07.name}}" in its arguments stands for the name of the record step S-07 makes, and
"{{S-07.2.name}}" for that of its second change, when it has several, which a later change of S-07
may use too.
"""

import json
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _

from rtcamp_mcp.utils.contants import SETUP_PLAN_DOCTYPE, SETUP_REQUIREMENT_DOCTYPE, SETUP_SECTION_DOCTYPE

if TYPE_CHECKING:
    from rtcamp_mcp.mcp.tool import MCPTool

# What a step is: changes the planner makes, or work it only describes.
CHANGE, MANUAL, NEEDS_DEVELOPMENT = "Change", "Manual", "Needs development"
# The tool that undoes one change, which no change calls: a plan's are undone by revert_setup_step.
UNDO_TOOL = "undo_change"
# Where a step or a change stands. A step whose changes are only partly applied is Partly applied.
PROPOSED, APPLIED, PARTLY_APPLIED, FAILED, REVERTED, SKIPPED = (
    "Proposed",
    "Applied",
    "Partly applied",
    "Failed",
    "Reverted",
    "Skipped",
)
# What a change would do to the site, as it stood when the plan was saved.
SITE_NEW, SITE_CHANGE, SITE_EXISTS = "New", "Change", "Exists"
# Values a new record of these DocTypes gets unless the change gives its own: what the consultant
# approves is meant to work once applied, and Frappe creates a Client Script disabled.
CREATE_DEFAULTS = {"Client Script": {"enabled": 1}}

# A step's ID within its plan, e.g. "S-07".
STEP_ID = re.compile(r"^S-\d+$")
# "{{S-07.name}}", or "{{S-07.2.name}}" for the second change of step S-07: a value of the record an
# earlier step makes.
REFERENCE = re.compile(r"\{\{\s*(S-\d+)(?:\.(\d+))?\.(\w+)\s*\}\}")


def references(value: Any) -> set[tuple[str, int | None]]:
    """The earlier steps' records a change's arguments use, as (step ID, change number or None)."""
    if isinstance(value, str):
        return {(step_id, int(number) if number else None) for step_id, number, _key in REFERENCE.findall(value)}
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return set().union(*(references(item) for item in value))
    return set()


def map_strings(value: Any, fn: Callable[[str], Any]) -> Any:
    """`value`, a change's arguments, with each text in it replaced by what `fn` returns for it."""
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, dict):
        return {key: map_strings(item, fn) for key, item in value.items()}
    if isinstance(value, list):
        return [map_strings(item, fn) for item in value]
    return value


def change_tools() -> dict[str, "MCPTool"]:
    """The tools a change may call, by name: those that change data, as a step of a plans.py plan
    may call, and the planner's own, such as import_documents."""
    # Imported here: plans.py needs the whole MCP server, which saving a step in Desk doesn't.
    from rtcamp_mcp.mcp.plans import step_tools

    return {name: tool for name, tool in step_tools(planner=True).items() if name != UNDO_TOOL}


def change_action(tool: str, doctype: str | None) -> str:
    """What a change does, as the user reads it, e.g. "Create Custom Field", or by its tool's title,
    e.g. "Submit Document · Stock Entry"."""
    if tool in ("create_document", "update_document"):
        action = _("Create {0}") if tool == "create_document" else _("Update {0}")
        return action.format(_(doctype))
    found = change_tools().get(tool)
    title = _(found.title or frappe.unscrub(tool)) if found else tool
    return f"{title} · {_(doctype)}" if doctype else title


def with_create_defaults(tool: str, doctype: str | None, arguments: dict) -> dict:
    """A change's arguments with the values a new record of its DocType gets unless the change gives
    its own (CREATE_DEFAULTS)."""
    if tool == "create_document" and isinstance(arguments.get("values"), dict):
        for fieldname, default in CREATE_DEFAULTS.get(doctype, {}).items():
            arguments["values"].setdefault(fieldname, default)
    return arguments


def plan_sections(plan: str) -> list[str]:
    """The plan's sections, in the order they are applied."""
    return frappe.get_all(
        SETUP_SECTION_DOCTYPE,
        {"parenttype": SETUP_PLAN_DOCTYPE, "parent": plan},
        pluck="section",
        order_by="idx",
    )


def plan_requirement_ids(plan: str) -> set[str]:
    """The IDs of the requirements the plan lists."""
    return set(
        frappe.get_all(
            SETUP_REQUIREMENT_DOCTYPE, {"parenttype": SETUP_PLAN_DOCTYPE, "parent": plan}, pluck="requirement_id"
        )
    )


def run_order(sections: list[str], section: str, position: int) -> tuple[int, int]:
    """Where a step comes in the order a plan's steps are applied: by its section's place among the
    plan's `sections`, then by position."""
    return sections.index(section), position


def change_arguments(row: Any, step_id: str) -> dict:
    """A change's arguments, from the JSON its row keeps, or raise."""
    try:
        arguments = json.loads(row.arguments or "")
    except ValueError:
        arguments = None
    if not isinstance(arguments, dict):
        frappe.throw(_("Change {0} of step {1}: its arguments must be a JSON object.").format(row.idx, step_id))
    return arguments


def same_arguments(one: str | None, other: str | None) -> bool:
    """Whether two changes' arguments, as their rows keep them, are the same, however laid out."""
    try:
        return json.loads(one or "null") == json.loads(other or "null")
    except ValueError:
        return one == other


def listed_ids(text: str | None) -> list[str]:
    """The IDs in a list of them separated by commas, e.g. "R-03, R-04"."""
    return [item.strip() for item in (text or "").split(",") if item.strip()]
