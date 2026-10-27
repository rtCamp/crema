"""
Validation of untrusted tool arguments before they reach `frappe.get_list`.

`frappe.get_list` already applies role, user-permission, sharing and permission-query rules to
rows. These helpers additionally restrict tool input to plain fieldnames the user may read and
a small set of filter operators, so an MCP client cannot pass SQL expressions or functions, or
filter on fields hidden from it.
"""

import re

import frappe
from frappe import _
from frappe.model import child_table_fields
from frappe.model.meta import Meta

from crema.mcp.settings import get_setting, hidden_doctypes, hidden_fields
from crema.utils.contants import FILTER_OPERATORS

FIELDNAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
ORDER_BY_ITEM = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*)(?:\s+(asc|desc))?$", re.IGNORECASE)
SCALAR_TYPES = (str, int, float, bool, type(None))


def get_meta_for_mcp(doctype: str) -> Meta:
    """Return the meta of `doctype`, or raise if it cannot be queried over MCP at all.

    Child tables are read through their parent document. Virtual DocTypes are refused because
    their controllers can run arbitrary code outside the database's read-only guarantee.
    """
    if not frappe.db.exists("DocType", doctype):
        frappe.throw(_("DocType {0} not found").format(doctype), frappe.DoesNotExistError)

    if doctype in hidden_doctypes():
        frappe.throw(_("DocType {0} is not available over MCP").format(doctype), frappe.PermissionError)

    meta = frappe.get_meta(doctype)
    if meta.istable:
        frappe.throw(_("{0} is a child table; read it through its parent document").format(doctype))
    if meta.is_virtual:
        frappe.throw(_("Virtual DocType {0} is not supported over MCP").format(doctype))
    return meta


def get_readable_doc(doctype: str, name: str | None):
    """Return a document after checking the user may read it (Single DocTypes need no name)."""
    meta = get_meta_for_mcp(doctype)
    if meta.issingle:
        name = doctype
    elif not name:
        frappe.throw(_("name is required for {0}").format(doctype))

    doc = frappe.get_doc(doctype, name)
    if not doc.has_permission("read"):
        frappe.throw(_("You do not have permission to read {0} {1}").format(doctype, name), frappe.PermissionError)
    return doc


def get_listable_meta(doctype: str) -> Meta:
    """Return the meta of `doctype` after checking the user may list its records."""
    meta = get_meta_for_mcp(doctype)
    if meta.issingle:
        frappe.throw(_("{0} is a Single DocType; use get_document to read it").format(doctype))

    # "select" is also granted by "read"; select-only users just see fewer fields.
    if not frappe.has_permission(doctype, "select"):
        frappe.throw(_("You do not have permission to read {0}").format(doctype), frappe.PermissionError)
    return meta


def get_readable_fieldnames(meta: Meta, parenttype: str | None = None) -> list[str]:
    """Return the fieldnames with a column that the session user may read in `meta`.

    Built from the user's permlevel access rather than `frappe.model.get_permitted_fields`,
    which skips permlevel checks for core DocTypes such as User.
    """
    if parenttype:
        permission_type = "read"
        standard_fields = [*meta.default_fields, *child_table_fields]
    else:
        permission_type = "select" if frappe.only_has_select_perm(meta.name) else "read"
        standard_fields = meta.default_fields

    permitted = meta.get_permitted_fieldnames(
        parenttype=parenttype, permission_type=permission_type, with_virtual_fields=False
    )
    hidden = hidden_fields(meta.name)
    return [f for f in dict.fromkeys([*standard_fields, *permitted]) if f not in hidden]


def get_masked_fields(meta: Meta) -> dict[str, frappe._dict]:
    """The fields of `meta` the session user sees masked (Frappe's Mask property), by fieldname.

    Frappe masks a field in a query's result only under its own name, so a tool that returns one
    under another, such as an aggregate's alias, or from elsewhere, such as a version's data, must
    keep it masked itself.
    """
    return {df.fieldname: df for df in meta.get_masked_fields()}


