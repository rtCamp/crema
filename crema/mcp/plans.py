"""
Plans: a request that takes two or more changes, approved by the user once and run step by step.

The AI proposes every step at once with start_plan (tools/plans.py): for each, a tool that changes
data and its arguments, in the order they run. The plan's preview is each step's own preview, checked
as the tool checks it, so the user sees every change before approving any of them. A step that uses
an earlier step's result, such as the name of the record step 1 creates ("{{step1.name}}"), is
checked as far as it can be without that result (MCPTool.check_planned), such as which fields it
sets, and in full when it runs; its preview shows what it is given. Each step is checked as it will
be once the steps before it are done: a record an earlier step deletes or cancels
(MCPTool.planned_removal) no longer stops it (removed_before()), so a plan can remove what links to
a record, then the record.

Once the user confirms the plan, it is kept here, in Redis, for the user who approved it, and
run_plan runs its steps in order, in one call, as far as they go: the approval card makes that call
itself when the user approves the plan in it, and shows each step as it runs. A step whose tool
creates or changes records (kind write) runs on the plan's approval; run_plan stops before any
other, which asks the user to confirm it with its own preview (MCPTool.asks_again_in_plan), and
goes on from it once they do. Each step runs as a call of its tool would on its own: in a
transaction of its own, logged as that tool's call with the plan's ID, and with its own change_id
to undo it by.

A plan stops at the first step that fails or is refused, and the steps done stay done; the AI
proposes the rest as a new plan if the user still wants them. A plan no step of which has run for
the plan_idle_minutes setting expires the same way, and approving a new plan ends the user's
earlier one.

Plans are state, not cache: hooks.py lists KEY_PREFIX in persistent_cache_keys, so bench
clear-cache doesn't drop a plan halfway through.
"""

import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import frappe
from frappe import _
from frappe.model import table_fields

from crema.mcp.access import arguments_schema, check_arguments, check_tool_enabled, with_message
from crema.mcp.changes import form_filled, left_out_note, set_form_filled_note
from crema.mcp.confirm import confirmation_id
from crema.mcp.log import current_call
from crema.mcp.preview import as_text, make_preview, make_table
from crema.mcp.query import get_meta_for_mcp
from crema.mcp.settings import get_setting
from crema.mcp.tool import MCPTool
from crema.utils.contants import CHANGE_ID

KEY_PREFIX = "crema:plan:"
# Under KEY_PREFIX + ACTIVE + a user: the ID of the plan they approved last.
ACTIVE = "active:"
# Under KEY_PREFIX + CLAIMED + a plan's ID and a step's number: set by the call that runs the step.
CLAIMED = "claimed:"
# How long a plan is kept after it was approved or a step last ran, to say what came of it.
KEEP_SECONDS = 24 * 60 * 60
# How long a step stays claimed should the call running it never finish.
CLAIM_SECONDS = 10 * 60
PLAN_ID_LENGTH = 16
# "{{step1.name}}" in a step's arguments: the value of `name` in step 1's result.
REFERENCE = re.compile(r"\{\{\s*step(\d+)\.(\w+)\s*\}\}")
# The tools that make and run plans and setup plans, which can't be steps of one.
PLAN_TOOLS = frozenset(
    {"start_plan", "run_plan", "save_setup_plan", "apply_setup_section", "skip_setup_section", "revert_setup_step"}
)
# In frappe.flags while a plan's steps are checked before approval: the records the steps checked so
# far delete or cancel, as {(doctype, name): "Delete" or "Cancel"} (see removed_before()).
PLANNED_REMOVALS = "mcp_planned_removals"

