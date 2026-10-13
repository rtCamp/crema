"""
rtCamp MCP server.

Endpoint: /api/method/rtcamp_mcp.mcp.handle_mcp

Clients authenticate like any Frappe API client (OAuth bearer token, API key/secret, or a
session). Only users with the MCP User role may connect, and each tool returns only what that
user is permitted to read. Having the AI create or change data, by prefilling forms or with the
tools that change data (this app's own, in write_tools.py, and other apps'), also needs the MCP
Write User role, and then the user's own permissions apply.

Other apps add tools by listing functions in their hooks.py (see get_server).
"""

import inspect

import frappe
import frappe_mcp
from werkzeug.wrappers import Response

from rtcamp_mcp.mcp.access import can_write, check_mcp_access, read_only_tool, write_tool
from rtcamp_mcp.utils.contants import APP_TOOLS_HOOK, APP_WRITE_TOOLS_HOOK

SERVER_NAME = "rtcamp-mcp"

# Sent to clients when they connect; clients such as Claude add it to the model's context.
INSTRUCTIONS = """\
These tools work on rtCamp's ERP as the signed-in user, with that user's permissions. They only \
read, apart from any listed at the end as changing data. prefill_form saves nothing: it prepares a \
form for the user to review and save.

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

A request can take several records, some linking to others. Go through them one at a time, \
each before the records that link to it, as one continuous flow: for each, ask only what that \
record still needs, then prepare it with prefill_form (or make it with a tool that changes data), \
and once it is saved, go straight on to the next, with the saved record's name where the next one \
links to it. Don't lay out a plan or ask about later records up front: keep what the user said \
about them until you get to them.

When the user asks to create, add, apply for, raise or set up a record, and no tool that changes \
data does exactly that:
1. If the user names records it links to, find them with search_documents. If one isn't there, \
say so in a line, and create it first if the user asked for that, or ask whether to. If several \
might be meant, ask which.
2. Call describe_doctype. If its can_create is false, tell the user only that they are not allowed \
to create it, and stop.
3. Its ask_user_for lists the fields only the user can fill in. Ask, in one short message, for the \
ones they haven't given, for the required child_fields of any table rows you will add, and about \
anything unclear in what they gave: a line each, with the choices (a Select's options, or a few \
matching records for a link from search_documents). Don't ask about other fields, and never make \
up a value. Wait for the answer. If nothing is missing, go on without asking.
4. Look up the IDs of linked records (search_documents, list_documents) when you need them, then \
call prefill_form with all the values. If it returns ask_user_for instead of a link, ask for \
those the same way and call it again. Set fill_rest_on_form only if the user says they will fill \
those fields in on the form themselves.
5. Give the user the link and say what it fills in, and which fields in required_still_empty they \
still need to fill in, and ask them to tell you when they have saved it. Never say the record was \
created or saved: the user reviews the form and saves it.
6. When the user says they saved it, or comes back to it, call prefill_status with the link. Give \
the record's name and form_url, and if it is a Draft that needs submitting, tell them to submit it \
on its form. If it isn't saved yet, say so and wait. Then go on to the next record, if there is \
one.

If prefill_form or a tool that changes data says the user is not allowed, tell them only that \
they are not allowed, as its message says. Do not suggest workarounds or who else could do it. If \
it lists problems with values, fix them or ask the user, then call it again.

When the user asks to change an existing record, and no tool that changes data does exactly that:
1. Call get_document for it. If its can_change is false, tell the user only that they are not \
allowed to change it, and stop.
2. Ask, in one message, about anything unclear in what to change. Never make up a value.
3. Call prefill_form with the doctype, the record's name and only the values to change, with \
child table rows by their name. If it lists problems, fix them or ask the user, then call it again.
4. Give the user the link and say what it changes, and ask them to tell you when they have saved \
it. Never say the record was changed or saved: the user reviews the changes and saves them. Use \
prefill_status as for a new record.

When the user asks to submit, cancel or delete a record, and no tool that changes data does it, \
you cannot do it or prepare it: tell them to do it on the record's form (its form_url from \
get_document).
"""

mcp = frappe_mcp.MCP(SERVER_NAME, instructions=INSTRUCTIONS)

