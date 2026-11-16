# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

"""
A step of a setup plan (see mcp/setup_plans.py): changes to records of one DocType in one section of
the plan, or work the planner only describes, by hand (Manual) or by a developer (Needs development).

What may be saved is checked here, whoever saves it, the planner's tools or someone in Desk: the tool
each change calls and its arguments, the requirements it names, and the earlier steps whose records
it uses; and when the planner saves a whole plan, that a step done by hand or by a developer comes
after every step with changes, at the end of the plan, as the consultant does that work once the
rest is applied, and that each step done by hand it gives is a guide to follow, its actions on
numbered lines.
Whether a change can be made on the site is checked by its tool's preview, when the plan is saved and
again when it runs. A change that is applied can't be edited or removed until it is reverted.
"""

import json
import re
from collections import Counter, defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.share import get_shared

from crema.crema.doctype.crema_setup_plan.crema_setup_plan import applied_steps, sees_every_plan
from crema.mcp.setup_plans import (
    APPLIED,
    CHANGE,
    MANUAL,
    SKIPPED,
    STEP_ID,
    change_arguments,
    change_tools,
    listed_ids,
    plan_requirement_ids,
    plan_sections,
    references,
    run_order,
    same_arguments,
    with_create_defaults,
)
from crema.utils.contants import SETUP_CHANGE_DOCTYPE, SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE

# A line of a guide that is one of its actions, e.g. "1. In Select Transaction, choose Sales Invoice."
GUIDE_ACTION = re.compile(r"^\s*\d+[.)]\s+\S", re.MULTILINE)


