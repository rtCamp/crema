"""
How the document tools change records (see tools/documents.py): which DocTypes the AI may write,
which fields it may set, and checking the values it gives before the user is asked to confirm them.

These only narrow what Frappe allows. The tools then insert, save, submit, cancel and delete through
Frappe, as the user, so its permission checks, validations and workflows all apply. The AI never
writes:

- the Read-only DocTypes in Crema Settings, nor its Hidden DocTypes and Fields, which no tool reads;
- its Planner-only DocTypes, such as Client Script, unless the user may use the planner;
- Crema Settings itself, which holds those lists and the AI's limits. Other settings pages (Single
  DocTypes, such as Stock Settings) are changed like any record, but never created or deleted;
- a field the user couldn't change on the form: read-only, fetched from a link, hidden, at a
  permission level they can't write, or a password. On a saved record, nor a field set only once;
  on a submitted one, any field not allowed on submit; and on a cancelled one, nothing;
- the state field of a DocType's active Workflow, which changes only through its actions
  (workflow_state_field, tools/workflows.py), even when named in set_form_filled;
- a record whose workflow state lets only another role edit it (its Only Allow Edit For), as its form
  doesn't let the user (check_editable_in_state). Frappe's server doesn't check this, only the form.

The preview checks the values as the form would before saving: their types, Select options,
required fields and links to records that exist. Frappe checks the rest when the change is made. A
step of a plan whose values use earlier steps' results is checked as far as it can be before those
are known (check_planned_values).

A value given for a field the form fills in itself, read-only, fetched or hidden there, is left out
rather than refused (form_filled), and the preview says so: the AI may give one, such as a Series it
assumes, and the change goes ahead with what the form fills in. Any other field the AI may not set is
refused, saying why.

The AI may still set such a field where a change needs it, by naming it in set_form_filled: a value
a form's script would fill in, which the tools don't run, such as the DocType a Dynamic Link names.
That is the AI's call, for each change, not a rule here. The preview shows those values apart, for
the user to approve (set_form_filled_note), and an admin can keep them from the AI in Crema Settings
(settings.form_filled_allowed). Never a password, a field Crema Settings hides, a table, or a field at a
permission level the user can't write. A Dynamic Link given without its DocType is refused, saying to
give it (_links_without_doctype).

A new record is named as the ERP names it, but for a DocType whose records are named by hand, such
as Client Script or Print Format: the AI gives the name, and the preview shows it (new_name).

Some records change other DocTypes when they are saved, which deleting them doesn't take back: a
Custom Field adds a column to its DocType's table, and a Workflow a field to its DocType. Their
previews say so (created_note, removed_note). A new Property Setter would delete the one already set
for the same property, which undoing it wouldn't bring back, so it is refused (check_not_replacing).

A Custom Field's fieldname is filled in by its form, from the label (custom_fieldname). One given
that it wouldn't get is refused, naming the one it gets, rather than left out: whatever then used
the field by the name given would find nothing (checked_fieldname).
"""

from typing import Any

import frappe
from frappe import _
from frappe.model import default_fields, no_value_fields, table_fields
from frappe.model.document import Document
from frappe.model.meta import Meta
from frappe.model.naming import validate_name
from frappe.model.workflow import get_workflow, get_workflow_name, get_workflow_state_field
from frappe.utils import cint, cstr, flt, get_datetime, getdate, strip_html

from crema.mcp.access import may_use_planner
from crema.mcp.preview import as_text, display_value, make_table
from crema.mcp.query import get_meta_for_mcp
from crema.mcp.settings import (
    form_filled_allowed,
    hidden_doctypes,
    hidden_fields,
    planner_only_doctypes,
    read_only_doctypes,
)
from crema.utils.contants import SETTINGS_DOCTYPE

# What a preview shows for a field with no value, before or after a change.
EMPTY = "—"
CUSTOM_FIELD = "Custom Field"
NUMBER_TYPES = ("Int", "Float", "Currency", "Percent")
SCALAR_TYPES = (str, int, float, bool, type(None))


class NothingToChange(frappe.ValidationError):
    """An update that would leave the record as it is (see changes_preview)."""


def get_writable_meta(doctype: str) -> Meta:
    """The meta of `doctype`, or raise unless the AI may write its records."""
    meta = get_meta_for_mcp(doctype)
    if kept_read_only(meta.name):
        frappe.throw(_("{0} can't be changed through the AI assistant.").format(_(doctype)), frappe.PermissionError)
    return meta


