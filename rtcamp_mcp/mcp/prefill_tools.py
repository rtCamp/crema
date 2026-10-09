"""
prefill_form: prepare a new document as a link that opens its form filled in.

The tool checks the values and keeps them as a draft in the cache. It writes nothing to the
database: the user opens the link, reviews the form and saves it. See rtcamp_mcp/mcp/prefill.py.
"""

from rtcamp_mcp.mcp import mcp
from rtcamp_mcp.mcp.access import read_only_tool
from rtcamp_mcp.mcp.prefill import prepare_draft


@read_only_tool(mcp, title="Prefill a new form")
def prefill_form(doctype: str, values: dict, fill_rest_on_form: bool = False) -> dict:
    """Prepare a new record as a link that opens its form already filled in, for the user to review and save.

    Use this when the user asks to create, add, apply for, raise or set up something: a leave
    application, an expense claim, a task, a custom field, and so on. It saves nothing: the user
    opens the link, checks the form and clicks Save, so never say the record was created.

    Ask before you call it. describe_doctype's ask_user_for lists the fields only the user can fill
    in; ask for the ones they haven't given in a single message, offering the options listed, and
    don't make up values. If the result has ask_user_for instead of a link, required fields are
    still empty: ask the user for them and call again.

    The values are checked against the DocType and the user's permissions first. If the result
    says the user is not allowed, tell them only that. If it lists problems, fix the values (or ask
    the user) and call it again. Fields the form fills in itself, such as names fetched from a
    linked record, are refused: leave them out.

    Args:
        doctype: DocType of the new record, e.g. "Leave Application".
        values: Field values by fieldname, as listed by describe_doctype. Link fields take the linked record's ID or its exact title, such as an employee's full name. Dates are YYYY-MM-DD, times HH:MM:SS, checkboxes 0 or 1. A child table takes a list of rows, each an object of the child table's fieldnames.
        fill_rest_on_form: Set to true only when the user has said they will fill in the remaining required fields on the form themselves; the link is then made with them empty.
    """
    return prepare_draft(doctype, values, fill_rest_on_form)
