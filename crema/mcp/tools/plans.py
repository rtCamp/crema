"""
Plans: requests that take two or more changes, which the user approves once (see
crema/mcp/plans.py).

start_plan previews every step and, once the user confirms, starts the plan. run_plan runs its steps
in order, in one call, as far as they go. A step that creates or changes records runs on the plan's
approval. run_plan stops before one that submits, cancels or deletes, or takes a workflow action:
called again, it returns that step's own preview to confirm, as a call of its tool on its own would,
and with the confirmation, it runs that step and goes on. get_plan_progress is the approval card's,
which shows the plan's steps as they run.
"""

from typing import ClassVar

from frappe import _

from crema.mcp.access import call_within
from crema.mcp.log import current_call
from crema.mcp.plans import (
    FAILED,
    FINISHED,
    STOPPED,
    Plan,
    get_plan,
    new_plan,
    next_to_run,
    plan_preview,
    plan_steps,
    plan_version,
    progress,
    run_id,
    run_step,
    standing,
    start,
    step_arguments,
    step_call,
    step_change_id,
)
from crema.mcp.tool import MCPTool, register

STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "description": "A tool that changes data, e.g. create_document."},
        "arguments": {"type": "object", "description": "Its arguments, without confirmation_token."},
        "summary": {"type": "string", "description": "What the step does, in a few words."},
    },
    "required": ["tool", "arguments"],
    "additionalProperties": False,
}


@register
class StartPlan(MCPTool):
    """Plan two or more changes the user asks for now, for them to approve at once, then run them with
    run_plan. Not for setting a site up from a client's requirements, which is a setup plan."""

    name = "start_plan"
    kind = "write"
    input_schema: ClassVar[dict] = {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "minItems": 2,
                "items": STEP_SCHEMA,
                "description": 'In order. "{{step1.name}}" in arguments stands for that value of step 1\'s result.',
            },
            "title": {"type": "string", "description": "What the plan does, in a few words."},
        },
        "required": ["steps"],
    }

    def execute(self, steps: list[dict], title: str | None = None) -> dict:
        """
        Args:
            steps: The changes, in order, each {"tool", "arguments", "summary"}.
            title: What the plan does, in a few words.
        """
        plan = new_plan(title, plan_steps(steps))
        start(plan)
        if call := current_call():
            call.plan = plan.plan_id
        return {**progress(plan), "message": _("The user approved the plan. Run it with run_plan.")}

    def preview(self, steps: list[dict], title: str | None = None) -> dict:
        return plan_preview(title, plan_steps(steps))

    def version(self, steps: list[dict], title: str | None = None) -> str:
        return plan_version(steps)


@register
class RunPlan(MCPTool):
    """Run the steps of a plan the user approved with start_plan, in order, as far as they go."""

    name = "run_plan"
    kind = "write"

    def execute(self, plan_id: str) -> dict:
        """
        Args:
            plan_id: The plan_id start_plan returned.
        """
        plan = get_plan(plan_id)
        step = next_to_run(plan)
        call = current_call()
        # A step that asks again is reached only with the confirmation_token of its preview (see
        # approval()): the change it makes is undone by that confirmation.
        confirmed = call.confirmation if step.asks_again else None
        call.plan, call.confirmation = plan.plan_id, run_id(plan, step)
        while step is not None and (confirmed or not step.asks_again):
            try:
                with call_within(self, {"plan_id": plan_id}, confirmed or step_change_id(plan, step)):
                    run_step(plan, step)
            except Exception:
                if plan.status != STOPPED:
                    raise
                break
            step, confirmed = plan.next_step, None
        return {**progress(plan), "message": _after_run(plan)}

    def preview(self, plan_id: str) -> dict:
        """The preview of the next step, which asks the user to confirm it."""
        plan = get_plan(plan_id)
        step = next_to_run(plan)
        tool, arguments = step_call(plan, step)
        return {**tool.preview(**arguments), "step": {"number": step.number, "of": len(plan.steps)}}

    def version(self, plan_id: str) -> str | None:
        plan = get_plan(plan_id)
        step = next_to_run(plan)
        tool, arguments = step_arguments(plan, step)
        return f"{step.number}:{tool.version(**arguments)}"

    def approval(self, plan_id: str) -> str | None:
        """The plan's approval covers its steps up to the next one that asks the user again."""
        plan = get_plan(plan_id)
        step = next_to_run(plan)
        return None if step.asks_again else run_id(plan, step)


@register
class GetPlanProgress(MCPTool):
    """Where a plan stands, step by step. Only the approval card calls this."""

    name = "get_plan_progress"
    title = "Get plan progress"
    meta: ClassVar[dict] = {"ui": {"visibility": ["app"]}}
    # The card asks every few seconds while the plan runs, to show each step as it does: reads that
    # say nothing of what the AI did, so they aren't logged.
    log_success = False

    def execute(self, plan_id: str) -> dict:
        """
        Args:
            plan_id: The plan_id start_plan returned.
        """
        return progress(get_plan(plan_id))


def _after_run(plan: Plan) -> str:
    """What came of run_plan's call, for the AI to tell the user, and what it does next."""
    if plan.status == FINISHED:
        return _("Every step of the plan is done.")
    if plan.status == STOPPED:
        failed = next(step for step in plan.steps if step.status == FAILED)
        message = _("Step {0} was not done, so the plan stopped: {1}").format(failed.number, failed.error)
        return message + "\n" + standing(plan)
    return _("Step {0} asks the user to confirm it: call run_plan again for its preview.").format(plan.next_step.number)