def kept_read_only(doctype: str) -> bool:
    """Whether the AI may only read `doctype`'s records: one of Crema Settings' Read-only DocTypes,
    one of its Planner-only DocTypes for a user who may not use the planner, or Crema Settings
    itself, as the AI never loosens its own limits, nor the lists that keep data from it."""
    if doctype == SETTINGS_DOCTYPE or doctype in read_only_doctypes():
        return True
    return doctype in planner_only_doctypes() and not may_use_planner()


def record_name(doctype: str, name: str | None) -> str:
    """The name of the record to change: a settings page's is its DocType's, and any other record
    must be named."""
    if get_meta_for_mcp(doctype).issingle:
        return doctype
    if not name:
        frappe.throw(_("Give the name of the {0} record to change.").format(_(doctype)))
    return name


def new_document(
    doctype: str, values: dict, name: str | None = None, set_form_filled: list[str] | None = None
) -> Document:
    """A new record of `doctype` with `values`, not saved, once the values are found fit and the
    user may create it. One whose DocType is named by hand is named `name` (see new_name). Values
    for the fields the form fills in itself are set only where `set_form_filled` names them."""
    meta = _creatable_meta(doctype)
    name = new_name(meta, name)
    values = form_filled(meta, checked_fieldname(meta, values), set_form_filled)[0]
    check_values(meta, values, set_form_filled=set_form_filled)
    doc = frappe.new_doc(doctype)
    if name:
        doc.name = name
    set_values(doc, values)
    # Again with the values, for the user permissions on the records it links to.
    if not frappe.has_permission(doctype, "create", doc):
        frappe.throw(_("You are not allowed to create {0}.").format(_(doctype)), frappe.PermissionError)
    check_complete(doc)
    check_not_replacing(doc)
    return doc


def named_by_hand(meta: Meta) -> bool:
    """Whether whoever creates a record of `meta` names it, as for Client Script or Print Format,
    rather than the ERP."""
    return (meta.autoname or "").lower() == "prompt"


def new_name(meta: Meta, name: str | None) -> str | None:
    """The name given for a new record of `meta`, checked, or raise. A DocType whose records are
    named by hand needs one that no record has yet; any other takes none, as the ERP names it."""
    if not named_by_hand(meta):
        if name:
            frappe.throw(_("{0} records are named by the ERP: leave out name.").format(_(meta.name)))
        return None
    if not (name or "").strip():
        frappe.throw(_("{0} records are named by hand: give the new record's name.").format(_(meta.name)))
    name = validate_name(meta.name, name)
    if frappe.db.exists(meta.name, name):
        frappe.throw(
            _("There is already a {0} named {1}: give the new record another name.").format(_(meta.name), name),
            frappe.DuplicateEntryError,
        )
    return name


def check_not_replacing(doc: Document) -> None:
    """Raise if creating `doc` would delete records it replaces, which undoing it wouldn't bring
    back: Frappe deletes the Property Setters already set for the property a new one sets."""
    if doc.doctype != "Property Setter" or not (doc.doc_type and doc.property):
        return
    # What Property Setter.validate deletes (frappe.custom...property_setter.delete_property_setter).
    filters = {"doc_type": doc.doc_type, "property": doc.property}
    if doc.field_name:
        filters["field_name"] = doc.field_name
    if doc.row_name:
        filters["row_name"] = doc.row_name
    if existing := frappe.db.get_value("Property Setter", filters, "name"):
        frappe.throw(
            _("Property Setter {0} already sets this property: change it with update_document instead.").format(
                existing
            )
        )


def custom_fieldname(values: dict) -> str | None:
    """The fieldname a new Custom Field with `values` gets: its form fills it in from the label, as
    custom_ and the label in lowercase, e.g. custom_po_date (Frappe's CustomField.set_fieldname).
    None without a label: a break gets a random one."""
    label = values.get("label") if isinstance(values, dict) else None
    if not isinstance(label, str) or not label.strip():
        return None
    field = frappe.new_doc(CUSTOM_FIELD)
    field.label = label
    field.set_fieldname()
    return field.fieldname


def checked_fieldname(meta: Meta, values: dict) -> dict:
    """`values` for a new record of `meta`, without a Custom Field's fieldname when it is the one
    the field gets (custom_fieldname). Raises when it is another, naming the one it gets."""
    if meta.name != CUSTOM_FIELD or not values.get("fieldname") or not custom_fieldname(values):
        return values
    if problem := fieldname_problem(values):
        frappe.throw(problem)
    return {key: value for key, value in values.items() if key != "fieldname"}


