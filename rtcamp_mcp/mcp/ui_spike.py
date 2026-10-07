"""
Throwaway test of MCP Apps (step 1 of the AI guide plan).

One tool whose result MCP Apps clients (Claude, ChatGPT, VS Code) show in an interactive page:
sample steps next to a preview of a DocType's form, and an "Open in ERP" button. It proves the
page loads, receives the tool's data and can open links, before the real guide is built.
Loaded only in developer mode (see load_tools); delete this file and ui/spike.html after the test.
"""

from pathlib import Path

import frappe
from frappe import _
from frappe.model import no_value_fields
from frappe.utils import get_url

from rtcamp_mcp.mcp import mcp
from rtcamp_mcp.mcp.access import read_only_tool
from rtcamp_mcp.mcp.query import get_meta_for_mcp, get_readable_fieldnames

SPIKE_URI = "ui://rtcamp-mcp/spike"
APP_MIME_TYPE = "text/html;profile=mcp-app"
MAX_PREVIEW_FIELDS = 8


@mcp.resource(SPIKE_URI, title="MCP Apps test", mime_type=APP_MIME_TYPE, meta={"ui": {"prefersBorder": True}})
def ui_spike_view() -> str:
    """Test page: steps next to a form preview."""
    return (Path(__file__).parent / "ui" / "spike.html").read_text()


@read_only_tool(mcp, title="MCP Apps test", meta={"ui": {"resourceUri": SPIKE_URI}})
def ui_spike(doctype: str = "ToDo") -> dict:
    """Test tool for interactive pages: shows sample steps next to a preview of a DocType's form.

    Args:
        doctype: The DocType whose form to preview, e.g. "ToDo" or "Leave Application".
    """
    meta = get_meta_for_mcp(doctype)
    if not (frappe.has_permission(doctype, "read") and frappe.has_permission(doctype, "create")):
        # Only say so: no steps or preview, and no hint of who could do it instead.
        return {
            "allowed": False,
            "title": _("Not allowed"),
            "message": _("You are not allowed to create {0}.").format(_(doctype)),
            "user": frappe.session.user,
        }

    readable = set(get_readable_fieldnames(meta))
    fields = [
        {"fieldname": df.fieldname, "label": _(df.label), "fieldtype": df.fieldtype, "reqd": bool(df.reqd)}
        for df in meta.fields
        if df.fieldname in readable and df.fieldtype not in no_value_fields and not df.hidden
    ][:MAX_PREVIEW_FIELDS]

    # Required fields first, as a guide would ask for them.
    to_fill = sorted(fields, key=lambda f: not f["reqd"])[:2]
    steps = [
        {"text": _("Open a new {0}.").format(_(doctype))},
        *({"text": _("Fill in {0}.").format(f["label"]), "fieldname": f["fieldname"]} for f in to_fill),
        {"text": _("Click Save.")},
    ]

    # Desk routes use the DocType name in lower case with hyphens, e.g. /app/leave-application.
    route = f"/app/{doctype.lower().replace(' ', '-')}/new"
    return {
        "allowed": True,
        "title": _("New {0}").format(_(doctype)),
        "doctype": doctype,
        "user": frappe.session.user,
        "steps": steps,
        "fields": fields,
        "open_url": get_url(route),
    }
