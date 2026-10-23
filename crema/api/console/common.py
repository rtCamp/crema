"""
What the admin console's modules share: the DocTypes and roles they name, the action log query
the figures are counted with, and how dates and arguments are read and returned.
"""

from datetime import date, datetime

import frappe
from frappe.utils import get_datetime

from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    MCP_MANAGER_ROLE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
)

TOKEN_DOCTYPE = "OAuth Bearer Token"
CLIENT_DOCTYPE = "OAuth Client"
ACTIVE_TOKEN, REVOKED_TOKEN = "Active", "Revoked"
ADMINISTRATOR = "Administrator"
# The roles the access screen lists users by, in the order it shows them.
CREMA_ROLES = (MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE, MCP_MANAGER_ROLE)


def log_query(
    fields: list,
    since: datetime,
    filters: dict | None = None,
    group_by: str | None = None,
    order_by: str | None = None,
    limit: int | None = None,
):
    """A query of the Crema Action Log's rows since `since` that the session user may read, with
    their permissions applied as frappe.get_list applies them."""
    return frappe.qb.get_query(
        ACTION_LOG_DOCTYPE,
        fields=fields,
        filters={"creation": [">=", since], **(filters or {})},
        group_by=group_by,
        order_by=order_by,
        limit=limit,
        ignore_permissions=False,
    )


def start_of(day: date) -> datetime:
    """Midnight at the start of `day`."""
    return get_datetime(day).replace(hour=0, minute=0, second=0, microsecond=0)


def as_text(value: datetime | str | None) -> str | None:
    """A date and time as "YYYY-MM-DD HH:MM:SS"."""
    return get_datetime(value).strftime("%Y-%m-%d %H:%M:%S") if value else None


def text_argument(value: object) -> str | None:
    """An argument as text without surrounding spaces, or None if it isn't text or is empty."""
    return value.strip() or None if isinstance(value, str) else None