def fieldname_problem(values: dict) -> str | None:
    """Why a new Custom Field can't have the fieldname `values` give it, if it can't."""
    given, made = values.get("fieldname"), custom_fieldname(values)
    if not given or not made or str(given).strip().lower() == made:
        return None
    return _(
        "The ERP names this field {0}, from its label, not {1}: leave out fieldname, and use {0} wherever the "
        "field is used."
    ).format(made, given)


def created_note(doc: Document) -> str | None:
    """What the preview of creating `doc` says it changes besides the record, which undoing it
    leaves: a Custom Field's column, and the field a Workflow adds to its DocType."""
    if doc.doctype == CUSTOM_FIELD and doc.dt:
        if fieldname := doc.fieldname or custom_fieldname(doc.as_dict()):
            return _(
                "It adds the field {0} to {1}, with a column in its table at once. Undoing it deletes the "
                "field, but the column and its data stay until an admin removes them with bench trim-tables."
            ).format(fieldname, _(doc.dt))
        return _(
            "It adds a column to the {0} table at once. Undoing it deletes the field, but the column and "
            "its data stay until an admin removes them with bench trim-tables."
        ).format(_(doc.dt))
    if (
        doc.doctype == "Workflow"
        and doc.document_type
        and doc.workflow_state_field
        and not frappe.get_meta(doc.document_type).has_field(doc.workflow_state_field)
    ):
        return _("It adds a hidden {0} field to {1}, which stays if the Workflow is undone.").format(
            doc.workflow_state_field, _(doc.document_type)
        )
    return None


def removed_note(doc: Document) -> str | None:
    """What the preview of deleting `doc`, or of undoing its create, says stays. Raises for a
    Custom Field that Frappe lets only Administrator delete, such as the one a Workflow adds."""
    if doc.doctype == "Custom Field":
        if doc.owner == "Administrator" and frappe.session.user != "Administrator":
            frappe.throw(
                _("Custom Field {0} was added by Administrator, so only Administrator can delete it.").format(doc.name),
                frappe.PermissionError,
            )
        return _(
            "Its column and data stay in the {0} table until an admin removes them with bench trim-tables."
        ).format(_(doc.dt))
    if doc.doctype == "Workflow" and doc.document_type and doc.workflow_state_field:
        return _("The {0} field of {1} stays.").format(doc.workflow_state_field, _(doc.document_type))
    return None


def check_planned_values(
    doctype: str,
    values: dict,
    name: str | None = None,
    remove_rows: dict | None = None,
    create: bool = False,
    set_form_filled: list[str] | None = None,
) -> None:
    """For a step of a plan whose values use earlier steps' results, raise, listing every problem,
    unless the AI may create or change `doctype`'s records and set each of `values`. A value that
    comes from an earlier step is given as None, so only its field is checked; the step is checked
    in full when it runs."""
    named = set_form_filled
    if create:
        meta = _creatable_meta(doctype)
        check_values(meta, form_filled(meta, values, named)[0], set_form_filled=named)
    elif name is None:
        # The record is one an earlier step makes.
        meta = get_writable_meta(doctype)
        if not frappe.has_permission(doctype, "write"):
            frappe.throw(_("You are not allowed to change {0}.").format(_(doctype)), frappe.PermissionError)
        check_values(meta, form_filled(meta, values, named)[0], remove_rows=remove_rows, set_form_filled=named)
    else:
        doc = writable_document(doctype, record_name(doctype, name), "write")
        check_editable_in_state(doc)
        check_values(doc.meta, form_filled(doc.meta, values, named)[0], doc, remove_rows, named)


def form_filled(meta: Meta, values: dict, set_form_filled: list[str] | None = None) -> tuple[dict, list[str]]:
    """`values` without those given for fields the form fills in itself, read-only, fetched or
    hidden there, but for the fields `set_form_filled` names, and what was left out, as "Series:
    HR-EMP-", for the preview to say. Child rows lose theirs the same way."""
    kept, left_out, _named = _sorted_values(meta, values, set(set_form_filled or ()))
    return kept, left_out


def left_out_note(left_out: list[str]) -> str | None:
    """What a preview says of the values form_filled() left out."""
    if not left_out:
        return None
    return _("Left out, as the form fills them in itself: {0}.").format("; ".join(left_out))


def set_form_filled_note(meta: Meta, values: dict, set_form_filled: list[str] | None) -> str | None:
    """What a preview says of the values set for fields the form fills in itself, which the AI named
    in `set_form_filled`, for the user to see apart before approving them."""
    named = _sorted_values(meta, values, set(set_form_filled or ()))[2]
    if not named:
        return None
    return _("Set, though the form fills them in itself: {0}.").format("; ".join(named))