# Copies of `mcp` with other apps' tools added, by the hooked paths of the read-only tools and the
# write tools they were built from.
_app_servers: dict[tuple[tuple[str, ...], tuple[str, ...]], frappe_mcp.MCP] = {}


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
    """The MCP server for this site and user: `mcp`, plus a tool for each function that the site's
    apps list in their hooks, `rtcamp_mcp_tools` for tools that only read and
    `rtcamp_mcp_write_tools` for tools that change data, e.g. `["my_app.mcp.open_tasks"]`. Only
    users who may write (can_write) get the tools that change data.

    `mcp` is shared by every site a worker serves, while hooks belong to a site, so the tools are
    not added to `mcp`. Each set of them gets a copy of it instead, built in full on its first
    request and reused after that: a site never lists another site's tools, a user never lists
    tools they may not call, and requests on the worker's other threads never see a server
    half-built.
    """
    read_paths = tuple(dict.fromkeys(frappe.get_hooks(APP_TOOLS_HOOK)))
    write_paths = tuple(dict.fromkeys(frappe.get_hooks(APP_WRITE_TOOLS_HOOK))) if can_write() else ()
    if not read_paths and not write_paths:
        return mcp
    key = (read_paths, write_paths)
    if key not in _app_servers:
        _app_servers[key] = build_server(read_paths, write_paths)
    return _app_servers[key]


def build_server(read_paths: tuple[str, ...], write_paths: tuple[str, ...]) -> frappe_mcp.MCP:
    """A copy of `mcp` with the functions at `read_paths` added as read-only tools, and those at
    `write_paths` as tools that change data.

    They go through read_only_tool and write_tool, so they are handled like this app's own tools:
    a read-only one is just as read-only, and a write tool is run as write_tool describes. Each
    is named after its function and described by its docstring, and its type hints give its
    arguments. A path that can't be added, or would replace a tool already there, is left out and
    recorded in the Error Log, so one app's mistake can't break the server.

    The write tools' docstrings are left as their apps wrote them: the server instructions name
    the tools that change data instead (see instructions_for).
    """
    hooked = []
    names = set(mcp._tool_registry)
    for register, paths in ((read_only_tool, read_paths), (write_tool, write_paths)):
        for path in paths:
            try:
                fn = frappe.get_attr(path)
                if not inspect.isfunction(fn) or not inspect.getdoc(fn):
                    raise TypeError("A tool must be a function with a docstring, which tells the AI what it does.")
                if fn.__name__ in names:
                    raise ValueError(f"There is already a tool named {fn.__name__}.")
                names.add(fn.__name__)
                hooked.append((register, fn))
            except Exception:
                frappe.log_error(f"MCP tool {path} was not added")

    write_tools = [fn.__name__ for register, fn in hooked if register is write_tool]
    server = frappe_mcp.MCP(SERVER_NAME, instructions=instructions_for(write_tools))
    # frappe_mcp has no way to copy a server, so this reads its registries; pyproject.toml pins
    # frappe-mcp to one commit, and test_mcp checks that the copy has every tool and prompt.
    for tool in mcp._tool_registry.values():
        server.add_tool(tool)
    for prompt in mcp._prompt_registry.values():
        server.add_prompt(prompt)
    for register, fn in hooked:
        register(server, title=frappe.unscrub(fn.__name__))(fn)
    return server


def instructions_for(write_tools: list[str]) -> str:
    """The server instructions, naming the tools that change data when there are any, and how to
    use them: ask the user first, as for prefill_form.

    MCP clients show the model each tool's name, description and arguments, but not whether it
    changes data (its annotations), so the instructions say which do. A write tool that needs more
    from the user once called returns ask_user_for, in the shape prefill_form returns it, without
    saving anything.
    """
    if not write_tools:
        return INSTRUCTIONS
    return (
        f"{INSTRUCTIONS}\nTools that change data: {', '.join(write_tools)}. They save as soon as they are "
        "called. Before calling one, look up what you can (record IDs, the user's defaults), ask the user "
        "in one message for every other required argument they haven't given, offering the choices, and "
        "never make up a value. Then tell them exactly what it will change and wait for them to agree. If "
        "it returns ask_user_for instead of saving, ask the user for those the same way and call it again.\n"
    )


# Guests are let through to check_mcp_access, which answers them with HTTP 401: the status on
# which MCP clients start OAuth sign-in. Frappe's own check would answer 403 instead.
@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep
def handle_mcp() -> Response:
    check_mcp_access()
    load_app_hooks()
    load_tools()
    return get_server().handle(frappe.request, Response())
