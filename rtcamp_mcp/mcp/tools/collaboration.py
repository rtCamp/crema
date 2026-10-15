"""
Collaboration tools, which change data: comments, assignments, tags and notifications.

Like every tool that isn't a read tool, they are served only to users with the MCP User and MCP
Write User roles, each call checks those roles again before the tool runs, and each runs in a
transaction of its own (see rtcamp_mcp/mcp/access.py), once the user has confirmed its preview.
Each then calls the function the desk calls for the same action, so Frappe applies the same
permission checks as on the desk, and the tools never skip them. Each preview checks the same
permission first, so the user is never asked to confirm a change that would be refused. Each
result has the ERP link to what changed: the record's form_url, or the notifications' list_url.

Each can be undone (see undo.py), through the same desk functions, unless what it changed has
changed again since: a comment is deleted, an assignment removed or reopened, a tag removed or
added back, and notifications marked unread.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import mark_all_as_read, mark_as_read
from frappe.desk.doctype.tag.tag import DocTags
from frappe.desk.doctype.tag.tag import add_tag as add_desk_tag
from frappe.desk.doctype.tag.tag import remove_tag as remove_desk_tag
from frappe.desk.form import assign_to as desk_assign_to
from frappe.desk.form.utils import add_comment as add_desk_comment
from frappe.utils import (
    cstr,
    escape_html,
    formatdate,
    get_fullname,
    get_url_to_form,
    get_url_to_list,
    nowdate,
    strip_html,
)

from rtcamp_mcp.mcp.preview import make_preview, record_preview
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.mcp.undo import remember_undo

OPEN_TODO = {"status": ("not in", ("Cancelled", "Closed"))}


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
        modified = cstr(frappe.db.get_value("Comment", added.name, "modified"))
        remember_undo(doctype=doctype, name=name, comment=added.name, modified=modified)
        return {**_record(doctype, name), "comment": added.name}

    def preview(self, doctype: str, name: str, comment: str) -> dict:
        return make_preview(_("Add a comment"), record_preview(doctype, name), [(_("Comment"), comment)])

    def undo_preview(self, doctype: str, name: str, comment: str, modified: str) -> dict:
        added = _added_comment(comment, modified)
        details = [(_("Comment"), strip_html(added.content or ""))]
        return make_preview(
            _("Delete the comment"), record_preview(doctype, name), details, _("This undoes adding it.")
        )

    def undo(self, doctype: str, name: str, comment: str, modified: str) -> dict:
        _added_comment(comment, modified)
        frappe.delete_doc("Comment", comment)
        return _record(doctype, name)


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
        before = _assignees(doctype, name)
        assigned = sorted({row.owner for row in desk_assign_to.add(args)})
        if added := [user for user in assigned if user not in before]:
            remember_undo(doctype=doctype, name=name, users=added)
        return {
            **_record(doctype, name),
            "assigned_to": assigned,
            "notes": [_message_text(message) for message in frappe.local.message_log[messages:]],
        }

    def preview(
        self,
        doctype: str,
        name: str,
        users: list[str],
        description: str = "",
        date: str | None = None,
        priority: str = "Medium",
    ) -> dict:
        if not users:
            frappe.throw(_("Name at least one user to assign it to."))
        record = record_preview(doctype, name)
        if unknown := sorted(set(users) - set(frappe.get_all("User", {"name": ["in", users]}, pluck="name"))):
            frappe.throw(_("There is no user {0}.").format(", ".join(unknown)), frappe.DoesNotExistError)

        # The desk shares the record with assignees who can't read it, unless sharing is turned off.
        note = _("Each person gets a to-do for it and a notification.")
        if cannot_read := [user for user in users if not frappe.has_permission(doctype, doc=name, user=user)]:
            if frappe.get_system_settings("disable_document_sharing"):
                frappe.throw(
                    _(
                        "{0} can't read this record, and document sharing is turned off, so they can't be assigned."
                    ).format(", ".join(cannot_read))
                )
            note += " " + _("{0} can't read it yet, so they will be given read access to it.").format(
                ", ".join(_person(user) for user in cannot_read)
            )

        return make_preview(
            _("Assign"),
            record,
            [
                (_("Assign to"), [_person(user) for user in users]),
                (_("Description"), description or _("Assignment for {0} {1}").format(doctype, name)),
                (_("Due date"), formatdate(date or nowdate())),
                (_("Priority"), priority),
            ],
            note,
        )

    def undo_preview(self, doctype: str, name: str, users: list[str]) -> dict:
        record = record_preview(doctype, name)
        _still_assigned(doctype, name, users)
        note = _("This undoes assigning it: their to-dos for it are cancelled.")
        return make_preview(_("Remove the assignment"), record, [(_("Assigned to"), [_person(u) for u in users])], note)

    def undo(self, doctype: str, name: str, users: list[str]) -> dict:
        _still_assigned(doctype, name, users)
        for user in users:
            desk_assign_to.remove(doctype, name, user)
        return {**_record(doctype, name), "assigned_to": _assignees(doctype, name)}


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
        todo = _open_todo(doctype, name, user)
        desk_assign_to.remove(doctype, name, user)
        if todo:
            remember_undo(doctype=doctype, name=name, user=user, todo=todo)
        return {**_record(doctype, name), "assigned_to": _assignees(doctype, name)}

    def preview(self, doctype: str, name: str, user: str) -> dict:
        record = record_preview(doctype, name)
        if user not in _assignees(doctype, name):
            frappe.throw(_("{0} isn't assigned to this record.").format(user), frappe.DoesNotExistError)
        return make_preview(
            _("Remove an assignment"), record, [(_("Person"), _person(user))], _("Their to-do for it is cancelled.")
        )

    def undo_preview(self, doctype: str, name: str, user: str, todo: str) -> dict:
        record = record_preview(doctype, name)
        _closed_todo(doctype, name, todo, "Cancelled")
        note = _("This undoes removing it: their to-do for it is open again.")
        return make_preview(_("Restore the assignment"), record, [(_("Person"), _person(user))], note)

    def undo(self, doctype: str, name: str, user: str, todo: str) -> dict:
        return _reopen(doctype, name, todo, "Cancelled")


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
        todo = _open_todo(doctype, name, frappe.session.user)
        desk_assign_to.close(doctype, name, frappe.session.user)
        if todo:
            remember_undo(doctype=doctype, name=name, todo=todo)
        return {**_record(doctype, name), "assigned_to": _assignees(doctype, name)}

    def preview(self, doctype: str, name: str) -> dict:
        record = record_preview(doctype, name)
        if frappe.session.user not in _assignees(doctype, name):
            frappe.throw(_("You have no open assignment on this record."), frappe.DoesNotExistError)
        return make_preview(_("Complete your assignment"), record, note=_("Your to-do for it is closed."))

    def undo_preview(self, doctype: str, name: str, todo: str) -> dict:
        record = record_preview(doctype, name)
        _closed_todo(doctype, name, todo, "Closed")
        return make_preview(
            _("Reopen your assignment"), record, note=_("This undoes completing it: your to-do for it is open again.")
        )

    def undo(self, doctype: str, name: str, todo: str) -> dict:
        return _reopen(doctype, name, todo, "Closed")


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
        before = _tags(doctype, name)
        add_desk_tag(tag, doctype, name)
        if tag not in before:
            remember_undo(doctype=doctype, name=name, tag=tag)
        return {**_record(doctype, name), "tags": _tags(doctype, name)}

    def preview(self, doctype: str, name: str, tag: str) -> dict:
        record = record_preview(doctype, name, "write")
        note = None if frappe.db.exists("Tag", tag) else _("{0} is a new tag, so it will be created.").format(tag)
        return make_preview(_("Add a tag"), record, [(_("Tag"), tag)], note)

    def undo_preview(self, doctype: str, name: str, tag: str) -> dict:
        record = record_preview(doctype, name, "write")
        _tag_is(doctype, name, tag, True)
        return make_preview(_("Remove a tag"), record, [(_("Tag"), tag)], _("This undoes adding it."))

    def undo(self, doctype: str, name: str, tag: str) -> dict:
        _tag_is(doctype, name, tag, True)
        remove_desk_tag(tag, doctype, name)
        return {**_record(doctype, name), "tags": _tags(doctype, name)}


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
        before = _tags(doctype, name)
        remove_desk_tag(tag, doctype, name)
        if tag in before:
            remember_undo(doctype=doctype, name=name, tag=tag)
        return {**_record(doctype, name), "tags": _tags(doctype, name)}

    def preview(self, doctype: str, name: str, tag: str) -> dict:
        return make_preview(_("Remove a tag"), record_preview(doctype, name, "write"), [(_("Tag"), tag)])

    def undo_preview(self, doctype: str, name: str, tag: str) -> dict:
        record = record_preview(doctype, name, "write")
        _tag_is(doctype, name, tag, False)
        return make_preview(_("Add a tag"), record, [(_("Tag"), tag)], _("This undoes removing it."))

    def undo(self, doctype: str, name: str, tag: str) -> dict:
        _tag_is(doctype, name, tag, False)
        add_desk_tag(tag, doctype, name)
        return {**_record(doctype, name), "tags": _tags(doctype, name)}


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
        if notification:
            _unread_subject(notification)
            marked = [notification]
            mark_as_read(notification)
        else:
            marked = frappe.get_all("Notification Log", _unread(), pluck="name")
            mark_all_as_read()
        if marked:
            remember_undo(notifications=marked)
        return {"marked_read": len(marked), "list_url": get_url_to_list("Notification Log")}

    def preview(self, notification: str | None = None) -> dict:
        if notification:
            subject = _unread_subject(notification)
            return make_preview(_("Mark a notification as read"), details=[(_("Notification"), subject)])
        count = frappe.db.count("Notification Log", _unread())
        return make_preview(_("Mark all your notifications as read"), details=[(_("Unread notifications"), count)])

    def undo_preview(self, notifications: list[str]) -> dict:
        count = len(_still_read(notifications))
        details = [(_("Notifications"), count)]
        return make_preview(_("Mark as unread"), details=details, note=_("This undoes marking them as read."))

    def undo(self, notifications: list[str]) -> dict:
        read = _still_read(notifications)
        # The user's own notifications, changed as the desk's mark_as_read changes them.
        frappe.db.set_value(
            "Notification Log",
            {"name": ("in", read), "for_user": frappe.session.user},
            "read",
            0,
            update_modified=False,
        )
        return {"marked_unread": len(read), "list_url": get_url_to_list("Notification Log")}


def _record(doctype: str, name: str) -> dict:
    """The record a tool changed, with its link in the ERP."""
    return {"doctype": doctype, "name": name, "form_url": get_url_to_form(doctype, name)}


def _unread() -> dict:
    return {"for_user": frappe.session.user, "read": 0}


def _unread_subject(notification: str) -> str:
    """The subject of one of the user's unread notifications; raise if it isn't one."""
    subject = frappe.db.get_value("Notification Log", {**_unread(), "name": notification}, "subject")
    if subject is None:
        frappe.throw(_("You have no unread notification {0}.").format(notification), frappe.DoesNotExistError)
    return strip_html(subject or "")


def _person(user: str) -> str:
    """A user as people know them: their name, with their ID."""
    full_name = get_fullname(user)
    return f"{full_name} ({user})" if full_name and full_name != user else user


def _as_html(text: str) -> str:
    """Plain text as HTML that shows it as written, for the desk's rich-text fields."""
    return escape_html(text).replace("\n", "<br>")


