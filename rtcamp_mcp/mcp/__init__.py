"""
rtCamp read-only MCP server.

Endpoint: /api/method/rtcamp_mcp.mcp.handle_mcp

Clients authenticate like any Frappe API client (OAuth bearer token, API key/secret, or a
session). Only users with the MCP User role may connect, and each tool returns only what that
user is permitted to read. Prefilling forms also needs the MCP Prefill User role.
"""

import frappe
import frappe_mcp

from rtcamp_mcp.mcp.access import check_mcp_access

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

mcp = frappe_mcp.MCP("rtcamp-mcp", instructions=INSTRUCTIONS)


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


# Guests are let through to check_mcp_access, which answers them with HTTP 401: the status on
# which MCP clients start OAuth sign-in. Frappe's own check would answer 403 instead.
@mcp.register(allow_guest=True)
def handle_mcp():
    check_mcp_access()
    load_app_hooks()
    load_tools()
