# Copyright (c) 2026, rtCamp and contributors
# For license information, please see license.txt

"""
A skill the MCP server serves: server instructions, a resource or a prompt (see mcp/skills.py).
Standard skills are synced from the apps' files; admins edit them and add their own here.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from rtcamp_mcp.mcp.registry import bump_registry_version
from rtcamp_mcp.mcp.skills import (
    ARGUMENT_NAME,
    INSTRUCTIONS,
    PROMPT,
    RESOURCE,
    SLUG,
    apply_standard_skill,
    argument_rows,
    find_standard_skill,
    placeholders,
)
from rtcamp_mcp.utils.contants import (
    MAX_INSTRUCTIONS_BYTES,
    MAX_SKILL_BYTES,
    MAX_SKILL_DESCRIPTION,
    SKILL_DOCTYPE,
)

# The fields a change to which makes a new version, and marks a standard skill customised.
VERSIONED_FIELDS = ("title", "skill_type", "description", "content", "part_of")


class CremaSkill(Document):
    # begin: auto-generated types
    # This code is auto-generated. Do not modify anything in this block.

    from typing import TYPE_CHECKING

    if TYPE_CHECKING:
        from frappe.core.doctype.has_role.has_role import HasRole
        from frappe.types import DF

        from rtcamp_mcp.crema.doctype.crema_skill_argument.crema_skill_argument import CremaSkillArgument

        app: DF.Data | None
        arguments: DF.Table[CremaSkillArgument]
        content: DF.MarkdownEditor
        customised: DF.Check
        description: DF.SmallText | None
        enabled: DF.Check
        is_standard: DF.Check
        part_of: DF.Link | None
        roles: DF.TableMultiSelect[HasRole]
        skill_type: DF.Literal["Server Instructions", "Resource", "Prompt"]
        slug: DF.Data
        title: DF.Data
        version: DF.Int
    # end: auto-generated types

    def validate(self) -> None:
        self.keep_standard_fields()
        self.validate_slug()
        self.validate_parts()
        self.validate_description()
        self.validate_content()
        if self.skill_type == PROMPT:
            self.validate_arguments()
        else:
            self.set("arguments", [])
        if self.skill_type == INSTRUCTIONS and self.enabled:
            self.validate_instructions_size()

    def before_save(self) -> None:
        before = self.get_doc_before_save()
        self.version = before.version if before else 0
        if not before or self.versioned_fields_changed(before):
            self.version += 1
            if before and self.is_standard and not self.flags.from_standard_file:
                self.customised = 1

    def on_update(self) -> None:
        # After the commit, or another worker could load the old skills again under the new version.
        frappe.db.after_commit.add(bump_registry_version)

    def on_trash(self) -> None:
        if self.is_standard and not self.flags.from_standard_file:
            frappe.throw(
                _("{0} ships this skill, so it can't be deleted. Disable it instead.").format(self.app),
                frappe.ValidationError,
            )

    def after_delete(self) -> None:
        frappe.db.after_commit.add(bump_registry_version)

    @frappe.whitelist(methods=["POST"])
    def reset_to_standard(self) -> None:
        """Replace an admin's edits to a standard skill with the text its app ships."""
        self.check_permission("write")
        if not self.is_standard:
            frappe.throw(_("Only a standard skill can be reset."), frappe.ValidationError)
        standard = find_standard_skill(self.slug, self.app)
        if not standard:
            frappe.throw(
                _("{0} no longer ships this skill: the next migrate makes it your own.").format(self.app),
                frappe.ValidationError,
            )
        apply_standard_skill(self, standard)
        self.save()

    def keep_standard_fields(self) -> None:
        """Only the sync from the apps' files decides whether a skill is standard."""
        if self.flags.from_standard_file:
            return
        before = self.get_doc_before_save()
        for fieldname in ("is_standard", "app", "customised"):
            self.set(fieldname, before.get(fieldname) if before else None)
        if not before:
            self.is_standard = self.customised = 0

    def validate_slug(self) -> None:
        self.slug = (self.slug or "").strip()
        if not SLUG.fullmatch(self.slug):
            frappe.throw(
                _("The slug may only hold lowercase letters, digits and single hyphens, e.g. timesheet-rules.")
            )
        if frappe.db.exists(SKILL_DOCTYPE, {"slug": self.slug, "name": ["!=", self.name]}):
            frappe.throw(_("There is already a skill with the slug {0}.").format(self.slug), frappe.DuplicateEntryError)

    def validate_parts(self) -> None:
        """A part is a part of a guide that isn't itself a part, and a guide with parts stays a guide."""
        if self.skill_type != RESOURCE:
            self.part_of = None
        parts = frappe.get_all(SKILL_DOCTYPE, filters={"part_of": self.name}, pluck="slug") if self.name else []
        if parts and self.skill_type != RESOURCE:
            frappe.throw(_("{0} are parts of this guide, so it stays a Resource.").format(", ".join(parts)))
        if not self.part_of:
            return
        if parts:
            frappe.throw(_("This guide has parts of its own, so it can't be a part of another."))
        guide = frappe.db.get_value(SKILL_DOCTYPE, self.part_of, ["skill_type", "part_of"], as_dict=True)
        if self.part_of == self.name or not guide or guide.skill_type != RESOURCE or guide.part_of:
            frappe.throw(_("Part of must be a guide (a Resource skill) that isn't itself a part."))

    def validate_description(self) -> None:
        """A resource's or prompt's description is how the AI, or the user, knows when to use it: the
        server instructions list every guide's, in every conversation."""
        self.description = (self.description or "").strip()
        if self.skill_type == INSTRUCTIONS:
            self.description = ""
            return
        if not self.description:
            frappe.throw(_("Say what this skill is for, and when to use it, in its description."))
        if len(self.description) > MAX_SKILL_DESCRIPTION:
            frappe.throw(_("The description may hold at most {0} characters.").format(MAX_SKILL_DESCRIPTION))

    def validate_content(self) -> None:
        if len((self.content or "").encode()) > MAX_SKILL_BYTES:
            frappe.throw(_("The content may hold at most {0} KB.").format(MAX_SKILL_BYTES // 1024))

    def validate_arguments(self) -> None:
        names = [row.argument_name for row in self.arguments]
        for name in names:
            if not ARGUMENT_NAME.fullmatch(name or ""):
                frappe.throw(_("Argument {0} may only hold lowercase letters, digits and underscores.").format(name))
        if len(set(names)) != len(names):
            frappe.throw(_("Each argument needs a name of its own."))
        if unknown := sorted(placeholders(self.content) - set(names)):
            frappe.throw(_("The content uses {0}, which no argument is named.").format(", ".join(unknown)))

    def validate_instructions_size(self) -> None:
        """All enabled server instructions go to every client that connects, so together they must
        stay small: they take up the AI's context in every conversation."""
        others = frappe.get_all(
            SKILL_DOCTYPE,
            filters={"skill_type": INSTRUCTIONS, "enabled": 1, "name": ["!=", self.name]},
            pluck="content",
        )
        total = sum(len((content or "").encode()) for content in [*others, self.content])
        if total > MAX_INSTRUCTIONS_BYTES:
            frappe.throw(
                _(
                    "All enabled server instructions together may hold at most {0} KB; with this one they hold {1} KB."
                ).format(MAX_INSTRUCTIONS_BYTES // 1024, round(total / 1024, 1))
            )

    def versioned_fields_changed(self, before: Document) -> bool:
        if any(self.has_value_changed(fieldname) for fieldname in VERSIONED_FIELDS):
            return True
        return argument_rows(self) != argument_rows(before)