def _sorted_values(meta: Meta, values: dict, named: set[str]) -> tuple[dict, list[str], list[str]]:
    """`values` without those for fields the form fills in itself that `named` doesn't name, what
    was left out, and what is set for such fields, each as "Label: value", "Table row 2: ..." in a
    child row."""
    kept, left_out, set_named = {}, [], []
    for fieldname, value in values.items():
        df = meta.get_field(fieldname) if isinstance(fieldname, str) else None
        if _filled_by_form(meta, df):
            shown = _("{0}: {1}").format(_(df.label or fieldname), as_text(value))
            if fieldname not in named:
                left_out.append(shown)
                continue
            set_named.append(shown)
        if df and df.fieldtype in table_fields and isinstance(value, list):
            child, rows = frappe.get_meta(df.options), []
            for number, row in enumerate(value, 1):
                if isinstance(row, dict):
                    row, dropped, row_named = _sorted_values(child, row, named)
                    prefix = _("{0} row {1}:").format(_(df.label), number) + " "
                    left_out.extend(prefix + item for item in dropped)
                    set_named.extend(prefix + item for item in row_named)
                rows.append(row)
            value = rows
        kept[fieldname] = value
    return kept, left_out, set_named


def _filled_by_form(meta: Meta, df) -> bool:
    """Whether the form fills the field in itself: one with a value, read-only, fetched or hidden
    there. Never a password, nor a field Crema Settings hides, which are refused as ever."""
    return bool(
        df
        and df.fieldtype not in table_fields
        and df.fieldtype not in no_value_fields
        and df.fieldtype != "Password"
        and df.fieldname not in hidden_fields(meta.name)
        and (df.read_only or df.hidden or df.is_virtual or (df.fetch_from and not df.fetch_if_empty))
    )


def _set_form_filled_problems(meta: Meta, set_form_filled: list[str] | None) -> list[str]:
    """What is wrong with the fields `set_form_filled` names: each must be one of `meta` or of its
    tables. Raises unless the AI may set fields the form fills in at all on this site."""
    if not set_form_filled:
        return []
    if not form_filled_allowed():
        frappe.throw(
            _("You are not allowed to set fields the form fills in itself through the AI assistant."),
            frappe.PermissionError,
        )
    known = _fieldnames(meta)
    for df in meta.get_table_fields():
        known |= _fieldnames(frappe.get_meta(df.options))
    return [
        _("set_form_filled names {0}, which isn't a field of {1} or its tables.").format(fieldname, _(meta.name))
        for fieldname in set_form_filled
        if fieldname not in known
    ]


def _fieldnames(meta: Meta) -> set[str]:
    """The fieldnames of `meta`, but those Crema Settings hides."""
    return {df.fieldname for df in meta.fields} - set(hidden_fields(meta.name))


def _creatable_meta(doctype: str) -> Meta:
    """The meta of `doctype`, or raise unless the user may create its records through the AI."""
    meta = get_writable_meta(doctype)
    if meta.issingle:
        frappe.throw(_("{0} is a settings page: change it with update_document.").format(_(doctype)))
    if meta.in_create or not frappe.has_permission(doctype, "create"):
        frappe.throw(_("You are not allowed to create {0}.").format(_(doctype)), frappe.PermissionError)
    return meta


def changed_document(
    doctype: str,
    name: str,
    values: dict,
    remove_rows: dict | None = None,
    set_form_filled: list[str] | None = None,
) -> tuple[Document, list[tuple[str, str]], list[dict]]:
    """The record with `values` set and `remove_rows` removed, not saved, once they are found fit
    and the user may change it, with what changes as a preview's details and tables. Values for the
    fields the form fills in itself are set only where `set_form_filled` names them."""
    doc = writable_document(doctype, name, "write")
    check_editable_in_state(doc)
    values = form_filled(doc.meta, values, set_form_filled)[0]
    check_values(doc.meta, values, doc, remove_rows, set_form_filled)
    details, tables = changes_preview(doc, values, remove_rows)
    set_values(doc, values, remove_rows)
    check_complete(doc)
    return doc, details, tables


def writable_document(doctype: str, name: str, ptype: str) -> Document:
    """The record, once the user is found to have `ptype` permission on it."""
    get_writable_meta(doctype)
    doc = frappe.get_doc(doctype, name)
    doc.check_permission(ptype)
    return doc


