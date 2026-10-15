"""
The MCP Action Log: one row per tool call, whatever came of it (see as_server_tool in access.py).

A row records who called which tool, from which client, on which record, and what came of it:
Success; Denied, with the gate that refused the call; or Error, with its message. It also records
how long the call took, how big the answer was, and the arguments, with secrets masked and long
text cut.

The row is written once the call's own transaction has been committed or rolled back, so calls
that fail or are refused are logged as well, and the request commits it. A row that can't be
written goes to the Error Log instead: logging never changes what a call returns.
"""

import json
import re
import time
from typing import Any

import frappe
from frappe.utils import strip_html

from rtcamp_mcp.mcp.tool import MCPTool
from rtcamp_mcp.utils.contants import ACTION_LOG_DOCTYPE, API_KEY_HEADER

SUCCESS, DENIED, ERROR = "Success", "Denied", "Error"
# The gates a call passes, in order. A call refused at one is logged as Denied, with its name.
MCP_ACCESS, WRITE_ACCESS, FRAPPE_PERMISSION = "MCP access", "Write access", "Frappe permission"

# Arguments named like this hold secrets, so their values are masked.
SECRET_NAME = re.compile(r"password|passwd|secret|token|api_?key|authori[sz]ation", re.IGNORECASE)
MASK = "********"
# Characters kept of a long text argument, of all the arguments as JSON, and of an error message.
MAX_TEXT = 500
MAX_ARGUMENTS = 10_000
MAX_MESSAGE = 1000
# What a Data or Link field holds.
MAX_DATA = 140


def log_call(
    tool: MCPTool,
    arguments: dict,
    started: float,
    response_bytes: int = 0,
    error: BaseException | None = None,
    gate: str | None = None,
) -> None:
    """Write the call's row.

    Args:
        tool: The tool that was called.
        arguments: The arguments it was called with.
        started: When the call started, from time.monotonic().
        response_bytes: The size of the answer, as JSON.
        error: What the call raised, if anything.
        gate: The gate the call had reached: a refusal there is logged as Denied, with this gate.
    """
    try:
        result = call_result(error, gate)
        ref_doctype, ref_name = call_record(arguments)
        client, client_id = call_client()
        row = frappe.get_doc(
            {
                "doctype": ACTION_LOG_DOCTYPE,
                "tool": tool.name[:MAX_DATA],
                "kind": tool.kind,
                "user": frappe.session.user,
                "client": client,
                "client_id": client_id,
                "result": result,
                "gate": gate if result == DENIED else None,
                "ref_doctype": ref_doctype,
                "ref_name": ref_name,
                "duration_ms": round((time.monotonic() - started) * 1000),
                "response_bytes": response_bytes,
                "message": strip_html(str(error))[:MAX_MESSAGE] if error else None,
                "arguments": arguments_json(arguments),
            }
        )
        # Every caller's calls are logged, though only System Managers may read the log and no one
        # may add rows to it. Links aren't checked: a call may name a record that doesn't exist.
        row.insert(ignore_permissions=True, ignore_links=True)
    except Exception:
        frappe.log_error(f"MCP call to {tool.name} was not logged")


def call_result(error: BaseException | None, gate: str | None) -> str:
    if error is None:
        return SUCCESS
    if gate and isinstance(error, frappe.PermissionError | frappe.AuthenticationError):
        return DENIED
    return ERROR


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
    text = json.dumps(redacted(arguments), indent=1, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_ARGUMENTS else text[:MAX_ARGUMENTS] + "…"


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
