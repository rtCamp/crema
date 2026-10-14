"""
Collaboration tools, which change data: comments, assignments, tags and notifications.

Like every tool that isn't a read tool, they are served only to users with the MCP User and MCP
Write User roles, each call checks those roles again before the tool runs, and each runs in a
transaction of its own (see rtcamp_mcp/mcp/access.py). Each then calls the function the desk
calls for the same action, so Frappe applies the same permission checks as on the desk, and the
tools never skip them.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import mark_all_as_read, mark_as_read
from frappe.desk.doctype.tag.tag import DocTags
from frappe.desk.doctype.tag.tag import add_tag as add_desk_tag
from frappe.desk.doctype.tag.tag import remove_tag as remove_desk_tag
from frappe.desk.form import assign_to as desk_assign_to
from frappe.desk.form.utils import add_comment as add_desk_comment
from frappe.utils import escape_html, get_fullname, strip_html

from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class AddComment(MCPTool):
    """Add a comment to a record's timeline, as the user, like the comment box on its form.

    The user must be able to read the record. The text is shown as written: it is not HTML.
    """

    name = "add_comment"
    kind = "write"

    def execute(self, doctype: str, name: str, comment: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Project".
            name: The record's ID.
            comment: The comment's text.
        """
        user = frappe.session.user
        added = add_desk_comment(doctype, name, _as_html(comment), comment_email=user, comment_by=get_fullname(user))
        return {"doctype": doctype, "name": name, "comment": added.name}


@register
class AssignTo(MCPTool):
    """Assign a record to people, like the Assign To button on its form.

    Each person gets a to-do for it and is notified. Someone who can't read the record yet is
    given read access to it, as the desk does, unless the site has disabled document sharing. Find
    the users' IDs (their email addresses) with search_documents on User.
    """

    name = "assign_to"
    kind = "write"

    def execute(
        self,
        doctype: str,
        name: str,
        users: list[str],
        description: str = "",
        date: str | None = None,
        priority: str = "Medium",
    ) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Task".
            name: The record's ID.
            users: User IDs (email addresses) to assign it to.
            description: What they should do. Defaults to "Assignment for <DocType> <ID>".
            date: When it is due, "YYYY-MM-DD".
            priority: "Low", "Medium" or "High".
        """
        if not users:
            frappe.throw(_("Name at least one user to assign it to."))
        args = {"doctype": doctype, "name": name, "assign_to": users, "priority": priority}
        if description:
            args["description"] = _as_html(description)
        if date:
            args["date"] = date

        messages = len(frappe.local.message_log)
        assignments = desk_assign_to.add(args)
        return {
            "doctype": doctype,
            "name": name,
            "assigned_to": sorted({row.owner for row in assignments}),
            "notes": [_message_text(message) for message in frappe.local.message_log[messages:]],
        }


@register
class RemoveAssignment(MCPTool):
    """Take someone's assignment off a record, like removing them from Assigned To on its form."""

    name = "remove_assignment"
    kind = "destructive"

    def execute(self, doctype: str, name: str, user: str) -> dict:
        """
        Args:
            doctype: The record's DocType.
            name: The record's ID.
            user: The assigned user's ID (email address).
        """
        desk_assign_to.remove(doctype, name, user)
        return {"doctype": doctype, "name": name, "assigned_to": _assignees(doctype, name)}


@register
class CompleteAssignment(MCPTool):
    """Mark the user's own assignment on a record as done, closing their to-do for it."""

    name = "complete_assignment"
    kind = "write"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType.
            name: The record's ID.
        """
        desk_assign_to.close(doctype, name, frappe.session.user)
        return {"doctype": doctype, "name": name, "assigned_to": _assignees(doctype, name)}


@register
class AddTag(MCPTool):
    """Add a tag to a record, like the tags on its form. The user must be able to change the record."""

    name = "add_tag"
    kind = "write"

    def execute(self, doctype: str, name: str, tag: str) -> dict:
        """
        Args:
            doctype: The record's DocType.
            name: The record's ID.
            tag: The tag, e.g. "Urgent". A tag that doesn't exist yet is created.
        """
        add_desk_tag(tag, doctype, name)
        return {"doctype": doctype, "name": name, "tags": _tags(doctype, name)}


@register
class RemoveTag(MCPTool):
    """Remove a tag from a record. The user must be able to change the record."""

    name = "remove_tag"
    kind = "destructive"

    def execute(self, doctype: str, name: str, tag: str) -> dict:
        """
        Args:
            doctype: The record's DocType.
            name: The record's ID.
            tag: The tag to remove.
        """
        remove_desk_tag(tag, doctype, name)
        return {"doctype": doctype, "name": name, "tags": _tags(doctype, name)}


@register
class MarkNotificationsRead(MCPTool):
    """Mark the user's own notifications as read: one, or all of them."""

    name = "mark_notifications_read"
    kind = "write"

    def execute(self, notification: str | None = None) -> dict:
        """
        Args:
            notification: The Notification Log ID to mark as read. Leave it out to mark all of them.
        """
        unread = {"for_user": frappe.session.user, "read": 0}
        if notification:
            if not frappe.db.exists("Notification Log", {**unread, "name": notification}):
                frappe.throw(_("You have no unread notification {0}.").format(notification), frappe.DoesNotExistError)
            mark_as_read(notification)
            return {"marked_read": 1}

        count = frappe.db.count("Notification Log", unread)
        mark_all_as_read()
        return {"marked_read": count}


def _as_html(text: str) -> str:
    """Plain text as HTML that shows it as written, for the desk's rich-text fields."""
    return escape_html(text).replace("\n", "<br>")


def _message_text(message) -> str:
    return strip_html(message.get("message") if isinstance(message, dict) else str(message)).strip()


def _assignees(doctype: str, name: str) -> list[str]:
    return sorted({row.owner for row in desk_assign_to.get({"doctype": doctype, "name": name})})


def _tags(doctype: str, name: str) -> list[str]:
    return [tag for tag in DocTags(doctype).get_tags(name).split(",") if tag]
