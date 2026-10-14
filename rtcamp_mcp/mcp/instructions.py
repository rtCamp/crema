"""
What the MCP server tells clients when they connect: how to use its tools.

Clients such as Claude add these instructions to the model's context.
"""

INSTRUCTIONS = """\
These tools work on rtCamp's ERP as the signed-in user, with that user's permissions. They only \
read, apart from any listed at the end as changing data.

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
record still needs, then make it with a tool that changes data, and once it is made, go straight \
on to the next, with the new record's name where the next one links to it. Don't lay out a plan or \
ask about later records up front: keep what the user said about them until you get to them.

If a tool that changes data says the user is not allowed, tell them only that they are not \
allowed, as its message says. Do not suggest workarounds or who else could do it. If it lists \
problems with values, fix them or ask the user, then call it again.

When the user asks to create, change, submit, cancel or delete a record, and no tool that changes \
data does it, you cannot do it: say so, and tell them to do it in the ERP, on the record's form \
(its form_url from get_document) when the record already exists.
"""


def instructions_for(write_tools: list[str]) -> str:
    """The server instructions, naming the tools that change data when there are any, and how to
    use them: ask the user first.

    MCP clients show the model each tool's name, description and arguments, but not whether it
    changes data (its annotations), so the instructions say which do. A write tool that needs more
    from the user once called returns ask_user_for, a list of what to ask them for, without saving
    anything.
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
