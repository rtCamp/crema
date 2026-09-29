"""
Prompt templates for recurring analyses.

MCP clients list these as ready-made prompts (in Claude Code they appear as slash commands).
Each only returns instructions; the assistant then gathers the data with the read-only tools,
under the user's own permissions.
"""

from frappe_mcp import PromptMessage, TextContent
from frappe_mcp.server.prompts import PromptArgument

from rtcamp_mcp.mcp import mcp


def _ask(text: str) -> list[PromptMessage]:
    return [PromptMessage(role="user", content=TextContent(text=text))]


@mcp.prompt(
    arguments=[
        PromptArgument(name="month", description='Month to review, "YYYY-MM"', required=True),
        PromptArgument(name="business_unit", description='Limit to one business unit, e.g. "Jupiter"', required=False),
    ]
)
def monthly_billability_review(month: str, business_unit: str = ""):
    """Review billability and utilisation for a month, optionally for one business unit."""
    scope = f"the {business_unit} business unit" if business_unit else "everyone I can see"
    return _ask(
        f"Review billability for {month} for {scope}.\n"
        f"1. Call capacity for the whole month{f' with business_unit={business_unit!r}' if business_unit else ''}.\n"
        "2. Call timesheet_summary for the same month grouped by project, to see where hours went.\n"
        "3. Summarise total capacity, logged, billable and spare hours, and utilisation and billable %.\n"
        "4. List the five people with the lowest billable % and the five with the most spare hours.\n"
        "5. Flag anyone with logged hours above capacity, or no timesheets at all.\n"
        "Quote the numbers the tools return; do not estimate. Mention any notes the tools add."
    )


@mcp.prompt(
    arguments=[
        PromptArgument(name="business_unit", description='Business unit, e.g. "Jupiter"', required=True),
        PromptArgument(name="from_date", description='Start date, "YYYY-MM-DD"', required=True),
        PromptArgument(name="to_date", description='End date, "YYYY-MM-DD"', required=True),
    ]
)
def capacity_by_business_unit(business_unit: str, from_date: str, to_date: str):
    """Capacity, bookings and spare time for a business unit over a period."""
    return _ask(
        f"Show capacity for the {business_unit} business unit from {from_date} to {to_date}.\n"
        f"1. Call capacity with business_unit={business_unit!r}, from_date={from_date!r}, to_date={to_date!r}.\n"
        "2. Report head count, capacity, booked (confirmed and tentative), logged and spare hours, "
        "and utilisation %.\n"
        "3. List who has the most spare hours, and who is booked beyond capacity.\n"
        "Quote the tool's numbers exactly and mention its notes."
    )


@mcp.prompt(arguments=[PromptArgument(name="project", description='Project ID, e.g. "PROJ-0344"', required=True)])
def project_health_check(project: str):
    """Health check of one project: schedule, tasks, hours, budget and recent activity."""
    return _ask(
        f"Give me a health check of project {project}.\n"
        f"1. Call project_health for {project!r} and explain each signal it returns.\n"
        "2. Call get_linked_documents for it to see open tasks, timesheets and invoices.\n"
        "3. Call get_document_history for it and summarise the last few changes and comments.\n"
        "4. End with a short verdict (on track / at risk / off track) and the three things to act on."
    )


@mcp.prompt(
    arguments=[PromptArgument(name="week_start", description='Monday of the week, "YYYY-MM-DD"', required=False)]
)
def my_week(week_start: str = ""):
    """My week at a glance: time logged, leave balance and open ToDos."""
    week = f"the week starting {week_start}" if week_start else "this week (Monday to today)"
    return _ask(
        f"Summarise my {week}.\n"
        "1. Call get_user_defaults to find my employee ID and today's date.\n"
        "2. Call timesheet_summary for me for that week, grouped by date, then by project.\n"
        "3. Call leave_balance for me.\n"
        '4. Call list_documents on ToDo with filters {"status": "Open"} to list my open ToDos.\n'
        "Point out days with no time logged."
    )
