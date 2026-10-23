"""
The planner's tools: setup plans the AI makes from a client's requirements, which a consultant
applies to a site one section at a time (see rtcamp_mcp/mcp/setup_plans.py). Only users who may use
the planner get them (MCPTool.planner).

save_setup_plan saves a plan, or revises one, once it is checked as a whole against the site (see
setup_proposals.py), and show_setup_plan shows where it stands. apply_setup_section makes the
changes of the plan's next section once the user approves them, as far as one call goes: called
again, it carries on, on the same approval (see setup_runs.py), while the plan view follows each
change with get_section_progress. skip_setup_section skips a section, and revert_setup_step undoes
the changes a step applied, last first, each as undo_change would.
"""

from typing import ClassVar

import frappe
from frappe import _
from frappe.utils import get_url_to_form, get_url_to_list

from rtcamp_mcp.mcp.access import can_write
from rtcamp_mcp.mcp.changes import CUSTOM_FIELD, custom_fieldname
from rtcamp_mcp.mcp.field_references import made_fieldname
from rtcamp_mcp.mcp.log import current_call
from rtcamp_mcp.mcp.plan_view import VIEW_META
from rtcamp_mcp.mcp.plans import FAILED, STOPPED
from rtcamp_mcp.mcp.preview import make_preview, make_table, record_of
from rtcamp_mcp.mcp.setup_plans import (
    APPLIED,
    CHANGE,
    MANUAL,
    NEEDS_DEVELOPMENT,
    SKIPPED,
    change_action,
    change_tools,
    listed_ids,
)
from rtcamp_mcp.mcp.setup_proposals import check_proposal, proposal_preview, propose, save_proposal, state_label
from rtcamp_mcp.mcp.setup_runs import (
    READY,
    check_section_ready,
    check_unskippable,
    checked,
    label,
    plan_prerequisites,
    plan_steps,
    prerequisites_text,
    revert_plan,
    revert_step,
    revert_version,
    run_section,
    running_approval,
    saved_version,
    section_changes,
    section_plan,
    section_progress,
    section_run,
    section_states,
    section_version,
    skip_section,
    start_section_run,
    steps_version,
    unskip_section,
)
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.mcp.undo import remember_undo
from rtcamp_mcp.rtcamp_mcp.doctype.mcp_setup_plan.mcp_setup_plan import applied_steps
from rtcamp_mcp.utils.contants import SETUP_PLAN_DOCTYPE, VIEW_ONLY

CHANGE_SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {
            "type": "string",
            "description": "A tool that changes data, e.g. create_document, update_document, submit_document or "
            "import_documents.",
        },
        "arguments": {
            "type": "object",
            "description": 'The tool\'s arguments. "{{S-07.name}}" stands for the record step S-07 makes.',
        },
        "requirement_id": {"type": "string"},
    },
    "required": ["tool", "arguments"],
    "additionalProperties": False,
}
STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "step_id": {"type": "string", "description": 'e.g. "S-07".'},
        "section": {"type": "string"},
        "position": {"type": "integer", "description": "Its place in its section."},
        "kind": {"enum": [CHANGE, MANUAL, NEEDS_DEVELOPMENT]},
        "summary": {"type": "string", "description": 'e.g. "Sales Invoice: 4 Custom Fields".'},
        "target_doctype": {
            "type": "string",
            "description": "The DocType of the records its changes make or change; a Manual step's, the one its work "
            "is done in.",
        },
        "changes": {"type": "array", "items": CHANGE_SCHEMA},
        "requirement_ids": {"type": "array", "items": {"type": "string"}},
        "instructions": {
            "type": "string",
            "description": "For a step that isn't a Change. Manual: a guide to follow in the ERP, in plain text, a line "
            'each: "Before you start: …" when something is needed first, "Where: …", each action on a numbered line '
            'of its own ("1. In Select Transaction, choose Sales Invoice."), fields and buttons by their labels and '
            'the exact values, then "Done when: …". Needs development: what to build, ending "Works when: …".',
        },
    },
    "required": ["step_id", "section", "kind", "summary"],
    "additionalProperties": False,
}
REQUIREMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "requirement_id": {"type": "string", "description": 'e.g. "R-12".'},
        "requirement": {"type": "string"},
        "quote": {"type": "string", "description": "The client's words it comes from."},
        "page": {"type": "string"},
    },
    "required": ["requirement_id", "requirement"],
    "additionalProperties": False,
}
SECTION_SCHEMA = {
    "type": "object",
    "properties": {"section": {"type": "string"}, "description": {"type": "string"}},
    "required": ["section"],
    "additionalProperties": False,
}


