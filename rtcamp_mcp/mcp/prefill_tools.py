"""
prefill_form: prepare a new document, or changes to an existing one, as a link that opens its form
filled in.
prefill_status: whether the user has saved that form yet, and as which record.

The tool checks the values and keeps them as a draft in the cache. It writes nothing to the
database: the user opens the link, reviews the form and saves it. See rtcamp_mcp/mcp/prefill.py.
"""

from rtcamp_mcp.mcp.prefill import prefill_link_status, prepare_draft
from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class PrefillForm(MCPTool):
    """Prepare a new record, or changes to an existing one, as a link that opens its form already filled in, for the user to review and save.

    Use this when the user asks to create, add, apply for, raise or set up something (a leave
    application, an expense claim, a task, a custom field, and so on), or to change an existing
    record. It saves nothing: the user opens the link, checks the form and clicks Save, so never
    say the record was created or changed.

    To change a record, pass its name and only the values to change, after reading it with
    get_document (its can_change says whether the user may). null empties a field. A child table
    takes a list of row changes: {"name": <row ID from get_document>, ...fields} changes that row,
    {"name": <row ID>, "remove": true} removes it, and a row without a name is added; rows not
    listed stay as they are. Values the record already has come back as unchanged. A submitted
    record only takes the changes its form allows after submitting.

    Ask before you call it. describe_doctype's ask_user_for lists the fields only the user can fill
    in; ask for the ones they haven't given, and the required fields of any rows you add, in one
    short message, offering the options listed, and don't make up values. If the result has
    ask_user_for instead of a link, required fields are still empty: ask the user for them and call
    again.

    When the request takes several records, prepare one at a time, each before the records that
    link to it: ask only what this one needs, and go on to the next once the user has saved it.

    The values are checked against the DocType and the user's permissions first. If the result
    says the user is not allowed, tell them only that. If it lists problems, fix the values (or ask
    the user) and call it again. Fields the form fills in itself, such as names fetched from a
    linked record, are refused: leave them out.

    Give the user the link and ask them to tell you when they have saved it. Then call
    prefill_status with the link to see which record it became.
    """

    name = "prefill_form"
    title = "Prefill a form"

    def execute(self, doctype: str, values: dict, fill_rest_on_form: bool = False, name: str = "") -> dict:
        """
        Args:
            doctype: DocType of the record, e.g. "Leave Application".
            values: Field values by fieldname, as listed by describe_doctype. Link fields take the linked record's ID or its exact title, such as an employee's full name. Dates are YYYY-MM-DD, times HH:MM:SS, checkboxes 0 or 1. A child table takes a list of rows, each an object of the child table's fieldnames.
            fill_rest_on_form: Set to true only when the user has said they will fill in the remaining required fields on the form themselves; the link is then made with them empty. Only for a new record.
            name: The ID of an existing record to change. Leave it out for a new record. A Single DocType (a settings page) is always changed, so it needs no name.
        """
        return prepare_draft(doctype, values, fill_rest_on_form, name or None)


@register
class PrefillStatus(MCPTool):
    """Whether the user has saved the form a prefill_form link opened, and as which record.

    Call it when the user says they saved the form, or comes back to the request, rather than
    assuming either way. If it was saved, give the record's name and form_url. A submittable record
    in state Draft still has to be submitted: the user does that on its form. If the request takes
    another record next, go straight on to it, with this record's name where it links to this one.
    """

    name = "prefill_status"
    title = "Check a prefilled form"

    def execute(self, link: str) -> dict:
        """
        Args:
            link: The link prefill_form returned (or just the token at its end).
        """
        return prefill_link_status(link)