def _message_text(message) -> str:
    return strip_html(message.get("message") if isinstance(message, dict) else str(message)).strip()


def _assignees(doctype: str, name: str) -> list[str]:
    return sorted({row.owner for row in desk_assign_to.get({"doctype": doctype, "name": name})})


def _open_todo(doctype: str, name: str, user: str) -> str | None:
    """The to-do of `user`'s open assignment on the record."""
    filters = {"reference_type": doctype, "reference_name": name, "allocated_to": user, **OPEN_TODO}
    return frappe.db.get_value("ToDo", filters, "name")


def _added_comment(comment: str, modified: str):
    """The comment the AI added, to delete it, once it hasn't been edited since and the user may."""
    if not frappe.db.exists("Comment", comment):
        frappe.throw(_("The comment was deleted already, so nothing was undone."), frappe.DoesNotExistError)
    added = frappe.get_doc("Comment", comment)
    if cstr(added.modified) != modified:
        frappe.throw(_("The comment has been edited since, so nothing was undone."))
    if not frappe.has_permission("Comment", "delete", doc=added):
        frappe.throw(_("You are not allowed to delete comments."), frappe.PermissionError)
    return added


def _still_assigned(doctype: str, name: str, users: list[str]) -> None:
    """Raise unless each of `users` is still assigned to the record."""
    if changed := [user for user in users if user not in _assignees(doctype, name)]:
        frappe.throw(_("The assignment of {0} has changed since, so nothing was undone.").format(", ".join(changed)))


