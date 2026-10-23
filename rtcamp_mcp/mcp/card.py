"""
The approval card: the MCP Apps view in which the user confirms or declines a change in the chat.

Every tool that changes data names the card in its _meta (TOOL_META), so clients that support MCP
Apps, such as Claude, show the tool's result in it: the preview with Confirm and Decline, then what
came of the change, with its ERP link. The card gets the tool's arguments and result from the
client. When the user confirms, it calls the tool again with the confirmation_token itself; when
they decline, it calls discard_confirmation. Either way it tells the AI what the user chose. Other
clients ignore the card, and the AI shows the user the preview as text (see confirm.py). Once a
change that can be undone is done, the card offers Undo, which shows undo_change's preview to
confirm in the same way (see undo.py). A plan's preview lists its steps. Once the user approves the
plan in the card, the card runs it, calling run_plan itself, and shows how many steps are done and
where each stands, asking get_plan_progress every 2 seconds while steps run. Each step keeps the
preview the user approved, folded under it, which a step that fails opens on. It stops before a
step that asks the user again, whose preview it shows among the steps to confirm, and goes on once
they do; the AI is told what came of it, so the user needn't say anything in the chat (see plans.py).

The card is one HTML file, ui/approval_card.html, with no outside scripts, styles or fonts. The
client's colours and fonts replace its defaults, and its text is put in, in the user's language,
each time a client reads it.

Clients such as Claude keep a card they have read by its URI, and show that copy again, so the URI
names the card's version: a changed card gets a new URI, which they read afresh. Its older URIs
still read the card, for the cards in earlier chats.
"""

import hashlib
import json
from pathlib import Path

import frappe
from frappe import _

from rtcamp_mcp.mcp.server import Resource
from rtcamp_mcp.utils.contants import APPROVAL_CARD_URI, MCP_APP_MIME_TYPE

CARD_HTML = Path(__file__).parent / "ui" / "approval_card.html"
# Where the card's text goes in its HTML.
LABELS_PLACEHOLDER = "/* labels */ {}"
# The card's version: of its HTML and of this file, which has its text.
CARD_VERSION = hashlib.sha256(CARD_HTML.read_bytes() + Path(__file__).read_bytes()).hexdigest()[:12]
CARD_URI = f"{APPROVAL_CARD_URI}/{CARD_VERSION}"
# The _meta of each tool that changes data. "ui/resourceUri" is the older form, for older clients.
TOOL_META = {"ui": {"resourceUri": CARD_URI}, "ui/resourceUri": CARD_URI}


def approval_card() -> Resource:
    """The card, as the server serves it. Clients read it by the URI the tools name, so it isn't
    listed with the resources the user can pick."""
    return Resource(
        uri=CARD_URI,
        name="record-approval",
        title="Approval card",
        text="",
        mime_type=MCP_APP_MIME_TYPE,
        # The card draws its own border.
        meta={"ui": {"prefersBorder": False}},
        listed_in_resources=False,
        render=render_card,
        read_older=APPROVAL_CARD_URI,
    )


def render_card() -> str:
    """The card's HTML, with its text in the user's language."""
    # Escaped so no text can close the <script> it goes in.
    labels = json.dumps(card_labels(), ensure_ascii=False).replace("<", "\\u003c")
    return CARD_HTML.read_text().replace(LABELS_PLACEHOLDER, labels, 1)


