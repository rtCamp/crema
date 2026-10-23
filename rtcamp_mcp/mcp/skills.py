"""
Skills: what the AI is told beyond the tools' own descriptions. Each Crema Skill record is one of:

- Server Instructions: sent to every client when it connects, in initialize's instructions.
  The enabled ones are joined, standard ones first.
- Resource: listed by resources/list, and read by resources/read as Markdown at
  erp://rtcamp/skills/<slug>. The AI reads one when it needs it.
- Prompt: listed by prompts/list. prompts/get replaces each {{argument}} in the content with what
  the user gave: plain text replacement, so no template code ever runs.

A skill with roles goes only to users who have one of them; one without goes to every MCP user.

A guide too long to read at once is split into parts: Resource skills that link to it in Part of
(part_of; a file names the guide by its slug). Only the guide is listed in the server instructions;
get_skill returns its parts with their descriptions, and the AI reads a part only when the request
needs what it covers. A part is served only with its guide. Each part is a skill of its own, with
its own size limit, and an admin can add one in Desk, such as a guide to one business domain.

Admins (Crema Manager or System Manager) add skills in Desk. Apps ship standard ones as .md files in
the folders their rtcamp_mcp_skills hook lists, by path from the app's folder; this app's own
server instructions are one. Each file is named <slug>.md and starts with YAML front matter:

    ---
    title: Timesheet rules
    type: resource                  # instructions, resource or prompt
    description: How to log time.   # what a resource or prompt is for
    roles: [Projects User]          # optional
    part_of: timesheets             # a resource's: the slug of the guide it is a part of
    arguments:                      # a prompt's
      - name: project
        description: The project's name
        required: true
    ---
    The content, in Markdown.

Migrate, and installing or uninstalling an app, syncs them to Crema Skill records marked standard.
An admin may disable one or change its roles. Once they edit anything else it is marked customised
and migrate stops updating it, until they reset it to the standard text. A standard skill whose
file is gone is deleted, unless it was customised: then it stays, as the admin's own.

The registry (registry.py) loads the enabled skills with the tools, and saving a skill has every
worker load them again.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import frappe
import yaml

from rtcamp_mcp.utils.contants import APP_SKILLS_HOOK, SKILL_DOCTYPE

INSTRUCTIONS, RESOURCE, PROMPT = "Server Instructions", "Resource", "Prompt"
# The `type` of a standard skill file, and the skill type it stands for.
FILE_TYPES = {"instructions": INSTRUCTIONS, "resource": RESOURCE, "prompt": PROMPT}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ARGUMENT_NAME = re.compile(r"[a-z_][a-z0-9_]*")
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.DOTALL)


@dataclass(frozen=True)
class Skill:
    """An enabled Crema Skill, as the server serves it."""

    slug: str
    title: str
    type: str
    description: str
    content: str
    # Each {"name": ..., "description": ..., "required": bool}.
    arguments: tuple[dict[str, Any], ...] = ()
    # Who gets it; empty for everyone.
    roles: frozenset[str] = frozenset()
    # A guide's part: the slug of the guide it is a part of.
    part_of: str = ""

    def visible_to(self, roles: set[str]) -> bool:
        return not self.roles or bool(self.roles & roles)

    def prompt_messages(self, **arguments: str) -> list[dict[str, Any]]:
        """The prompt's content with each {{argument}} replaced by its value, or by nothing when
        an optional one is left out."""
        values = {argument["name"]: arguments.get(argument["name"], "") for argument in self.arguments}
        text = PLACEHOLDER.sub(lambda match: values.get(match[1], match[0]), self.content)
        return [{"role": "user", "content": {"type": "text", "text": text}}]


@dataclass
class StandardSkill:
    """A skill as an app's .md file defines it."""

    app: str
    slug: str
    title: str
    type: str
    content: str
    description: str = ""
    arguments: list[dict[str, Any]] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    part_of: str = ""


