"""
Confirmation of the tools that change data: gate 3 of the action layer.

A call to a tool of any kind but read without a confirmation_token changes nothing. It returns the
tool's preview (see preview.py) and a token, which is stored in Redis with the user, the tool and a
hash of the arguments, for as long as the confirmation_seconds setting says (300 by default). The AI
shows the user the preview and, once they agree, calls the tool again with the same arguments and
the token.

The AI could also call it again without asking, if text it reads told it to. Where that matters, an
admin turns on Confirm Changes Only in the Approval Card (Crema Settings): the token then goes only
to the approval card (under VIEW_ONLY, sent in the result's _meta, which no client gives the model), so only the
user's click on Confirm makes the change. Clients without the card can't make changes then.

The token is taken from Redis and deleted in one step, so it works once, whatever comes of the call.
It must have been given to the same user, for the same tool and arguments; any other call with it
is refused, and nothing runs. So is a call after what the preview showed has changed, such as the
record someone else has edited since (see MCPTool.version).

A new preview of the same change (the same user and tool, on the same record) replaces the one
before it, whose token is then refused: when the user asks for something different, only what they
were shown last can be confirmed. discard_confirmation() drops a token the user declined, as the
approval card does when they click Decline (see card.py).

Tokens are state, not cache: hooks.py lists KEY_PREFIX in persistent_cache_keys, so bench
clear-cache doesn't drop the previews users are about to confirm.
"""

import hashlib
import json
import pickle
import time

import frappe
from frappe import _

from crema.mcp.settings import confirm_in_card_only, get_setting
from crema.mcp.tool import MCPTool
from crema.utils.contants import CHANGE_ID, VIEW_ONLY

TOKEN_ARGUMENT = "confirmation_token"
AWAITING_CONFIRMATION = "awaiting_confirmation"
KEY_PREFIX = "crema:confirmation:"
# Under KEY_PREFIX + LATEST + a change's scope: the token of its newest preview.
LATEST = "latest:"
# What a replaced token's key holds until it would have expired.
REPLACED = {"replaced": True}
TOKEN_LENGTH = 32


def token_schema() -> dict:
    """The confirmation_token argument, which every tool that changes data takes. Its description
    is short, as every such tool repeats it: the server instructions say how to confirm."""
    return {
        "type": "string",
        "maxLength": TOKEN_LENGTH,
        "description": "Leave it out for a preview. Pass its token once the user has confirmed it.",
    }


def request_confirmation(tool: MCPTool, arguments: dict, preview: dict, version: str | None = None) -> dict:
    """Store a new token for this call, with the version of what the preview showed (see
    MCPTool.version), and return what the AI is told instead of the tool's result: the preview, the
    token and how long it lasts."""
    token = frappe.generate_hash(length=TOKEN_LENGTH)
    seconds = get_setting("confirmation_seconds")
    latest = KEY_PREFIX + LATEST + _scope(tool, arguments)
    if previous := frappe.cache.get_value(latest, expires=True):
        frappe.cache.set_value(KEY_PREFIX + previous, REPLACED, expires_in_sec=seconds)
    pending = {**_pending(tool, arguments), "version": version}
    frappe.cache.set_value(KEY_PREFIX + token, pending, expires_in_sec=seconds)
    frappe.cache.set_value(latest, token, expires_in_sec=seconds)
    reply = {
        "status": AWAITING_CONFIRMATION,
        "tool": tool.name,
        "user": frappe.session.user,
        "message": _(
            "Nothing has changed yet. Show the user this preview and ask them to confirm it. Only if they "
            "agree, call {0} again with the same arguments and this confirmation_token, within {1} seconds."
        ).format(tool.name, seconds),
        "preview": preview,
        TOKEN_ARGUMENT: token,
        "expires_in": seconds,
        # Unix time, so the approval card knows when it has expired, even shown again later.
        "expires_at": int(time.time()) + seconds,
    }
    # What the preview has only for the tool's view stays out of the model's text (see tool_result).
    if VIEW_ONLY in preview:
        reply[VIEW_ONLY] = preview.pop(VIEW_ONLY)
    if confirm_in_card_only():
        # Only the approval card gets the token, so only the user's click on Confirm makes the change.
        reply[VIEW_ONLY] = {**reply.get(VIEW_ONLY, {}), TOKEN_ARGUMENT: reply.pop(TOKEN_ARGUMENT)}
        reply["message"] = _(
            "Nothing has changed yet. Show the user this preview: they confirm or decline it in the approval card, "
            "within {0} seconds. You can't confirm it for them."
        ).format(seconds)
    return reply