@register
class SaveSetupPlan(MCPTool):
    """Save a new setup plan made from a client's requirements, or revise one: give its plan and only
    what changes. Its sections are applied later, one at a time. Not for changes the user asks for
    now: those take their own tools, or start_plan."""

    name = "save_setup_plan"
    meta: ClassVar[dict] = VIEW_META
    kind = "write"
    planner = True
    input_schema: ClassVar[dict] = {
        "type": "object",
        "properties": {
            "plan": {
                "type": "string",
                "description": "The plan to revise, with only what changes. Left out only for a new plan.",
            },
            "title": {"type": "string"},
            "client": {"type": "string"},
            "domain": {"type": "string", "description": 'The client\'s business, e.g. "Manufacturing".'},
            "summary": {"type": "string"},
            "requirements": {"type": "array", "items": REQUIREMENT_SCHEMA},
            "sections": {
                "type": "array",
                "items": SECTION_SCHEMA,
                "description": "All of them, in the order they are applied.",
            },
            "steps": {"type": "array", "items": STEP_SCHEMA, "description": "New ones, or ones to replace."},
            "drop_steps": {"type": "array", "items": {"type": "string"}, "description": "Step IDs to skip."},
        },
    }

    def execute(self, plan: str | None = None, **arguments) -> dict:
        proposal = propose(plan, **arguments)
        doc = save_proposal(proposal, check_proposal(proposal))
        _about_plan(doc.name)
        if plan is None:
            remember_undo(doctype=SETUP_PLAN_DOCTYPE, name=doc.name, version=saved_version(doc.name))
        steps = plan_steps(doc.name)
        prerequisites = plan_prerequisites(doc.name, steps)
        return {
            "plan": doc.name,
            "title": doc.title,
            "form_url": get_url_to_form(SETUP_PLAN_DOCTYPE, doc.name),
            "prerequisites": prerequisites,
            "message": _("The plan is saved. Show it to the user with show_setup_plan.")
            + " "
            + next_to_do(section_states(doc.name, steps), prerequisites, steps),
        }

    def preview(self, plan: str | None = None, **arguments) -> dict:
        proposal = propose(plan, **arguments)
        preview = proposal_preview(proposal, check_proposal(proposal))
        # The plan as it would be saved, in full, for the plan view to show before the user approves it.
        return {**preview, VIEW_ONLY: {"draft": draft_shown(proposal, preview["prerequisites"])}}

    def version(self, plan: str | None = None, **arguments) -> str | None:
        return saved_version(plan) if plan else None

    def undo_preview(self, doctype: str, name: str, version: str) -> dict:
        doc = _plan_to_delete(name, version)
        steps = len(plan_steps(name))
        note = _("This undoes saving it: its steps are deleted with it.")
        return make_preview(_("Delete setup plan"), record_of(doc), [(_("Steps"), steps)], note)

    def undo(self, doctype: str, name: str, version: str) -> dict:
        _plan_to_delete(name, version)
        frappe.delete_doc(SETUP_PLAN_DOCTYPE, name)
        return {"doctype": SETUP_PLAN_DOCTYPE, "name": name, "deleted": True}

    def undo_version(self, doctype: str, name: str, **undo) -> str:
        return saved_version(name)

    def undo_removal(self, doctype: str, name: str, **undo) -> tuple[str, str, str]:
        return doctype, name, "Delete"


