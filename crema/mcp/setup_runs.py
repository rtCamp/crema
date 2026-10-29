"""
Applying a setup plan, one section at a time (see setup_plans.py): what the consultant needs first,
which section is next, and running a section's changes.

Before any section is applied, the plan's prerequisites must be met (plan_prerequisites): the roles
the consultant needs for each change, as each DocType's permissions say, and the site settings some
changes need, such as server_script_enabled for Server Scripts. Sections are applied in the plan's
order: one is ready once each before it is done, every change in it applied, skipped, or there on
the site already (Exists).

The consultant approves a section's changes at once. Each is checked as its tool checks it, with the
records earlier steps made filled in (section_plan), and kept as approved, as a plan of plans.py
(start_section_run), which run_section runs as run_plan runs a plan: each change in a call of its
own, logged as its tool's call, with its own change_id, so undo_change reverts it. The approval
covers every change of the section, those that can't be taken back or that delete or remove
something too, such as submitting opening entries, which a plan of start_plan would ask about again:
its preview marks them. The step's row
records what came of each change in the change's own transaction, so it never says Applied for a
change that was rolled back, nor misses one that was made.

A change that makes a Custom Field reads back the fieldname it was made with (use_made_field). One
the plan didn't expect, as when a hook names fields its own way, is then used by the plan's later
changes about that DocType in place of the one expected, as a record an earlier step makes is: what
the user approved is the field the change makes.

A call runs changes for plan_run_seconds() at most, at least one, and stops between two: the next
call carries on from the first change not done, on the same approval, until the run expires. A
change whose call the web server ended part-way was rolled back with it, so once that call can no
longer be running, the change is run again (or found done, if it was committed). A section stops at
its first failure; a new approval covers the changes still to be made.
"""

import hashlib
import json
import re
import time

import frappe
from frappe import _
from frappe.utils.safe_exec import is_safe_exec_enabled

from crema.mcp import plans
from crema.mcp.access import call_within, write_transaction
from crema.mcp.changes import CUSTOM_FIELD, custom_fieldname
from crema.mcp.field_references import about_doctype, made_fieldname, with_field_renamed
from crema.mcp.settings import get_setting, plan_run_seconds, request_timeout
from crema.mcp.setup_plans import (
    APPLIED,
    CHANGE,
    FAILED,
    PARTLY_APPLIED,
    PROPOSED,
    REFERENCE,
    REVERTED,
    SITE_EXISTS,
    SKIPPED,
    change_action,
    change_tools,
    map_strings,
    plan_sections,
)
from crema.mcp.tool import MCPTool
from crema.utils.contants import CHANGE_ID, SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE

# Under plans.KEY_PREFIX + SETUP_RUN + a plan and a section: the section's run, as
# {"run": its plans.py ID, "changes": [[step, change row], ...] in run order, "labels": ["S-07.2", ...]}.
SETUP_RUN = "setup:"
# Where a section stands: done, ready to apply next, or waiting for one before it.
DONE, READY, WAITING = "Done", "Ready", "Waiting"
# A change that may still be applied.
TO_DO = (PROPOSED, FAILED, REVERTED)
# Roles no one is given, which a list of the roles a change needs leaves out.
UNASSIGNABLE_ROLES = frozenset({"Administrator", "Guest", "All"})


def plan_steps(plan: str, section: str | None = None) -> list:
    """The plan's steps the user may read, or those of one section, in the order they are applied
    within a section."""
    filters = {"plan": plan, **({"section": section} if section else {})}
    names = frappe.get_list(SETUP_STEP_DOCTYPE, filters, pluck="name", order_by="position asc, step_id asc")
    return [frappe.get_doc(SETUP_STEP_DOCTYPE, name) for name in names]


def runnable(step, row) -> bool:
    """Whether the change is still to be applied: not applied, skipped, nor there on the site already."""
    return step.kind == CHANGE and row.status in TO_DO and row.site_state != SITE_EXISTS


def label(step, row) -> str:
    """How a change is named to the user: its step's ID, and its number when the step has several."""
    return step.step_id if len(step.changes) == 1 else f"{step.step_id}.{row.idx}"


# Prerequisites