# What has come of a plan, and of each of its steps.
RUNNING, FINISHED, STOPPED, REPLACED = "running", "finished", "stopped", "replaced"
PENDING, IN_PROGRESS, DONE, FAILED = "pending", "running", "done", "failed"
# What progress() says of a plan no step of which has run for too long.
EXPIRED = "expired"
# What progress() shows of a done step's result: the record it made or changed, and its change_id.
# The last three, for a Custom Field a setup plan's change makes (setup_runs.use_made_field).
SHOWN_RESULT = ("doctype", "name", "form_url", "list_url", CHANGE_ID, "fieldname", "planned_fieldname", "now_used_by")


@dataclass
class Step:
    """A step of a plan: one call of a tool that changes data."""

    number: int
    tool: str
    arguments: dict
    # What it does, e.g. "Create Task", as the plan's preview showed it.
    action: str
    asks_again: bool
    # The earlier steps whose results its arguments use.
    uses: list[int] = field(default_factory=list)
    # For a step that uses none: the record its preview showed, and its version then.
    record: tuple[str, str] | None = None
    version: str | None = None
    status: str = PENDING
    # The plain values of what it returned, which later steps may use, and its change_id.
    result: dict | None = None
    error: str | None = None


@dataclass
class Plan:
    plan_id: str
    user: str
    title: str
    steps: list[Step]
    status: str = RUNNING
    # When it was approved, or a step of it last ran (Unix time).
    last_run: float = field(default_factory=time.time)
    # Whether its steps may call the planner's tools: a run of a setup plan's section (setup_runs.py).
    planner: bool = False

    @property
    def next_step(self) -> Step | None:
        return next((step for step in self.steps if step.status in (PENDING, IN_PROGRESS)), None)

    def expired(self) -> bool:
        return self.status == RUNNING and time.time() - self.last_run > get_setting("plan_idle_minutes") * 60


# Proposing a plan


def plan_steps(steps: list[dict], limit: int | None = None, planner: bool = False) -> list[tuple[Step, dict]]:
    """The steps the AI proposes, each checked, with its preview. Raises, listing what is wrong with
    every step at once, so the AI can fix them all before the user is asked. At most `limit` steps,
    or the max_plan_steps setting: the planner runs longer ones (see setup_plans.py), whose steps
    may call its tools too (`planner`)."""
    limit = limit or get_setting("max_plan_steps")
    if len(steps) > limit:
        frappe.throw(
            _("A plan takes at most {0} steps. Plan the first {0}, and the rest once they are done.").format(limit)
        )
    tools = step_tools(planner)
    planned, problems, denied = [], [], False
    removals = frappe.flags[PLANNED_REMOVALS] = {}
    try:
        for number, proposed in enumerate(steps, 1):
            try:
                step, preview = _plan_step(number, proposed, tools)
            # A name already taken is a NameError, which isn't a ValidationError.
            except (frappe.ValidationError, frappe.PermissionError, frappe.NameError) as e:
                denied = denied or isinstance(e, frappe.PermissionError)
                problems.append(_("Step {0}: {1}").format(number, with_message(e)))
                continue
            planned.append((step, preview))
            removal = None if step.uses else tools[step.tool].planned_removal(**step.arguments)
            if removal:
                removals[removal[:2]] = removal[2]
    finally:
        frappe.flags[PLANNED_REMOVALS] = None
    if problems:
        frappe.throw("\n".join(problems), frappe.PermissionError if denied else frappe.ValidationError)
    return planned


def removed_before(doctype: str, name: str) -> str | None:
    """While a plan's steps are checked before approval: "Delete" or "Cancel" if a step before the
    one being checked deletes or cancels the record, so its checks count it as done."""
    return (frappe.flags.get(PLANNED_REMOVALS) or {}).get((doctype, name))


def plan_preview(title: str | None, planned: list[tuple[Step, dict]]) -> dict:
    """What the user approves: the plan, with each step's preview."""
    asking = [str(step.number) for step, _preview in planned if step.asks_again]
    note = _("Creates and updates run as soon as you approve the plan.")
    if asking:
        note += " " + _("These steps ask you to confirm them again when they're reached: {0}.").format(
            ", ".join(asking)
        )
    steps = [
        {**preview, "number": step.number, "asks_again": step.asks_again, "uses": step.uses}
        for step, preview in planned
    ]
    return {**make_preview(_("Approve the plan"), note=note), "title": plan_title(title, planned), "steps": steps}


