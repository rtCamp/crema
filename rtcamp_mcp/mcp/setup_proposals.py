"""
Saving a setup plan the AI proposes or revises (see setup_plans.py): what the call gives, merged with
what the plan has, checked as a whole, then saved.

A call gives the plan's details, its requirements, its sections in the order they are applied, and
its steps; revising a plan, only what changes. A requirement or a step given with the ID of one the
plan has replaces it, and any other is added. Sections, when given, are the plan's whole list, in
order. A step's changes are matched by their place in it: one that is applied stays as it is, and
the others may be changed, added or removed. A dropped step stays in the plan, its changes skipped.

The plan is checked as a whole before any of it is saved: each step as its DocType checks it, in the
plan as it will be (CremaSetupStep.check_in_plan), and each step done by hand the call gives as a
guide to follow (validate_guide), then, in the order they are applied, each change still to be
applied as its tool checks it, on the site as it is now (site_states). Every problem is listed at
once, by the change it is in, e.g. "S-07.2: ...". What each change would do there is kept on its row
as its site_state: make a record (New), change one (Change), or nothing, as the record is there
already with its values (Exists), which is then never applied. A change that uses a record an
earlier change makes is checked as far as it can be before that record is made, as a step of a
plans.py plan is. A change to a DocType the user may not change yet is left unchecked, its
site_state empty: it is among the plan's prerequisites (setup_runs.plan_prerequisites), and is
checked when the plan is saved again, and when its section is applied.
"""

import json
import re
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.model import no_value_fields, table_fields
from frappe.model.document import Document
from frappe.model.meta import Meta

from rtcamp_mcp.mcp.access import arguments_schema, check_arguments, with_message
from rtcamp_mcp.mcp.changes import (
    CUSTOM_FIELD,
    NothingToChange,
    check_planned_values,
    checked_fieldname,
    custom_fieldname,
    form_filled,
    named_by_hand,
    record_name,
)
from rtcamp_mcp.mcp.field_references import field_problems, made_fieldname, plan_fields
from rtcamp_mcp.mcp.preview import make_preview, make_table, record_of
from rtcamp_mcp.mcp.query import get_meta_for_mcp
from rtcamp_mcp.mcp.setup_plans import (
    APPLIED,
    CHANGE,
    FAILED,
    PROPOSED,
    REFERENCE,
    SITE_CHANGE,
    SITE_EXISTS,
    SITE_NEW,
    SKIPPED,
    change_tools,
    map_strings,
    references,
    same_arguments,
    with_create_defaults,
)
from rtcamp_mcp.mcp.setup_runs import (
    label,
    plan_prerequisites,
    plan_steps,
    prerequisites_text,
    section_states,
    step_status,
)
from rtcamp_mcp.mcp.tool import MCPTool
from rtcamp_mcp.utils.contants import SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE

# The plan's own fields a call may give.
PLAN_FIELDS = ("title", "client", "domain", "summary")


@dataclass
class Proposal:
    """A plan as a call proposes it, none of it saved yet."""

    plan: Document
    # Every step of the plan, in the order they are applied.
    steps: list
    # The IDs of the steps the call gives or drops.
    touched: set[str] = field(default_factory=set)


def propose(
    plan: str | None = None,
    title: str | None = None,
    client: str | None = None,
    domain: str | None = None,
    summary: str | None = None,
    requirements: list[dict] | None = None,
    sections: list[dict] | None = None,
    steps: list[dict] | None = None,
    drop_steps: list[str] | None = None,
) -> Proposal:
    """The plan as the call proposes it: a new one, or `plan` revised. Raises if what the call gives
    can't be merged with the plan, such as a change to a change that is applied."""
    doc = plan_to_change(plan)
    doc.update(
        {
            key: value
            for key, value in zip(PLAN_FIELDS, (title, client, domain, summary), strict=True)
            if value is not None
        }
    )
    if not (doc.title or "").strip():
        frappe.throw(_("Give the plan a title."))
    doc.check_title()
    listed = {row.requirement_id: row for row in doc.requirements}
    for item in requirements or []:
        if row := listed.get(item["requirement_id"].strip()):
            row.update(item)
        else:
            # Copies: Frappe adds to the rows it is given, which are the call's arguments.
            listed[item["requirement_id"].strip()] = doc.append("requirements", dict(item))
    if sections is not None:
        doc.set("sections", [dict(item) for item in sections])
    doc.check_lists()

    saved = {step.step_id: step for step in plan_steps(doc.name)} if plan else {}
    running = (
        [item["section"] for item in section_states(plan, list(saved.values())) if item["running"]] if plan else []
    )
    if running:
        frappe.throw(_("Section {0} is being applied: change the plan once it is done.").format(running[0]))
    touched = merge_steps(saved, steps or [])
    touched |= drop(saved, drop_steps or [], touched)
    order = [row.section for row in doc.sections]
    ordered = sorted(
        saved.values(),
        key=lambda step: (order.index(step.section) if step.section in order else len(order), step.position),
    )
    return Proposal(doc, ordered, touched)