def plan_prerequisites(plan: str, steps: list | None = None) -> dict:
    """What the user needs before any section is applied, worked out afresh each time: the roles
    each change still to be applied needs, by its DocType's permissions, and the site settings it
    needs. `met` once there is nothing left to set up. `steps` are the plan's, if already loaded,
    or as they are about to be saved."""
    tools, needed, server_scripts = change_tools(), {}, False
    for step in plan_steps(plan) if steps is None else steps:
        for row in step.changes:
            if not runnable(step, row) or row.tool not in tools:
                continue
            server_scripts = server_scripts or step.target_doctype == "Server Script"
            for key in tools[row.tool].permissions_needed(**frappe.parse_json(row.arguments)):
                if key not in needed and not frappe.has_permission(*key):
                    needed[key] = roles_for(*key)
    roles = [{"doctype": doctype, "permission": ptype, "roles": roles} for (doctype, ptype), roles in needed.items()]
    site_settings = []
    if server_scripts and not is_safe_exec_enabled():
        site_settings.append(
            {
                "setting": "server_script_enabled",
                "how": "bench set-config -g server_script_enabled 1",
                "why": _("Server Scripts are saved, but run only once Server Scripts are enabled for the bench."),
            }
        )
    return {"met": not roles and not site_settings, "roles": roles, "site_settings": site_settings}


def roles_for(doctype: str, ptype: str) -> list[str]:
    """The roles that give `ptype` permission on `doctype`, any one of which will do. The one place
    the AI names roles, for the consultants who use the planner: they set the site up."""
    meta = frappe.get_meta(doctype)
    return sorted(
        {perm.role for perm in meta.permissions if not perm.permlevel and perm.get(ptype)} - UNASSIGNABLE_ROLES
    )


def prerequisites_text(prerequisites: dict) -> str:
    """The unmet prerequisites, for the AI to tell the user."""
    lines = [
        _("To {0} {1}, one of these roles: {2}.").format(
            _(need["permission"]), _(need["doctype"]), ", ".join(need["roles"])
        )
        for need in prerequisites["roles"]
    ]
    lines += [
        _("{0}: {1} Set it with: {2}").format(item["setting"], item["why"], item["how"])
        for item in prerequisites["site_settings"]
    ]
    return "\n".join(lines)


# Sections


def section_states(plan: str, steps: list | None = None) -> list[dict]:
    """The plan's sections in order, each Done, Ready (the next to apply) or Waiting, with how many
    changes it still has to apply, and whether a run of it is going on."""
    steps = plan_steps(plan) if steps is None else steps
    states, earlier_to_do = [], False
    for section in plan_sections(plan):
        to_do = sum(runnable(step, row) for step in steps if step.section == section for row in step.changes)
        state = DONE if not to_do else WAITING if earlier_to_do else READY
        earlier_to_do = earlier_to_do or bool(to_do)
        states.append({"section": section, "state": state, "to_do": to_do, "running": section_running(plan, section)})
    return states


def check_section_ready(plan: str, section: str, skipping: bool = False) -> None:
    """Raise unless `section` is the plan's next to apply (or to skip), and, to apply it, the plan's
    prerequisites are met."""
    # Only a planner who may change the plan applies or skips its sections, which record what came of
    # each change on its steps.
    frappe.has_permission(SETUP_PLAN_DOCTYPE, "write", plan, throw=True)
    states = section_states(plan)
    state = next((item for item in states if item["section"] == section), None)
    if state is None:
        frappe.throw(_("The plan has no section {0}.").format(section))
    if state["state"] == DONE:
        frappe.throw(_("Section {0} has nothing left to apply.").format(section))
    if state["state"] == WAITING:
        earlier = [item["section"] for item in states[: states.index(state)] if item["state"] != DONE]
        frappe.throw(_("Apply or skip {0} first: sections are applied in the plan's order.").format(", ".join(earlier)))
    # The user's own run goes on, on its approval, or is replaced by a new one; no one else's is.
    if state["running"] and (skipping or section_run(plan, section)[0].user != frappe.session.user):
        frappe.throw(_("Section {0} is being applied: wait until it is done.").format(section))
    if not skipping and not (prerequisites := plan_prerequisites(plan))["met"]:
        frappe.throw(
            _("Set up what the plan needs first:") + "\n" + prerequisites_text(prerequisites), frappe.PermissionError
        )


def section_changes(plan: str, section: str) -> list[tuple]:
    """The section's changes still to be applied, as (step, change row), in the order they run."""
    return [(step, row) for step in plan_steps(plan, section) for row in step.changes if runnable(step, row)]