def plan_version(steps: list[dict], planner: bool = False) -> str:
    """The version of what the plan's preview showed: each step's (see MCPTool.version)."""
    tools = step_tools(planner)
    versions = []
    for proposed in steps:
        tool, arguments = tools.get(proposed.get("tool")), proposed.get("arguments") or {}
        versions.append(tool.version(**arguments) if tool and not references(arguments) else None)
    return hashlib.sha256(json.dumps(versions, default=str).encode()).hexdigest()


def plan_title(title: str | None, planned: list) -> str:
    return title or _("{0} changes").format(len(planned))


def step_tools(planner: bool = False) -> dict[str, MCPTool]:
    """The tools a step may call: those that change data, but for the plan tools themselves, and
    the planner's, which are only for some users (MCPTool.planner), unless the plan is a run of a
    setup plan's section (`planner`), which only they apply."""
    from crema.mcp.registry import get_registry

    return {
        tool.name: tool
        for tool in get_registry().tools
        if tool.writes and tool.name not in PLAN_TOOLS and (planner or not tool.planner)
    }


def _plan_step(number: int, proposed: dict, tools: dict[str, MCPTool]) -> tuple[Step, dict]:
    tool = tools.get(proposed["tool"])
    if tool is None:
        frappe.throw(_("{0} is not a tool that changes data, as each step of a plan is.").format(proposed["tool"]))
    check_tool_enabled(tool)
    arguments = proposed.get("arguments") or {}
    check_arguments(arguments_schema(tool), arguments)
    uses = sorted(references(arguments))
    if later := [used for used in uses if used >= number]:
        frappe.throw(_("A step can only use the results of the steps before it, not of step {0}.").format(later[0]))

    if uses:
        tool.check_planned(**unknown_results(arguments))
        preview = _uses_preview(tool, arguments, proposed.get("summary"), uses)
        # By its kind: what it would ask depends on values only known once it runs.
        asks_again, record, version = MCPTool.asks_again_in_plan(tool, **arguments), None, None
    else:
        preview = tool.preview(**arguments)
        asks_again, version = tool.asks_again_in_plan(**arguments), tool.version(**arguments)
        record = (preview["record"]["doctype"], preview["record"]["name"]) if preview.get("record") else None
    step = Step(number, tool.name, arguments, preview["action"], asks_again, uses, record, version)
    return step, preview


def _uses_preview(tool: MCPTool, arguments: dict, summary: str | None, uses: list[int]) -> dict:
    """The preview of a step that uses earlier steps' results: what it is given, and that it is
    checked when it runs."""
    doctype = arguments.get("doctype")
    meta = get_meta_for_mcp(doctype) if isinstance(doctype, str) else None
    # Said in the note, with the values it sets, rather than listed.
    named = arguments.get("set_form_filled")
    arguments = {key: value for key, value in arguments.items() if key != "set_form_filled"}
    left_out, named_note = [], None
    if meta and isinstance(arguments.get("values"), dict):
        values, left_out = form_filled(meta, arguments["values"], named)
        named_note = set_form_filled_note(meta, values, named)
        arguments = {**arguments, "values": values}
    details, tables = [], []
    for key, value in arguments.items():
        if not isinstance(value, dict):
            details.append((_("DocType") if key == "doctype" else frappe.unscrub(key), _shown(value)))
            continue
        for fieldname, item in value.items():
            df = meta.get_field(fieldname) if meta else None
            if df and df.fieldtype in table_fields and _are_rows(item):
                tables.append(_rows_table(df, item))
            else:
                details.append((_label(meta, fieldname), _shown(item)))
    action = summary or tool.title or frappe.unscrub(tool.name)
    note = _("Checked in full when it runs, since it uses the result of step {0}.").format(
        ", ".join(str(used) for used in uses)
    )
    if named_note:
        note = named_note + " " + note
    if left_out:
        note += " " + left_out_note(left_out)
    values = arguments.get("values")
    title = values.get(meta.get_title_field()) if meta and isinstance(values, dict) else None
    subject = _shown(title) if title not in (None, "") else None
    return make_preview(action, None, details, note, tables, subject)