@register
class ShowSetupPlan(MCPTool):
    """Show a setup plan: what the user must set up first, then its sections in order, each step and
    where it stands, and what to do next."""

    name = "show_setup_plan"
    meta: ClassVar[dict] = VIEW_META
    planner = True

    def execute(self, plan: str, detail: bool = False) -> dict:
        """
        Args:
            plan: The plan's ID, from save_setup_plan.
            detail: Also each change's arguments, and the plan's requirements.
        """
        doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, plan)
        doc.check_permission("read")
        _about_plan(plan)
        steps = plan_steps(plan)
        states = section_states(plan, steps)
        prerequisites = plan_prerequisites(plan, steps)
        descriptions = {row.section: row.description for row in doc.sections}
        sections = [
            {
                **state,
                "description": descriptions.get(state["section"]),
                "steps": [step_shown(step, detail) for step in steps if step.section == state["section"]],
            }
            for state in states
        ]
        shown = {
            "plan": doc.name,
            "title": doc.title,
            "client": doc.client,
            "domain": doc.domain,
            "summary": doc.summary,
            "form_url": get_url_to_form(SETUP_PLAN_DOCTYPE, doc.name),
            "prerequisites": prerequisites,
            "sections": sections,
            "message": next_to_do(states, prerequisites, steps),
        }
        if detail:
            # Whether the plan view offers its buttons: only users who may write get those tools.
            shown["may_change"] = can_write() and doc.has_permission("write")
            shown["requirements"] = requirements_shown(doc)
        return shown


@register
class ApplySetupSection(MCPTool):
    """Apply the next section of a setup plan: make its changes, in order, once the user approves
    them."""

    name = "apply_setup_section"
    meta: ClassVar[dict] = VIEW_META
    kind = "write"
    planner = True

    def execute(self, plan: str, section: str) -> dict:
        """
        Args:
            plan: The plan's ID.
            section: The section, as the plan names it.
        """
        call = current_call()
        # Approved now, with the preview's token, rather than carrying on with a run approved before.
        if call is None or call.confirmation != running_approval(plan, section):
            check_section_ready(plan, section)
            start_section_run(plan, section, *section_plan(plan, section))
        _about_plan(plan)
        if call:
            call.plan = section_run(plan, section)[0].plan_id
        progress = run_section(self, plan, section)
        return {"plan": plan, "section": section, **progress, "message": after_section(plan, section, progress)}

    def preview(self, plan: str, section: str) -> dict:
        check_section_ready(plan, section)
        planned, _changes, labels = section_plan(plan, section)
        kinds = {name: tool.kind for name, tool in change_tools().items()}
        note = _(
            "Its changes are made as soon as the user approves them, in this order. If one fails, the section "
            "stops there, and the changes made before it stay."
        )
        if marked := [
            change for (step, _p), change in zip(planned, labels, strict=True) if kinds.get(step.tool) != "write"
        ]:
            note += " " + _(
                "These can't be taken back, or delete or remove something, and are made on this approval too: {0}."
            ).format(", ".join(marked))
        title = frappe.db.get_value(SETUP_PLAN_DOCTYPE, plan, "title")
        return run_preview(_("Apply {0}").format(section), f"{title}: {section}", planned, labels, note, kinds)

    def version(self, plan: str, section: str) -> str:
        return section_version(plan, section)

    def approval(self, plan: str, section: str) -> str | None:
        """A run of the section the user approved carries on without asking them again."""
        return running_approval(plan, section)


@register
class GetSectionProgress(MCPTool):
    """Where the user's run of a setup plan's section stands, change by change. Only the plan view
    calls this."""

    name = "get_section_progress"
    title = "Get section progress"
    meta: ClassVar[dict] = {"ui": {"visibility": ["app"]}}
    planner = True
    # The plan view asks every second or so while a section is applied, to show each change as it
    # is made: reads that say nothing of what the AI did, so they aren't logged.
    log_success = False

    def execute(self, plan: str, section: str) -> dict:
        """
        Args:
            plan: The plan's ID.
            section: The section, as the plan names it.
        """
        found = section_run(plan, section) if frappe.has_permission(SETUP_PLAN_DOCTYPE, "read", plan) else None
        if not found or found[0].user != frappe.session.user:
            frappe.throw(_("Section {0} has no run of yours.").format(section), frappe.DoesNotExistError)
        return section_progress(*found)


