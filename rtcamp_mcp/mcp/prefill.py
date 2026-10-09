"""
Prefilled forms: check the values an AI proposes for a new document, keep them as a draft, and
give the user a link that opens the form filled in. Nothing is saved: the user reviews the form
and saves it, with their own permissions and the form's own validation.

Everything comes from the DocType's metadata and the user's permissions, so this works for any
DocType without code for particular ones. A value is refused when the user could not enter it on
the form either: unknown, hidden, read-only or fetched fields, fields at a permission level they
cannot edit, field types that can hold code or files, invalid numbers, dates or options, and
linked records that don't exist or that their user permissions exclude.

Prefilling needs both the MCP User role, which grants use of the MCP server, and the MCP Prefill
User role (see access.can_prefill): users with just MCP User can only read. Both are checked
again when the link is opened.

The draft is kept in the cache, not the database, so the tool call stays read-only. It expires
after PREFILL_DRAFT_HOURS, and only the user it was made for can open it. The desk page
/app/mcp-prefill/<token> (rtcamp_mcp/rtcamp_mcp/page/mcp_prefill) reads it with
get_prefill_draft and sets the values one by one, as a person would, so the form's own scripts
and fetches run.
"""

import math
import re
from datetime import date, datetime, time

import frappe
from frappe import _
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.model import no_value_fields, table_fields
from frappe.model.create_new import get_new_doc
from frappe.model.meta import Meta
from frappe.permissions import get_allowed_docs_for_doctype
from frappe.utils import add_to_date, get_datetime, get_url, get_url_to_form, now_datetime

from rtcamp_mcp.mcp.access import can_prefill, whitelist_for_roles
from rtcamp_mcp.mcp.query import get_meta_for_mcp
from rtcamp_mcp.utils.contants import (
    BLOCKED_DOCTYPES,
    MAX_PREFILL_ROWS,
    MCP_PREFILL_ROLE,
    MCP_USER_ROLE,
    PREFILL_BLOCKED_DOCTYPES,
    PREFILL_CACHE_KEY,
    PREFILL_DRAFT_HOURS,
    PREFILL_FIELDTYPES,
    PREFILL_PAGE,
)

TOKEN = re.compile(r"^[0-9a-f]{32}$")
NUMBER_FIELDTYPES = frozenset({"Currency", "Float", "Percent", "Rating"})
# Field types searched to find a linked record by its title, as the link field's dropdown does.
TITLE_FIELDTYPES = frozenset({"Autocomplete", "Data", "Dynamic Link", "Link", "Phone", "Read Only", "Select"})
# Fields stored as varchar(140) unless the field sets its own length.
VARCHAR_FIELDTYPES = frozenset({"Autocomplete", "Color", "Data", "Phone"})
MAX_LISTED_OPTIONS = 20
MAX_LINK_MATCHES = 5


class ValueProblem(Exception):
    """A value that can't be used, with the reason in words the AI can act on."""


def not_allowed_to_prefill() -> str:
    """What users who may not prefill forms are told: only that they are not allowed."""
    return _("You are not allowed to create or change records through the AI assistant.")