def plan_to_change(plan: str | None) -> Document:
    """The plan the call revises, or a new one, once the user is found to be allowed to."""
    if plan is None:
        if not frappe.has_permission(SETUP_PLAN_DOCTYPE, "create"):
            frappe.throw(_("You are not allowed to create setup plans."), frappe.PermissionError)
        return frappe.new_doc(SETUP_PLAN_DOCTYPE)
    doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, plan)
    doc.check_permission("write")
    return doc


def merge_steps(saved: dict, given: list[dict]) -> set[str]:
    """Merge the steps the call gives into the plan's, `saved`, by step ID, and return their IDs. A
    new step without a position comes after the plan's steps, in the order given."""
    ids = [item["step_id"].strip() for item in given]
    if twice := sorted({step_id for step_id in ids if ids.count(step_id) > 1}):
        frappe.throw(_("Steps {0} are given twice.").format(", ".join(twice)))
    last = max((step.position for step in saved.values()), default=0)
    for number, (step_id, item) in enumerate(zip(ids, given, strict=True), 1):
        step = saved.get(step_id)
        if step is None:
            if not frappe.has_permission(SETUP_STEP_DOCTYPE, "create"):
                frappe.throw(_("You are not allowed to create setup plans."), frappe.PermissionError)
            step = frappe.new_doc(SETUP_STEP_DOCTYPE)
        else:
            step.check_permission("write")
        position = item.get("position")
        if position is None:
            position = last + number if step.is_new() else step.position
        merge_step(step, {**item, "step_id": step_id, "position": position})
        saved[step_id] = step
    return set(ids)


def merge_step(step: Document, item: dict) -> None:
    """Set what the call gives of a step on it. Its changes are matched by their place: one that is
    applied stays as it is, and any other takes what is given, proposed again if it differs."""
    placed = (item["section"].strip(), item["kind"], item.get("target_doctype"))
    if any(row.status == APPLIED for row in step.changes) and placed != (step.section, step.kind, step.target_doctype):
        frappe.throw(_("Step {0} has changes that are applied: revert them first.").format(step.step_id))
    step.update(
        {
            "step_id": item["step_id"],
            "section": item["section"].strip(),
            "position": item["position"],
            "kind": item["kind"],
            "summary": item["summary"],
            "target_doctype": item.get("target_doctype"),
            "requirement_ids": ", ".join(item.get("requirement_ids") or []),
            "instructions": item.get("instructions"),
        }
    )
    rows, given = list(step.changes), item.get("changes") or []
    for number, change in enumerate(given, 1):
        arguments = with_create_defaults(change["tool"], step.target_doctype, deepcopy(change["arguments"]))
        values = {
            "tool": change["tool"],
            "requirement_id": change.get("requirement_id"),
            "arguments": json.dumps(arguments, indent=1, ensure_ascii=False),
        }
        row = rows[number - 1] if number <= len(rows) else None
        same = row is not None and row.tool == values["tool"] and same_arguments(row.arguments, values["arguments"])
        if row is None:
            step.append("changes", {**values, "status": PROPOSED})
        elif row.status == APPLIED and not same:
            frappe.throw(_applied(row, step))
        elif row.status == SKIPPED or not same:
            row.update({**values, "status": PROPOSED, "error": None, "result_name": None, "change_id": None})
        else:
            row.requirement_id = values["requirement_id"]
    for row in rows[len(given) :]:
        if row.status == APPLIED:
            frappe.throw(_applied(row, step))
        step.remove(row)
    for idx, row in enumerate(step.changes, 1):
        row.idx = idx
    if not any(row.status == FAILED for row in step.changes):
        step.error = None
    step.status = PROPOSED
    step.status = step_status(step)


def _applied(row, step: Document) -> str:
    return _("Change {0} of step {1} is applied: revert it before changing or removing it.").format(
        row.idx, step.step_id
    )