def _label(meta, fieldname: str) -> str:
    df = meta.get_field(fieldname) if meta else None
    return _(df.label) if df and df.label else frappe.unscrub(fieldname)


def _are_rows(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(row, dict) for row in value)


def _rows_table(df, rows: list[dict]) -> dict:
    """Child rows a step sets, as a table with a column for each field the rows give."""
    child = frappe.get_meta(df.options)
    keys = list(dict.fromkeys(key for row in rows for key in row))
    cells = [[_shown(row[key]) if row.get(key) is not None else "" for key in keys] for row in rows]
    return make_table(_(df.label), [_label(child, key) for key in keys], cells)


def _shown(value: Any) -> str:
    """A value of a step's arguments as the user reads it, saying which earlier result it uses."""
    return REFERENCE.sub(lambda match: _("{1} from step {0}").format(*match.groups()), as_text(value))


# Running a plan


def start(plan: Plan) -> None:
    """Keep the plan the user has just approved, which ends their earlier one, if it is running."""
    active = KEY_PREFIX + ACTIVE + plan.user
    previous = frappe.cache.get_value(active, expires=True, use_local_cache=False)
    if previous and (earlier := load_plan(previous)) and earlier.status == RUNNING:
        earlier.status = REPLACED
        save_plan(earlier)
    save_plan(plan)
    frappe.cache.set_value(active, plan.plan_id, expires_in_sec=KEEP_SECONDS)


def new_plan(title: str | None, planned: list[tuple[Step, dict]], planner: bool = False) -> Plan:
    steps = [step for step, _preview in planned]
    plan_id = frappe.generate_hash(length=PLAN_ID_LENGTH)
    return Plan(plan_id, frappe.session.user, plan_title(title, planned), steps, planner=planner)


def get_plan(plan_id: str) -> Plan:
    """The session user's plan, or raise. A run of a setup plan's section isn't one: only the
    planner's tools run it (setup_runs.run_section), for a user who may use the planner, recording
    each change on the setup plan."""
    plan = load_plan(plan_id)
    if plan is None or plan.user != frappe.session.user or plan.planner:
        frappe.throw(_("There is no plan {0} of yours.").format(plan_id), frappe.DoesNotExistError)
    return plan


def save_plan(plan: Plan) -> None:
    frappe.cache.set_value(KEY_PREFIX + plan.plan_id, asdict(plan), expires_in_sec=KEEP_SECONDS)


def next_to_run(plan: Plan) -> Step:
    """The plan's next step, or raise, saying why, if the plan has ended."""
    if plan.status == REPLACED:
        frappe.throw(_("This plan was replaced by a newer one the user approved."))
    if plan.status == FINISHED:
        frappe.throw(_("Every step of this plan is done."))
    if plan.status == STOPPED:
        failed = next(step for step in plan.steps if step.status == FAILED)
        frappe.throw(
            _("This plan stopped at step {0}: {1}").format(failed.number, failed.error) + "\n" + standing(plan)
        )
    if plan.expired():
        minutes = get_setting("plan_idle_minutes")
        frappe.throw(
            _("This plan expired, as no step of it ran for {0} minutes.").format(minutes) + " " + standing(plan)
        )
    return plan.next_step


def run_id(plan: Plan, step: Step) -> str:
    """The ID of a call of run_plan that starts at `step` on the plan's approval: not a change of its
    own, as each step it runs is logged with the change's own ID."""
    return confirmation_id(f"{plan.plan_id}:run:{step.number}")