def get_readable_table_fields(meta: Meta) -> list[str]:
    """Child-table fieldnames of `meta` whose permission level the session user can read, but for
    tables of hidden DocTypes."""
    permlevels = meta.get_permlevel_access("read")
    hidden = hidden_doctypes()
    return [df.fieldname for df in meta.get_table_fields() if df.permlevel in permlevels and df.options not in hidden]


def parse_fields(meta: Meta, fields: list[str] | None) -> list[str]:
    """Validate requested `fields`; `["*"]` means every readable field."""
    readable = get_readable_fieldnames(meta)
    if not fields:
        title = meta.title_field
        return ["name", title] if title and title != "name" and title in readable else ["name"]

    if "*" in fields:
        return readable

    for fieldname in fields:
        check_readable_field(meta, fieldname, readable)
    return list(dict.fromkeys(fields))


def parse_filters(meta: Meta, filters: list | dict | None) -> list[list]:
    """Normalise dict or list filters to `[[fieldname, operator, value], ...]`.

    Accepted forms: `{"status": "Open"}`, `{"status": ["!=", "Closed"]}`,
    `[["status", "=", "Open"]]` and `[["status", "Open"]]`.
    """
    if not filters:
        return []

    if isinstance(filters, dict):
        conditions = [[f, *v] if isinstance(v, list) else [f, "=", v] for f, v in filters.items()]
    else:
        conditions = filters

    readable = get_readable_fieldnames(meta)
    parsed = []
    for condition in conditions:
        if not isinstance(condition, list) or len(condition) not in (2, 3):
            frappe.throw(_("Invalid filter {0}: use [fieldname, operator, value]").format(condition))
        if len(condition) == 2:
            condition = [condition[0], "=", condition[1]]

        fieldname, operator, value = condition
        check_readable_field(meta, fieldname, readable)

        operator = str(operator).lower()
        if operator not in FILTER_OPERATORS:
            frappe.throw(
                _("Unsupported filter operator {0}. Use one of: {1}").format(
                    operator, ", ".join(sorted(FILTER_OPERATORS))
                )
            )

        values = value if isinstance(value, list) else [value]
        if not all(isinstance(v, SCALAR_TYPES) for v in values):
            frappe.throw(_("Filter values for {0} must be strings, numbers or lists of them").format(fieldname))

        parsed.append([fieldname, operator, value])
    return parsed


def parse_order_by(meta: Meta, order_by: str | None) -> str | None:
    """Validate an order such as `"modified desc, name asc"` against readable fields."""
    if not order_by:
        return None

    readable = get_readable_fieldnames(meta)
    clauses = []
    for item in order_by.split(","):
        match = ORDER_BY_ITEM.match(item.strip())
        if not match:
            frappe.throw(_("Invalid order_by {0}: use 'fieldname asc' or 'fieldname desc'").format(item))
        fieldname, direction = match.groups()
        check_readable_field(meta, fieldname, readable)
        clauses.append(f"{fieldname} {(direction or 'asc').lower()}")
    return ", ".join(clauses)


def parse_page(limit: int | None, offset: int, *, reports: bool = False) -> tuple[int, int]:
    """Apply the site's default and maximum to `limit`, and reject a negative `offset`.

    Listings use default_page_length and max_page_length. Report rows use max_report_rows for both.
    """
    if offset < 0:
        frappe.throw(_("offset must not be negative"))
    maximum = get_setting("max_report_rows" if reports else "max_page_length")
    if limit is None:
        limit = maximum if reports else get_setting("default_page_length")
    return max(1, min(limit, maximum)), offset


def check_readable_field(meta: Meta, fieldname: str, readable: list[str]) -> None:
    if not isinstance(fieldname, str) or not FIELDNAME.match(fieldname) or fieldname not in readable:
        frappe.throw(
            _("Field {0} does not exist in {1} or you do not have permission to read it").format(fieldname, meta.name),
            frappe.PermissionError,
        )
