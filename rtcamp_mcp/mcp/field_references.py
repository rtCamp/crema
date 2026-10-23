"""
The fields a setup plan's changes refer to, checked before the plan is saved (see
setup_proposals.site_states).

Frappe saves a Custom Field inserted after a field its DocType doesn't have, a Property Setter for a
field that isn't there, and a script or condition that uses one, without a word: the field ends up
last, the setter does nothing, and the script fails or does nothing when it runs. So each change
still to be applied is checked against the fields its DocType will have by then: those it has on the
site, and those the plan's earlier changes add: a Custom Field's by the fieldname it has once it is
there, applied or found on the site, else by the one the ERP will give it (changes.custom_fieldname).
Each field it refers to that won't be there is a problem, which names the closest field that will be.
Once a Custom Field is made, setup_runs.use_made_field has the plan's later changes use the name it
was made with, if another (about_doctype, with_field_renamed).

A change is about the DocTypes its record links to as DocTypes: a Custom Field's dt, a Property
Setter's doc_type, a Client Script's dt, a Server Script's reference_doctype, a Notification's
document_type. The fields it refers to are:
- those a field's properties name (FIELD_PROPERTIES), set on a Custom Field or by a Property Setter,
  and the field a Property Setter is for;
- in its scripts, conditions and templates, doc.X and frm.doc.X, and the fields named to the form's
  methods, such as frm.set_value("X", ...), which may be of the DocType's child tables too.
A Custom Field given a fieldname the ERP won't give it is a problem (changes.fieldname_problem), even
where the user may not make it yet, and so, anywhere in a change, is that fieldname, naming the one
the field will have, and a custom_ name that no DocType has and no earlier change adds.

A script's doc that is another record, such as one it fetches, is checked as the script's DocType's:
the guides tell the AI to call other records something else.
"""

import difflib
import re
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.model import child_table_fields, default_fields, optional_fields
from frappe.model.document import Document

from rtcamp_mcp.mcp.changes import CUSTOM_FIELD, custom_fieldname, fieldname_problem

PROPERTY_SETTER = "Property Setter"
# The properties of a field that name other fields of its DocType: insert_after and the link field
# of fetch_from name one; a depends_on is a field, or a condition (eval:doc.X).
FIELD_PROPERTIES = (
    "insert_after",
    "fetch_from",
    "depends_on",
    "mandatory_depends_on",
    "read_only_depends_on",
    "collapsible_depends_on",
)
NAME = r"[A-Za-z_]\w*"
# doc.X and frm.doc.X, but not a call of the record's methods, e.g. doc.save().
DOC_FIELD = re.compile(rf"(?:(?<![\w.])|(?<=frm\.))doc\.({NAME})\b(?!\s*\()")
# A field named to the form's methods, or to a record's get and set.
FORM_CALL = re.compile(
    r"\b(?:(?:cur_)?frm\.(?:set_value|toggle_reqd|toggle_display|toggle_enable|set_df_property|refresh_field"
    rf"|set_query|get_field|get_docfield)|doc\.(?:get|set|has_value_changed))\(\s*['\"]({NAME})['\"]"
)
MODEL_SET_VALUE = re.compile(rf"\bfrappe\.model\.set_value\(\s*[^,()]+,\s*[^,()]+,\s*['\"]({NAME})['\"]")
FIELDS_DICT = re.compile(rf"\bfields_dict(?:\.({NAME})|\[\s*['\"]({NAME})['\"]\s*\])")
CUSTOM_NAME = re.compile(r"\bcustom_\w+")
# What doc.X may be besides a field: the record's own attributes and methods.
NOT_FIELDS = {*default_fields, *child_table_fields, *optional_fields, *dir(Document), "flags", "meta"}


@dataclass
class PlanFields:
    """The fields a plan's changes add, by DocType, as far as the changes counted in go; and the
    names the plan uses for fields that have others, each with the one it has: a fieldname the plan
    gives a Custom Field that the ERP won't, or the one the ERP would that the field, once there,
    doesn't have, with the change that adds it."""

    added: dict[str, set[str]] = field(default_factory=dict)
    renamed: dict[str, tuple[str, str | None]] = field(default_factory=dict)

    def add(self, tool: str, arguments: dict, record: str | None = None, change: str | None = None) -> None:
        """Count in the field a change adds: a Custom Field's, by the fieldname of its `record`
        once it is there (made, or there already), else by the one the ERP will give it; or the
        state field of a Workflow."""
        if tool != "create_document":
            return
        values = _values(arguments)
        if arguments.get("doctype") == CUSTOM_FIELD:
            doctype, fieldname = values.get("dt"), custom_fieldname(values)
            if record and (made := made_fieldname(record)):
                if fieldname and fieldname != made:
                    self.renamed[fieldname] = (made, change)
                fieldname = made
        elif arguments.get("doctype") == "Workflow":
            doctype, fieldname = values.get("document_type"), values.get("workflow_state_field")
        else:
            return
        if isinstance(doctype, str) and isinstance(fieldname, str) and fieldname:
            self.added.setdefault(doctype, set()).add(fieldname)