def update_undone(
    before: Document, after: Document, values: dict, remove_rows: dict | None, set_form_filled: list[str] | None = None
) -> dict:
    """The values, remove_rows and set_form_filled of the update that puts `after` back as `before`
    was, for what an update with `values`, `remove_rows` and `set_form_filled` changed: each field's
    old value, and in its child tables, the old values of changed rows, the removed rows added again
    and the added rows removed. Of the fields the form fills in itself, it puts back those the update
    set, and in a row added again, the DocType each of its Dynamic Links names, without which the row
    names nothing."""
    named = list(set_form_filled or ())
    tables = {name for name in values if before.meta.get_field(name).fieldtype in table_fields}
    tables |= set(remove_rows or {})
    undo_values = {name: before.get(name) for name in values if name not in tables}
    undo_remove = {}
    for fieldname in tables:
        child = frappe.get_meta(before.meta.get_field(fieldname).options)
        columns = _undo_columns(child, before.doctype, named)
        link_doctypes = [df.options for df in child.get_dynamic_link_fields() if df.options]
        added_back = _undo_columns(child, before.doctype, [*named, *link_doctypes])
        now = {row.name: row for row in after.get(fieldname)}
        rows = []
        for row in before.get(fieldname):
            if row.name not in now:
                rows.append({df.fieldname: row.get(df.fieldname) for df in added_back})
            elif changed := {
                df.fieldname: row.get(df.fieldname)
                for df in columns
                if not _same(df, now[row.name].get(df.fieldname), row.get(df.fieldname))
            }:
                rows.append({"name": row.name, **changed})
        if rows:
            undo_values[fieldname] = rows
        if added := [name for name in now if name not in {row.name for row in before.get(fieldname)}]:
            undo_remove[fieldname] = added
    undo_named = sorted(_form_filled_given(before.meta, undo_values))
    return {"values": undo_values, "remove_rows": undo_remove or None, "set_form_filled": undo_named or None}


def _undo_columns(child: Meta, parenttype: str, set_form_filled: list[str]) -> list:
    """The fields of a child table's rows an undo puts back: those the user could fill in on the
    form, and of those the form fills in itself, the ones `set_form_filled` names."""
    fields = settable_fields(child, parenttype, set_form_filled).values()
    return [df for df in fields if df.fieldtype not in table_fields]


def _form_filled_given(meta: Meta, values: dict) -> set[str]:
    """The fields the form fills in itself that `values` gives, in the record or its rows."""
    given = set()
    for fieldname, value in values.items():
        df = meta.get_field(fieldname)
        if _filled_by_form(meta, df):
            given.add(fieldname)
        elif df and df.fieldtype in table_fields and isinstance(value, list):
            child = frappe.get_meta(df.options)
            for row in value:
                given |= _form_filled_given(child, {key: item for key, item in row.items() if key != "name"})
    return given


def record_version(doctype: str, name: str) -> str:
    """When the record was last changed, which a confirmation is checked against."""
    return cstr(frappe.db.get_value(doctype, name, "modified"))


def settable_fields(meta: Meta, parenttype: str | None = None, set_form_filled: list[str] | None = None) -> dict:
    """The fields of `meta` the user could fill in on the form, child tables included, by fieldname.
    None that Crema Settings hides, nor tables of hidden DocTypes. With `set_form_filled`, also the
    fields it names that the form fills in itself, read-only, hidden or fetched there, but a table."""
    permlevels = meta.get_permlevel_access("write", parenttype=parenttype)
    hidden, hidden_tables = hidden_fields(meta.name), hidden_doctypes()
    named = set(set_form_filled or ())
    state_field = workflow_state_field(meta.name)
    return {
        df.fieldname: df
        for df in meta.fields
        if (df.fieldtype in table_fields or df.fieldtype not in no_value_fields)
        and df.fieldtype != "Password"
        and not df.is_virtual
        and (
            (df.fieldname in named and df.fieldtype not in table_fields)
            or not (df.read_only or df.hidden or (df.fetch_from and not df.fetch_if_empty))
        )
        and df.permlevel in permlevels
        and df.fieldname not in hidden
        and df.fieldname != state_field
        and not (df.fieldtype in table_fields and df.options in hidden_tables)
    }


def workflow_state_field(doctype: str) -> str | None:
    """The field holding a record's state in its DocType's active Workflow, if it has one. It
    changes only through the workflow's actions (see tools/workflows.py), never as a value the AI
    sets: Frappe would check the move between states, but not the workflow's self-approval rule."""
    workflow = get_workflow_name(doctype)
    return get_workflow_state_field(workflow) if workflow else None


