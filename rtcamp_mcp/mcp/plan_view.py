"""
The plan view: the MCP Apps view in which a consultant reviews a setup plan and applies it, section by
section, in the chat (see setup_plans.py).

The planner's tools name the view in their _meta (VIEW_META), so clients that support MCP Apps, such
as Claude, show their results in it rather than in the approval card. Whichever tool opened it, the
view shows the plan in full, as show_setup_plan(detail=True) returns it, which it calls itself: what
the user must set up first, with Check again, then each section in order, its steps, and each
change, with the requirement it meets, the client's words and page, what it would do on the site,
where it stands, its values, and its code in full. A section that is next has Apply and Skip, and
a step with changes applied has Revert; steps done by hand or by a developer have none.

Above them, an overview: tiles counting the requirements covered, the changes applied, the steps
by hand and what needs attention (failed steps, requirements no step meets), each a filter, and
the sections in order, each opening its section. Tabs show the plan by section, by requirement
(each with the steps that meet it, and Ask to cover one none does) or its steps by hand, and the
list can be searched and filtered by kind and state. All of it is worked out in the view, from
what show_setup_plan returns.

A button calls its tool without a confirmation_token, and the preview it returns is shown in the
view to approve or decline, as the approval card does: Approve calls the tool again with the token,
and Decline calls discard_confirmation. A section's run that a call leaves running is carried on by
calling apply_setup_section again, on the same approval, until it is done. The view then tells the
AI what the user did (ui/update-model-context), and loads the plan again. A preview the AI asked for,
such as save_setup_plan's, is approved in the view the same way.

The view is one HTML file, ui/setup_plan.html, with no outside scripts, styles or fonts. Every value
in it is set as text, never as HTML: plans hold the client's words and the AI's. Its own text is put
in, in the user's language, each time a client reads it, and its URI names its version, as the
approval card's does (see card.py).
"""

import hashlib
import json
from pathlib import Path

import frappe
from frappe import _

from rtcamp_mcp.mcp.card import LABELS_PLACEHOLDER
from rtcamp_mcp.mcp.server import Resource
from rtcamp_mcp.utils.contants import MCP_APP_MIME_TYPE, SETUP_PLAN_VIEW_URI

VIEW_HTML = Path(__file__).parent / "ui" / "setup_plan.html"
# The view's version: of its HTML and of this file, which has its text.
VIEW_VERSION = hashlib.sha256(VIEW_HTML.read_bytes() + Path(__file__).read_bytes()).hexdigest()[:12]
VIEW_URI = f"{SETUP_PLAN_VIEW_URI}/{VIEW_VERSION}"
# The _meta of each of the planner's tools. "ui/resourceUri" is the older form, for older clients.
VIEW_META = {"ui": {"resourceUri": VIEW_URI}, "ui/resourceUri": VIEW_URI}


def plan_view() -> Resource:
    """The view, as the server serves it, read by the URI the planner's tools name."""
    return Resource(
        uri=VIEW_URI,
        name="setup-plan",
        title="Setup plan",
        text="",
        mime_type=MCP_APP_MIME_TYPE,
        # The view draws its own border.
        meta={"ui": {"prefersBorder": False}},
        listed_in_resources=False,
        render=render_view,
        read_older=SETUP_PLAN_VIEW_URI,
    )


def render_view() -> str:
    """The view's HTML, with its text in the user's language."""
    # Escaped so no text can close the <script> it goes in.
    labels = json.dumps(view_labels(), ensure_ascii=False).replace("<", "\\u003c")
    return VIEW_HTML.read_text().replace(LABELS_PLACEHOLDER, labels, 1)