def claim(plan: Plan, step: Step) -> None:
    """Mark the step as being run by this call, or raise if another call is running it."""
    # set_value can't set a key only if it isn't set, so this sets the key it would, with the site's
    # prefix, in a pipeline.
    key = claim_key(plan, step)
    with frappe.cache.pipeline() as pipe:
        pipe.set(key, 1, nx=True, ex=CLAIM_SECONDS)
        (claimed,) = pipe.execute()
    if not claimed:
        frappe.throw(_("Step {0} is being run already.").format(step.number))
    # Kept at once, whatever comes of the call's transaction, so the approval card shows it running.
    step.status = IN_PROGRESS
    save_plan(plan)


def claim_key(plan: Plan, step: Step) -> str:
    """The Redis key, with the site's prefix, that marks the step as being run."""
    return frappe.cache.make_key(f"{KEY_PREFIX}{CLAIMED}{plan.plan_id}:{step.number}")


def run_step(plan: Plan, step: Step) -> None:
    """Run the step in the call running it (see access.call_within), and record what came of it. A
    step that asks the user again was checked when they confirmed its preview; any other is refused
    if its record has changed since the plan's approval."""
    claim(plan, step)
    try:
        tool, arguments = step_call(plan, step)
        if not step.asks_again:
            check_unchanged_since_approval(plan, step, tool, arguments)
        result = tool.execute(**arguments)
    except Exception as e:
        raise step_failed(plan, step, e) from e
    step_done(plan, step, result)


def step_call(plan: Plan, step: Step) -> tuple[MCPTool, dict]:
    """The tool the step calls and its arguments (see step_arguments), with the call logged as the
    tool's own, with the plan's ID and the step's number. Refused if an admin has switched the tool
    off since the plan was approved."""
    tool, arguments = step_arguments(plan, step)
    if call := current_call():
        call.run_as(tool, arguments, plan.plan_id, step.number)
    check_tool_enabled(tool)
    return tool, arguments


def step_arguments(plan: Plan, step: Step) -> tuple[MCPTool, dict]:
    """The tool the step calls, and its arguments, with the earlier results they use filled in."""
    tool = step_tools(plan.planner).get(step.tool)
    if tool is None:
        frappe.throw(_("{0} is no longer a tool the AI may use.").format(step.tool))
    arguments = resolved(step.arguments, plan)
    if step.uses:
        check_arguments(arguments_schema(tool), arguments)
    return tool, arguments


def step_change_id(plan: Plan, step: Step) -> str:
    """The ID a step that runs on the plan's approval is made with, and undone by."""
    return confirmation_id(f"{plan.plan_id}:{step.number}")


def check_unchanged_since_approval(plan: Plan, step: Step, tool: MCPTool, arguments: dict) -> None:
    """Raise if the record the step's preview showed has changed since the user approved the plan,
    unless an earlier step of it is what changed it."""
    if step.version is None or step.record is None:
        return
    touched = {tuple(earlier.record) for earlier in plan.steps if earlier.status == DONE and earlier.record}
    touched |= {_result_record(earlier) for earlier in plan.steps if earlier.status == DONE}
    if tuple(step.record) in touched:
        return
    if tool.version(**arguments) != step.version:
        doctype, name = step.record
        frappe.throw(_("{0} {1} has changed since the user approved the plan.").format(_(doctype), name))


def step_done(plan: Plan, step: Step, result: Any) -> None:
    """Record what the step returned, once the call's transaction commits: a step whose change is
    rolled back isn't done."""
    step.status = DONE
    kept = result.items() if isinstance(result, dict) else ()
    step.result = {key: value for key, value in kept if isinstance(value, str | int | float | bool)}
    if (call := current_call()) and call.undo:
        step.result[CHANGE_ID] = call.confirmation
    plan.last_run = time.time()
    if plan.next_step is None:
        plan.status = FINISHED
    frappe.db.after_commit.add(lambda: save_plan(plan))


