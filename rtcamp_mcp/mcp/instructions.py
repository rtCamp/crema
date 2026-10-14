"""
What the MCP server tells clients when they connect: how to use its tools.

Clients such as Claude add these instructions to the model's context.
"""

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