def section_plan(plan: str, section: str) -> tuple[list[tuple[plans.Step, dict]], list[list[str]], list[str]]:
    """The section's changes still to be applied, each checked as its tool checks it, with its
    preview, as plans.plan_steps returns them; with which step and change row each is, and their
    labels. Raises, naming each change that can't be made, e.g. "S-07.2: ...".
    """
    proposed, changes, labels = section_proposed(plan, section)
    return checked(proposed, labels, planner=True), changes, labels


def section_proposed(plan: str, section: str) -> tuple[list[dict], list[list[str]], list[str]]:
    """The section's changes still to be applied, as plans.plan_steps takes them, with the records
    of earlier steps they use filled in; with which step and change row each is, and their labels."""
    changes = section_changes(plan, section)
    limit = get_setting("max_section_changes")
    if len(changes) > limit:
        frappe.throw(
            _("Section {0} has {1} changes, more than the {2} one approval may apply. Split it.").format(
                section, len(changes), limit
            )
        )
    in_run = {(step.name, row.name): number for number, (step, row) in enumerate(changes, 1)}
    records = {step.step_id: step for step in plan_steps(plan)}
    labels = [label(step, row) for step, row in changes]
    proposed = [
        {
            "tool": row.tool,
            "arguments": resolve(frappe.parse_json(row.arguments), records, in_run),
            # What it does, which its preview says by this when it uses an earlier change's record.
            "summary": change_action(row.tool, step.target_doctype),
        }
        for step, row in changes
    ]
    return proposed, [[step.name, row.name] for step, row in changes], labels


def checked(proposed: list[dict], labels: list[str], planner: bool = False) -> list[tuple[plans.Step, dict]]:
    """The changes, each checked as its tool checks it, with its preview, as plans.plan_steps
    returns them; or raise, naming each change that can't be made by its label. A section's changes
    may call the planner's tools (`planner`)."""
    try:
        return plans.plan_steps(proposed, limit=max(len(proposed), 1), planner=planner)
    except (frappe.ValidationError, frappe.PermissionError) as e:
        raise type(e)(relabelled(str(e), labels)) from e


def section_version(plan: str, section: str) -> str:
    """The version of what applying the section previews: its steps as saved, and the records its
    changes update, as they are (see MCPTool.version)."""
    proposed = section_proposed(plan, section)[0]
    return version_of(steps_version(plan_steps(plan, section)), plans.plan_version(proposed, planner=True))


def resolve(value, records: dict, in_run: dict):
    """A change's arguments with each record of an earlier step they use filled in: as "{{stepN.key}}"
    of plans.py when that change runs in the same run, else the record's name, once applied, or
    known from the change itself (an update's, or the name given to a record named by hand)."""
    return map_strings(value, lambda text: REFERENCE.sub(lambda match: _resolved(match, records, in_run), text))


def _resolved(match: re.Match, records: dict, in_run: dict) -> str:
    step_id, number, key = match.groups()
    step = records.get(step_id)
    if step is None or not step.changes:
        frappe.throw(_("{0} isn't a step of the plan that makes changes.").format(step_id))
    row = step.changes[int(number or 1) - 1]
    if (step.name, row.name) in in_run:
        return f"{{{{step{in_run[(step.name, row.name)]}.{key}}}}}"
    if key == "doctype":
        return step.target_doctype
    there = row.status == APPLIED or row.site_state == SITE_EXISTS
    if key == "name" and (name := row.result_name if there else _known_name(row)):
        return name
    frappe.throw(_("{0} isn't applied, so its record's {1} isn't known yet.").format(label(step, row), key))


def _known_name(row) -> str | None:
    """The name of the record a change makes or changes, when the change itself says it."""
    arguments = frappe.parse_json(row.arguments)
    name = arguments.get("name")
    return name if isinstance(name, str) and name else None


def relabelled(message: str, labels: list[str]) -> str:
    """plans.plan_steps' problems, "Step 3: ...", as "S-07.2: ...", the change the user knows."""
    before, after = _("Step {0}: {1}").format("{0}", "").split("{0}")
    prefix = re.compile(f"^{re.escape(before)}(\\d+){re.escape(after)}", re.MULTILINE)
    return prefix.sub(lambda match: f"{labels[int(match[1]) - 1]}: ", message)


# Running a section


def run_key(plan: str, section: str) -> str:
    return f"{plans.KEY_PREFIX}{SETUP_RUN}{plan}:{section}"