def _closed_todo(doctype: str, name: str, todo: str, status: str) -> None:
    """Raise unless the to-do is still as the change left it, `status`, and its person hasn't
    been assigned to the record again."""
    current = frappe.db.get_value("ToDo", todo, ["status", "allocated_to"], as_dict=True)
    if not current or current.status != status:
        frappe.throw(_("The assignment has changed since, so nothing was undone."))
    if current.allocated_to in _assignees(doctype, name):
        frappe.throw(_("{0} is assigned to it again, so nothing was undone.").format(current.allocated_to))


def _reopen(doctype: str, name: str, todo: str, status: str) -> dict:
    """Open a to-do the AI cancelled or closed again, as the desk opens one."""
    _closed_todo(doctype, name, todo, status)
    frappe.get_doc(doctype, name).check_permission()
    reopened = frappe.get_doc("ToDo", todo)
    reopened.status = "Open"
    # As the desk's assign_to.set_status saves it, once the user may read the record.
    reopened.save(ignore_permissions=True)
    return {**_record(doctype, name), "assigned_to": _assignees(doctype, name)}


def _tag_is(doctype: str, name: str, tag: str, present: bool) -> None:
    """Raise unless the record still has the tag (`present`) or still hasn't."""
    if (tag in _tags(doctype, name)) != present:
        frappe.throw(_("The tag {0} has changed since, so nothing was undone.").format(tag))


def _still_read(notifications: list[str]) -> list[str]:
    """Those of the user's `notifications` that are still read; raise if none are."""
    filters = {"name": ("in", notifications), "for_user": frappe.session.user, "read": 1}
    if not (read := frappe.get_all("Notification Log", filters, pluck="name")):
        frappe.throw(_("They are unread already, so nothing was undone."))
    return read


def _tags(doctype: str, name: str) -> list[str]:
    return [tag for tag in DocTags(doctype).get_tags(name).split(",") if tag]