def step_failed(plan: Plan, step: Step, error: Exception) -> Exception:
    """Stop the plan at the step, which failed or was refused, and return the error to raise, saying
    where the plan stands."""
    error = with_message(error)
    step.status, step.error = FAILED, str(error)
    plan.status, plan.last_run = STOPPED, time.time()
    # Kept whatever comes of the call's transaction, which is rolled back.
    save_plan(plan)
    if not isinstance(error, frappe.ValidationError | frappe.PermissionError):
        return error
    message = _("Step {0} was not done, so the plan stopped: {1}").format(step.number, error)
    return type(error)(message + "\n" + standing(plan))


def progress(plan: Plan) -> dict:
    """Where the plan stands, step by step: what each done step made or changed, and why a step that
    failed did."""
    following = plan.next_step
    steps = []
    for step in plan.steps:
        shown = {"number": step.number, "action": step.action, "status": step.status, "asks_again": step.asks_again}
        if step.result:
            shown["result"] = {key: step.result[key] for key in SHOWN_RESULT if key in step.result}
        if step.error:
            shown["error"] = step.error
        steps.append(shown)
    return {
        "plan_id": plan.plan_id,
        "title": plan.title,
        "status": EXPIRED if plan.expired() else plan.status,
        "steps": steps,
        "next_step": following.number if following else None,
    }


def standing(plan: Plan) -> str:
    """Which steps are done and which aren't, for the AI to tell the user."""
    done = [str(step.number) for step in plan.steps if step.status == DONE]
    left = [str(step.number) for step in plan.steps if step.status != DONE]
    parts = [_("Steps done: {0}.").format(", ".join(done))] if done else []
    if left:
        parts.append(
            _("Steps not done: {0}. If the user still wants them, propose them as a new plan.").format(", ".join(left))
        )
    return " ".join(parts)


def references(value: Any) -> set[int]:
    """The steps whose results `value`, a step's arguments, uses."""
    if isinstance(value, str):
        return {int(number) for number, _key in REFERENCE.findall(value)}
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return set().union(*(references(item) for item in items))


def unknown_results(value: Any) -> Any:
    """`value`, a step's arguments, with each value that uses an earlier step's result as None, as
    MCPTool.check_planned takes them."""
    if isinstance(value, str):
        return None if REFERENCE.search(value) else value
    if isinstance(value, dict):
        return {key: unknown_results(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unknown_results(item) for item in value]
    return value


def resolved(value: Any, plan: Plan) -> Any:
    """`value` with each reference to an earlier step's result replaced by the result's value: as it
    is, when the reference is the whole text, or as text within it."""
    if isinstance(value, str):
        if whole := REFERENCE.fullmatch(value):
            return _result_value(plan, *whole.groups())
        return REFERENCE.sub(lambda match: str(_result_value(plan, *match.groups())), value)
    if isinstance(value, dict):
        return {key: resolved(item, plan) for key, item in value.items()}
    if isinstance(value, list):
        return [resolved(item, plan) for item in value]
    return value


def _result_value(plan: Plan, number: str, key: str) -> Any:
    step = plan.steps[int(number) - 1]
    value = (step.result or {}).get(key)
    if value is None:
        frappe.throw(_("Step {0}'s result has no {1}.").format(number, key))
    return value


def _result_record(step: Step) -> tuple | None:
    result = step.result or {}
    return (result.get("doctype"), result.get("name")) if result.get("doctype") else None


def load_plan(plan_id: str) -> Plan | None:
    """The plan, whoever approved it, or None once it is no longer kept."""
    data = frappe.cache.get_value(KEY_PREFIX + plan_id, expires=True, use_local_cache=False)
    if not isinstance(data, dict):
        return None
    return Plan(**{**data, "steps": [Step(**step) for step in data["steps"]]})