def plan_fields(changes: list[tuple[str, dict]]) -> PlanFields:
    """What a plan's changes, as (tool, arguments), would add, before any is counted in: the
    fieldnames given to Custom Fields that the ERP won't use, with the ones it will."""
    fields = PlanFields()
    for tool, arguments in changes:
        values = _values(arguments)
        given = values.get("fieldname")
        if tool == "create_document" and arguments.get("doctype") == CUSTOM_FIELD and isinstance(given, str):
            made = custom_fieldname(values)
            if made and given.strip().lower() != made:
                fields.renamed[given.strip()] = (made, None)
    return fields


def made_fieldname(record: str) -> str | None:
    """The fieldname a Custom Field that is there has, by its record's name."""
    return frappe.db.get_value(CUSTOM_FIELD, record, "fieldname")


def about_doctype(arguments: dict, doctype: str) -> bool:
    """Whether a change is about `doctype` (see subjects), or a DocType it is a child table of."""
    name = arguments.get("doctype")
    meta = frappe.get_meta(name) if isinstance(name, str) and frappe.db.exists("DocType", name) else None
    for subject in subjects(meta, _values(arguments), arguments.get("name")) if meta else []:
        if subject == doctype or doctype in {df.options for df in frappe.get_meta(subject).get_table_fields()}:
            return True
    return False


def with_field_renamed(arguments: dict, old: str, new: str) -> dict:
    """A change's arguments with field `old` called `new`: as a word in any text, and as a key."""
    word = re.compile(rf"\b{re.escape(old)}\b")

    def renamed(value):
        if isinstance(value, str):
            return word.sub(new, value)
        if isinstance(value, dict):
            return {(new if key == old else key): renamed(item) for key, item in value.items()}
        if isinstance(value, list):
            return [renamed(item) for item in value]
        return value

    return renamed(arguments)


def field_problems(tool: str, arguments: dict, fields: PlanFields) -> list[str]:
    """What is wrong with the fields a change refers to, each said once: those its DocType won't
    have when it is applied, given the fields the plan's earlier changes add."""
    doctype = arguments.get("doctype")
    if not isinstance(doctype, str) or not frappe.db.exists("DocType", doctype):
        return []
    values = _values(arguments)
    # A Custom Field's own fieldname, which changes.checked_fieldname checks.
    own = custom_fieldname(values) if tool == "create_document" and doctype == CUSTOM_FIELD else None
    texts = list(_texts({key: value for key, value in values.items() if not (own and key == "fieldname")}))
    problems: dict[str, str] = {}
    if own and (problem := fieldname_problem(values)):
        problems[values["fieldname"]] = problem

    about = subjects(frappe.get_meta(doctype), values, arguments.get("name"))
    if about:
        own_fields = set().union(*(field_names(subject, fields) for subject in about)) | {own} - {None}
        all_fields = set().union(*(field_names(subject, fields, tables=True) for subject in about)) | own_fields
        for name in _named_by_properties(doctype, values):
            if name not in own_fields and name not in problems:
                problems[name] = _unknown(name, about, own_fields, fields)
        for name, target, standard in _fetched(about, values):
            known = field_names(target, fields) | (set(default_fields) if standard else set())
            if name not in known and name not in problems:
                problems[name] = _unknown(name, [target], known, fields)
        for name in _named_in_code(texts):
            if name not in all_fields and name not in problems:
                problems[name] = _unknown(name, about, all_fields, fields)

    names = "|".join(re.escape(name) for name in fields.renamed)
    renamed = re.compile(rf"\b({names})\b") if names else None
    custom = {name for text in texts for name in CUSTOM_NAME.findall(text)}
    known = _site_fields(custom) | set().union(*fields.added.values()) | {own} - {None}
    for text in texts:
        for name in renamed.findall(text) if renamed else []:
            problems.setdefault(name, _unknown(name, about, set(), fields))
        for name in CUSTOM_NAME.findall(text):
            if name not in known and name not in problems:
                close = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.6)
                problems[name] = _("No DocType has a field {0}, and no earlier change adds one.{1}").format(
                    name, _did_you_mean(close)
                )
    return list(problems.values())