def load_skills() -> list[Skill]:
    """The site's enabled skills, standard ones first, each in the order it was added."""
    rows = frappe.get_all(
        SKILL_DOCTYPE,
        filters={"enabled": 1},
        fields=["name", "slug", "title", "skill_type", "description", "content", "part_of"],
        order_by="is_standard desc, creation asc",
    )
    if not rows:
        return []
    # A part is loaded only with its guide, by the guide's slug.
    slugs = {row.name: row.slug for row in rows}
    rows = [row for row in rows if not row.part_of or row.part_of in slugs]
    names = [row.name for row in rows]
    arguments, roles = {}, {}
    for row in frappe.get_all(
        "Crema Skill Argument",
        filters={"parenttype": SKILL_DOCTYPE, "parent": ["in", names]},
        fields=["parent", "argument_name", "description", "required"],
        order_by="idx asc",
    ):
        argument = {"name": row.argument_name, "required": bool(row.required)}
        if row.description:
            argument["description"] = row.description
        arguments.setdefault(row.parent, []).append(argument)
    for row in frappe.get_all(
        "Has Role", filters={"parenttype": SKILL_DOCTYPE, "parent": ["in", names]}, fields=["parent", "role"]
    ):
        roles.setdefault(row.parent, set()).add(row.role)

    return [
        Skill(
            slug=row.slug,
            title=row.title,
            type=row.skill_type,
            description=row.description or "",
            content=row.content or "",
            arguments=tuple(arguments.get(row.name, ())),
            roles=frozenset(roles.get(row.name, ())),
            part_of=slugs.get(row.part_of, ""),
        )
        for row in rows
    ]


def served_skills(skills: list[Skill], roles: set[str]) -> list[Skill]:
    """The skills users with `roles` get: those meant for one of their roles, with each part only
    if its guide is among them."""
    visible = [skill for skill in skills if skill.visible_to(roles)]
    guides = {skill.slug for skill in visible if skill.type == RESOURCE and not skill.part_of}
    return [skill for skill in visible if not skill.part_of or skill.part_of in guides]


def guide_parts(skills: list[Skill], slug: str) -> list[Skill]:
    """The parts of the guide `slug` among `skills`, in order."""
    return [skill for skill in skills if skill.type == RESOURCE and skill.part_of == slug]


def placeholders(content: str) -> set[str]:
    """The argument names a prompt's content uses, as {{name}}."""
    return set(PLACEHOLDER.findall(content or ""))


def skill_folders() -> list[tuple[str, Path]]:
    """Each installed app's standard skill folders, from its rtcamp_mcp_skills hook."""
    folders = []
    for app in frappe.get_installed_apps():
        app_folder = Path(frappe.get_app_source_path(app)).resolve()
        for entry in frappe.get_hooks(APP_SKILLS_HOOK, app_name=app):
            folder = (app_folder / entry).resolve()
            if folder.is_relative_to(app_folder) and folder.is_dir():
                folders.append((app, folder))
            else:
                frappe.log_error(f"MCP skill folder {entry} of {app} was not found")
    return folders


def read_standard_skills(folders: list[tuple[str, Path]]) -> dict[str, StandardSkill]:
    """The skills in `folders`, by slug. A file that can't be read, or whose slug another file has
    already taken, is left out and recorded in the Error Log."""
    skills: dict[str, StandardSkill] = {}
    for app, folder in folders:
        for path in sorted(folder.glob("*.md")):
            try:
                skill = parse_skill_file(app, path)
                if skill.slug in skills:
                    raise ValueError(f"{skills[skill.slug].app} already has a skill named {skill.slug}.")
            except Exception:
                frappe.log_error(f"MCP skill {path} was not added")
                continue
            skills[skill.slug] = skill
    return skills