def view_labels() -> dict:
    """The view's text, and the language it is in. The view fills in {0}, {1} and {2}."""
    site = frappe.get_website_settings("app_name") or frappe.get_system_settings("app_name") or _("Frappe")
    return {
        "lang": frappe.local.lang or "en",
        "site": site,
        "mark": _("ERP"),
        # What the badge says.
        "waiting": _("Preparing"),
        "working": _("Working"),
        "pending": _("Needs your approval"),
        "setup_first": _("Set up first"),
        "ready": _("Ready to apply"),
        # Every change applied, with steps by hand or by a developer left.
        "rest_by_hand": _("Rest by hand"),
        "done": _("Done"),
        "failed": _("Not done"),
        "preparing": _("Preparing…"),
        "loading": _("Loading the plan…"),
        "stopped": _("The call was stopped before it finished."),
        "call_failed": _("The call couldn't be sent: {0}"),
        "no_client": _("This view couldn't connect to the AI client: {0}"),
        # The plan.
        "plan": _("Setup plan"),
        "sections_done": _("{0} of {1} sections done"),
        "to_apply": _("{0} to apply"),
        "open_plan": _("Open the plan in {0}"),
        "open_record": _("Open {0} in {1}"),
        "logged": _("every change is logged in Crema Action Log"),
        "link_failed": _("Couldn't open the link. Open {0} yourself."),
        "prerequisites": _("Before any section is applied"),
        "role_needed": _("To {0} {1}, one of these roles: {2}."),
        "create_permission": _("create"),
        "write_permission": _("change"),
        "read_permission": _("read"),
        "submit_permission": _("submit"),
        "cancel_permission": _("cancel"),
        "delete_permission": _("delete"),
        "set_with": _("Set it with: {0}"),
        "check_again": _("Check again"),
        "prerequisites_first": _("Set up what the plan needs first."),
        "record_of": _("the record {0} makes"),
        "tool_kind_irreversible": _("Can't be taken back"),
        "tool_kind_destructive": _("Deletes or removes"),
        "rows_removed": _("Rows removed"),
        "fieldname": _("Fieldname, from the label"),
        "page": _("page {0}"),
        "edited": _("Edited"),
        "more_rows": _("{0} more rows"),
        # Buttons, and what they do.
        "apply": _("Apply"),
        "skip": _("Skip"),
        "carry_on": _("Carry on"),
        "revert": _("Revert"),
        "decline": _("Decline"),
        "apply_section": _("Apply {0}"),
        "skip_section": _("Skip {0}"),
        "revert_step": _("Revert {0}"),
        "applying": _("Applying {0}: {1} of {2} changes made…"),
        "applying_change": _("Applying…"),
        "reverting": _("Reverting…"),
        "expires_in": _("Approval expires in {0} · single use"),
        "confirm_in_chat": _("Reply in the chat to approve or decline."),
        "declined": _("Declined. Nothing changed."),
        "expired": _("This preview has expired, so nothing changed."),
        "by_hand": _("{0} by hand"),
        "by_developer": _("{0} for a developer"),
        # The overview: tiles, each a filter, and the sections in order.
        "tile_requirements": _("Requirements covered"),
        "without_step": _("{0} with no step"),
        "tile_changes": _("Changes applied"),
        "tile_changes_draft": _("Changes to apply"),
        "failed_count": _("{0} failed"),
        "tile_by_hand": _("Steps by hand"),
        "tile_attention": _("Need attention"),
        "nothing_to_fix": _("Nothing to fix"),
        "sections_in_order": _("Sections, in the order they are applied"),
        "changes_applied": _("{0} of {1} changes applied"),
        # Tabs and filters.
        "tab_sections": _("Sections"),
        "tab_requirements": _("Requirements"),
        "tab_by_hand": _("By hand"),
        "search_steps": _("Search steps"),
        "search_requirements": _("Search requirements"),
        "all_kinds": _("All kinds"),
        "any_state": _("Any state"),
        "state_to_apply": _("To apply"),
        "state_attention": _("Needs attention"),
        "state_by_hand": _("By hand or by a developer"),
        "req_by_hand": _("By hand"),
        "not_covered": _("{0} not covered"),
        "shown_of": _("{0} of {1} shown"),
        "nothing_matches": _("Nothing matches."),
        "clear_filters": _("Clear filters"),
        "in_section": _("in {0}"),
        "no_step": _("No step meets this"),
        "applied_of": _("{0} of {1} applied"),
        "by_hand_intro": _(
            "What the consultant does in the ERP, in the plan's order: each step says where, what to enter, and how "
            "to tell it worked. Then what a developer builds."
        ),
        "for_developer": _("For a developer"),
        # Reviewing the plan: a draft before it is saved, and what the user does about a step.
        "draft": _("Draft, not saved yet"),
        "draft_badge": _("Draft"),
        "revised": _("In this revision"),
        "drop": _("Drop"),
        "drop_step": _("Drop {0}"),
        "change": _("Change…"),
        "ask": _("Ask…"),
        "change_placeholder": _("What should change in {0}?"),
        "ask_placeholder": _("What would you like to know about {0}?"),
        "send_change": _("Send"),
        "send_question": _("Ask"),
        "cancel": _("Cancel"),
        "sending": _("Sending to the chat…"),
        "sent": _("Sent to the chat."),
        "sent_draft": _("Sent to the chat. The changed plan is shown there to approve."),
        "send_failed": _("This chat app didn't take the message. Write it in the chat instead."),
        # What the user sends to the chat, as their own message.
        "message_change": _("Plan view: change step {0} ({1}) of setup plan {2}: {3}\nRevise only this step."),
        "message_change_draft": _(
            "Plan view: change step {0} ({1}) of the draft setup plan {2}, not saved yet: {3}\nChange only this "
            "step, keep the rest of the plan as it is, and show me the plan again."
        ),
        "message_ask": _("Plan view: a question about step {0} ({1}) of setup plan {2}: {3}"),
        "cover": _("Ask to cover…"),
        "cover_placeholder": _("Anything the AI should know to cover {0}? You can leave this empty."),
        "message_cover": _(
            "Plan view: no step of setup plan {2} meets requirement {0} ({1}). Add steps for it, or tell me why it "
            "needs none."
        ),
        "message_cover_draft": _(
            "Plan view: no step of the draft setup plan {2}, not saved yet, meets requirement {0} ({1}). Add steps "
            "for it, keep the rest of the plan as it is, and show me the plan again; or tell me why it needs none."
        ),
        # What came of the user's own calls; the AI is told more.
        "plan_saved": _("The plan is saved."),
        "section_applied": _("{0} is applied."),
        "section_stopped": _(
            "{0} failed, so the section stopped: {1} The changes made before it stay. Ask in the chat to fix the "
            "step, then apply the section again for the rest."
        ),
        "section_skipped": _("{0} is skipped."),
        "step_reverted": _("{0} is reverted. Its changes are to be applied again, with its section."),
        "revert_stopped": _(
            "{0} couldn't be undone, so the revert stopped: {1} The changes undone before it stay undone."
        ),
        # What the AI is told once the user has used the view.
        "told_done": _(
            "In the plan view, the user approved “{0}”, and it was done: {1} Don't call the tool again for it."
        ),
        "told_failed": _("In the plan view, the user approved “{0}”, but it was not done: {1}"),
        "told_declined": _("In the plan view, the user declined “{0}”. Nothing changed."),
        "told_refused": _("In the plan view, the user asked to “{0}”, which was refused: {1}"),
        "told_dropped": _(
            "In the plan view, the user dropped step {0} ({1}) from the draft before saving it: its preview, now "
            "waiting for their approval, is without it. Leave it out when you send the plan again."
        ),
        # The values of the plan's states, as the user reads them.
        "values": {
            value: _(value)
            for value in (
                "Proposed",
                "Applied",
                "Partly applied",
                "Failed",
                "Reverted",
                "Skipped",
                "New",
                "Change",
                "Exists",
                "Not checked",
                "Done",
                "Ready",
                "Waiting",
                "Running",
                "Manual",
                "Needs development",
            )
        },
    }