def prepare_draft(doctype: str, values: dict, fill_rest_on_form: bool = False) -> dict:
    """Check `values` for a new `doctype` document, keep them as a draft, and return its link.

    Returns `allowed: False` and a message when the user may not prefill forms or create the
    DocType. Raises a ValidationError listing every value that can't be used, so the AI can fix
    them in one go. While required fields that only the user can fill in are empty, returns them
    as `ask_user_for` and no link, so the AI asks the user first, unless `fill_rest_on_form` says
    the user will fill them in on the form.
    """
    if not can_prefill():
        return {"allowed": False, "message": not_allowed_to_prefill()}
    meta = get_meta_for_mcp(doctype)
    if meta.issingle:
        frappe.throw(_("{0} is a settings page (a Single DocType), so it has no new form to fill in").format(doctype))
    if meta.name in PREFILL_BLOCKED_DOCTYPES:
        frappe.throw(_("{0} can't be prefilled; the user fills it in on the form themselves").format(doctype))
    if not frappe.has_permission(meta.name, "create"):
        return {"allowed": False, "message": _("You are not allowed to create {0}.").format(_(meta.name))}
    if not isinstance(values, dict) or not values:
        frappe.throw(_("values must be an object of field values, by fieldname"))

    problems: list[str] = []
    matches: list[str] = []
    fields, tables = check_values(meta, values, problems, matches)
    if problems:
        frappe.throw(
            _("These values can't be used. Fix them (describe_doctype lists the fields) and call again:")
            + "\n- "
            + "\n- ".join(problems)
        )
    if not fields and not any(table["rows"] for table in tables):
        frappe.throw(_("values has nothing to fill in"))

    still_empty = fields_to_ask_for(meta, fields, tables)
    missing = [field for field in still_empty if must_ask(field)]
    if missing and not fill_rest_on_form:
        return {
            "allowed": True,
            "complete": False,
            "doctype": meta.name,
            "ask_user_for": missing,
            "values": dict(fields),
            "matched": matches,
            "note": _(
                "No link yet: required fields are empty. Ask the user for all of them in one message, "
                "offering the options listed, then call prefill_form again with every value. Set "
                "fill_rest_on_form only if the user says they will fill them in on the form themselves."
            ),
        }

    token = save_draft(meta.name, fields, tables)
    return {
        "allowed": True,
        "complete": True,
        "url": get_url(f"/app/{PREFILL_PAGE}/{token}"),
        "doctype": meta.name,
        "values": dict(fields),
        "rows": {table["fieldname"]: len(table["rows"]) for table in tables},
        "matched": matches,
        "required_still_empty": [describe_empty(field) for field in still_empty],
        "link_expires": str(add_to_date(now_datetime(), hours=PREFILL_DRAFT_HOURS)),
        "note": _(
            "Nothing has been saved. The user opens the link, reviews the form and saves it. Fields in "
            "required_still_empty are the user's to fill in on the form: tell them which."
        ),
    }


def check_values(
    meta: Meta, values: dict, problems: list[str], matches: list[str], parent: str | None = None, where: str = ""
) -> tuple[list, list]:
    """Return the usable `values` for a new `meta` document, in form order, as
    `([[fieldname, value], ...], [{"fieldname": table, "rows": [...]}, ...])`.

    Each value that can't be used adds a line to `problems`, prefixed with `where`. A linked
    record found by its title adds a line to `matches`. `parent` is the parent DocType when
    `meta` is a child table, whose permissions then apply.
    """
    if not isinstance(values, dict):
        problems.append(where + _("must be an object of field values, by fieldname"))
        return [], []

    for fieldname in values:
        if not isinstance(fieldname, str) or not meta.get_field(fieldname):
            problems.append(where + _("{0} has no field {1}").format(meta.name, repr(fieldname)))

    writable = set(meta.get_permlevel_access("write", parenttype=parent))
    fields: dict = {}
    tables: dict = {}
    # A Dynamic Link takes its DocType from another field, so it is checked after the others.
    given = sorted((df for df in meta.fields if df.fieldname in values), key=lambda df: df.fieldtype == "Dynamic Link")
    for df in given:
        label = f"{where}{_(df.label) if df.label else df.fieldname} ({df.fieldname})"
        value = values[df.fieldname]
        try:
            check_field(df, writable)
            if df.fieldtype in table_fields:
                tables[df.fieldname] = check_rows(meta, df, value, problems, matches, where)
            elif value not in (None, ""):
                fields[df.fieldname] = clean_value(meta, df, value, fields, matches, label, parent or meta.name)
        except ValueProblem as e:
            problems.append(f"{label}: {e}")

    # In form order, which is the order the form page sets them in.
    order = [df.fieldname for df in meta.fields]
    return (
        [[fieldname, fields[fieldname]] for fieldname in order if fieldname in fields],
        [{"fieldname": fieldname, "rows": tables[fieldname]} for fieldname in order if fieldname in tables],
    )


def check_field(df, writable: set[int]) -> None:
    """Raise ValueProblem unless the user could fill in `df` on a new form themselves."""
    if df.fetch_from and not df.fetch_if_empty:
        raise ValueProblem(_("the form fills it in from {0}").format(df.fetch_from))
    if df.read_only or df.fieldtype == "Read Only" or df.get("is_virtual"):
        raise ValueProblem(_("it is read-only"))
    if df.hidden:
        raise ValueProblem(_("it is hidden on the form"))
    if df.fieldtype not in PREFILL_FIELDTYPES:
        raise ValueProblem(_("{0} fields can't be prefilled; the user fills it in on the form").format(df.fieldtype))
    if df.permlevel not in writable:
        raise ValueProblem(_("you are not allowed to edit it"))


