"""
rtCamp read-only MCP server.

Endpoint: /api/method/rtcamp_mcp.mcp.handle_mcp

Clients authenticate like any Frappe API client (OAuth bearer token, API key/secret, or a
session). Only users with the MCP User role may connect, and each tool returns only what that
user is permitted to read. Prefilling forms also needs the MCP Prefill User role.

Other apps add tools by listing functions in their hooks.py (see get_server).
"""

import inspect

import frappe
import frappe_mcp
from werkzeug.wrappers import Response

from rtcamp_mcp.mcp.access import check_mcp_access, read_only_tool
from rtcamp_mcp.utils.contants import APP_TOOLS_HOOK

SERVER_NAME = "rtcamp-mcp"

# Sent to clients when they connect; clients such as Claude add it to the model's context.
INSTRUCTIONS = """\
These tools read rtCamp's ERP as the signed-in user, with that user's permissions. They cannot \
create, change or delete anything. The only help with creating a record is prefill_form, which \
prepares the form for the user to save; nothing else saves on their behalf.

Reading:
- When the user says "me", "my" or "today", call get_user_defaults first. It gives their \
employee ID, company and today's date: don't guess them.
- Find DocTypes and fields with list_doctypes and describe_doctype, and record IDs with \
search_documents, rather than guessing names.
- For totals and analysis, prefer a saved report (list_reports, run_report) when one fits.
- Quote the numbers tools return, without estimating, and mention any notes a result includes.
- When you point the user to a record, give the form_url get_document returns next to the \
record's data, never a field of the record.
- If a tool says the user may not see something, tell them only that they are not allowed to see \
it.

When the user asks to create, add, apply for, raise or set up a record:
1. Call describe_doctype. If its can_create is false, tell the user only that they are not allowed \
to create it, and stop.
2. Its ask_user_for lists the fields only the user can fill in. Before anything else, ask for \
every one they haven't given, and for anything unclear in what they gave, in a single message. \
Offer the choices: a Select's options, or a few matching records for a link (search_documents). \
Don't ask about other fields, and never make up a value. Wait for the answer.
3. Look up the IDs of linked records (search_documents, list_documents) when you need them, then \
call prefill_form with all the values. If it returns ask_user_for instead of a link, ask for \
those the same way and call it again. Set fill_rest_on_form only if the user says they will fill \
those fields in on the form themselves.
4. Give the user the link and say what it fills in, and which fields in required_still_empty they \
still need to fill in. Never say the record was created or saved: the user reviews the form and \
saves it.
5. When the user says they saved it, or comes back to it, call prefill_status with the link. Give \
the record's name and form_url, and if it is a Draft that needs submitting, tell them to submit it \
on its form.

If prefill_form says the user is not allowed, tell them only that they are not allowed, as its \
message says. Do not suggest workarounds or who else could do it. If it lists problems with values, \
fix them or ask the user, then call it again.

When the user asks to change, submit, cancel or delete an existing record, you cannot do it or \
prepare it: tell them to do it on the record's form (its form_url from get_document), and what to \
change if that helps.
"""

mcp = frappe_mcp.MCP(SERVER_NAME, instructions=INSTRUCTIONS)

# Copies of `mcp` with other apps' tools added, by the hooked paths they were built from.
_app_servers: dict[tuple[str, ...], frappe_mcp.MCP] = {}


def load_app_hooks():
    """Import every installed app's hooks module, as a desk page load does.

    Some apps patch other apps' functions when their hooks module is imported: rtcamp replaces
    hrms's leave-day count, pro-rating and earned-leave allocation. Outside developer mode Frappe
    serves hooks from its cache, so a worker that has only answered API calls may never import
    them, and tools like leave_balance would then run hrms without rtCamp's leave rules.
    Importing an already imported module does nothing, so this is cheap after the first call.
    """
    for app in frappe.get_installed_apps():
        frappe.get_module(f"{app}.hooks")


def load_tools():
    """Import every module that registers tools or prompts on `mcp`."""
    import rtcamp_mcp.mcp.analytics_tools
    import rtcamp_mcp.mcp.context_tools
    import rtcamp_mcp.mcp.prefill_tools
    import rtcamp_mcp.mcp.prompts
    import rtcamp_mcp.mcp.rtcamp_tools
    import rtcamp_mcp.mcp.tools  # noqa: F401


def get_server() -> frappe_mcp.MCP:
    """The MCP server for this site: `mcp`, plus a tool for each function that the site's apps
    list in their `rtcamp_mcp_tools` hook, e.g. `rtcamp_mcp_tools = ["my_app.mcp.open_tasks"]`.

    `mcp` is shared by every site a worker serves, while hooks belong to a site, so the tools are
    not added to `mcp`. Each set of them gets a copy of it instead, built in full on its first
    request and reused after that: a site never lists another site's tools, and requests on the
    worker's other threads never see a server half-built.
    """
    paths = tuple(dict.fromkeys(frappe.get_hooks(APP_TOOLS_HOOK)))
    if not paths:
        return mcp
    if paths not in _app_servers:
        _app_servers[paths] = build_server(paths)
    return _app_servers[paths]


def build_server(paths: tuple[str, ...]) -> frappe_mcp.MCP:
    """A copy of `mcp` with the functions at `paths` added as tools.

    They go through read_only_tool like this app's own tools, so they are just as read-only and
    need the MCP User role. Each is named after its function and described by its docstring, and
    its type hints give its arguments. A path that can't be added, or would replace a tool already
    there, is left out and recorded in the Error Log, so one app's mistake can't break the server.
    """
    server = frappe_mcp.MCP(SERVER_NAME, instructions=INSTRUCTIONS)
    # frappe_mcp has no way to copy a server, so this reads its registries; pyproject.toml pins
    # frappe-mcp to one commit, and test_mcp checks that the copy has every tool and prompt.
    for tool in mcp._tool_registry.values():
        server.add_tool(tool)
    for prompt in mcp._prompt_registry.values():
        server.add_prompt(prompt)

    names = set(mcp._tool_registry)
    for path in paths:
        try:
            fn = frappe.get_attr(path)
            if not inspect.isfunction(fn) or not inspect.getdoc(fn):
                raise TypeError("A tool must be a function with a docstring, which tells the AI what it does.")
            if fn.__name__ in names:
                raise ValueError(f"There is already a tool named {fn.__name__}.")
            read_only_tool(server, title=frappe.unscrub(fn.__name__))(fn)
            names.add(fn.__name__)
        except Exception:
            frappe.log_error(f"MCP tool {path} was not added")
    return server


# Guests are let through to check_mcp_access, which answers them with HTTP 401: the status on
# which MCP clients start OAuth sign-in. Frappe's own check would answer 403 instead.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep
def handle_mcp() -> Response:
    check_mcp_access()
    load_app_hooks()
    load_tools()
    return get_server().handle(frappe.request, Response())