def field_names(doctype: str, fields: PlanFields, tables: bool = False) -> set[str]:
    """The fields `doctype` will have: its own, and those the plan's changes counted in add; with
    `tables`, its child tables' too."""
    if not frappe.db.exists("DocType", doctype):
        return set()
    meta = frappe.get_meta(doctype)
    names = {df.fieldname for df in meta.fields} | fields.added.get(doctype, set())
    if tables:
        for df in meta.get_table_fields():
            names |= field_names(df.options, fields)
    return names


def subjects(meta, values: dict, name) -> list[str]:
    """The DocTypes a record is about: those its Links to DocType name, as a Custom Field's dt or a
    Server Script's reference_doctype, given in `values` or else on the record changed."""
    links = [df.fieldname for df in meta.fields if df.fieldtype == "Link" and df.options == "DocType"]
    found = [values.get(link) for link in links if values.get(link)]
    if not found and links and isinstance(name, str) and not meta.issingle and frappe.db.exists(meta.name, name):
        found = [value for value in frappe.db.get_value(meta.name, name, links, as_dict=True).values() if value]
    return [item for item in dict.fromkeys(found) if isinstance(item, str) and frappe.db.exists("DocType", item)]


def _named_by_properties(doctype: str, values: dict) -> list[str]:
    """The fields a change's field properties name, but fetch_from's: a Custom Field's, or the one a
    Property Setter is for, and the property it sets."""
    properties = {key: values.get(key) for key in FIELD_PROPERTIES}
    names = []
    if doctype == PROPERTY_SETTER:
        names.append(values.get("field_name"))
        if values.get("property") in FIELD_PROPERTIES:
            properties[values["property"]] = values.get("value")
    for key, value in properties.items():
        if not isinstance(value, str) or not value.strip() or key == "fetch_from":
            continue
        value = value.strip()
        # A condition's fields are found with the code's; insert_after may append the field last.
        if re.fullmatch(NAME, value) and value != "append":
            names.append(value)
    return [name for name in names if isinstance(name, str) and name]


def _fetched(doctypes: list[str], values: dict) -> list[tuple[str, str, bool]]:
    """The fields fetch_from names, link_field.field, each with the DocType it must be of and
    whether it may be one of that DocType's standard fields, such as name or owner: the link field
    of the change's DocTypes, which may not, and the field of the DocType it links to, when known,
    which may."""
    fetch_from = values.get("fetch_from")
    if values.get("property") == "fetch_from":
        fetch_from = values.get("value")
    if not isinstance(fetch_from, str) or "." not in fetch_from:
        return []
    link, fetched = (part.strip() for part in fetch_from.split(".", 1))
    names = [(link, doctype, False) for doctype in doctypes[:1]]
    df = frappe.get_meta(doctypes[0]).get_field(link) if doctypes else None
    if df and df.fieldtype == "Link" and df.options:
        names.append((fetched, df.options, True))
    return names


def _named_in_code(texts: list[str]) -> list[str]:
    """The fields scripts, conditions and templates use: doc.X and frm.doc.X, and those named to
    the form's methods."""
    names = []
    for text in texts:
        names += [name for name in DOC_FIELD.findall(text) if name not in NOT_FIELDS and not name.startswith("_")]
        names += FORM_CALL.findall(text) + MODEL_SET_VALUE.findall(text)
        names += [dotted or quoted for dotted, quoted in FIELDS_DICT.findall(text)]
    return list(dict.fromkeys(names))


def _unknown(name: str, doctypes: list[str], known: set[str], fields: PlanFields) -> str:
    """Why a change can't refer to field `name`, with the field it may mean."""
    if name in fields.renamed:
        made, change = fields.renamed[name]
        if change:
            return _("{0} isn't the name of the field {1} adds: it is {2}. Use {2}.").format(name, change, made)
        return _("{0} won't be a field: the ERP names it {1}, from its label. Use {1}.").format(name, made)
    close = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.6)
    return _("{0} isn't a field of {1}, and no earlier change adds it.{2}").format(
        name, ", ".join(_(doctype) for doctype in doctypes), _did_you_mean(close)
    )


def _did_you_mean(close: list[str]) -> str:
    return " " + _("Did you mean {0}?").format(close[0]) if close else ""


def _site_fields(names: set[str]) -> set[str]:
    """Which of `names` a DocType on the site has as a field."""
    if not names:
        return set()
    # Only whether a DocType has a field by that name, which describe_doctype tells: no record's data.
    standard = frappe.get_all("DocField", filters={"fieldname": ("in", list(names))}, pluck="fieldname")
    custom = frappe.get_all(CUSTOM_FIELD, filters={"fieldname": ("in", list(names))}, pluck="fieldname")
    return set(standard) | set(custom)


def _values(arguments: dict) -> dict:
    values = arguments.get("values")
    return values if isinstance(values, dict) else {}


def _texts(value) -> list[str]:
    """Every text in `value`, in its lists and dicts too."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return []
