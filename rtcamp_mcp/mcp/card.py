"""
The approval card: the MCP Apps view in which the user confirms or declines a change in the chat.

Every tool that changes data names the card in its _meta (TOOL_META), so clients that support MCP
Apps, such as Claude, show the tool's result in it: the preview with Confirm and Decline, then what
came of the change, with its ERP link. The card gets the tool's arguments and result from the
client. When the user confirms, it calls the tool again with the confirmation_token itself; when
they decline, it calls discard_confirmation. Either way it tells the AI what the user chose. Other
clients ignore the card, and the AI shows the user the preview as text (see confirm.py). Once a
change that can be undone is done, the card offers Undo, which shows undo_change's preview to
confirm in the same way (see undo.py).

The card is one HTML file, ui/approval_card.html, with no outside scripts, styles or fonts. The
client's colours and fonts replace its defaults, and its text is put in, in the user's language,
each time a client reads it.
"""

import json
from pathlib import Path

import frappe
from frappe import _

from rtcamp_mcp.mcp.server import Resource
from rtcamp_mcp.utils.contants import APPROVAL_CARD_URI, MCP_APP_MIME_TYPE

CARD_HTML = Path(__file__).parent / "ui" / "approval_card.html"
# Where the card's text goes in its HTML.
LABELS_PLACEHOLDER = "/* labels */ {}"
# The _meta of each tool that changes data. "ui/resourceUri" is the older form, for older clients.
TOOL_META = {"ui": {"resourceUri": APPROVAL_CARD_URI}, "ui/resourceUri": APPROVAL_CARD_URI}


def approval_card() -> Resource:
    """The card, as the server serves it. Clients read it by the URI the tools name, so it isn't
    listed with the resources the user can pick."""
    return Resource(
        uri=APPROVAL_CARD_URI,
        name="record-approval",
        title="Approval card",
        text="",
        mime_type=MCP_APP_MIME_TYPE,
        # The card draws its own border.
        meta={"ui": {"prefersBorder": False}},
        listed_in_resources=False,
        render=render_card,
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
        "logged": _("logged in MCP Action Log"),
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
    }