def check_editable_in_state(doc: Document) -> None:
    """Raise unless the user may edit `doc` in its workflow state: where its DocType has an active
    Workflow, a state lets only its Only Allow Edit For role edit the record. The form is read-only
    for anyone else, but Frappe's server doesn't check it, so the record tools do, as the form does:
    a record without a state is in the first one for its docstatus. Taking a workflow action isn't
    an edit, and needs no such role (see tools/workflows.py)."""
    if doc.is_new() or not get_workflow_name(doc.doctype):
        return
    workflow = get_workflow(doc.doctype)
    state = doc.get(workflow.workflow_state_field)
    current = (
        row for row in workflow.states if (row.state == state if state else cint(row.doc_status) == cint(doc.docstatus))
    )
    row = next(current, None)
    if row and row.allow_edit and row.allow_edit not in frappe.get_roles():
        frappe.throw(
            _("You are not allowed to change {0} {1} in its workflow state.").format(_(doc.doctype), doc.name),
            frappe.PermissionError,
        )


def check_values(
    meta: Meta,
    values: dict,
    doc: Document | None = None,
    remove_rows: dict | None = None,
    set_form_filled: list[str] | None = None,
) -> None:
    """Raise, listing every problem, unless the user may set `values` on a new record of `meta` or
    on `doc`, and remove `remove_rows` from it: of the fields the form fills in itself, those
    `set_form_filled` names."""
    if doc and doc.docstatus.is_cancelled():
        frappe.throw(_("A cancelled record can't be changed."))
    submitted = bool(doc and doc.docstatus.is_submitted())
    fields = settable_fields(meta, set_form_filled=set_form_filled)
    problems = _set_form_filled_problems(meta, set_form_filled)

    for fieldname, value in values.items():
        df = fields.get(fieldname)
        if not df:
            problems.append(_cant_set(meta, fieldname))
        elif submitted and not df.allow_on_submit:
            problems.append(_("{0} can't be changed once the record is submitted.").format(_(df.label)))
        elif df.fieldtype in table_fields:
            problems.extend(_check_rows(meta, df, value, doc, submitted, set_form_filled))
        else:
            problems.extend(_check_value(df, value))
            if (
                doc
                and df.set_only_once
                and doc.get(fieldname) not in (None, "")
                and not _same(df, doc.get(fieldname), value)
            ):
                problems.append(_("{0} can only be set when the record is created.").format(_(df.label)))

    for fieldname, names in (remove_rows or {}).items():
        df = fields.get(fieldname)
        if not df or df.fieldtype not in table_fields:
            problems.append(_("{0} is not a child table the user can change.").format(fieldname))
        elif submitted and not df.allow_on_submit:
            problems.append(_("{0} can't be changed once the record is submitted.").format(_(df.label)))
        else:
            rows = {row.name for row in doc.get(fieldname)} if doc else set()
            problems.extend(_("{0} has no row {1}.").format(_(df.label), name) for name in names if name not in rows)

    if problems:
        frappe.throw("\n".join(problems))


def set_values(doc: Document, values: dict, remove_rows: dict | None = None) -> None:
    """Set checked `values` on `doc`. In a child table, a row with a name changes the fields given
    of that row, and one without is added. `remove_rows` deletes rows by name."""
    for fieldname, value in values.items():
        if doc.meta.get_field(fieldname).fieldtype not in table_fields:
            doc.set(fieldname, _stored(value))
            continue
        rows = {row.name: row for row in doc.get(fieldname)}
        for row in value:
            fields = {key: _stored(item) for key, item in row.items() if key != "name"}
            if row.get("name"):
                rows[row["name"]].update(fields)
            else:
                doc.append(fieldname, fields)

    for fieldname, names in (remove_rows or {}).items():
        doc.set(fieldname, [row for row in doc.get(fieldname) if row.name not in set(names)])
        for idx, row in enumerate(doc.get(fieldname), 1):
            row.idx = idx


def check_complete(doc: Document) -> None:
    """Raise unless every required field the user can fill in has a value, in the record and its
    rows, and every link is to a record that exists."""
    missing = []
    for df in settable_fields(doc.meta).values():
        if df.fieldtype not in table_fields:
            if df.reqd and _is_empty(df, doc.get(df.fieldname)):
                missing.append(_(df.label))
            continue
        rows = doc.get(df.fieldname)
        if df.reqd and not rows:
            missing.append(_(df.label))
        child_fields = settable_fields(frappe.get_meta(df.options), parenttype=doc.doctype).values()
        for row in rows:
            missing.extend(
                _("{0} row {1}: {2}").format(_(df.label), row.idx, _(child.label))
                for child in child_fields
                if child.reqd and child.fieldtype not in table_fields and _is_empty(child, row.get(child.fieldname))
            )
    if missing:
        frappe.throw(_("These required values are missing: {0}.").format(", ".join(missing)), frappe.MandatoryError)
    if unnamed := _links_without_doctype(doc):
        frappe.throw("\n".join(unnamed), frappe.LinkValidationError)

    invalid, cancelled = doc.get_invalid_links()
    for row in doc.get_all_children():
        row_invalid, row_cancelled = row.get_invalid_links(is_submittable=doc.meta.is_submittable)
        invalid.extend(row_invalid)
        cancelled.extend(row_cancelled)
    if invalid:
        frappe.throw(_("Could not find {0}").format(", ".join(each[2] for each in invalid)), frappe.LinkValidationError)
    if cancelled:
        frappe.throw(
            _("Cannot link cancelled document: {0}").format(", ".join(each[2] for each in cancelled)),
            frappe.CancelledLinkError,
        )