def check_rows(meta: Meta, df, rows, problems: list[str], matches: list[str], where: str) -> list[list]:
    """Return the usable rows for child table `df`, each as `[[fieldname, value], ...]`.

    A Table MultiSelect also takes plain values, for the Link field of its child table.
    """
    if not isinstance(rows, list):
        raise ValueProblem(_("must be a list of rows"))
    if len(rows) > MAX_PREFILL_ROWS:
        raise ValueProblem(_("has more than {0} rows").format(MAX_PREFILL_ROWS))

    child_meta = frappe.get_meta(df.options)
    link_field = next((d.fieldname for d in child_meta.fields if d.fieldtype == "Link"), None)
    usable = []
    for number, row in enumerate(rows, 1):
        if df.fieldtype == "Table MultiSelect" and not isinstance(row, dict) and link_field:
            row = {link_field: row}
        row_where = f"{where}{_(df.label) if df.label else df.fieldname} row {number}: "
        row_fields, _tables = check_values(child_meta, row, problems, matches, parent=meta.name, where=row_where)
        if row_fields:
            usable.append(row_fields)
    return usable


def clean_value(meta: Meta, df, value, row: dict, matches: list[str], label: str, document_doctype: str):
    """Return `value` in the form the field stores, or raise ValueProblem.

    `row` holds the values already cleaned for the same document or table row, for the
    DocType of a Dynamic Link. `document_doctype` is the DocType of the document being filled
    in (the parent, for a table row), whose user permissions apply to links.
    """
    if isinstance(value, dict | list):
        raise ValueProblem(_("must be a single value, not a list or object"))

    fieldtype = df.fieldtype
    if fieldtype == "Check":
        if value in (True, False, 0, 1, "0", "1"):
            return int(value in (True, 1, "1"))
        raise ValueProblem(_("must be 0 or 1"))

    if fieldtype in ("Int", "Duration"):
        number = to_number(value)
        if number != int(number) or (fieldtype == "Duration" and number < 0):
            raise ValueProblem(_("must be a whole number") if fieldtype == "Int" else _("must be whole seconds"))
        return int(number)

    if fieldtype in NUMBER_FIELDTYPES:
        number = to_number(value)
        if fieldtype == "Rating" and not 0 <= number <= 1:
            raise ValueProblem(_("must be between 0 and 1 (a share of the stars)"))
        return number

    if fieldtype == "Date":
        return parse(date.fromisoformat, value, "YYYY-MM-DD").isoformat()
    if fieldtype == "Datetime":
        parsed = parse(datetime.fromisoformat, value, "YYYY-MM-DD HH:MM:SS")
        if parsed.tzinfo:
            raise ValueProblem(_("must be in the system's time zone, without an offset"))
        return parsed.strftime("%Y-%m-%d %H:%M:%S")
    if fieldtype == "Time":
        return parse(time.fromisoformat, value, "HH:MM:SS").strftime("%H:%M:%S")

    value = str(value)
    if fieldtype == "Select":
        options = [option for option in (df.options or "").split("\n") if option.strip()]
        if options and value not in options:
            listed = ", ".join(options[:MAX_LISTED_OPTIONS]) + (", …" if len(options) > MAX_LISTED_OPTIONS else "")
            raise ValueProblem(_("must be one of: {0}").format(listed))
        return value

    if fieldtype == "Link":
        if not df.options:
            raise ValueProblem(_("the field doesn't say which DocType it links to"))
        return resolve_link(df.options, value, df, document_doctype, matches, label)
    if fieldtype == "Dynamic Link":
        doctype_field = meta.get_field(df.options)
        doctype = row.get(df.options) or (doctype_field.default if doctype_field else None)
        if not doctype:
            raise ValueProblem(_("set {0} too: it holds the DocType this field links to").format(df.options))
        return resolve_link(doctype, value, df, document_doctype, matches, label)

    if fieldtype in VARCHAR_FIELDTYPES and len(value) > (df.length or 140):
        raise ValueProblem(_("is longer than {0} characters").format(df.length or 140))
    return value


