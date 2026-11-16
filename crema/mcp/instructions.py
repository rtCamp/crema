"""
What the MCP server tells clients when they connect, in initialize's instructions. Clients such as
Claude add them to the model's context.

The text comes from the enabled Server Instructions skills (see skills.py). This app ships its own
in crema/mcp_skills/erp-tools.md, and admins can edit it or add more in Desk. Two lists are
written here, since they depend on what each user gets: the guides (Resource skills), which the AI
reads with get_skill, and the tools that change data. Users with the planner's tools have two kinds
of plan, so they are also told which a request takes.
"""

GUIDES_TEXT = "Guides: before you act on a request one of these covers, read it with get_skill."

WRITE_TOOLS_TEXT = (
    "Tools that change data: {tools}. Before calling one, look up what you can (record IDs, the user's "
    "defaults), ask the user in one message for any other required value they haven't given, and never "
    "make up a value. Called without confirmation_token, it changes nothing and returns a preview: show the "
    "user the preview and wait for a clear yes. Only then call it again with the same arguments and the "
    "confirmation_token, and never confirm for them. If they want something changed, call it again without "
    "the token, with the new values: the new preview replaces the old one. Where the preview is shown as a "
    "card, the user may confirm or cancel it there instead: you are then told what they chose, and must not "
    "use that token again. If it lists problems with values, fix them or ask the user, then call it again. "
    "A change's result may have a change_id: if the user asks to undo that change, call undo_change with it."
)
# Added when the user has the plan tools.
PLAN_TEXT = (
    "When a request takes two or more changes, propose them all as one plan with start_plan, which is "
    "previewed and confirmed like any change. Once the user approves it, call run_plan once with its plan_id, "
    "unless they approved it in the approval card, which runs it: the steps run in order without asking again, "
    "but for one that submits, cancels or deletes, or takes a workflow action, which run_plan previews for the "
    "user to confirm."
)
PLAN_TOOL = "start_plan"
# Added when the user has the planner's tools too: which kind of plan a request takes.
SETUP_PLAN_TEXT = (
    "There are two kinds of plan. A setup plan (save_setup_plan) sets up or customises the site from a "
    "client's requirements: it is saved, reviewed, and applied one section at a time. A plan (start_plan) "
    "makes changes the user asks for now, which run together once they approve. A client's requirements, a "
    "requirement document, an implementation, or a setup plan the user asks for always take a setup plan, "
    "never start_plan. When it isn't clear which the user wants, ask them."
)
SETUP_PLAN_TOOL = "save_setup_plan"


def instructions_for(skill_texts: list[str], write_tools: list[str], guides: list[tuple[str, str]] = ()) -> str | None:
    """The server instructions: the skills' texts in order, the guides by slug with when to use
    each, then the tools that change data, if there are any, and how to use them: ask the user
    first.

    Only a guide's slug and description go in the instructions, which every conversation carries,
    and not its parts, which get_skill offers with it; the AI reads the rest when it needs it. MCP
    clients show the model each tool's name, description and arguments, but not whether it changes
    data (its annotations), so the instructions say which do.
    """
    parts = [text.strip() for text in skill_texts if text and text.strip()]
    if guides:
        parts.append("\n".join([GUIDES_TEXT, *(f"- {slug}: {description}" for slug, description in guides)]))
    if write_tools:
        parts.append(WRITE_TOOLS_TEXT.format(tools=", ".join(write_tools)))
    if PLAN_TOOL in write_tools:
        parts.append(PLAN_TEXT)
    if SETUP_PLAN_TOOL in write_tools:
        parts.append(SETUP_PLAN_TEXT)
    return "\n\n".join(parts) + "\n" if parts else None