def _links_without_doctype(doc: Document) -> list[str]:
    """Each Dynamic Link of `doc` and its rows that names a record but not its DocType, saying to
    give the DocType with it, and to name it in set_form_filled where the form fills it in itself.
    Frappe would refuse it only as "Reference Document must be set first"."""
    problems = []
    for record in (doc, *doc.get_all_children()):
        prefix = ""
        if record is not doc:
            table = doc.meta.get_field(record.parentfield)
            prefix = _("{0} row {1}:").format(_(table.label), record.idx) + " "
        for df in record.meta.get_dynamic_link_fields():
            if df.options and record.get(df.fieldname) and not record.get(df.options):
                problem = _("{0} needs {1} ({2}), the DocType of the record it names: give {2} with it.")
                if _filled_by_form(record.meta, record.meta.get_field(df.options)):
                    problem = _(
                        "{0} needs {1} ({2}), the DocType of the record it names, which the form fills in "
                        "itself: give {2} with it, and name it in set_form_filled."
                    )
                problems.append(prefix + problem.format(_(df.label), _(record.meta.get_label(df.options)), df.options))
    return problems


def values_preview(meta: Meta, values: dict) -> tuple[list[tuple[str, str]], list[dict]]:
    """A new record's values, as a preview's details and tables."""
    details, tables = [], []
    for fieldname, value in values.items():
        df = meta.get_field(fieldname)
        if df.fieldtype not in table_fields:
            details.append((_(df.label), display_value(df, value)))
            continue
        child = frappe.get_meta(df.options)
        columns = [child.get_field(key) for key in dict.fromkeys(key for row in value for key in row)]
        rows = [[display_value(column, row.get(column.fieldname)) for column in columns] for row in value]
        tables.append(make_table(_(df.label), [_(column.label) for column in columns], rows))
    return details, tables


def changes_preview(
    doc: Document, values: dict, remove_rows: dict | None = None
) -> tuple[list[tuple[str, str]], list[dict]]:
    """What checked `values` and `remove_rows` would change on `doc`, before they are set, as a
    preview's details ("Open → Closed") and tables. Raises if nothing would change."""
    details, tables = [], []
    for fieldname, value in values.items():
        df = doc.meta.get_field(fieldname)
        if df.fieldtype not in table_fields and not _same(df, doc.get(fieldname), value):
            details.append((_(df.label), f"{_shown(df, doc.get(fieldname))} → {_shown(df, value)}"))

    table_fieldnames = {df.fieldname for df in doc.meta.get_table_fields()}
    for fieldname in dict.fromkeys([*(f for f in values if f in table_fieldnames), *(remove_rows or {})]):
        if table := _rows_preview(doc, fieldname, values.get(fieldname) or [], (remove_rows or {}).get(fieldname, [])):
            tables.append(table)

    if not details and not tables:
        frappe.throw(_("Nothing would change: the record already has these values."), NothingToChange)
    return details, tables


def _rows_preview(doc: Document, fieldname: str, rows: list[dict], removed: list[str]) -> dict | None:
    """The changes to one child table: rows changed, added and removed."""
    child = frappe.get_meta(doc.meta.get_field(fieldname).options)
    existing = {row.name: row for row in doc.get(fieldname)}
    columns = [child.get_field(key) for key in dict.fromkeys(key for row in rows for key in row if key != "name")]
    lines = []
    for row in rows:
        if not row.get("name"):
            lines.append([_("New"), *(_shown(column, row.get(column.fieldname)) for column in columns)])
            continue
        before = existing[row["name"]]
        cells = [
            f"{_shown(column, before.get(column.fieldname))} → {_shown(column, row[column.fieldname])}"
            if column.fieldname in row and not _same(column, before.get(column.fieldname), row[column.fieldname])
            else ""
            for column in columns
        ]
        if any(cells):
            lines.append([f"#{before.idx}", *cells])
    lines.extend([_("#{0} removed").format(existing[name].idx), *("" for _column in columns)] for name in removed)
    if not lines:
        return None
    label = _(doc.meta.get_field(fieldname).label)
    return make_table(label, [_("Row"), *(_(column.label) for column in columns)], lines)


