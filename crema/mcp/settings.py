"""
Limits of the MCP server, the lists that keep data from the AI, the tools switched off, and whether
writes are paused and the planner is on, set in Crema Settings (/app/crema-settings).

A limit falls back to its default in `crema.utils.contants` when Crema Settings has no valid
value for it, for example on a site not yet migrated since the DocType was added. A list has no
fallback: what it starts with is added once, on install, so an admin may clear it.
Values come from the document cache, which Frappe clears when the settings are saved, so a change
applies from the next tool call.
"""

import frappe
from frappe.utils import cint

from crema.utils.contants import (
    CLIENT_CALL_SECONDS,
    DEFAULT_HTTP_TIMEOUT,
    RUN_TIME_SHARE,
    SETTINGS_DEFAULTS,
    SETTINGS_DOCTYPE,
)

DEFAULTS = SETTINGS_DEFAULTS


def get_setting(name: str):
    """Return the value of setting `name` from Crema Settings, or its default."""
    default = DEFAULTS[name]
    value = stored_settings().get(name)

    if isinstance(default, str):
        return value.strip() if isinstance(value, str) and value.strip() else default
    number = cint(value) if isinstance(value, int | float | str) and not isinstance(value, bool) else 0
    return number if number > 0 else default


def plan_run_seconds() -> float:
    """How long one call applying a section of a setup plan runs before it stops, to be called again:
    worked out from the web server's request timeout and the AI client's cut-off for a tool call, so
    it needs no setting."""
    return RUN_TIME_SHARE * min(request_timeout(), CLIENT_CALL_SECONDS)


def request_timeout() -> int:
    """The web server's request timeout, in seconds: http_timeout in the site config, which bench
    starts the web server with. No request runs longer."""
    return cint(frappe.conf.get("http_timeout")) or DEFAULT_HTTP_TIMEOUT


def read_only_doctypes() -> frozenset[str]:
    """The DocTypes the AI may read but not write."""
    return frozenset(row.document_type for row in listed("read_only_doctypes"))


def planner_only_doctypes() -> frozenset[str]:
    """The DocTypes the AI may write only for users who may use the planner, and only read for others."""
    return frozenset(row.document_type for row in listed("planner_only_doctypes"))


def hidden_doctypes() -> frozenset[str]:
    """The DocTypes no tool reads, lists or searches, even for users who may read them."""
    return frozenset(row.document_type for row in listed("hidden_doctypes"))


def hidden_fields(doctype: str) -> frozenset[str]:
    """The fields of `doctype` that no tool returns, filters or sorts on."""
    return frozenset(row.fieldname for row in listed("hidden_fields") if row.document_type == doctype)


def disabled_tools() -> frozenset[str]:
    """The tools an admin has switched off: no user is offered them, and no call may use them, a
    plan's steps included (see access.check_tool_enabled).

    The list starts empty and needs no patch on sites that had the app before it was added, unlike
    the lists in SETTINGS_LIST_DEFAULTS: an empty list switches nothing off, which is how every
    tool was served before, so it leaves nothing open that was closed."""
    return frozenset(row.tool for row in listed("disabled_tools") if row.tool)


def confirm_in_card_only() -> bool:
    """Whether an admin has made the approval card the only way to confirm a change: the AI then
    never gets a preview's confirmation token, so it can't confirm a change by itself, even if text
    it reads tells it to (see confirm.request_confirmation)."""
    return bool(get_setting("confirm_in_card_only"))


def writes_paused() -> bool:
    """Whether an admin has paused writes over MCP: while they are, no user may have the AI create
    or change data (see access.can_write)."""
    return bool(get_setting("pause_writes"))


def planner_enabled() -> bool:
    """Whether an admin has turned the planner on for this site (see access.may_use_planner). It is
    off until they do, and on a site not yet migrated since the switch was added."""
    try:
        settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
    except frappe.DoesNotExistError:
        return False
    return bool(cint(settings.get("enable_planner")))


def form_filled_allowed() -> bool:
    """Whether the AI may set a field the form fills in itself where it names it, as a change needs
    (see changes.py): unless an admin keeps such fields from it in Crema Settings. Allowed until they do,
    and on a site not yet migrated since the switch was added."""
    try:
        settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
    except frappe.DoesNotExistError:
        return True
    return not cint(settings.get("keep_form_filled_fields"))


def listed(fieldname: str) -> list:
    """The rows of the list `fieldname` in Crema Settings, or none if the DocType is not installed yet."""
    try:
        settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
    except frappe.DoesNotExistError:
        return []
    return settings.get(fieldname) or []


def stored_settings() -> dict:
    """The values saved in Crema Settings, or none if the DocType is not installed yet."""
    try:
        settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
    except frappe.DoesNotExistError:
        return {}
    return {name: settings.get(name) for name in DEFAULTS}