def drop(saved: dict, step_ids: list[str], given: set[str]) -> set[str]:
    """Skip the changes of the steps the call drops, but for those applied, and return their IDs."""
    step_ids = {step_id.strip() for step_id in step_ids}
    if both := sorted(step_ids & given):
        frappe.throw(_("Steps {0} are both given and dropped.").format(", ".join(both)))
    if unknown := sorted(step_ids - set(saved)):
        frappe.throw(_("The plan has no steps {0} to drop.").format(", ".join(unknown)))
    for step_id in step_ids:
        step = saved[step_id]
        step.check_permission("write")
        for row in step.changes:
            if row.status != APPLIED:
                row.status = SKIPPED
        step.status = SKIPPED
        step.status = step_status(step)
    return step_ids


# Checking a plan


def check_proposal(proposal: Proposal) -> dict:
    """Raise, listing every problem, unless the plan may be saved as proposed, and return what each
    change still to be applied would do on the site (site_states)."""
    sections = [row.section for row in proposal.plan.sections]
    ids = {row.requirement_id for row in proposal.plan.requirements}
    steps = {
        step.step_id: frappe._dict(
            section=step.section, position=step.position, kind=step.kind, status=step.status, changes=len(step.changes)
        )
        for step in proposal.steps
    }
    problems = []
    for step in proposal.steps:
        try:
            step.check_in_plan(sections, ids, steps)
            # Only those the call gives: a step saved before is held to it once it is revised.
            if step.step_id in proposal.touched:
                step.validate_guide()
        except frappe.ValidationError as e:
            problems.append(str(with_message(e)))
    if problems:
        frappe.throw("\n".join(problems))
    return site_states(proposal.steps)


def site_states(steps: list) -> dict[tuple[str, int], tuple[str, str | None]]:
    """What each change still to be applied would do on the site as it is now, checked in the order
    they are applied, as {(step ID, change number): (site_state, the record there already, for
    Exists)}. One to a DocType the user may not change yet is left unchecked (""). Raises, naming
    each change that can't be made, e.g. "S-07.2: ...", with every problem at once."""
    tools = change_tools()
    by_id = {step.step_id: step for step in steps}
    # The records changes make that are there, applied or there already, which later ones may use.
    there: dict[tuple[str, int], str] = {}
    # The records named before they are made, by the change that makes each.
    named: dict[tuple[str, str], str] = {}
    changes = [(step, row) for step in steps if step.kind == CHANGE for row in step.changes if row.status != SKIPPED]
    # The fields the changes add, counted in as they are checked, which later ones may use.
    fields = plan_fields([(row.tool, frappe.parse_json(row.arguments)) for _step, row in changes])
    states, problems, denied = {}, [], False
    for step, row in changes:
        key = (step.step_id, row.idx)
        arguments = frappe.parse_json(row.arguments)
        if row.status == APPLIED:
            there[key] = row.result_name
        else:
            states[key] = ("", None)
            tool = tools[row.tool]
            try:
                # One the user may not make yet is left unchecked; its fields are checked all the same.
                if may_make(tool, arguments):
                    states[key] = change_state(tool, step, row, by_id, there, named)
            # A name already taken is a NameError, which isn't a ValidationError.
            except (frappe.ValidationError, frappe.PermissionError, frappe.NameError) as e:
                denied = denied or isinstance(e, frappe.PermissionError)
                problems.append(f"{label(step, row)}: {with_message(e)}")
            problems.extend(f"{label(step, row)}: {problem}" for problem in field_problems(row.tool, arguments, fields))
            if states[key][1]:
                there[key] = states[key][1]
        # A field is counted in by its name on the site once it is there, else by the one it will get.
        fields.add(row.tool, arguments, there.get(key), label(step, row))
    if problems:
        # A Custom Field's fieldname is checked both as its tool checks it and with the fields.
        problems = list(dict.fromkeys(problems))
        frappe.throw("\n".join(problems), frappe.PermissionError if denied else frappe.ValidationError)
    return states


def may_make(tool: MCPTool, arguments: dict) -> bool:
    """Whether the user has the permissions the change needs (MCPTool.permissions_needed)."""
    return all(frappe.has_permission(doctype, ptype) for doctype, ptype in tool.permissions_needed(**arguments))


