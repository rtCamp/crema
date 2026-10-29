# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

"""
A tool the site serves, for Crema Settings' Disabled Tools to link to. The tools are classes in code
(mcp/registry.py): these records are kept in step with them by sync_tool_records, and no one edits them.
"""

from frappe.model.document import Document


class CremaTool(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        kind: DF.Literal["read", "write", "irreversible", "destructive"]
        planner: DF.Check
        title: DF.Data | None
        tool_name: DF.Data
    # end: auto-generated types

    pass
