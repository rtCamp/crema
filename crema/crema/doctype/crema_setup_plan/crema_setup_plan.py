# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

"""
A setup plan the planner applies (see mcp/setup_plans.py): a client's requirements, each with the
quote and page it comes from, and the sections it is applied in, in order. Its steps are Crema Setup
Step records, which name their section, and the requirements they meet by their IDs.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from crema.mcp.setup_plans import APPLIED, change_arguments, listed_ids
from crema.utils.contants import SETUP_CHANGE_DOCTYPE, SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE


class CremaSetupPlan(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.types import DF

        from crema.crema.doctype.crema_setup_requirement.crema_setup_requirement import CremaSetupRequirement
        from crema.crema.doctype.crema_setup_section.crema_setup_section import CremaSetupSection

        client: DF.Data | None
        domain: DF.Data | None
        requirements: DF.Table[CremaSetupRequirement]
        sections: DF.Table[CremaSetupSection]
        summary: DF.SmallText | None
        title: DF.Data
    # end: auto-generated types

    def validate(self) -> None:
        self.check_title()
        ids, sections = self.check_lists()
        if self.is_new():
            return
        if missing := sorted(self.requirements_of_steps() - ids):
            frappe.throw(_("Steps meet requirements {0}, so they stay in the plan.").format(", ".join(missing)))
        steps = frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": self.name}, ["name", "section"])
        if missing := sorted({step.section for step in steps} - sections):
            frappe.throw(_("Steps are in sections {0}, so they stay in the plan.").format(", ".join(missing)))
        self.check_steps_in_new_order([step.name for step in steps])

    def check_title(self) -> None:
        """Raise if a new plan, or one given a new title, takes another plan's title. A plan is found
        again by its title, and one saved again by mistake, rather than revised, would be applied twice."""
        self.title = (self.title or "").strip()
        if not self.is_new() and frappe.db.get_value(SETUP_PLAN_DOCTYPE, self.name, "title") == self.title:
            return
        filters = {"title": self.title, "name": ["!=", self.name]} if self.name else {"title": self.title}
        if other := frappe.db.get_value(SETUP_PLAN_DOCTYPE, filters):
            shown = other if frappe.has_permission(SETUP_PLAN_DOCTYPE, "read", other) else _("another plan")
            frappe.throw(
                _(
                    "There is already a setup plan titled {0} ({1}). Revise that plan, or give this one a title of its own."
                ).format(self.title, shown)
            )

    def check_lists(self) -> tuple[set[str], set[str]]:
        """Raise unless each requirement and section is listed once, and return their IDs and
        names. The sections are numbered in the order they are listed, which is the order they are
        applied in, however the list was made."""
        ids = unique(self.requirements, "requirement_id", _("Requirement {0} is listed twice."))
        sections = unique(self.sections, "section", _("Section {0} is listed twice."))
        for idx, row in enumerate(self.sections, 1):
            row.idx = idx
        return ids, sections

    def check_steps_in_new_order(self, steps: list[str]) -> None:
        """Once the sections are put in another order, check again that each step uses only records
        of steps applied before it."""
        order = [row.section for row in self.sections]
        before = self.get_doc_before_save()
        if before and [row.section for row in before.sections] == order:
            return
        for name in steps:
            step = frappe.get_doc(SETUP_STEP_DOCTYPE, name)
            step.validate_references([change_arguments(row, step.step_id) for row in step.changes], order)

    def on_trash(self) -> None:
        """Delete the plan's steps with it, unless some of their changes are applied: those are
        reverted first, so the plan keeps the record of what the planner changed."""
        steps = frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": self.name}, ["name", "step_id"])
        applied = applied_steps([step.name for step in steps])
        if applied:
            step_ids = sorted(step.step_id for step in steps if step.name in applied)
            frappe.throw(_("Steps {0} are applied: revert them before deleting the plan.").format(", ".join(step_ids)))
        for step in steps:
            # Part of deleting the plan, which the user may.
            frappe.delete_doc(
                SETUP_STEP_DOCTYPE, step.name, ignore_permissions=True, flags=frappe._dict(with_plan=True)
            )

    def requirements_of_steps(self) -> set[str]:
        """The IDs of the requirements the plan's steps say they meet."""
        steps = frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": self.name}, ["name", "requirement_ids"])
        ids = {item for step in steps for item in listed_ids(step.requirement_ids)}
        if steps:
            ids |= set(
                frappe.get_all(
                    SETUP_CHANGE_DOCTYPE,
                    {"parenttype": SETUP_STEP_DOCTYPE, "parent": ("in", [step.name for step in steps])},
                    pluck="requirement_id",
                )
            )
        ids.discard(None)
        ids.discard("")
        return ids


def unique(rows: list, fieldname: str, twice: str) -> set[str]:
    """The values of `fieldname` in `rows`, trimmed, or raise with `twice` if one is there twice."""
    seen = set()
    for row in rows:
        value = (row.get(fieldname) or "").strip()
        row.set(fieldname, value)
        if value in seen:
            frappe.throw(twice.format(value))
        seen.add(value)
    return seen


def get_permission_query_conditions(user: str | None = None) -> str:
    """The plans `user` may list: their own, or every plan for a System Manager. Frappe adds the
    plans shared with them itself."""
    user = user or frappe.session.user
    if sees_every_plan(user):
        return ""
    return f"`tab{SETUP_PLAN_DOCTYPE}`.`owner` = {frappe.db.escape(user)}"


def has_permission(doc: Document, ptype: str | None, user: str) -> bool:
    """A plan is the planner's who made it: another planner may not read or change it, nor plant a
    change in it for its planner to apply with their own permissions. Frappe still allows a plan
    shared with the user, as it checks shares after this; a System Manager may open every plan.

    A saved plan's owner is read from the database, not from the document: Frappe checks a save
    against the document as the client sent it, so an owner given there could take the plan over."""
    if sees_every_plan(user):
        return True
    owner = doc.owner if doc.is_new() else frappe.db.get_value(SETUP_PLAN_DOCTYPE, doc.name, "owner")
    return not owner or owner.lower() == user.lower()


def sees_every_plan(user: str) -> bool:
    """Whether `user` may open every plan, whoever made it: System Managers, as the plans' admins."""
    return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def applied_steps(steps: list[str]) -> set[str]:
    """Those of `steps` with a change that is applied."""
    if not steps:
        return set()
    return set(
        frappe.get_all(
            SETUP_CHANGE_DOCTYPE,
            {"parenttype": SETUP_STEP_DOCTYPE, "parent": ("in", steps), "status": APPLIED},
            pluck="parent",
        )
    )