def section_run(plan: str, section: str) -> tuple[plans.Plan, dict] | None:
    """The section's latest run, whoever approved it, and what it runs, or None."""
    info = frappe.cache.get_value(run_key(plan, section), expires=True, use_local_cache=False)
    run = plans.load_plan(info["run"]) if isinstance(info, dict) else None
    return (run, info) if run else None


def section_running(plan: str, section: str) -> bool:
    """Whether a run of the section has changes left and hasn't stopped or expired."""
    found = section_run(plan, section)
    return bool(found and _going_on(found[0]))


def _going_on(run: plans.Plan) -> bool:
    return run.status == plans.RUNNING and not run.expired() and run.next_step is not None


def start_section_run(plan: str, section: str, planned: list, changes: list, labels: list) -> plans.Plan:
    """Keep the section's changes as the user approved them, as a run that run_section runs. It
    replaces the section's earlier run, and leaves the user's plans made with start_plan alone."""
    title = frappe.db.get_value(SETUP_PLAN_DOCTYPE, plan, "title")
    # The section's approval covers every change, none of which asks the user again.
    for step, _preview in planned:
        step.asks_again = False
    run = plans.new_plan(_("{0}: {1}").format(title, section), planned, planner=True)
    plans.save_plan(run)
    info = {"run": run.plan_id, "changes": changes, "labels": labels}
    frappe.cache.set_value(run_key(plan, section), info, expires_in_sec=plans.KEEP_SECONDS)
    return run


def running_approval(plan: str, section: str) -> str | None:
    """The approval of the user's own run of the section that is going on, which a call carrying on
    with it runs on (see MCPTool.approval), or None."""
    found = section_run(plan, section)
    if not found or found[0].user != frappe.session.user or not _going_on(found[0]):
        return None
    run = found[0]
    return plans.run_id(run, run.next_step)


def run_section(tool: MCPTool, plan: str, section: str) -> dict:
    """Run the changes of the section's run the user approved, in order, as far as they go in this
    call: until they are all done, one fails, or plan_run_seconds() have passed. Returns where the
    run stands (section_progress)."""
    found = section_run(plan, section)
    if not found:
        frappe.throw(_("Section {0} has no approved run: approve it first.").format(section))
    run, info = found
    if run.user != frappe.session.user:
        frappe.throw(_("Section {0} is being applied by {1}.").format(section, run.user))
    plans.next_to_run(run)  # raises, saying why, once the run has ended
    deadline = time.monotonic() + plan_run_seconds()
    ran = 0
    while (step := run.next_step) is not None and run.status == plans.RUNNING:
        if ran and time.monotonic() >= deadline:
            break
        step_name, row_name = info["changes"][step.number - 1]
        if step.status == plans.IN_PROGRESS and _recovered(run, step, info):
            continue
        try:
            with call_within(tool, {"plan": plan, "section": section}, plans.step_change_id(run, step)):
                plans.run_step(run, step)
                record_change(step_name, row_name, APPLIED, step.result or {})
                use_made_field(plan, run, step)
        except Exception:
            if run.status != plans.STOPPED:
                raise
            # The change's transaction was rolled back: what came of it is saved on its own.
            with write_transaction():
                record_change(step_name, row_name, FAILED, error=step.error)
            break
        ran += 1
    return section_progress(run, info)


def use_made_field(plan: str, run: plans.Plan, step: plans.Step) -> None:
    """Once a change has made a Custom Field, read back the fieldname it was made with, which the
    change's result then gives. If it isn't the one the plan expects, from its label, the plan's
    later changes about its DocType use the one it has: those still to run in this run, as what the
    user approved is the field the change makes, and those of later sections, which show as edited."""
    arguments = step.arguments if isinstance(step.arguments, dict) else {}
    record = (step.result or {}).get("name")
    if step.tool != "create_document" or arguments.get("doctype") != CUSTOM_FIELD or not record:
        return
    if not (made := made_fieldname(record)):
        return
    step.result["fieldname"] = made
    values = arguments.get("values") or {}
    planned = custom_fieldname(values)
    if not planned or planned == made:
        return
    step.result["planned_fieldname"] = planned
    doctype = values.get("dt")
    for later in run.steps[step.number :]:
        if later.status == plans.PENDING and about_doctype(later.arguments, doctype):
            later.arguments = with_field_renamed(later.arguments, planned, made)
    edited = []
    for plan_step in plan_steps(plan):
        changed = False
        for row in plan_step.changes:
            proposed = frappe.parse_json(row.arguments)
            if row.status not in TO_DO or not about_doctype(proposed, doctype):
                continue
            if (renamed := with_field_renamed(proposed, planned, made)) != proposed:
                row.arguments = json.dumps(renamed, indent=1, ensure_ascii=False)
                edited.append(label(plan_step, row))
                changed = True
        if changed:
            plan_step.flags.from_runner = True
            plan_step.save()
    if edited:
        step.result["now_used_by"] = ", ".join(edited)