class CremaSetupStep(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from crema.crema.doctype.crema_setup_change.crema_setup_change import CremaSetupChange

        changes: DF.Table[CremaSetupChange]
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
        self.keep_applied_changes()
        self.wait_for_running_section()
        sections = plan_sections(self.plan)
        arguments = self.check_in_plan(sections, plan_requirement_ids(self.plan))
        if frappe.db.exists(
            SETUP_STEP_DOCTYPE, {"plan": self.plan, "step_id": self.step_id, "name": ("!=", self.name)}
        ):
            frappe.throw(_("The plan has a step {0} already.").format(self.step_id))
        self.check_dependents(sections)
        self.track_edits(arguments)

    def check_in_plan(self, sections: list[str], requirement_ids: set[str], steps: dict | None = None) -> list[dict]:
        """Raise unless the step may be saved in a plan with these sections, in the order they are
        applied, these requirements, and these steps (see validate_references), and return its
        changes' arguments. The planner checks a plan it is about to save this way, each step in the
        plan as it will be, before saving any of them (see mcp/setup_proposals.py)."""
        self.step_id = (self.step_id or "").strip()
        if not STEP_ID.match(self.step_id):
            frappe.throw(_("Step ID {0} must be S and a number, e.g. S-07.").format(self.step_id))
        self.validate_kind()
        self.section = (self.section or "").strip()
        if self.section not in sections:
            frappe.throw(_("Step {0}: the plan has no section {1}.").format(self.step_id, self.section))
        arguments = [change_arguments(row, self.step_id) for row in self.changes]
        self.validate_changes(arguments)
        self.validate_requirements(requirement_ids)
        self.validate_references(arguments, sections, steps)
        self.validate_place(sections, steps)
        return arguments

    def validate_place(self, sections: list[str], steps: dict | None) -> None:
        """Refuse a step done by hand or by a developer in a section with changes, or before one:
        those steps go last. Steps dropped from the plan don't count."""
        if not steps or self.kind == CHANGE or self.status == SKIPPED:
            return
        here = sections.index(self.section)
        if any(
            other.kind == CHANGE and other.status != SKIPPED and sections.index(other.section) >= here
            for step_id, other in steps.items()
            if step_id != self.step_id and other.section in sections
        ):
            if self.kind == MANUAL:
                message = _(
                    "Step {0} is done by hand, so it goes after every step with changes: put it in a section "
                    "at the end of the plan, such as Manual setup."
                )
            else:
                message = _(
                    "Step {0} is for a developer, so it goes after every step with changes: put it in a "
                    "section at the end of the plan, such as Development."
                )
            frappe.throw(message.format(self.step_id))

    def validate_guide(self) -> None:
        """Refuse a step done by hand whose instructions aren't a guide to follow, each action on a
        numbered line of its own, as the planner writes them. Those written in Desk aren't checked."""
        if self.kind != MANUAL or self.status == SKIPPED:
            return
        if len(GUIDE_ACTION.findall(self.instructions or "")) < 2:
            frappe.throw(
                _(
                    "Step {0} is done by hand, so its instructions are a guide to follow: put each action on a "
                    'numbered line of its own, such as "1. In Select Transaction, choose Sales Invoice.", as the '
                    "part frappe-setup-manual shows."
                ).format(self.step_id)
            )

    def on_trash(self) -> None:
        if applied_steps([self.name]):
            frappe.throw(_("Step {0} has changes that are applied: revert them first.").format(self.step_id))
        # Deleted with its plan, whose steps all go.
        if self.flags.with_plan:
            return
        if dependents := self.dependents(self.step_id):
            frappe.throw(
                _("Steps {0} use the records of step {1}: change them first.").format(
                    ", ".join(sorted(step.step_id for step, _arguments in dependents)), self.step_id
                )
            )

    def check_dependents(self, sections: list[str]) -> None:
        """Refuse to rename or move a step, or to change its kind or how many changes it makes, when
        a saved step that uses the records of its changes would no longer find them before it. The
        planner checks the whole plan as it will be before it saves its steps one by one
        (flags.checked_in_plan, see mcp/setup_proposals.py)."""
        if self.is_new() or self.flags.checked_in_plan:
            return
        before = self.get_doc_before_save()
        if not before or self.place(before) == self.place(self):
            return
        dependents = self.dependents(before.step_id)
        if not dependents:
            return
        used = {
            step_id for _step, arguments in dependents for values in arguments for step_id, _n in references(values)
        }
        steps = self.saved_steps(used - {before.step_id})
        steps[self.step_id] = frappe._dict(
            section=self.section, position=self.position, kind=self.kind, changes=len(self.changes)
        )
        for step, arguments in dependents:
            step.validate_references(arguments, sections, steps)

    @staticmethod
    def place(step: Document) -> tuple:
        """What the steps that use a step's records rely on: its ID, where it is applied, its kind
        and how many changes it makes."""
        return step.step_id, step.section, step.position, step.kind, len(step.changes)

    def dependents(self, step_id: str) -> list[tuple[Document, list[dict]]]:
        """The plan's other saved steps whose changes use the records of step `step_id`'s, each with
        its changes' arguments."""
        steps = frappe.get_all(
            SETUP_STEP_DOCTYPE,
            {"plan": self.plan, "name": ("!=", self.name)},
            ["name", "step_id", "section", "position"],
        )
        rows = frappe.get_all(
            SETUP_CHANGE_DOCTYPE,
            {"parenttype": SETUP_STEP_DOCTYPE, "parent": ("in", [step.name for step in steps] or [""])},
            ["parent", "arguments"],
            order_by="idx asc",
        )
        by_step = defaultdict(list)
        for row in rows:
            by_step[row.parent].append(row)
        found = []
        for step in steps:
            arguments = [change_arguments(row, step.step_id) for row in by_step[step.name]]
            if any(used == step_id for values in arguments for used, _number in references(values)):
                found.append((frappe.get_doc({"doctype": SETUP_STEP_DOCTYPE, "plan": self.plan, **step}), arguments))
        return found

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
        from crema.mcp.setup_runs import section_running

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
        """Every change calls a tool that changes data, those that name a DocType the step's, and a
        settings page's are updates."""
        if self.kind != CHANGE:
            return
        if not self.target_doctype and any("doctype" in values for values in arguments):
            frappe.throw(_("Step {0} makes changes, so it needs the DocType they are to.").format(self.step_id))
        settings = bool(self.target_doctype) and frappe.get_meta(self.target_doctype).issingle
        tools = change_tools()
        for row, values in zip(self.changes, arguments, strict=True):
            if row.tool not in tools:
                frappe.throw(
                    _("Change {0} of step {1}: {2} isn't a tool that changes data, as each change calls.").format(
                        row.idx, self.step_id, row.tool
                    )
                )
            if "doctype" in values and values["doctype"] != self.target_doctype:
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
            with_create_defaults(row.tool, self.target_doctype, values)
            # Laid out the same way whoever wrote it, for the consultant to read.
            row.arguments = json.dumps(values, indent=1, ensure_ascii=False)

    def validate_requirements(self, listed: set[str]) -> None:
        """The step, and each change, names only requirements the plan lists."""
        ids = listed_ids(self.requirement_ids)
        self.requirement_ids = ", ".join(ids)
        named = {*ids, *(row.requirement_id.strip() for row in self.changes if row.requirement_id)}
        if unknown := sorted(named - listed):
            frappe.throw(
                _("Step {0} names requirements the plan doesn't list: {1}.").format(self.step_id, ", ".join(unknown))
            )

    def validate_references(self, arguments: list[dict], sections: list[str], steps: dict | None = None) -> None:
        """Each record an earlier step makes that a change uses: a change of a step applied before
        this one, which says which of its changes when it has several, or a change of this step
        before it. `steps` are the plan's, by step ID, each with its section, position, kind and how
        many changes it makes: by default, those saved."""
        used = {
            (step_id, number, idx) for idx, values in enumerate(arguments, 1) for step_id, number in references(values)
        }
        if not used:
            return
        if steps is None:
            steps = self.saved_steps({step_id for step_id, _number, _idx in used})
        mine = run_order(sections, self.section, self.position)
        problems = []
        for step_id, number, idx in sorted(used, key=lambda item: (item[0], item[1] or 0, item[2])):
            step = steps.get(step_id)
            if step_id == self.step_id:
                if number is None or not 1 <= number < idx:
                    used_label = f"{step_id}.{number}" if number else step_id
                    problems.append(
                        _("Change {0} can use only the changes of its step before it, not {1}.").format(idx, used_label)
                    )
            elif step is None:
                problems.append(_("{0} isn't an earlier step of the plan.").format(step_id))
            elif step.kind != CHANGE:
                problems.append(_("{0} makes no changes.").format(step_id))
            elif step.section not in sections:
                problems.append(_("{0} isn't in a section of the plan.").format(step_id))
            elif run_order(sections, step.section, step.position) >= mine:
                problems.append(_("{0} is applied after {1}.").format(step_id, self.step_id))
            elif number is None and step.changes != 1:
                problems.append(
                    _("{0} makes {1} records: say which, e.g. {{{{{0}.1.name}}}}.").format(step_id, step.changes)
                )
            elif number is not None and not 1 <= number <= step.changes:
                problems.append(_("{0} has no change {1}.").format(step_id, number))
        if problems:
            frappe.throw(
                _("Step {0} uses records it can't: {1}").format(self.step_id, " ".join(dict.fromkeys(problems)))
            )

    def saved_steps(self, step_ids: set[str]) -> dict:
        """The plan's saved steps with these IDs, as validate_references takes them."""
        steps = frappe.get_all(
            SETUP_STEP_DOCTYPE,
            {"plan": self.plan, "step_id": ("in", step_ids)},
            ["name", "step_id", "section", "position", "kind"],
        )
        counts = Counter(
            frappe.get_all(
                SETUP_CHANGE_DOCTYPE,
                {"parenttype": SETUP_STEP_DOCTYPE, "parent": ("in", [step.name for step in steps] or [""])},
                pluck="parent",
            )
        )
        return {step.step_id: frappe._dict(step, changes=counts[step.name]) for step in steps}

    def track_edits(self, arguments: list[dict]) -> None:
        """Keep each change's arguments as first proposed, and mark those edited since, so what the
        consultant changes in a plan can be learnt from."""
        for row, values in zip(self.changes, arguments, strict=True):
            if not row.proposed_arguments:
                row.proposed_arguments = json.dumps(values, indent=1, ensure_ascii=False)
            row.edited = int(not same_arguments(row.proposed_arguments, row.arguments))


def get_permission_query_conditions(user: str | None = None) -> str:
    """The steps `user` may list: those of the plans they may (see Crema Setup Plan). Steps aren't
    shared themselves, so the plans shared with the user are named here."""
    user = user or frappe.session.user
    if sees_every_plan(user):
        return ""
    owned = (
        f"`tab{SETUP_STEP_DOCTYPE}`.`plan` in "
        f"(select `name` from `tab{SETUP_PLAN_DOCTYPE}` where `owner` = {frappe.db.escape(user)})"
    )
    if not (shared := get_shared(SETUP_PLAN_DOCTYPE, user)):
        return owned
    names = ", ".join(frappe.db.escape(name) for name in shared)
    return f"({owned} or `tab{SETUP_STEP_DOCTYPE}`.`plan` in ({names}))"


def has_permission(doc: Document, ptype: str | None, user: str) -> bool:
    """A step goes with its plan: reading it needs read on the plan, and changing, adding or
    removing it needs write on the plan.

    For a saved step, that is the plan it is in, read from the database, as well as the one the
    document names: Frappe checks a save against the document as the client sent it, so a plan given
    there could move the step out of a plan the user may only read."""
    plans = {doc.plan}
    if not doc.is_new():
        plans.add(frappe.db.get_value(SETUP_STEP_DOCTYPE, doc.name, "plan"))
    plans.discard(None)
    plans.discard("")
    plan_ptype = "write" if ptype in ("write", "create", "delete") else "read"
    return all(frappe.has_permission(SETUP_PLAN_DOCTYPE, plan_ptype, plan, user=user) for plan in plans)


def on_doctype_update() -> None:
    frappe.db.add_unique(SETUP_STEP_DOCTYPE, ["plan", "step_id"], constraint_name="unique_plan_step_id")