def to_number(value) -> float:
    """Return `value` as a finite number, or raise ValueProblem."""
    if isinstance(value, bool):
        raise ValueProblem(_("must be a number"))
    try:
        number = float(value.strip() if isinstance(value, str) else value)
    except (TypeError, ValueError):
        raise ValueProblem(_("must be a number"))
    if not math.isfinite(number):
        raise ValueProblem(_("must be a number"))
    return number


def parse(parser, value, expected: str):
    """Return `parser(value)` for an ISO date or time string, or raise ValueProblem."""
    try:
        return parser(value.strip())
    except (AttributeError, ValueError):
        raise ValueProblem(_("must be written as {0}").format(expected))


def resolve_link(doctype: str, value: str, df, document_doctype: str, matches: list[str], label: str) -> str:
    """Return the ID of the `doctype` record that `value` names, for link field `df`.

    A record is found by its ID, as the form accepts a typed ID, or by its exact title, as the link
    field's dropdown finds it. Only records the user could pick on the form count, so the answer
    never reveals whether other records exist:
    - The user needs Select permission on `doctype`, as the form's link check (a permission-checked
      search) requires, before anything is looked up. Like the form, it lets anyone link a DocType.
    - Unless the field ignores them, the user's user permissions apply the way Frappe applies them
      on save: a restricted user may only link a `document_doctype` record to allowed ones. A
      record they exclude gets the same answer as one that doesn't exist.
    """
    value = value.strip()
    if doctype in BLOCKED_DOCTYPES:
        raise ValueProblem(_("records of {0} can't be linked over MCP").format(doctype))
    if doctype != "DocType" and not frappe.has_permission(doctype, "select"):
        raise ValueProblem(_("you are not allowed to link {0} records").format(doctype))

    def may_link(name: str) -> bool:
        return df.ignore_user_permissions or allowed_by_user_permissions(doctype, name, document_doctype)

    if frappe.db.exists(doctype, value) and may_link(value):
        return value

    found = [name for name in find_by_title(doctype, value) if may_link(name)]
    if len(found) > 1:
        raise ValueProblem(
            _("{0} records with that name: {1}. Pass the ID of the right one").format(
                doctype, ", ".join(found[:MAX_LINK_MATCHES]) + (", …" if len(found) > MAX_LINK_MATCHES else "")
            )
        )
    if not found:
        raise ValueProblem(_("there is no {0} {1} that you may link here").format(doctype, repr(value)))
    matches.append(f"{label}: {value!r} is {doctype} {found[0]}")
    return found[0]


def allowed_by_user_permissions(doctype: str, name: str, document_doctype: str) -> bool:
    """Whether the user's user permissions let a `document_doctype` record link to `doctype` `name`.

    The same rule as frappe.permissions.has_user_permission applies to link fields on save.
    """
    restrictions = get_user_permissions().get(doctype)
    if not restrictions:
        return True
    allowed = get_allowed_docs_for_doctype(restrictions, document_doctype)
    return not allowed or str(name) in allowed


def find_by_title(doctype: str, value: str) -> list[str]:
    """IDs of the `doctype` records the user may select whose title or a search field is `value`."""
    meta = frappe.get_meta(doctype)
    candidates = dict.fromkeys([meta.title_field, *meta.get_search_fields()])
    fields = [
        fieldname
        for fieldname in candidates
        if fieldname and fieldname != "name" and (df := meta.get_field(fieldname)) and df.fieldtype in TITLE_FIELDTYPES
    ]
    if not fields:
        return []
    try:
        return frappe.get_list(
            doctype,
            or_filters=[[fieldname, "=", value] for fieldname in fields],
            pluck="name",
            limit=MAX_LINK_MATCHES + 1,
        )
    except frappe.PermissionError:
        # Users with only "select" permission may not filter on every search field.
        return []


