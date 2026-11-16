# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model import default_fields
from frappe.model.document import Document
from frappe.utils import cint

LIMITS = (
    "max_statement_seconds",
    "default_page_length",
    "max_page_length",
    "max_report_rows",
    "max_client_registrations_per_hour",
    "confirmation_seconds",
    "max_plan_steps",
    "plan_idle_minutes",
    "max_section_changes",
    "max_import_rows",
)
# A plan is for two or more changes: a single change is confirmed on its own.
MIN_PLAN_STEPS = 2


class CremaSettings(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from crema.crema.doctype.crema_settings_doctype.crema_settings_doctype import CremaSettingsDocType
        from crema.crema.doctype.crema_settings_field.crema_settings_field import CremaSettingsField
        from crema.crema.doctype.crema_settings_tool.crema_settings_tool import CremaSettingsTool

        confirm_in_card_only: DF.Check
        confirmation_seconds: DF.Int
        default_page_length: DF.Int
        disabled_tools: DF.Table[CremaSettingsTool]
        enable_planner: DF.Check
        hidden_doctypes: DF.TableMultiSelect[CremaSettingsDocType]
        hidden_fields: DF.Table[CremaSettingsField]
        keep_form_filled_fields: DF.Check
        max_client_registrations_per_hour: DF.Int
        max_import_rows: DF.Int
        max_page_length: DF.Int
        max_plan_steps: DF.Int
        max_report_rows: DF.Int
        max_section_changes: DF.Int
        max_statement_seconds: DF.Int
        pause_writes: DF.Check
        plan_idle_minutes: DF.Int
        planner_only_doctypes: DF.TableMultiSelect[CremaSettingsDocType]
        read_only_doctypes: DF.TableMultiSelect[CremaSettingsDocType]
    # end: auto-generated types

    def validate(self) -> None:
        for fieldname in LIMITS:
            if cint(self.get(fieldname)) <= 0:
                frappe.throw(_("{0} must be greater than 0").format(self._label(fieldname)))

        if cint(self.max_plan_steps) < MIN_PLAN_STEPS:
            frappe.throw(_("{0} must be at least {1}").format(self._label("max_plan_steps"), MIN_PLAN_STEPS))

        if cint(self.default_page_length) > cint(self.max_page_length):
            frappe.throw(
                _("{0} cannot be more than {1}").format(
                    self._label("default_page_length"), self._label("max_page_length")
                )
            )

        for row in self.hidden_fields:
            if not frappe.db.exists("DocType", row.document_type) or row.fieldname in default_fields:
                continue
            if not frappe.get_meta(row.document_type).has_field(row.fieldname):
                frappe.throw(
                    _("{0} row {1}: {2} has no field {3}").format(
                        self._label("hidden_fields"), row.idx, _(row.document_type), row.fieldname
                    )
                )

        self.validate_disabled_tools()

    def validate_disabled_tools(self) -> None:
        """Each tool is listed once, by its name as the server serves it."""
        listed = set()
        for row in self.disabled_tools:
            row.tool = (row.tool or "").strip()
            if row.tool in listed:
                frappe.throw(
                    _("{0} row {1}: {2} is listed already").format(self._label("disabled_tools"), row.idx, row.tool)
                )
            listed.add(row.tool)

    def _label(self, fieldname: str) -> str:
        return _(self.meta.get_label(fieldname))