def _check_value(df, value: Any, prefix: str = "") -> list[str]:
    """What is wrong with `value` for the field `df`, if anything."""
    label = prefix + _(df.label)
    if not isinstance(value, SCALAR_TYPES):
        return [_("{0} takes a single value.").format(label)]
    if value in (None, ""):
        return []
    if df.fieldtype == "Check" and value not in (0, 1, True, False):
        return [_("{0} is a checkbox: give true or false.").format(label)]
    if df.fieldtype in NUMBER_TYPES and not _is_number(value):
        return [_("{0} takes a number.").format(label)]
    if df.fieldtype == "Select":
        options = [option for option in (df.options or "").split("\n") if option]
        if options and cstr(value) not in options:
            return [_("{0} must be one of: {1}.").format(label, ", ".join(options))]
    if df.fieldtype in ("Date", "Datetime"):
        try:
            getdate(value) if df.fieldtype == "Date" else get_datetime(value)
        except Exception:
            return [_("{0} takes a date, such as 2026-10-15.").format(label)]
    return []


def _check_rows(
    meta: Meta, df, rows: Any, doc: Document | None, submitted: bool, set_form_filled: list[str] | None = None
) -> list[str]:
    """What is wrong with the rows given for the child table `df`, if anything."""
    label = _(df.label)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return [_("{0} takes a list of rows, each an object of its fields.").format(label)]
    child = frappe.get_meta(df.options)
    fields = settable_fields(child, parenttype=meta.name, set_form_filled=set_form_filled)
    existing = {row.name for row in doc.get(df.fieldname)} if doc else set()
    problems = []
    for number, row in enumerate(rows, 1):
        prefix = _("{0} row {1}:").format(label, number) + " "
        if row.get("name") is not None and row["name"] not in existing:
            problems.append(_("{0} has no row {1}.").format(label, row["name"]))
            continue
        for fieldname, value in row.items():
            field = fields.get(fieldname)
            if fieldname == "name":
                continue
            if not field or field.fieldtype in table_fields:
                problems.append(prefix + _cant_set(child, fieldname, parenttype=meta.name))
            elif submitted and not field.allow_on_submit:
                problems.append(prefix + _("{0} can't be changed once the record is submitted.").format(_(field.label)))
            else:
                problems.extend(_check_value(field, value, prefix))
    return problems


def _cant_set(meta: Meta, fieldname: str, parenttype: str | None = None) -> str:
    """Why the AI may not set the field. One the form fills in itself is left out before this (see
    form_filled)."""
    df = meta.get_field(fieldname)
    if not (
        (df and (df.fieldtype in table_fields or df.fieldtype not in no_value_fields)) or fieldname in default_fields
    ):
        return _("{0} has no field {1}.").format(meta.name, fieldname)
    # Standard fields, passwords and the fields Crema Settings hides: never set, and nothing more said.
    if not df or df.fieldtype == "Password" or fieldname in hidden_fields(meta.name):
        return _("{0} can't be set through the AI assistant.").format(fieldname)
    if fieldname == workflow_state_field(meta.name):
        return _("{0} changes only through its workflow's actions (apply_workflow_action).").format(fieldname)
    if df.permlevel not in meta.get_permlevel_access("write", parenttype=parenttype):
        return _("You are not allowed to set {0} ({1}).").format(_(df.label or fieldname), fieldname)
    return _("{0} can't be set through the AI assistant.").format(fieldname)


def _same(df, before: Any, after: Any) -> bool:
    """Whether a field's value would stay as it is."""
    if before in (None, "") and after in (None, ""):
        return True
    if df.fieldtype in NUMBER_TYPES or df.fieldtype == "Check":
        return _is_number(after) and flt(before) == flt(after)
    if df.fieldtype in ("Date", "Datetime") and before and after:
        try:
            return get_datetime(before) == get_datetime(after)
        except Exception:
            return False
    return cstr(before) == cstr(after)


def _shown(df, value: Any) -> str:
    return display_value(df, _stored(value)) or EMPTY


def _stored(value: Any) -> Any:
    """A value as Frappe stores it: a checkbox as 0 or 1."""
    return cint(value) if isinstance(value, bool) else value


def _is_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def _is_empty(df, value: Any) -> bool:
    if df.fieldtype == "Check":
        return False
    return value in (None, "") or (isinstance(value, str) and not strip_html(value).strip())