def fields_to_ask_for(meta: Meta, fields: list | tuple = (), tables: list | tuple = ()) -> list[dict]:
    """The fields of a new `meta` record that only the user can fill in and hasn't, in form order.

    A field is listed when it is required and nothing else fills it in: no default for this user,
    not fetched from a linked record, not read-only or hidden (the form or its scripts fill those
    in), and at a permission level the user may edit. Fields required only under a condition are
    left to the form, which asks for them on save: the server can't evaluate the form's conditions,
    and scripts fill many of them in. `fields` and `tables` are the values already given, as
    check_values returns them. Each row given for a table is checked the same way for the fields
    its rows need.

    Each entry has the fieldname, label and fieldtype, and the choices when there are some
    (`options`: a Select's options, or the DocType a Link or table points to). A field prefill_form
    can't fill, such as an attachment, is marked `on_form_only`. A required table with no rows
    lists the fields each row needs as `row_fields`; a field missing from a given row names its
    `table` and `row`.
    """
    given = {fieldname for fieldname, _value in fields}
    rows_given = {table["fieldname"]: table["rows"] for table in tables if table["rows"]}
    writable = set(meta.get_permlevel_access("write"))
    defaults = new_record_defaults(meta.name)

    asked = []
    for df in meta.fields:
        if df.fieldtype in table_fields and df.fieldname in rows_given:
            child_meta = frappe.get_meta(df.options)
            for idx, row in enumerate(rows_given[df.fieldname], 1):
                asked += [
                    {**field, "table": df.fieldname, "row": idx}
                    for field in fields_rows_need(child_meta, meta.name, {fieldname for fieldname, _value in row})
                ]
        elif field := field_to_ask(df, given, defaults, writable):
            if df.fieldtype in table_fields:
                field["row_fields"] = fields_rows_need(frappe.get_meta(df.options), meta.name)
            asked.append(field)
    return asked


def fields_rows_need(child_meta: Meta, parent: str, given: set | frozenset = frozenset()) -> list[dict]:
    """The fields a row of child table `child_meta` needs from the user, as fields_to_ask_for."""
    writable = set(child_meta.get_permlevel_access("write", parenttype=parent))
    defaults = {df.fieldname: df.default for df in child_meta.fields if df.default}
    return [field for df in child_meta.fields if (field := field_to_ask(df, given, defaults, writable))]


def field_to_ask(df, given: set, defaults: dict, writable: set) -> dict | None:
    """The entry for `df` in fields_to_ask_for, or None when the user needn't be asked for it."""
    # A field the form shows only under a condition is required only while it shows.
    if not df.reqd or df.depends_on:
        return None
    if (
        df.fieldname in given
        or defaults.get(df.fieldname)
        or (df.fieldtype in no_value_fields and df.fieldtype not in table_fields)
        or df.fetch_from
        or df.read_only
        or df.hidden
        or df.is_virtual
        or df.fieldtype == "Read Only"
        or df.permlevel not in writable
    ):
        return None

    field = {"fieldname": df.fieldname, "label": _(df.label) if df.label else df.fieldname, "fieldtype": df.fieldtype}
    if df.fieldtype == "Select":
        field["options"] = [option for option in (df.options or "").split("\n") if option.strip()]
    elif df.options and (df.fieldtype in ("Link", "Dynamic Link") or df.fieldtype in table_fields):
        field["options"] = df.options
    if df.fieldtype not in PREFILL_FIELDTYPES:
        field["on_form_only"] = True
    return field


def must_ask(field: dict) -> bool:
    """Whether prefill_form waits for `field`: everything but what only the form can fill in."""
    return not field.get("on_form_only")


def describe_empty(field: dict) -> str:
    """`field` from fields_to_ask_for in words, e.g. "Expenses row 1: Amount (amount)"."""
    where = f"{field['table']} row {field['row']}: " if field.get("table") else ""
    return f"{where}{field['label']} ({field['fieldname']})"


def new_record_defaults(doctype: str) -> dict:
    """The values a new `doctype` record starts with for the user: field and user defaults."""
    try:
        return get_new_doc(doctype, as_dict=True)
    except Exception:
        return {}


def save_draft(doctype: str, fields: list, tables: list) -> str:
    """Keep a draft in the cache for the session user, and return its token."""
    token = frappe.generate_hash(length=32)
    key = cache_key(token)
    draft = {
        "user": frappe.session.user,
        "doctype": doctype,
        "fields": fields,
        "tables": tables,
        "created": str(now_datetime()),
    }
    frappe.cache.set_value(key, draft, expires_in_sec=PREFILL_DRAFT_HOURS * 3600)
    # set_value ignores a missing Redis; the form page, in another request, would then find nothing.
    if not frappe.cache.get_value(key, use_local_cache=False):
        frappe.throw(_("The draft could not be stored because the cache is not available. Try again later."))
    return token


def cache_key(token: str) -> str:
    return f"{PREFILL_CACHE_KEY}:{token}"


