"""
The Crema Action Log: one row per tool call, whatever came of it (see as_server_tool in access.py),
but for the successful calls of a tool that turns off MCPTool.log_success, which the approval card
calls over and over to show a plan's progress.

A row records who called which tool, from which client, on which record, and what came of it:
Success; Preview, when a tool that changes data returned a preview to be confirmed instead (see
confirm.py); Denied, with the gate that refused the call; or Error, with its message. It also
records how long the call took, how big the answer was, the arguments, with secrets masked and long
text cut, and for the tools that change data, the ID of the confirmation, which the preview and the
confirmed call share. A change that can be undone also keeps what undoing it needs (see undo.py),
and once it is undone, the Confirmation ID of the undo. A step of a plan is logged as a call of the
tool it ran, with the plan's ID and the step's number (see plans.py).

The row is written once the call's own transaction has been committed or rolled back, so calls
that fail or are refused are logged as well, and the request commits it. A row that can't be
written goes to the Error Log instead: logging never changes what a call returns.
"""

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import frappe
from frappe.model import table_fields
from frappe.model.meta import Meta
from frappe.utils import strip_html

from crema.mcp.tool import MCPTool
from crema.utils.contants import ACTION_LOG_DOCTYPE, API_KEY_HEADER

SUCCESS, PREVIEW, DENIED, ERROR = "Success", "Preview", "Denied", "Error"
# The gates a call passes, in order. A call refused at one is logged as Denied, with its name. Only
# the planner's tools pass the Planner gate (see access.may_use_planner). The Tool gate refuses a tool
# an admin has switched off in Crema Settings (see access.check_tool_enabled).
MCP_ACCESS, TOOL, WRITE_ACCESS, PLANNER, CONFIRMATION, FRAPPE_PERMISSION = (
    "MCP access",
    "Tool",
    "Write access",
    "Planner",
    "Confirmation",
    "Frappe permission",
)

# Arguments named like this hold secrets, so their values are masked.
SECRET_NAME = re.compile(r"password|passwd|secret|token|api_?key|authori[sz]ation", re.IGNORECASE)
MASK = "********"
# Characters kept of a long text argument, of all the arguments as JSON, and of an error message.
MAX_TEXT = 500
MAX_ARGUMENTS = 10_000
MAX_MESSAGE = 1000
# What a Data or Link field holds.
MAX_DATA = 140


@dataclass
class Call:
    """One tool call, as it goes along: what the action log records of it."""

    tool: MCPTool
    arguments: dict
    started: float = field(default_factory=time.monotonic)
    # The gate the call has reached: a refusal there is logged as Denied, with this gate. None
    # while the arguments are checked, since arguments that don't fit are an error, not a refusal.
    gate: str | None = MCP_ACCESS
    response_bytes: int = 0
    # What the call raised, if anything.
    error: BaseException | None = None
    # Whether it returned a preview to be confirmed, instead of running.
    previewed: bool = False
    # The ID of the confirmation it was given or used (see confirm.confirmation_id).
    confirmation: str | None = None
    # What undoing the change needs, as the tool recorded it (see undo.remember_undo).
    undo: dict | None = None
    # The record the call was about, when its arguments don't name it, as with undo_change.
    record: tuple[str | None, str | None] | None = None
    # The plan the call approved, or whose step it ran, and the step's number (see plans.py).
    plan: str | None = None
    plan_step: int | None = None

    def run_as(self, tool: MCPTool, arguments: dict, plan: str, step: int) -> None:
        """Log the call as the step of a plan it runs: as a call of the step's own tool, with its
        arguments, so its row is the change's, as a call of the tool itself would be."""
        self.tool, self.arguments, self.plan, self.plan_step = tool, arguments, plan, step

    @property
    def result(self) -> str:
        if self.error is None:
            return PREVIEW if self.previewed else SUCCESS
        if self.gate and isinstance(self.error, frappe.PermissionError | frappe.AuthenticationError):
            return DENIED
        return ERROR


def current_call() -> Call | None:
    """The tool call being run, while it runs (see access.as_server_tool)."""
    return frappe.flags.get("mcp_call")