def _recovered(run: plans.Plan, step: plans.Step, info: dict) -> bool:
    """For a change a call claimed and never finished, as when the web server ended it: once that
    call can no longer be running, find it done if it was committed, else let it run again. Raises
    while it may still be running."""
    key = plans.claim_key(run, step)
    remaining = frappe.cache.ttl(key)
    if remaining > 0 and plans.CLAIM_SECONDS - remaining < request_timeout():
        frappe.throw(_("{0} is being applied by another call already.").format(info["labels"][step.number - 1]))
    frappe.cache.delete(key)
    row = _change_row(*info["changes"][step.number - 1])
    if row.status == APPLIED:
        step.status, step.result = plans.DONE, {"name": row.result_name, CHANGE_ID: row.change_id}
        if run.next_step is None:
            run.status = plans.FINISHED
    else:
        step.status = plans.PENDING
    plans.save_plan(run)
    return step.status == plans.DONE


def record_change(step_name: str, row_name: str, status: str, result: dict | None = None, error: str | None = None):
    """Save what came of a change on its row, and where its step stands now, as the user."""
    step = frappe.get_doc(SETUP_STEP_DOCTYPE, step_name)
    row = next(row for row in step.changes if row.name == row_name)
    row.status, row.error = status, error
    if status == APPLIED:
        row.result_name, row.change_id = (result or {}).get("name"), (result or {}).get(CHANGE_ID)
    step.status, step.error = step_status(step), error
    step.flags.from_runner = True
    step.save()


def _change_row(step_name: str, row_name: str):
    step = frappe.get_doc(SETUP_STEP_DOCTYPE, step_name)
    return next(row for row in step.changes if row.name == row_name)


def step_status(step) -> str:
    """Where a step stands, from its changes, leaving out those there on the site already."""
    statuses = [row.status for row in step.changes if row.site_state != SITE_EXISTS]
    if not statuses:
        return step.status
    if APPLIED in statuses:
        return APPLIED if set(statuses) == {APPLIED} else PARTLY_APPLIED
    if FAILED in statuses:
        return FAILED
    if set(statuses) in ({SKIPPED}, {REVERTED}):
        return statuses[0]
    return PROPOSED


def section_progress(run: plans.Plan, info: dict) -> dict:
    """Where a section's run stands: running (call again to go on), finished or stopped, and each
    change, by its label."""
    progress = plans.progress(run)
    changes = [
        {**without_change_id(shown), "change": info["labels"][shown["number"] - 1]} for shown in progress["steps"]
    ]
    status = progress["status"]
    if status == plans.RUNNING and run.next_step is not None:
        status = "running"
    done = sum(change["status"] == plans.DONE for change in changes)
    return {"status": status, "done": done, "of": len(changes), "changes": changes}


def without_change_id(shown: dict) -> dict:
    """A change as plans.progress shows it, without the change_id it is undone by: the planner's
    changes are reverted a step at a time (revert_setup_step), so that the plan says so."""
    if "result" in shown:
        shown = {**shown, "result": {key: value for key, value in shown["result"].items() if key != CHANGE_ID}}
    return shown


def skip_section(plan: str, section: str) -> list[dict]:
    """Mark the section's changes still to be applied Skipped, so the next section is ready, and
    return each, as {"change": its label, "step", "row", "status": what it was}, to put them back."""
    check_section_ready(plan, section, skipping=True)
    skipped = []
    for step in plan_steps(plan, section):
        rows = [row for row in step.changes if runnable(step, row)]
        for row in rows:
            skipped.append({"change": label(step, row), "step": step.name, "row": row.name, "status": row.status})
            row.status = SKIPPED
        if rows:
            step.status = step_status(step)
            step.flags.from_runner = True
            step.save()
    return skipped


