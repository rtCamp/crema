"""Keep the Crema Action Log for 30 days, not 90, on sites whose Log Settings still has the old default.

Log Settings only adds the log types it lacks, so a new default never reaches a site that has the row.
"""

import frappe

from crema.utils.contants import ACTION_LOG_DOCTYPE, ACTION_LOG_RETENTION_DAYS

OLD_RETENTION_DAYS = 90


def execute() -> None:
    frappe.db.set_value(
        "Logs To Clear",
        {"parent": "Log Settings", "ref_doctype": ACTION_LOG_DOCTYPE, "days": OLD_RETENTION_DAYS},
        "days",
        ACTION_LOG_RETENTION_DAYS,
    )
