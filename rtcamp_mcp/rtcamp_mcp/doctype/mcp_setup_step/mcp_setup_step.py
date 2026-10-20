# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

"""
A step of a setup plan (see mcp/setup_plans.py): changes to records of one DocType in one section of
the plan, or work the planner only describes, by hand (Manual) or by a developer (Needs development).

What may be saved is checked here, whoever saves it, the planner's tools or someone in Desk: each
change's arguments, the requirements it names, and the earlier steps whose records it uses. Whether a
change can be made on the site is checked by its tool's preview, when the plan is saved and again
when it runs. A change that is applied can't be edited or removed until it is reverted.
"""

import json
from collections import Counter

import frappe
from frappe import _
from frappe.model.document import Document

from rtcamp_mcp.mcp.setup_plans import (
    APPLIED,
    CHANGE,
    CREATE_DEFAULTS,
    STEP_ID,
    change_arguments,
    listed_ids,
    plan_sections,
    references,
    run_order,
    same_arguments,
)
from rtcamp_mcp.rtcamp_mcp.doctype.mcp_setup_plan.mcp_setup_plan import applied_steps
from rtcamp_mcp.utils.contants import (
    SETUP_CHANGE_DOCTYPE,
    SETUP_PLAN_DOCTYPE,
    SETUP_REQUIREMENT_DOCTYPE,
    SETUP_STEP_DOCTYPE,
)


