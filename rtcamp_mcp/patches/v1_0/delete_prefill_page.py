"""Delete the desk page that opened prefilled forms (/app/mcp-prefill), which the app no longer has.

Migrate creates and updates pages from the app's files, but never deletes one whose files are gone.
"""

import frappe

PAGE = "mcp-prefill"


def execute():
    frappe.delete_doc_if_exists("Page", PAGE, force=True)