def saved_key(token: str) -> str:
    """Where the record a prefill link was saved as is noted."""
    return f"{cache_key(token)}:saved"


def own_draft(token: str) -> dict | None:
    """The draft behind `token`, if it exists and was made for the session user."""
    draft = frappe.cache.get_value(cache_key(token), use_local_cache=False) if TOKEN.match(token or "") else None
    return draft if draft and draft.get("user") == frappe.session.user else None


@whitelist_for_roles(MCP_USER_ROLE, MCP_PREFILL_ROLE)
def get_prefill_draft(token: str) -> dict:
    """Return the draft behind a prefill link, for the form page to fill in a new form.

    Only users who may prefill forms may call it. Only the user the draft was made for gets it,
    and only while they may still create the DocType.
    """
    draft = own_draft(token)
    if not draft:
        frappe.throw(
            _("This link has expired or was made for another user. Ask for the form again."), frappe.DoesNotExistError
        )
    if not frappe.has_permission(draft["doctype"], "create"):
        frappe.throw(_("You are not allowed to create {0}.").format(_(draft["doctype"])), frappe.PermissionError)
    return {"doctype": draft["doctype"], "fields": draft["fields"], "tables": draft["tables"]}


@whitelist_for_roles(MCP_USER_ROLE, MCP_PREFILL_ROLE, methods=["POST"])
def record_prefill_saved(token: str, name: str) -> bool:
    """Note that the form a prefill link opened was saved as record `name`, for prefill_status.

    The form page calls this when the user saves. Only users who may prefill forms may call it.
    It is noted only when the record is what the link prepared: of the draft's DocType, created by the user after the draft was made, and
    readable by them. Anything else is ignored rather than refused, so saving never shows an
    error because of it, and it reveals nothing about records that aren't the user's.
    """
    draft = own_draft(token)
    if not draft or not isinstance(name, str):
        return False
    doctype = draft["doctype"]
    record = frappe.db.get_value(doctype, name, ["name", "owner", "creation"], as_dict=True)
    if (
        not record
        or record.owner != frappe.session.user
        or get_datetime(record.creation) < get_datetime(draft["created"])
    ):
        return False
    may_read = frappe.has_permission(doctype, "read", doc=record.name)
    if not may_read:
        return False

    frappe.cache.set_value(
        saved_key(token),
        {"user": frappe.session.user, "doctype": doctype, "name": record.name},
        expires_in_sec=PREFILL_DRAFT_HOURS * 3600,
    )
    return True


def prefill_link_status(link: str) -> dict:
    """Whether the user saved the form prefill link `link` opened, and as which record."""
    if not can_prefill():
        return {"allowed": False, "message": not_allowed_to_prefill()}
    token = (link or "").strip().split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    saved = frappe.cache.get_value(saved_key(token), use_local_cache=False) if TOKEN.match(token) else None
    if saved and saved.get("user") == frappe.session.user:
        doctype, name = saved["doctype"], saved["name"]
        docstatus = frappe.db.get_value(doctype, name, "docstatus")
        if docstatus is None:
            return {
                "saved": True,
                "doctype": doctype,
                "name": name,
                "note": _("It was saved as {0} {1}, which has since been deleted.").format(_(doctype), name),
            }
        status = {
            "saved": True,
            "doctype": doctype,
            "name": name,
            "form_url": get_url_to_form(doctype, name),
            "state": record_state(frappe.get_meta(doctype), docstatus),
        }
        if status["state"] == "Draft":
            status["note"] = _("Saved as a draft: the user submits it on its form when it is ready.")
        return status

    draft = own_draft(token)
    if draft:
        return {
            "saved": False,
            "doctype": draft["doctype"],
            "note": _(
                "The form from this link hasn't been saved yet. A form saved after reloading its page "
                "isn't tracked, so if the user says they saved it, look for it with list_documents."
            ),
        }
    return {"saved": False, "note": _("This link has expired, or was made for another user.")}


def record_state(meta: Meta, docstatus: int) -> str:
    """A saved record's state in words: Saved, or for a submittable DocType Draft, Submitted or
    Cancelled."""
    if not meta.is_submittable:
        return "Saved"
    return {0: "Draft", 1: "Submitted", 2: "Cancelled"}.get(int(docstatus), "Saved")
