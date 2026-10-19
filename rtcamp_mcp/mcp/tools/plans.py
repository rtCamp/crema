"""
Plans: requests that take two or more changes, which the user approves once and the AI then runs
step by step (see rtcamp_mcp/mcp/plans.py).

start_plan previews every step and, once the user confirms, starts the plan. run_plan_step runs its
steps in order, one call each. A step that creates or changes records runs on the plan's approval;
one that submits, cancels or deletes returns its own preview to confirm first, as a call of its tool
on its own would. get_plan_progress is the approval card's, which shows the plan's steps as they run.
"""

from typing import ClassVar

from frappe import _

from rtcamp_mcp.mcp.log import current_call
from rtcamp_mcp.mcp.plans import (
    check_unchanged_since_approval,
    claim,
    get_plan,
    new_plan,
    plan_preview,
    plan_steps,
    plan_version,
    progress,
    start,
    step_call,
    step_change_id,
    step_done,
    step_failed,
    step_to_run,
)
from rtcamp_mcp.mcp.tool import MCPTool, register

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
    """Plan two or more changes for the user to approve at once, then run them with run_plan_step."""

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
        message = _(
            "The user approved the plan. Run its steps in order with run_plan_step, without asking the user "
            "again in between, and tell them in a line how each went."
        )
        return {**progress(plan), "message": message}

    def preview(self, steps: list[dict], title: str | None = None) -> dict:
        return plan_preview(title, plan_steps(steps))

    def version(self, steps: list[dict], title: str | None = None) -> str:
        return plan_version(steps)


@register
class RunPlanStep(MCPTool):
    """Run the next step of a plan the user approved with start_plan."""

    name = "run_plan_step"
    kind = "write"

    def execute(self, plan_id: str, step: int) -> dict:
        """
        Args:
            plan_id: The plan_id start_plan returned.
            step: The number of the step to run: the next one.
        """
        plan = get_plan(plan_id)
        current = step_to_run(plan, step)
        claim(plan, current)
        try:
            tool, arguments = step_call(plan, current)
            if not current.asks_again:
                # A step the user confirms on its own was checked when they were shown its preview.
                check_unchanged_since_approval(plan, current, tool, arguments)
            result = tool.execute(**arguments)
        except Exception as e:
            raise step_failed(plan, current, e) from e
        step_done(plan, current, result)
        result = result if isinstance(result, dict) else {"result": result}
        return {
            **result,
            "plan": {**progress(plan), "step": current.number, "action": current.action, "message": _next(plan)},
        }

    def preview(self, plan_id: str, step: int) -> dict:
        plan = get_plan(plan_id)
        current = step_to_run(plan, step)
        tool, arguments = step_call(plan, current)
        return {**tool.preview(**arguments), "step": {"number": current.number, "of": len(plan.steps)}}

    def version(self, plan_id: str, step: int) -> str | None:
        plan = get_plan(plan_id)
        tool, arguments = step_call(plan, step_to_run(plan, step))
        return tool.version(**arguments)

    def approval(self, plan_id: str, step: int) -> str | None:
        """A step that creates or changes records was approved with the plan."""
        plan = get_plan(plan_id)
        current = step_to_run(plan, step)
        return None if current.asks_again else step_change_id(plan, current)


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


def _next(plan) -> str:
    """What the AI does next, once a step is done."""
    following = plan.next_step
    if following is None:
        return _("Every step of the plan is done.")
    if following.asks_again:
        return _("Step {0} asks the user to confirm it: call run_plan_step for its preview.").format(following.number)
    return _("Run step {0} next.").format(following.number)