@register
class SkipSetupSection(MCPTool):
    """Skip the next section of a setup plan: its changes aren't made, and the section after it can
    be applied."""

    name = "skip_setup_section"
    meta: ClassVar[dict] = VIEW_META
    kind = "write"
    planner = True

    def execute(self, plan: str, section: str) -> dict:
        """
        Args:
            plan: The plan's ID.
            section: The section, as the plan names it.
        """
        skipped = skip_section(plan, section)
        _about_plan(plan)
        remember_undo(doctype=SETUP_PLAN_DOCTYPE, name=plan, section=section, skipped=skipped)
        steps = plan_steps(plan)
        message = _("Section {0} is skipped.").format(section)
        message += " " + next_to_do(section_states(plan, steps), plan_prerequisites(plan, steps), steps)
        return {"plan": plan, "section": section, "skipped": [item["change"] for item in skipped], "message": message}

    def preview(self, plan: str, section: str) -> dict:
        check_section_ready(plan, section, skipping=True)
        doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, plan)
        changes = section_changes(plan, section)
        rows = [[label(step, row), step.summary] for step, row in changes]
        note = _(
            "Its changes aren't made, and the next section can be applied. Undoing this puts them back, until a "
            "later section has changes applied."
        )
        table = make_table(_("Changes"), [_("Change"), _("Step")], rows)
        return make_preview(_("Skip {0}").format(section), record_of(doc), [(_("Changes"), len(rows))], note, [table])

    def version(self, plan: str, section: str) -> str:
        return steps_version(plan_steps(plan, section))

    def undo_preview(self, doctype: str, name: str, section: str, skipped: list[dict]) -> dict:
        check_unskippable(name, section, skipped)
        note = _("This undoes skipping it: its changes are to be applied again.")
        changes = ", ".join(item["change"] for item in skipped)
        doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, name)
        return make_preview(_("Put back {0}").format(section), record_of(doc), [(_("Changes"), changes)], note)

    def undo(self, doctype: str, name: str, section: str, skipped: list[dict]) -> dict:
        return {"plan": name, "section": section, "put_back": unskip_section(name, section, skipped)}

    def undo_version(self, doctype: str, name: str, section: str, **undo) -> str:
        return steps_version(plan_steps(name, section))


@register
class RevertSetupStep(MCPTool):
    """Revert the changes a step of a setup plan applied, last first."""

    name = "revert_setup_step"
    meta: ClassVar[dict] = VIEW_META
    kind = "destructive"
    planner = True

    def execute(self, plan: str, step: str) -> dict:
        """
        Args:
            plan: The plan's ID.
            step: The step's ID, e.g. "S-07".
        """
        doc, rows, proposed, labels = revert_plan(plan, step)
        _about_plan(plan)
        result = revert_step(self, plan, doc, rows, checked(proposed, labels), labels)
        return {"plan": plan, **result, "message": after_revert(result)}

    def preview(self, plan: str, step: str) -> dict:
        doc, _rows, proposed, labels = revert_plan(plan, step)
        note = _(
            "Each change is undone, last first. If one can't be, the revert stops there, and the changes undone "
            "before it stay undone."
        )
        return run_preview(_("Revert {0}").format(step), doc.summary, checked(proposed, labels), labels, note)

    def version(self, plan: str, step: str) -> str:
        return revert_version(plan, step)


def _about_plan(plan: str) -> None:
    """Log the call as one about the plan, which its arguments don't name as a record."""
    if call := current_call():
        call.record = (SETUP_PLAN_DOCTYPE, plan)


def _plan_to_delete(name: str, version: str):
    """The plan whose saving is undone, once it is found unchanged since, with no changes applied."""
    if not frappe.db.exists(SETUP_PLAN_DOCTYPE, name):
        frappe.throw(_("The setup plan {0} no longer exists, so nothing was undone.").format(name))
    if saved_version(name) != version:
        frappe.throw(_("The setup plan {0} has changed since, so nothing was undone.").format(name))
    doc = frappe.get_doc(SETUP_PLAN_DOCTYPE, name)
    doc.check_permission("delete")
    if applied_steps([step.name for step in plan_steps(name)]):
        frappe.throw(_("The setup plan {0} has changes applied, so nothing was undone.").format(name))
    return doc


def run_preview(
    action: str, title: str, planned: list, labels: list[str], note: str, kinds: dict[str, str] | None = None
) -> dict:
    """What the user approves to make a plan's changes at once: a plans.py plan's preview, each of
    whose steps is a change, named by its label, none of which asks again. With the `kinds` of the
    tools they call, those that aren't creates and updates (kind write) say theirs."""
    steps = [
        {
            **preview,
            "action": f"{change}: {preview['action']}",
            "number": step.number,
            "asks_again": False,
            "uses": step.uses,
            **marked_kind((kinds or {}).get(step.tool)),
        }
        for (step, preview), change in zip(planned, labels, strict=True)
    ]
    return {**make_preview(action, note=note), "title": title, "steps": steps}


