# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

LIMITS = (
    "max_statement_seconds",
    "default_page_length",
    "max_page_length",
    "max_report_rows",
    "max_client_registrations_per_hour",
    "confirmation_seconds",
)


class MCPSettings(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        confirmation_seconds: DF.Int
        default_page_length: DF.Int
        max_client_registrations_per_hour: DF.Int
        max_page_length: DF.Int
        max_report_rows: DF.Int
        max_statement_seconds: DF.Int
    # end: auto-generated types

    def validate(self):
        for fieldname in LIMITS:
            if cint(self.get(fieldname)) <= 0:
                frappe.throw(_("{0} must be greater than 0").format(self._label(fieldname)))

        if cint(self.default_page_length) > cint(self.max_page_length):
            frappe.throw(
                _("{0} cannot be more than {1}").format(
                    self._label("default_page_length"), self._label("max_page_length")
                )
            )

    def _label(self, fieldname: str) -> str:
        return _(self.meta.get_label(fieldname))