def card_labels() -> dict[str, str]:
    """The card's text, and the language it is in. The card fills in {0} and {1}."""
    site = frappe.get_website_settings("app_name") or frappe.get_system_settings("app_name") or _("Frappe")
    return {
        "lang": frappe.local.lang or "en",
        "site": site,
        "mark": _("ERP"),
        # What the badge says in each state.
        "waiting": _("Preparing"),
        "pending": _("Needs your confirmation"),
        "working": _("Working"),
        "done": _("Done"),
        "undone": _("Undone"),
        "cancelled": _("Declined"),
        "failed": _("Not done"),
        "expired": _("Expired"),
        "preparing": _("Preparing the preview…"),
        "working_note": _("Making the change…"),
        "done_note": _("Done as {0}."),
        "undone_note": _("Undone as {0}."),
        "cancelled_note": _("Nothing changed."),
        "expired_note": _("This preview has expired, so nothing changed. Ask in the chat for a new one."),
        "undo": _("Undo"),
        "undo_preparing": _("Preparing the undo…"),
        "undo_expired": _("The undo wasn't confirmed in time, so nothing was undone."),
        "stopped": _("The call was stopped before it finished."),
        "call_failed": _("The change couldn't be sent: {0}"),
        "no_client": _("This card couldn't connect to the AI client: {0}"),
        # Not "Cancel": the change itself may be to cancel a record.
        "cancel": _("Decline"),
        "expires_in": _("Confirmation expires in {0} · single use"),
        "confirm_in_chat": _("Reply in the chat to confirm or cancel."),
        "more_rows": _("{0} more rows"),
        "open_record": _("Open {0} in {1}"),
        "open_list": _("Open in {0}"),
        "logged": _("logged in Crema Action Log"),
        "link_failed": _("Couldn't open the link. Open {0} yourself."),
        # What the AI is told once the user has used the card.
        "told_done": _(
            "The user confirmed “{0}” in the approval card, and it was done: {1}. Don't call the tool again "
            "with its confirmation_token."
        ),
        "told_cancelled": _(
            "The user declined “{0}” in the approval card. Nothing changed, and its confirmation_token can't be used."
        ),
        "told_failed": _("The user confirmed “{0}” in the approval card, but it was not done: {1}"),
        "told_undone": _("The user undid “{0}” in the approval card: {1}. Don't call undo_change for it again."),
        "told_not_undone": _("The user asked in the approval card to undo “{0}”, but it was not undone: {1}"),
        # Plans: the steps the user approves at once, then each step as it runs (see plans.py).
        "approved": _("Approved"),
        "running": _("Running"),
        "approved_note": _("Approved. Each step shows here as it runs."),
        "plan_starting": _("Starting the plan…"),
        "plan_running": _("Running the steps, one at a time."),
        "plan_waits": _("Step {0} asks you to confirm it before it runs."),
        "plan_asks": _("Step {0} needs your confirmation. The steps after it run once you confirm."),
        "plan_going_on": _("Running step {0} and the steps after it…"),
        "plan_declined": _("You declined step {0}, so it and the steps after it weren't run."),
        "plan_ask_expired": _(
            "Step {0} wasn't confirmed in time, so it and the steps after it weren't run. Ask in the chat to go on."
        ),
        "plan_progress": _("{0} of {1} done"),
        "step_now": _("Step {0} running"),
        "plan_finished": _("Every step is done."),
        "plan_stopped": _("The plan stopped at step {0}, which wasn't done. The steps before it stay done."),
        "plan_stopped_badge": _("Stopped"),
        "plan_expired": _("No step ran for a while, so the plan expired. Ask in the chat to go on."),
        "plan_replaced": _("A newer plan replaced this one."),
        "plan_replaced_badge": _("Replaced"),
        "plan_of": _("Plan · {0} steps"),
        "step_of": _("Step {0} of {1}"),
        "asks_again": _("Asks again"),
        "step_asking": _("Waiting for you"),
        "step_running": _("Running…"),
        "step_done": _("Done"),
        "step_failed": _("Not done"),
        # What the AI is told of a plan the card runs: its title, where it stands, and the step it asks about.
        "told_plan_running": _(
            "The plan “{0}” is running in the approval card, as the user approved it there. Don't call run_plan for it."
        ),
        "told_plan_ran": _(
            "The user approved the plan “{0}” in the approval card, which ran it as far as it went: {1}. Don't call "
            "run_plan for it again."
        ),
        "told_plan_waiting": _(
            "The approval card ran the plan “{0}” up to step {2}, and shows that step's preview for the user to "
            "confirm there: {1}. Don't call run_plan for it: the card goes on once they confirm."
        ),
        "told_step_declined": _(
            "The user declined step {2} of the plan “{0}” in the approval card, so it and the steps after it weren't "
            "run: {1}"
        ),
        "told_step_expired": _(
            "Step {2} of the plan “{0}” wasn't confirmed in time in the approval card, so it and the steps after it "
            "weren't run: {1}"
        ),
    }