def reply_token(reply: dict) -> str:
    """The token request_confirmation gave, wherever the reply holds it: for the AI, or only for the
    approval card."""
    return reply.get(TOKEN_ARGUMENT) or reply[VIEW_ONLY][TOKEN_ARGUMENT]


def check_confirmation(tool: MCPTool, arguments: dict, token: str) -> None:
    """Take the token, which can't be used again after this, and raise PermissionError unless it was
    given to this user for this tool and these arguments, and what its preview showed is unchanged."""
    # get_value can't read and delete a key in one step, so this takes the key set_value wrote, with
    # the site's prefix, in a pipeline (a Redis transaction).
    key = frappe.cache.make_key(KEY_PREFIX + token)
    with frappe.cache.pipeline() as pipe:
        pipe.get(key)
        pipe.delete(key)
        stored, _deleted = pipe.execute()
    pending = pickle.loads(stored) if stored else None
    if pending == REPLACED:
        frappe.throw(
            _(
                "This change was not made: the user has been shown a newer preview of it since. Only the "
                "newest preview's confirmation_token can be used."
            ),
            frappe.PermissionError,
        )
    version = pending.pop("version", None) if isinstance(pending, dict) else None
    if pending != _pending(tool, arguments):
        frappe.throw(
            _(
                "This change was not made: its confirmation_token has expired, was already used, or is for "
                "another change. Call {0} again without confirmation_token for a new preview, and ask the "
                "user to confirm it."
            ).format(tool.name),
            frappe.PermissionError,
        )
    if tool.version(**arguments) != version:
        frappe.throw(
            _(
                "This change was not made: the record has changed since the user was shown its preview. Call "
                "{0} again without confirmation_token for a new preview, and ask the user to confirm it."
            ).format(tool.name),
            frappe.PermissionError,
        )


def discard_confirmation(token: str) -> bool:
    """Drop a token, which then can't be used: the user declined the change it was for. Only the
    user it was given to can drop it. Returns whether there was such a token."""
    key = KEY_PREFIX + token
    # Read from Redis, not this request's copy, which may hold a token used since.
    pending = frappe.cache.get_value(key, expires=True, use_local_cache=False)
    if not isinstance(pending, dict) or pending.get("user") != frappe.session.user:
        return False
    frappe.cache.delete_value(key)
    return True


def confirmation_id(token: str) -> str:
    """A short ID of a token, which the action log records for both the preview and the confirmed
    call. The token itself is never logged."""
    return hashlib.sha256(token.encode()).hexdigest()[:12]


def _pending(tool: MCPTool, arguments: dict) -> dict:
    """What a token is given for: this user, tool and arguments."""
    return {"user": frappe.session.user, "tool": tool.name, "arguments": _hash(arguments)}


def _scope(tool: MCPTool, arguments: dict) -> str:
    """The change a preview is of, whatever the values: this user and tool, on the record, the
    change to undo or the plan the arguments name, if any."""
    names = ("doctype", "name", CHANGE_ID, "plan_id")
    record = [arguments.get(name) if isinstance(arguments.get(name), str) else None for name in names]
    return _hash([frappe.session.user, tool.name, *record])


def _hash(value) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()