def check_unskippable(plan: str, section: str, skipped: list[dict]) -> list:
    """The steps of the changes skip_section skipped, to put them back as they were, or raise if
    one has changed since, or a later section has changes applied: they were applied without these."""
    sections = plan_sections(plan)
    later = sections[sections.index(section) + 1 :] if section in sections else []
    steps = plan_steps(plan)
    applied = [
        label(step, row) for step in steps if step.section in later for row in step.changes if row.status == APPLIED
    ]
    if applied:
        frappe.throw(
            _("Changes of later sections are applied ({0}), so the changes of {1} can't be put back.").format(
                ", ".join(applied), section
            )
        )
    by_name = {step.name: step for step in steps}
    for item in skipped:
        step = by_name.get(item["step"])
        row = next((row for row in step.changes if row.name == item["row"]), None) if step else None
        if row is None or row.status != SKIPPED:
            frappe.throw(_("{0} has changed since it was skipped, so nothing was put back.").format(item["change"]))
    return [by_name[name] for name in dict.fromkeys(item["step"] for item in skipped)]


def unskip_section(plan: str, section: str, skipped: list[dict]) -> list[str]:
    """Put the changes skip_section skipped back as they were, to apply, and return their labels."""
    statuses = {item["row"]: item["status"] for item in skipped}
    for step in check_unskippable(plan, section, skipped):
        for row in step.changes:
            row.status = statuses.get(row.name, row.status)
        step.status = step_status(step)
        step.flags.from_runner = True
        step.save()
    return [item["change"] for item in skipped]


# Reverting a step


def plan_step(plan: str, step_id: str):
    """The plan's step with this ID, if the user may read it, or raise."""
    names = frappe.get_list(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": step_id}, pluck="name", limit=1)
    if not names:
        frappe.throw(_("The plan has no step {0}.").format(step_id), frappe.DoesNotExistError)
    return frappe.get_doc(SETUP_STEP_DOCTYPE, names[0])


def revert_plan(plan: str, step_id: str) -> tuple:
    """The step, its applied changes, last first, each undone by an undo_change call checked as that
    tool checks it, with its preview, as plans.plan_steps returns them, and their labels. A change
    whose record a later record links to can't be undone, which says so."""
    step = plan_step(plan, step_id)
    step.check_permission("write")
    if section_running(plan, step.section):
        frappe.throw(_("Section {0} is being applied: revert its steps once it is done.").format(step.section))
    rows = [row for row in reversed(step.changes) if row.status == APPLIED]
    if not rows:
        frappe.throw(_("Step {0} has no changes applied.").format(step_id))
    labels = [label(step, row) for row in rows]
    proposed = [
        {"tool": "undo_change", "arguments": {"change_id": row.change_id}, "summary": change}
        for row, change in zip(rows, labels, strict=True)
    ]
    return step, rows, proposed, labels


def revert_version(plan: str, step_id: str) -> str:
    """The version of what reverting the step previews: the step as saved, and its records as they
    are."""
    step, _rows, proposed, _labels = revert_plan(plan, step_id)
    return version_of(steps_version([step]), plans.plan_version(proposed))


def revert_step(tool: MCPTool, plan: str, step, rows: list, planned: list, labels: list) -> dict:
    """Undo the step's applied changes the user approved, last first, each in a call of its own,
    logged as undo_change's, and marked Reverted on its row in the same transaction. Stops at the
    first that fails, which stays applied."""
    run = plans.new_plan(_("Revert {0}").format(step.step_id), planned)
    reverted, failed = [], None
    for (planned_step, _preview), row, change in zip(planned, rows, labels, strict=True):
        try:
            with call_within(tool, {"plan": plan, "step": step.step_id}, plans.step_change_id(run, planned_step)):
                plans.run_step(run, planned_step)
                record_change(step.name, row.name, REVERTED)
        except Exception:
            if run.status != plans.STOPPED:
                raise
            failed = {"change": change, "error": planned_step.error}
            break
        reverted.append(change)
    status = frappe.db.get_value(SETUP_STEP_DOCTYPE, step.name, "status")
    return {"step": step.step_id, "status": status, "reverted": reverted, "failed": failed}


# Versions


def steps_version(steps: list) -> str:
    """When each of the steps was last saved."""
    return version_of(*((step.name, str(step.modified)) for step in steps))


def saved_version(plan: str) -> str:
    """When the plan and each of its steps were last saved."""
    modified = frappe.db.get_value(SETUP_PLAN_DOCTYPE, plan, "modified")
    return version_of(str(modified), steps_version(plan_steps(plan)))


def version_of(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()
