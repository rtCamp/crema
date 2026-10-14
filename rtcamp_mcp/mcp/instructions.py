"""
What the MCP server tells clients when they connect: how to use its tools.

Clients such as Claude add these instructions to the model's context.
"""

INSTRUCTIONS = """\
These tools work on rtCamp's ERP as the signed-in user, with that user's permissions. They only \
read, apart from any listed at the end as changing data.

- When the user says "me", "my" or "today", call get_user_defaults first. It gives their employee \
ID, company and today's date: don't guess them.
- Find DocTypes and fields with list_doctypes and describe_doctype, and record IDs with \
search_documents, rather than guessing names.
- For totals and analysis, prefer a saved report (list_reports, run_report) when one fits.
- Quote the numbers tools return, without estimating, and mention any notes a result includes.
- When you point the user to a record, give the form_url get_document returns next to the \
record's data, never a field of the record.
- If a tool says the user may not see or do something, tell them only that they are not allowed, \
without suggesting workarounds or who else could do it.
- If no tool does what the user asks, such as creating, changing, submitting, cancelling or \
deleting a record, say so and point them to the ERP: the record's form_url when it exists.
"""


def instructions_for(write_tools: list[str]) -> str:
    """The server instructions, naming the tools that change data when there are any, and how to
    use them: ask the user first.

    MCP clients show the model each tool's name, description and arguments, but not whether it
    changes data (its annotations), so the instructions say which do.
    """
    if not write_tools:
        return INSTRUCTIONS
    return (
        f"{INSTRUCTIONS}\nTools that change data: {', '.join(write_tools)}. They save as soon as they are "
        "called. Before calling one, look up what you can (record IDs, the user's defaults), ask the user "
        "in one message for any other required value they haven't given, and never make up a value. Then "
        "tell them exactly what it will change and wait for them to agree. If it lists problems with "
        "values, fix them or ask the user, then call it again.\n"
    )
