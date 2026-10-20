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
own, logged as its tool's call, with its own change_id, so undo_change reverts it. The step's row
records what came of each change in the change's own transaction, so it never says Applied for a
change that was rolled back, nor misses one that was made.

A call runs changes for plan_run_seconds() at most, at least one, and stops between two: the next
call carries on from the first change not done, on the same approval, until the run expires. A
change whose call the web server ended part-way was rolled back with it, so once that call can no
longer be running, the change is run again (or found done, if it was committed). A section stops at
its first failure; a new approval covers the changes still to be made.
"""

import re
import time

import frappe
from frappe import _
from frappe.utils.safe_exec import is_safe_exec_enabled

from rtcamp_mcp.mcp import plans
from rtcamp_mcp.mcp.access import call_within, write_transaction
from rtcamp_mcp.mcp.settings import get_setting, plan_run_seconds, request_timeout
from rtcamp_mcp.mcp.setup_plans import (
    APPLIED,
    CHANGE,
    FAILED,
    PARTLY_APPLIED,
    PROPOSED,
    REFERENCE,
    REVERTED,
    SITE_EXISTS,
    SKIPPED,
    plan_sections,
)
from rtcamp_mcp.mcp.tool import MCPTool
from rtcamp_mcp.utils.contants import CHANGE_ID, SETUP_PLAN_DOCTYPE, SETUP_STEP_DOCTYPE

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


def plan_prerequisites(plan: str) -> dict:
    """What the user needs before any section is applied, worked out afresh each time: the roles
    each change still to be applied needs, by its DocType's permissions, and the site settings it
    needs. `met` once there is nothing left to set up."""
    needed, server_scripts = {}, False
    for step in plan_steps(plan):
        for row in step.changes:
            if not runnable(step, row):
                continue
            ptype = "create" if row.tool == "create_document" else "write"
            server_scripts = server_scripts or step.target_doctype == "Server Script"
            key = (step.target_doctype, ptype)
            if key not in needed and not frappe.has_permission(step.target_doctype, ptype):
                needed[key] = roles_for(step.target_doctype, ptype)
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


def section_states(plan: str) -> list[dict]:
    """The plan's sections in order, each Done, Ready (the next to apply) or Waiting, with how many
    changes it still has to apply, and whether a run of it is going on."""
    steps = plan_steps(plan)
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
    states = section_states(plan)
    state = next((item for item in states if item["section"] == section), None)
    if state is None:
        frappe.throw(_("The plan has no section {0}.").format(section))
    if state["state"] == DONE:
        frappe.throw(_("Section {0} has nothing left to apply.").format(section))
    if state["state"] == WAITING:
        earlier = [item["section"] for item in states[: states.index(state)] if item["state"] != DONE]
        frappe.throw(_("Apply or skip {0} first: sections are applied in the plan's order.").format(", ".join(earlier)))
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
            "summary": label(step, row),
        }
        for step, row in changes
    ]
    try:
        planned = plans.plan_steps(proposed, limit=max(len(proposed), 1))
    except (frappe.ValidationError, frappe.PermissionError) as e:
        raise type(e)(relabelled(str(e), labels)) from e
    return planned, [[step.name, row.name] for step, row in changes], labels


def resolve(value, records: dict, in_run: dict):
    """A change's arguments with each record of an earlier step they use filled in: as "{{stepN.key}}"
    of plans.py when that change runs in the same run, else the record's name, once applied, or
    known from the change itself (an update's, or the name given to a record named by hand)."""
    if isinstance(value, dict):
        return {key: resolve(item, records, in_run) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, records, in_run) for item in value]
    if not isinstance(value, str):
        return value
    return REFERENCE.sub(lambda match: _resolved(match, records, in_run), value)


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
    if key == "name" and (name := row.result_name if row.status == APPLIED else _known_name(row)):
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
    run = plans.new_plan(_("{0}: {1}").format(title, section), planned)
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
        except Exception:
            if run.status != plans.STOPPED:
                raise
            # The change's transaction was rolled back: what came of it is saved on its own.
            with write_transaction():
                record_change(step_name, row_name, FAILED, error=step.error)
            break
        ran += 1
    return section_progress(run, info)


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
    changes = [{**shown, "change": info["labels"][shown["number"] - 1]} for shown in progress["steps"]]
    status = progress["status"]
    if status == plans.RUNNING and run.next_step is not None:
        status = "running"
    done = sum(change["status"] == plans.DONE for change in changes)
    return {"status": status, "done": done, "of": len(changes), "changes": changes}


def skip_section(plan: str, section: str) -> list[str]:
    """Mark the section's changes still to be applied Skipped, so the next section is ready, and
    return their labels."""
    check_section_ready(plan, section, skipping=True)
    skipped = []
    for step in plan_steps(plan, section):
        rows = [row for row in step.changes if runnable(step, row)]
        for row in rows:
            row.status = SKIPPED
            skipped.append(label(step, row))
        if rows:
            step.status = step_status(step)
            step.flags.from_runner = True
            step.save()
    return skipped