def marked_kind(kind: str | None) -> dict:
    """The kind of the tool a change calls, for the plan view to mark it, unless it creates or
    updates records (write)."""
    return {"tool_kind": kind} if kind and kind != "write" else {}


def draft_shown(proposal, prerequisites: dict) -> dict:
    """The plan a save_setup_plan call proposes, as show_setup_plan(detail=True) shows a saved one,
    for the plan view: each step saved already or not, and those the call gives or drops."""
    plan = proposal.plan
    sections = [
        {
            "section": row.section,
            "description": row.description,
            "steps": [draft_step(step, proposal) for step in proposal.steps if step.section == row.section],
        }
        for row in plan.sections
    ]
    shown = {
        "plan": None if plan.is_new() else plan.name,
        "title": plan.title,
        "client": plan.client,
        "domain": plan.domain,
        "summary": plan.summary,
        "prerequisites": prerequisites,
        "sections": sections,
        "requirements": requirements_shown(plan),
        "may_change": can_write(),
    }
    return {key: value for key, value in shown.items() if value is not None}


def draft_step(step, proposal) -> dict:
    """A step of a proposed plan, as show_setup_plan(detail=True) shows it, and whether it is saved
    already, and given or dropped by the call."""
    shown = step_shown(step, detail=True)
    shown["saved"] = not step.is_new()
    if not proposal.plan.is_new() and step.step_id in proposal.touched:
        shown["revised"] = True
    return shown


def requirements_shown(plan) -> list[dict]:
    return [
        {"requirement_id": row.requirement_id, "requirement": row.requirement, "quote": row.quote, "page": row.page}
        for row in plan.requirements
    ]


def step_shown(step, detail: bool) -> dict:
    """A step as show_setup_plan shows it."""
    shown = {
        "step_id": step.step_id,
        "summary": step.summary,
        "kind": step.kind,
        "target_doctype": step.target_doctype,
        "status": step.status,
        "requirement_ids": listed_ids(step.requirement_ids),
        "instructions": step.instructions,
        "error": step.error,
    }
    if step.kind == CHANGE:
        shown["changes"] = [change_shown(step, row, detail) for row in step.changes]
    elif step.kind == MANUAL and step.target_doctype:
        # Where the work is done: its list, or the settings page.
        single = frappe.get_meta(step.target_doctype).issingle
        doctype = step.target_doctype
        shown["form_url"] = get_url_to_form(doctype, doctype) if single else get_url_to_list(doctype)
    return {key: value for key, value in shown.items() if value not in (None, "", [])}


def change_shown(step, row, detail: bool) -> dict:
    """A change as show_setup_plan shows it: with `detail`, its arguments, and which of the values
    it sets are code (scripts, templates), by the DocType's fields."""
    tool = change_tools().get(row.tool)
    shown = {
        "change": label(step, row),
        "tool": row.tool,
        "action": change_action(row.tool, step.target_doctype),
        **marked_kind(tool.kind if tool else None),
        "requirement_id": row.requirement_id,
        "site_state": state_label(row.site_state),
        "status": row.status,
        "record": row.result_name,
        "error": row.error,
    }
    # A record the change deleted has no form to open. Applied, its arguments are ones its tool took.
    applied = tool and row.status == APPLIED
    deleted = applied and (tool.planned_removal(**frappe.parse_json(row.arguments)) or ())[2:] == ("Delete",)
    if row.result_name and step.target_doctype and not deleted:
        shown["form_url"] = get_url_to_form(step.target_doctype, row.result_name)
    if detail:
        arguments = frappe.parse_json(row.arguments)
        shown["arguments"] = arguments
        shown["code"] = code_fields(step.target_doctype, arguments)
        shown["labels"] = field_labels(step.target_doctype, arguments)
        shown["edited"] = bool(row.edited)
        # A new Custom Field's fieldname, as it is once the field is there, else as its form fills it
        # in, from the label.
        if row.tool == "create_document" and step.target_doctype == CUSTOM_FIELD:
            made = made_fieldname(row.result_name) if row.result_name else None
            shown["fieldname"] = made or custom_fieldname(arguments.get("values") or {})
    return {key: value for key, value in shown.items() if value not in (None, "", {})}