class MCPSetupStep(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from rtcamp_mcp.rtcamp_mcp.doctype.mcp_setup_change.mcp_setup_change import MCPSetupChange

        changes: DF.Table[MCPSetupChange]
        error: DF.SmallText | None
        instructions: DF.MarkdownEditor | None
        kind: DF.Literal["Change", "Manual", "Needs development"]
        plan: DF.Link
        position: DF.Int
        requirement_ids: DF.Data | None
        section: DF.Data
        status: DF.Literal["Proposed", "Applied", "Partly applied", "Failed", "Reverted", "Skipped"]
        step_id: DF.Data
        summary: DF.SmallText
        target_doctype: DF.Link | None
    # end: auto-generated types

    def validate(self) -> None:
        self.step_id = (self.step_id or "").strip()
        if not STEP_ID.match(self.step_id):
            frappe.throw(_("Step ID {0} must be S and a number, e.g. S-07.").format(self.step_id))
        if frappe.db.exists(
            SETUP_STEP_DOCTYPE, {"plan": self.plan, "step_id": self.step_id, "name": ("!=", self.name)}
        ):
            frappe.throw(_("The plan has a step {0} already.").format(self.step_id))
        self.keep_applied_changes()
        self.wait_for_running_section()
        self.validate_kind()
        sections = plan_sections(self.plan)
        self.section = (self.section or "").strip()
        if self.section not in sections:
            frappe.throw(_("Step {0}: the plan has no section {1}.").format(self.step_id, self.section))
        arguments = [change_arguments(row, self.step_id) for row in self.changes]
        self.validate_changes(arguments)
        self.validate_requirements()
        self.validate_references(arguments, sections)
        self.track_edits(arguments)

    def on_trash(self) -> None:
        if applied_steps([self.name]):
            frappe.throw(_("Step {0} has changes that are applied: revert them first.").format(self.step_id))

    def keep_applied_changes(self) -> None:
        """Refuse to edit or remove a change that is applied, or to move it to another section or
        DocType: it is reverted first."""
        before = self.get_doc_before_save()
        applied = [row for row in (before.changes if before else []) if row.status == APPLIED]
        if not applied:
            return
        if (self.section, self.kind, self.target_doctype) != (before.section, before.kind, before.target_doctype):
            frappe.throw(_("Step {0} has changes that are applied: revert them first.").format(self.step_id))
        rows = {row.name: row for row in self.changes}
        for row in applied:
            now = rows.get(row.name)
            if now is None or now.tool != row.tool or not same_arguments(now.arguments, row.arguments):
                frappe.throw(
                    _("Change {0} of step {1} is applied: revert it before changing or removing it.").format(
                        row.idx, self.step_id
                    )
                )

    def wait_for_running_section(self) -> None:
        """Refuse edits to a step whose section is being applied, but for the runner's own: what runs
        is what the user approved."""
        if self.flags.from_runner or self.is_new():
            return
        # Imported here: the runner needs the whole MCP server, which saving a step doesn't.
        from rtcamp_mcp.mcp.setup_runs import section_running

        before = self.get_doc_before_save()
        for section in {self.section, before.section if before else None} - {None}:
            if section_running(self.plan, section):
                frappe.throw(_("Section {0} is being applied: change its steps once it is done.").format(section))

    def validate_kind(self) -> None:
        if self.kind == CHANGE:
            if not self.changes:
                frappe.throw(_("Step {0} makes changes, so it needs at least one.").format(self.step_id))
            return
        if self.changes:
            frappe.throw(
                _("Step {0} is {1}, so the planner makes no changes for it: its instructions describe them.").format(
                    self.step_id, _(self.kind)
                )
            )
        if not (self.instructions or "").strip():
            frappe.throw(_("Step {0} is {1}, so it needs instructions.").format(self.step_id, _(self.kind)))

    def validate_changes(self, arguments: list[dict]) -> None:
        """Every change is to a record of the step's DocType, and a settings page's are updates."""
        if self.kind != CHANGE:
            return
        if not self.target_doctype:
            frappe.throw(_("Step {0} makes changes, so it needs the DocType they are to.").format(self.step_id))
        settings = frappe.get_meta(self.target_doctype).issingle
        for row, values in zip(self.changes, arguments, strict=True):
            if values.get("doctype") != self.target_doctype:
                frappe.throw(
                    _("Change {0} of step {1} is to {2}: every change of the step is to {3}.").format(
                        row.idx, self.step_id, values.get("doctype"), self.target_doctype
                    )
                )
            if settings and row.tool != "update_document":
                frappe.throw(
                    _("Change {0} of step {1}: {2} is a settings page, changed with update_document.").format(
                        row.idx, self.step_id, _(self.target_doctype)
                    )
                )
            if row.tool == "create_document" and isinstance(values.get("values"), dict):
                for fieldname, default in CREATE_DEFAULTS.get(self.target_doctype, {}).items():
                    values["values"].setdefault(fieldname, default)
            # Laid out the same way whoever wrote it, for the consultant to read.
            row.arguments = json.dumps(values, indent=1, ensure_ascii=False)

    def validate_requirements(self) -> None:
        """The step, and each change, names only requirements the plan lists."""
        ids = listed_ids(self.requirement_ids)
        self.requirement_ids = ", ".join(ids)
        named = {*ids, *(row.requirement_id.strip() for row in self.changes if row.requirement_id)}
        listed = set(
            frappe.get_all(
                SETUP_REQUIREMENT_DOCTYPE,
                {"parenttype": SETUP_PLAN_DOCTYPE, "parent": self.plan},
                pluck="requirement_id",
            )
        )
        if unknown := sorted(named - listed):
            frappe.throw(
                _("Step {0} names requirements the plan doesn't list: {1}.").format(self.step_id, ", ".join(unknown))
            )

    def validate_references(self, arguments: list[dict], sections: list[str]) -> None:
        """Each record an earlier step makes that a change uses: a change of a step applied before
        this one, which says which of its changes when it has several."""
        used = set().union(*(references(values) for values in arguments)) if arguments else set()
        if not used:
            return
        steps = {
            step.step_id: step
            for step in frappe.get_all(
                SETUP_STEP_DOCTYPE,
                {"plan": self.plan, "step_id": ("in", {step_id for step_id, _number in used})},
                ["name", "step_id", "section", "position", "kind"],
            )
        }
        counts = Counter(
            frappe.get_all(
                SETUP_CHANGE_DOCTYPE,
                {"parenttype": SETUP_STEP_DOCTYPE, "parent": ("in", [step.name for step in steps.values()] or [""])},
                pluck="parent",
            )
        )
        mine = run_order(sections, self.section, self.position)
        problems = []
        for step_id, number in sorted(used, key=lambda item: (item[0], item[1] or 0)):
            step = steps.get(step_id)
            if step is None or step.name == self.name:
                problems.append(_("{0} isn't an earlier step of the plan.").format(step_id))
            elif step.kind != CHANGE:
                problems.append(_("{0} makes no changes.").format(step_id))
            elif run_order(sections, step.section, step.position) >= mine:
                problems.append(_("{0} is applied after {1}.").format(step_id, self.step_id))
            elif number is None and counts[step.name] != 1:
                problems.append(
                    _("{0} makes {1} records: say which, e.g. {{{{{0}.1.name}}}}.").format(step_id, counts[step.name])
                )
            elif number is not None and not 1 <= number <= counts[step.name]:
                problems.append(_("{0} has no change {1}.").format(step_id, number))
        if problems:
            frappe.throw(_("Step {0} uses records it can't: {1}").format(self.step_id, " ".join(problems)))

    def track_edits(self, arguments: list[dict]) -> None:
        """Keep each change's arguments as first proposed, and mark those edited since, so what the
        consultant changes in a plan can be learnt from."""
        for row, values in zip(self.changes, arguments, strict=True):
            if not row.proposed_arguments:
                row.proposed_arguments = json.dumps(values, indent=1, ensure_ascii=False)
            row.edited = int(not same_arguments(row.proposed_arguments, row.arguments))


def on_doctype_update() -> None:
    frappe.db.add_unique(SETUP_STEP_DOCTYPE, ["plan", "step_id"], constraint_name="unique_plan_step_id")