def change_state(tool: MCPTool, step, row, by_id: dict, there: dict, named: dict) -> tuple[str, str | None]:
    """What a change would do on the site, once checked as its tool checks it: its site_state, and
    for Exists, the record there."""
    arguments = frappe.parse_json(row.arguments)
    check_arguments(arguments_schema(tool), arguments)
    for step_id, number in references(arguments):
        used = by_id[step_id].changes[(number or 1) - 1]
        if used.status == SKIPPED and (step_id, used.idx) not in there:
            frappe.throw(_("{0} is skipped, so the record it makes isn't there.").format(label(by_id[step_id], used)))
    arguments = map_strings(
        arguments, lambda text: REFERENCE.sub(lambda match: known_value(match, by_id, there) or match[0], text)
    )
    creates = row.tool == "create_document"
    if references(arguments):
        # It uses a record an earlier change makes, which isn't there yet.
        tool.check_planned(**map_strings(arguments, lambda text: None if REFERENCE.search(text) else text))
        return (SITE_NEW if creates else SITE_CHANGE), None
    if creates:
        return create_state(tool, label(step, row), arguments, named)
    try:
        tool.preview(**arguments)
    except NothingToChange:
        return SITE_EXISTS, record_name(arguments["doctype"], arguments.get("name"))
    return SITE_CHANGE, None


def known_value(match: re.Match, by_id: dict, there: dict) -> str | None:
    """What a reference to an earlier step's record stands for, when it is known before that step
    runs: the record's DocType, or its name when it is there, or the change updates it."""
    step_id, number, key = match.groups()
    step = by_id[step_id]
    row = step.changes[int(number or 1) - 1]
    if key == "doctype":
        return step.target_doctype
    if key != "name":
        return None
    if (step_id, row.idx) in there:
        return there[(step_id, row.idx)]
    arguments = frappe.parse_json(row.arguments)
    # A record a create makes may get a name other than the one given; any other change names the
    # record it changes.
    name = arguments.get("name") if row.tool != "create_document" else None
    return name if isinstance(name, str) and name and not references(name) else None


def create_state(tool: MCPTool, change: str, arguments: dict, named: dict) -> tuple[str, str | None]:
    """What a create would do: New, or Exists when the record is there already with its values.
    Raises if another change of the plan makes a record of the same name."""
    doctype, values = arguments["doctype"], arguments.get("values") or {}
    set_form_filled = arguments.get("set_form_filled")
    # The values fit, before a record with them is looked for.
    check_planned_values(doctype, values, create=True, set_form_filled=set_form_filled)
    meta = get_meta_for_mcp(doctype)
    values = checked_fieldname(meta, values)
    name = planned_name(meta, values, arguments.get("name"))
    if name:
        if earlier := named.get((meta.name, name)):
            frappe.throw(_("{0} makes {1} {2} already.").format(earlier, _(meta.name), name))
        named[(meta.name, name)] = change
    found = record_there(meta, values, name, set_form_filled)
    if not found and name and meta.name == CUSTOM_FIELD:
        # The field may be there with these values under a fieldname of its own.
        found = record_there(meta, values, None, set_form_filled)
    if found:
        return SITE_EXISTS, found
    tool.preview(**arguments)
    return SITE_NEW, None


def planned_name(meta: Meta, values: dict, name: str | None) -> str | None:
    """The name a new record will get, when it is known before it is made: the one given for a
    DocType named by hand, the value of the field the DocType is named by, e.g. a Role's, or a
    Custom Field's DocType and fieldname, e.g. "Sales Order-custom_po_date"."""
    if named_by_hand(meta):
        return (name or "").strip() or None
    if meta.name == CUSTOM_FIELD:
        fieldname = custom_fieldname(values)
        return f"{values['dt']}-{fieldname}" if fieldname and isinstance(values.get("dt"), str) else None
    autoname = (meta.autoname or "").strip()
    if autoname.lower().startswith("field:"):
        value = values.get(autoname.split(":", 1)[1].strip())
        return str(value).strip() if value not in (None, "") else None
    return None


def record_there(meta: Meta, values: dict, name: str | None, set_form_filled: list[str] | None = None) -> str | None:
    """The record a create would make that is there already, with every value the create sets but
    its tables', or None. Raises if a record has the name it would get, with other values."""
    filters = [
        [fieldname, "=", value]
        for fieldname, value in form_filled(meta, values, set_form_filled)[0].items()
        if _comparable(meta, fieldname, value)
    ]
    if name:
        if not frappe.db.exists(meta.name, name):
            return None
        if frappe.get_list(meta.name, filters=[["name", "=", name], *filters], pluck="name", limit=1):
            return name
        frappe.throw(
            _("There is already a {0} named {1}, with other values: change it with update_document.").format(
                _(meta.name), name
            ),
            frappe.DuplicateEntryError,
        )
    if not filters:
        return None
    found = frappe.get_list(meta.name, filters=filters, pluck="name", limit=1)
    return found[0] if found else None