def code_fields(doctype: str, arguments: dict) -> dict[str, str]:
    """The values a change sets that are code, by fieldname, with their language, e.g.
    {"script": "JS"}, from the DocType's Code fields."""
    values = arguments.get("values") if isinstance(arguments.get("values"), dict) else {}
    if not values or not doctype:
        return {}
    meta = frappe.get_meta(doctype)
    return {
        fieldname: meta.get_field(fieldname).options or "Code"
        for fieldname in values
        if isinstance(fieldname, str) and meta.get_field(fieldname) and meta.get_field(fieldname).fieldtype == "Code"
    }


def field_labels(doctype: str, arguments: dict) -> dict[str, str]:
    """The labels of the fields a change sets, by fieldname, as the form shows them."""
    values = arguments.get("values") if isinstance(arguments.get("values"), dict) else {}
    if not values or not doctype:
        return {}
    meta = frappe.get_meta(doctype)
    fields = {fieldname: meta.get_field(fieldname) for fieldname in values if isinstance(fieldname, str)}
    return {fieldname: _(df.label) for fieldname, df in fields.items() if df and df.label}


def next_to_do(states: list[dict], prerequisites: dict, steps: list) -> str:
    """What the user does next with the plan, for the AI to tell them."""
    if running := next((state for state in states if state["running"]), None):
        return _("Section {0} is being applied: call apply_setup_section to carry on.").format(running["section"])
    ready = next((state for state in states if state["state"] == READY), None)
    if ready is None:
        message = _("Every section is applied or skipped.")
        if any(step.kind != CHANGE and step.status != SKIPPED for step in steps):
            message += " " + _("The steps done by hand or by a developer are left to the user.")
        return message
    if not prerequisites["met"]:
        return _("Before any section is applied, the user needs:") + "\n" + prerequisites_text(prerequisites)
    return _("Next is section {0}: {1} to apply. Apply it with apply_setup_section, or skip it.").format(
        ready["section"], ready["to_do"]
    )


def after_section(plan: str, section: str, progress: dict) -> str:
    """What came of an apply_setup_section call, for the AI to tell the user, and what it does next;
    first, any field made under a fieldname other than the one the plan expected."""
    made = "".join(made_note(change) for change in progress["changes"])
    if progress["status"] == "running":
        return made + _(
            "Section {0}: {1} of {2} changes made so far. Call apply_setup_section again to carry on: it runs on "
            "the same approval."
        ).format(section, progress["done"], progress["of"])
    if progress["status"] == STOPPED:
        failed = next(change for change in progress["changes"] if change["status"] == FAILED)
        return made + _(
            "{0} failed, so section {1} stopped: {2} The changes made before it stay. To fix it, call "
            "save_setup_plan with plan {3} and only step {4}, whole, as it should be: not the whole plan. Then "
            "apply the section again for the rest. Or revert its applied steps with revert_setup_step."
        ).format(failed["change"], section, failed.get("error"), plan, failed["change"].split(".")[0])
    steps = plan_steps(plan)
    following = next_to_do(section_states(plan, steps), plan_prerequisites(plan, steps), steps)
    return made + _("Section {0} is applied.").format(section) + " " + following


def made_note(change: dict) -> str:
    """What the AI is told of a field a change made under a fieldname other than the one expected
    (setup_runs.use_made_field), to tell the user, or nothing."""
    result = change.get("result") or {}
    if not result.get("planned_fieldname"):
        return ""
    note = _("{0} made its field as {1}, not {2}.").format(
        change["change"], result["fieldname"], result["planned_fieldname"]
    )
    if result.get("now_used_by"):
        note += " " + _("The plan's changes that used {0} use {1} now: {2}.").format(
            result["planned_fieldname"], result["fieldname"], result["now_used_by"]
        )
    return note + " "


def after_revert(result: dict) -> str:
    """What came of a revert_setup_step call, for the AI to tell the user."""
    if failed := result["failed"]:
        return _("{0} couldn't be undone, so the revert stopped: {1} The changes undone before it stay undone.").format(
            failed["change"], failed["error"]
        )
    return _(
        "Step {0} is reverted. Its changes are to be applied again: apply or skip its section before the sections "
        "after it."
    ).format(result["step"])
