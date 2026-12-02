"""Drop the indexes Crema added that another index already covers.

Crema Action Log user and result, and Crema Setup Step plan, are no longer Search Index fields: the
composite index that starts with each covers its queries. OAuth Bearer Token (user, status) is no
longer in INDEX_TO_ADD (migrate.py): Frappe's own user index covers it. Migrate never drops an index
that add_index added, and the others are dropped here too, so no site relies on schema sync for them.

Each is dropped only when the index that covers it is there, so a site never loses both.
"""

import frappe
from frappe.database.utils import drop_index_if_exists
from frappe.utils import get_table_name

# DocType -> [(index to drop, index that covers it)]
REDUNDANT_INDEXES: dict[str, list[tuple[str, str]]] = {
    "Crema Action Log": [("user", "user_creation_index"), ("result", "result_creation_index")],
    "Crema Setup Step": [("plan", "unique_plan_step_id")],
    "OAuth Bearer Token": [("user_status_index", "user_index")],
}


def execute() -> None:
    for doctype, indexes in REDUNDANT_INDEXES.items():
        if not frappe.db.table_exists(doctype, cached=False):
            continue
        table = get_table_name(doctype)
        for index, covered_by in indexes:
            if frappe.db.has_index(table, covered_by):
                drop_index_if_exists(table, index)