def parse_skill_file(app: str, path: Path) -> StandardSkill:
    """The skill a standard .md file defines; raise ValueError if it isn't valid."""
    match = FRONT_MATTER.match(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError("A skill file must start with front matter between --- lines.")
    meta = yaml.safe_load(match[1]) or {}
    if not isinstance(meta, dict):
        raise ValueError("The front matter must be a mapping.")
    if not SLUG.fullmatch(path.stem):
        raise ValueError("The file name must be lowercase letters, digits and hyphens.")
    if not isinstance(meta.get("title"), str) or not meta["title"].strip():
        raise ValueError("title is required.")
    if meta.get("type") not in FILE_TYPES:
        raise ValueError(f"type must be one of {', '.join(FILE_TYPES)}.")

    roles = meta.get("roles") or []
    if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
        raise ValueError("roles must be a list of role names.")
    arguments = meta.get("arguments") or []
    if not isinstance(arguments, list) or not all(isinstance(a, dict) and a.get("name") for a in arguments):
        raise ValueError("arguments must be a list, each with a name.")
    part_of = meta.get("part_of") or ""
    if part_of and (meta["type"] != "resource" or not isinstance(part_of, str) or not SLUG.fullmatch(part_of)):
        raise ValueError("part_of is a resource's, and is the slug of the guide it is a part of.")

    return StandardSkill(
        app=app,
        slug=path.stem,
        title=meta["title"].strip(),
        type=FILE_TYPES[meta["type"]],
        content=match[2].strip() + "\n",
        description=str(meta.get("description") or "").strip(),
        arguments=[
            {
                "name": str(argument["name"]),
                "description": str(argument.get("description") or ""),
                "required": bool(argument.get("required")),
            }
            for argument in arguments
        ],
        roles=roles,
        part_of=part_of,
    )


def sync_standard_skills(folders: list[tuple[str, Path]] | None = None) -> None:
    """Bring the standard Crema Skill records in line with the apps' skill files (all installed
    apps' when `folders` is None). Runs as Administrator, on install, migrate and app changes."""
    standard = read_standard_skills(skill_folders() if folders is None else folders)
    existing = {
        row.slug: row
        for row in frappe.get_all(SKILL_DOCTYPE, fields=["name", "slug", "is_standard", "customised", "part_of"])
    }

    # Guides before their parts, which must name a guide that is there.
    for slug, skill in sorted(standard.items(), key=lambda item: bool(item[1].part_of)):
        row = existing.get(slug)
        if row and not row.is_standard:
            frappe.log_error(f"MCP skill {slug} of {skill.app} was not added: an admin's skill has that slug")
            continue
        if row and row.customised:
            continue
        doc = frappe.get_doc(SKILL_DOCTYPE, row.name) if row else frappe.new_doc(SKILL_DOCTYPE)
        before = standard_values(doc)
        apply_standard_skill(doc, skill)
        if doc.is_new() or standard_values(doc) != before:
            _save_quietly(doc, slug)

    # Parts before their guides, which can't be deleted while a part links to them.
    for slug, row in sorted(existing.items(), key=lambda item: not item[1].part_of):
        if row.is_standard and slug not in standard:
            doc = frappe.get_doc(SKILL_DOCTYPE, row.name)
            doc.flags.from_standard_file = True
            if row.customised or frappe.db.exists(SKILL_DOCTYPE, {"part_of": row.name}):
                # The admin's edits are kept, as a skill of their own, and so is a guide with parts left.
                doc.is_standard, doc.app, doc.customised = 0, None, 0
                _save_quietly(doc, slug)
            else:
                doc.delete()


def after_app_change(app_name: str) -> None:
    """Sync the standard skills after an app is installed or uninstalled."""
    sync_standard_skills()


def apply_standard_skill(doc, skill: StandardSkill) -> None:
    """Set the fields of a Crema Skill record that its file decides. Whether it is enabled, and its
    roles once it exists, are the admin's to change, so they are only set on a new record."""
    doc.flags.from_standard_file = True
    doc.update(
        {
            "slug": skill.slug,
            "title": skill.title,
            "skill_type": skill.type,
            "description": skill.description,
            "content": skill.content,
            "part_of": guide_name(skill.part_of),
            "is_standard": 1,
            "app": skill.app,
            "customised": 0,
        }
    )
    doc.set(
        "arguments",
        [
            {"argument_name": a["name"], "description": a["description"], "required": int(a["required"])}
            for a in skill.arguments
        ],
    )
    if doc.is_new():
        doc.set("roles", [{"role": role} for role in skill.roles])


def guide_name(slug: str) -> str | None:
    """The record of the guide with `slug`, which a part's file names. One that isn't there is left
    by its slug, for the save to refuse."""
    if not slug:
        return None
    return frappe.db.get_value(SKILL_DOCTYPE, {"slug": slug}) or slug


def standard_values(doc) -> tuple:
    """The values of the fields a standard skill's file decides, to tell whether they changed."""
    return (
        doc.get("title"),
        doc.get("skill_type"),
        doc.get("description") or "",
        doc.get("content") or "",
        doc.get("part_of") or "",
        doc.get("is_standard"),
        doc.get("app"),
        argument_rows(doc),
    )


def argument_rows(doc) -> tuple:
    return tuple(
        (row.argument_name, row.description or "", int(row.required or 0)) for row in doc.get("arguments") or []
    )


def find_standard_skill(slug: str, app: str) -> StandardSkill | None:
    """The standard skill `app` ships as `slug`, if its file is still there."""
    folders = [(folder_app, folder) for folder_app, folder in skill_folders() if folder_app == app]
    return read_standard_skills(folders).get(slug)


def _save_quietly(doc, slug: str) -> None:
    """Save a standard skill, or record in the Error Log why it can't be, without stopping the
    sync: one app's bad skill file must not break migrate."""
    frappe.db.savepoint("mcp_skill_sync")
    try:
        doc.save()
    except Exception:
        frappe.db.rollback(save_point="mcp_skill_sync")
        frappe.log_error(f"MCP skill {slug} was not added")
