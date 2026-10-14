"""
rtCamp shortcuts that answer everyday questions directly instead of making the assistant assemble
reports. Leave balances come from hrms, so the numbers match its leave applications, behind the same
access check.
"""

import frappe
from frappe import _
from frappe.utils import getdate, today

from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class LeaveBalance(MCPTool):
    """Return an employee's leave balance per leave type, as HR sees it on a leave application."""

    name = "leave_balance"
    title = "Leave balance"

    def execute(self, employee: str | None = None, date: str | None = None) -> dict:
        """
        Args:
            employee: Employee ID, e.g. "EMP-00397". Defaults to the current user's own employee record.
            date: Balance as of this date, "YYYY-MM-DD". Defaults to today.
        """
        _require_app("hrms")
        from hrms.hr.doctype.leave_application.leave_application import get_leave_details

        employee = employee or _current_employee()
        as_of = str(getdate(date or today()))
        # get_leave_details checks the user is the employee, their leave approver, or can read them.
        details = get_leave_details(employee, as_of)

        return {
            "employee": employee,
            "employee_name": frappe.db.get_value("Employee", employee, "employee_name"),
            "as_of": as_of,
            "leave_types": [
                {
                    "leave_type": leave_type,
                    "allocated": values.get("total_leaves"),
                    "taken": values.get("leaves_taken"),
                    "pending_approval": values.get("leaves_pending_approval"),
                    "expired": values.get("expired_leaves"),
                    "remaining": values.get("remaining_leaves"),
                }
                for leave_type, values in (details.get("leave_allocation") or {}).items()
            ],
            "leave_approver": details.get("leave_approver"),
            "leave_without_pay_types": details.get("lwps") or [],
        }


def _require_app(app: str) -> None:
    if app not in frappe.get_installed_apps():
        frappe.throw(_("This tool needs the {0} app").format(app))


def _current_employee() -> str:
    employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")
    if not employee:
        frappe.throw(_("No active employee is linked to your user; pass an employee ID"))
    return employee
