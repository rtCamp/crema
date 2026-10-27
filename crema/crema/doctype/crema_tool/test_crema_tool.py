# Copyright (c) 2026, rtCamp and Contributors
# See license.txt

"""Crema Tool records: kept in step with the tools the site serves, and what Crema Settings' Disabled
Tools link to. Each test runs inside a savepoint that is rolled back after it."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from crema.mcp.registry import load_tools, sync_tool_records
from crema.utils.contants import SETTINGS_DOCTYPE, TOOL_DOCTYPE

NEW_TOOL = frappe._dict(name="crema_test_tool", title="", kind="write", planner=True)


def served(*extra: frappe._dict, without: str | None = None):
    """Have the sync see the site's tools, plus `extra`, but for `without`."""
    tools = [tool for tool in load_tools((), ()) if tool.name != without] + list(extra)
    return patch("crema.mcp.registry.load_tools", return_value=tools)


class TestCremaTool(IntegrationTestCase):
    def test_every_served_tool_has_a_record(self):
        sync_tool_records()
        names = set(frappe.get_all(TOOL_DOCTYPE, pluck="name"))
        self.assertTrue({tool.name for tool in load_tools((), ())} <= names)
        record = frappe.get_doc(TOOL_DOCTYPE, "delete_document")
        self.assertEqual((record.title, record.kind, record.planner), ("Delete Document", "destructive", 0))

    def test_a_new_tool_is_added_and_a_changed_one_updated(self):
        with served(NEW_TOOL):
            sync_tool_records()
        self.assertEqual(
            frappe.db.get_value(TOOL_DOCTYPE, NEW_TOOL.name, ["title", "kind", "planner"]),
            ("Crema Test Tool", "write", 1),
        )
        with served(frappe._dict(NEW_TOOL, title="Renamed", kind="read")):
            sync_tool_records()
        self.assertEqual(frappe.db.get_value(TOOL_DOCTYPE, NEW_TOOL.name, ["title", "kind"]), ("Renamed", "read"))

    def test_a_tool_no_longer_served_loses_its_record_unless_switched_off(self):
        sync_tool_records()
        with (
            served(without="delete_document"),
            patch("crema.mcp.registry.disabled_tools", return_value={"delete_document"}),
        ):
            sync_tool_records()
        self.assertTrue(frappe.db.exists(TOOL_DOCTYPE, "delete_document"))
        with served(without="delete_document"), patch("crema.mcp.registry.disabled_tools", return_value=set()):
            sync_tool_records()
        self.assertFalse(frappe.db.exists(TOOL_DOCTYPE, "delete_document"))

    def test_only_a_tool_with_a_record_can_be_switched_off(self):
        sync_tool_records()
        settings = frappe.get_single(SETTINGS_DOCTYPE)
        settings.append("disabled_tools", {"tool": "no_such_tool"})
        with self.assertRaises(frappe.LinkValidationError):
            settings.save()