def _comparable(meta: Meta, fieldname: str, value) -> bool:
    df = meta.get_field(fieldname)
    return bool(
        df
        and df.fieldtype not in table_fields
        and df.fieldtype not in no_value_fields
        and df.fieldtype != "Password"
        and isinstance(value, str | int | float | bool)
    )


# Saving a plan


def set_site_states(proposal: Proposal, states: dict) -> set[str]:
    """Keep what each change would do on the site on its row, and return the IDs of the steps where
    that changed."""
    changed = set()
    for step in proposal.steps:
        for row in step.changes:
            if (key := (step.step_id, row.idx)) not in states:
                continue
            state, name = states[key]
            if ((row.site_state or ""), row.result_name or None) != (state, name):
                row.site_state, row.result_name = state, name
                changed.add(step.step_id)
    return changed


def save_proposal(proposal: Proposal, states: dict) -> Document:
    """Save the plan as proposed and checked, then the steps that are new, given or dropped, or whose
    changes' site_state changed, in the order they are applied, so each finds the steps before it."""
    changed = set_site_states(proposal, states) | proposal.touched
    plan = proposal.plan
    if plan.is_new():
        plan.insert()
    else:
        plan.save()
    for step in proposal.steps:
        if step.is_new() or step.step_id in changed:
            step.plan = plan.name
            # Checked with the whole plan as it will be (check_proposal), not as saved so far.
            step.flags.checked_in_plan = True
            step.save()
    return plan


def proposal_preview(proposal: Proposal, states: dict) -> dict:
    """What the user confirms to save the plan: what it holds, and the steps the call gives or drops
    (all of them, for a new plan), with what their changes would do on the site; and what the user
    needs before any section is applied."""
    set_site_states(proposal, states)
    plan = proposal.plan
    counts = Counter(state_label(state) for state, _name in states.values())
    details = [
        (_("Client"), plan.client),
        (_("Requirements"), len(plan.requirements)),
        (_("Sections"), ", ".join(row.section for row in plan.sections)),
        (_("Steps"), len(proposal.steps)),
        (_("Changes to apply"), ", ".join(f"{count} {state}" for state, count in counts.items())),
    ]
    shown = [step for step in proposal.steps if plan.is_new() or step.step_id in proposal.touched]
    tables = [
        make_table(
            row.section,
            [_("Step"), _("Summary"), _("Changes")],
            [[step.step_id, step.summary, step_changes(step)] for step in shown if step.section == row.section],
        )
        for row in plan.sections
        if any(step.section == row.section for step in shown)
    ]
    if added := added_fields(shown):
        tables.append(make_table(_("Fields it adds"), [_("Change"), _("DocType"), _("Fieldname"), _("Label")], added))
    prerequisites = plan_prerequisites(plan.name, proposal.steps)
    note = _("Saving the plan changes nothing on the site: each section is applied once the user approves it.")
    if not prerequisites["met"]:
        note += "\n" + _("Before any section is applied, the user needs:") + "\n" + prerequisites_text(prerequisites)
    action = _("Save setup plan") if plan.is_new() else _("Revise setup plan")
    record = None if plan.is_new() else record_of(plan)
    return {**make_preview(action, record, details, note, tables, plan.title), "prerequisites": prerequisites}


def added_fields(steps: list) -> list[list[str]]:
    """The Custom Fields the steps' changes add, each by the fieldname it has once it is there, else
    the one the ERP gives it, which the plan's other changes, and its scripts, must use."""
    rows = []
    for step in steps:
        for row in step.changes if step.kind == CHANGE and step.status != SKIPPED else []:
            values = frappe.parse_json(row.arguments).get("values") or {}
            if row.tool == "create_document" and step.target_doctype == CUSTOM_FIELD and row.status != SKIPPED:
                fieldname = (made_fieldname(row.result_name) if row.result_name else None) or custom_fieldname(values)
                rows.append([label(step, row), values.get("dt"), fieldname, values.get("label")])
    return rows


def step_changes(step) -> str:
    """What a step's changes would do, e.g. "3 New, 1 Exists", or what kind of step it is."""
    if step.kind != CHANGE:
        return _(step.kind)
    if step.status == SKIPPED:
        return _("Skipped")
    counts = Counter(
        _(row.status) if row.status == APPLIED else state_label(row.site_state)
        for row in step.changes
        if row.status != SKIPPED
    )
    return ", ".join(f"{count} {state}" for state, count in counts.items())


def state_label(site_state: str | None) -> str:
    """A change's site_state as the user reads it: unchecked until the user may make it."""
    return _(site_state) if site_state else _("Not checked")