def log_call(call: Call) -> None:
    """Write the call's row."""
    try:
        ref_doctype, ref_name = call.record or call_record(call.arguments)
        client, client_id = call_client()
        row = frappe.get_doc(
            {
                "doctype": ACTION_LOG_DOCTYPE,
                "tool": call.tool.name[:MAX_DATA],
                "kind": call.tool.kind,
                "user": frappe.session.user,
                "client": client,
                "client_id": client_id,
                "result": call.result,
                "gate": call.gate if call.result == DENIED else None,
                "confirmation": call.confirmation,
                "ref_doctype": ref_doctype,
                "ref_name": ref_name,
                "duration_ms": round((time.monotonic() - call.started) * 1000),
                "response_bytes": call.response_bytes,
                "message": strip_html(str(call.error))[:MAX_MESSAGE] if call.error else None,
                "arguments": arguments_json(call.arguments),
                "undo": frappe.as_json(call.undo, indent=None) if call.undo and call.result == SUCCESS else None,
                "plan": call.plan,
                "plan_step": call.plan_step,
            }
        )
        # Every caller's calls are logged, though only System Managers may read the log and no one
        # may add rows to it. Links aren't checked: a call may name a record that doesn't exist.
        row.insert(ignore_permissions=True, ignore_links=True)
    except Exception:
        frappe.log_error(f"MCP call to {call.tool.name} was not logged")


def call_record(arguments: dict) -> tuple[str | None, str | None]:
    """The record a call was about, from the arguments the tools share: a `report`, or a `doctype`
    and maybe the `name` of one of its records."""
    if isinstance(report := arguments.get("report"), str):
        return "Report", report[:MAX_DATA]
    doctype, name = arguments.get("doctype"), arguments.get("name")
    if not isinstance(doctype, str):
        return None, None
    return doctype[:MAX_DATA], name[:MAX_DATA] if isinstance(name, str) else None


def call_client() -> tuple[str | None, str | None]:
    """Which client made the call: its OAuth app's name and client ID, or how it signed in."""
    if not getattr(frappe.local, "request", None):
        return None, None
    scheme, _, credentials = (frappe.get_request_header("Authorization") or "").partition(" ")
    if scheme.lower() == "bearer":
        # A bearer token's record is named by the token itself.
        client_id = frappe.db.get_value("OAuth Bearer Token", credentials.strip(), "client")
        app_name = client_id and frappe.get_cached_value("OAuth Client", client_id, "app_name")
        return (app_name or client_id or "OAuth")[:MAX_DATA], client_id
    if scheme.lower() in ("token", "basic") or frappe.get_request_header(API_KEY_HEADER):
        return "API key", None
    return "Session", None


def arguments_json(arguments: dict) -> str:
    """The arguments as JSON, with secrets masked and long text cut."""
    text = json.dumps(redacted(without_passwords(arguments)), indent=1, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_ARGUMENTS else text[:MAX_ARGUMENTS] + "…"


def without_passwords(arguments: dict) -> dict:
    """`arguments` with the values given for the record's Password fields masked, child rows
    included, whatever the fields are called. The tools refuse to set them, but the AI may still try."""
    doctype, values = arguments.get("doctype"), arguments.get("values")
    if not (isinstance(doctype, str) and isinstance(values, dict) and frappe.db.exists("DocType", doctype)):
        return arguments
    return {**arguments, "values": _without_passwords(frappe.get_meta(doctype), values)}


def _without_passwords(meta: Meta, values: dict) -> dict:
    masked = {}
    for fieldname, value in values.items():
        df = meta.get_field(fieldname) if isinstance(fieldname, str) else None
        if df and df.fieldtype == "Password":
            value = MASK
        elif df and df.fieldtype in table_fields and isinstance(value, list):
            child = frappe.get_meta(df.options)
            value = [_without_passwords(child, row) if isinstance(row, dict) else row for row in value]
        masked[fieldname] = value
    return masked


def redacted(value: Any, name: str = "") -> Any:
    """`value` with the values of names that look like secrets masked, and long text cut."""
    if name and SECRET_NAME.search(name):
        return MASK
    if isinstance(value, dict):
        return {key: redacted(item, str(key)) for key, item in value.items()}
    if isinstance(value, list):
        return [redacted(item) for item in value]
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…"
    return value
