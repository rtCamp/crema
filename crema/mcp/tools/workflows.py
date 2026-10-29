"""
Workflow tools: the records waiting for the user's workflow action, the actions a record's workflow
offers the user now, such as Approve or Reject, and taking one.

A DocType with an active Workflow is submitted and cancelled through its actions, so
submit_document and cancel_document refuse it (see tools/documents.py), and the AI never sets the
workflow's state field itself (see changes.workflow_state_field). An action goes through Frappe's
own apply_workflow, as the desk's buttons do, so the user's roles, the transition's condition and
its self-approval rule apply, and then the permission its change of docstatus needs: write to save,
submit to submit or change a submitted record, cancel to cancel.

An action can't be undone through the AI assistant: what may come after it is the workflow's to say.

Records waiting for an action are Frappe's open Workflow Actions, which it keeps for every record
of a DocType with a workflow, for the roles that may take the next actions, and which its own
permission query limits to the user's roles. They don't apply the self-approval rule or the actions'
conditions, so a record listed may have no action left for the user: get_workflow_actions says.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.workflow import apply_workflow, get_transitions, get_workflow, get_workflow_name, has_approval_access
from frappe.utils import cint, get_url_to_form

from crema.mcp.changes import record_version, writable_document
from crema.mcp.preview import make_preview, record_details, record_of, record_tables
from crema.mcp.query import get_listable_meta, get_readable_doc, get_readable_fieldnames, parse_page
from crema.mcp.settings import hidden_doctypes
from crema.mcp.timeline import note_on_timeline
from crema.mcp.tool import MCPTool, register
from crema.mcp.tools.documents import check_not_linked, document_result

# The permission a workflow action needs, by the docstatus it moves the record from and to, as Frappe
# checks it when it saves, submits or cancels the record.
ACTION_PERMISSIONS = {(0, 0): "write", (0, 1): "submit", (1, 1): "submit", (1, 2): "cancel"}
DOCSTATUS_NAMES = {0: "Draft", 1: "Submitted", 2: "Cancelled"}
WORKFLOW_ACTION = "Workflow Action"


@register
class GetPendingApprovals(MCPTool):
    """Records waiting for a workflow action, such as an approval, from one of the user's roles,
    newest first."""

    name = "get_pending_approvals"

    def execute(self, doctype: str | None = None, limit: int | None = None, offset: int = 0) -> dict:
        """
        Args:
            doctype: Only records of this DocType, e.g. "Leave Application".
            limit: Most records to return.
            offset: Records to skip, for paging.
        """
        limit, offset = parse_page(limit, offset)
        filters = {"status": "Open"}
        if doctype:
            filters["reference_doctype"] = get_listable_meta(doctype).name
        # Frappe keeps the actions waiting for Desk users only: none wait for anyone else.
        if not frappe.has_permission(WORKFLOW_ACTION, "read"):
            return {"data": [], "has_more": False}
        rows = frappe.get_list(
            WORKFLOW_ACTION,
            filters=filters,
            fields=["reference_doctype", "reference_name", "workflow_state", "creation"],
            order_by="creation desc",
            limit=limit + 1,
            offset=offset,
        )
        titles = _readable_titles(rows[:limit])
        data = [
            {
                "doctype": row.reference_doctype,
                "name": row.reference_name,
                **({"title": title} if (title := titles[key]) else {}),
                "state": row.workflow_state,
                "waiting_since": row.creation,
                "form_url": get_url_to_form(row.reference_doctype, row.reference_name),
            }
            for row in rows[:limit]
            if (key := (row.reference_doctype, row.reference_name)) in titles
        ]
        return {"data": data, "has_more": len(rows) > limit}


@register
class GetWorkflowActions(MCPTool):
    """The workflow actions the user can take on a record now, such as Approve or Reject, and the
    state each leads to."""

    name = "get_workflow_actions"

    def execute(self, doctype: str, name: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Leave Application".
            name: The record's ID.
        """
        doc = get_readable_doc(doctype, name)
        workflow = _workflow(doc.doctype)
        state = doc.get(workflow.workflow_state_field)
        result = {
            "doctype": doc.doctype,
            "name": doc.name,
            "form_url": get_url_to_form(doc.doctype, doc.name),
            "workflow": workflow.name,
            "state": state or None,
            "actions": [_described(doc, transition) for transition in _actions(doc, workflow)],
        }
        if not state:
            result["note"] = _("The record has no workflow state yet; it gets one when it is next saved.")
        return result


@register
class ApplyWorkflowAction(MCPTool):
    """Take a workflow action on a record, such as Approve, which moves it to the action's next
    state, and may submit or cancel it."""

    name = "apply_workflow_action"
    kind = "irreversible"

    def execute(self, doctype: str, name: str, action: str) -> dict:
        """
        Args:
            doctype: The record's DocType, e.g. "Leave Application".
            name: The record's ID.
            action: The action, exactly as get_workflow_actions gives it, e.g. "Approve".
        """
        doc, transition = _action_on(doctype, name, action)
        done = apply_workflow(doc, transition.action)
        if done is None:
            # Frappe queues the submit of a DocType that is submitted in the background.
            return {
                **document_result(doc),
                "queued": True,
                "note": _("The record is being submitted in the background, as its DocType is."),
            }
        note_on_timeline(done, _("took the action {0}").format(_(transition.action)))
        return {**document_result(done), "state": done.get(_workflow(done.doctype).workflow_state_field)}

    def preview(self, doctype: str, name: str, action: str) -> dict:
        doc, transition = _action_on(doctype, name, action)
        moves = _docstatus_change(doc, transition)
        if moves == (1, 2):
            check_not_linked(doc, "Cancel")
        undone = _("A workflow action can't be undone through the AI assistant: what comes next is up to the workflow.")
        note = {
            (0, 1): _("It submits the record, which makes it final."),
            (1, 2): _("It cancels the record, which stays, marked Cancelled."),
        }.get(moves)
        note = f"{note} {undone}" if note else undone
        state = doc.get(_workflow(doc.doctype).workflow_state_field)
        details = [(_("State"), f"{_(state)} → {_(transition.next_state)}"), *record_details(doc)]
        action = f"{_(transition.action)} {_(doc.doctype)}"
        return make_preview(action, record_of(doc), details, note, record_tables(doc))

    def version(self, doctype: str, name: str, action: str) -> str:
        return record_version(doctype, name)

    def planned_removal(self, doctype: str, name: str, action: str) -> tuple[str, str, str] | None:
        """An action that cancels the record: known only once the record and the action are."""
        if not (name and action):
            return None
        try:
            doc, transition = _action_on(doctype, name, action)
        except (frappe.ValidationError, frappe.PermissionError):
            return None
        return (doc.doctype, doc.name, "Cancel") if _docstatus_change(doc, transition) == (1, 2) else None

    def permissions_needed(self, **arguments) -> list[tuple[str, str]]:
        """The permission the action's change of docstatus needs, or write until it is known."""
        doctype, name, action = (arguments.get(key) for key in ("doctype", "name", "action"))
        if not (isinstance(doctype, str) and doctype):
            return []
        if not (name and action):
            return [(doctype, "write")]
        try:
            doc, transition = _action_on(doctype, name, action)
        except (frappe.ValidationError, frappe.PermissionError):
            return [(doctype, "write")]
        return [(doc.doctype, ACTION_PERMISSIONS[_docstatus_change(doc, transition)])]


def _readable_titles(rows: list) -> dict[tuple[str, str], str | None]:
    """The records `rows` name that the user may read, each with its title where its DocType has a
    title field they may read: one query per DocType, none for the DocTypes kept from the AI."""
    names: dict[str, list[str]] = {}
    for row in rows:
        names.setdefault(row.reference_doctype, []).append(row.reference_name)
    titles = {}
    for doctype, records in names.items():
        if doctype in hidden_doctypes():
            continue
        try:
            meta = get_listable_meta(doctype)
        except (frappe.ValidationError, frappe.PermissionError):
            continue
        title_field = meta.get_title_field()
        title_field = title_field if title_field != "name" and title_field in get_readable_fieldnames(meta) else None
        found = frappe.get_list(
            doctype,
            filters={"name": ["in", records]},
            fields=["name", *([title_field] if title_field else [])],
            limit=len(records),
        )
        titles.update({(doctype, record.name): record.get(title_field) if title_field else None for record in found})
    return titles


def _workflow(doctype: str):
    """The DocType's active Workflow, or raise if it has none."""
    if not get_workflow_name(doctype):
        frappe.throw(_("{0} records have no workflow.").format(_(doctype)))
    return get_workflow(doctype)


def _transitions(doc: Document, workflow) -> list:
    """The transitions from the record's state that the user's roles and their conditions allow."""
    if not doc.get(workflow.workflow_state_field):
        return []
    return get_transitions(doc, workflow)


def _actions(doc: Document, workflow) -> list:
    """The transitions the user can take: as _transitions, and only those the self-approval rule
    lets them take on a record they made, which Frappe's get_transitions doesn't check."""
    user = frappe.session.user
    return [transition for transition in _transitions(doc, workflow) if has_approval_access(user, doc, transition)]


def _action_on(doctype: str, name: str, action: str) -> tuple[Document, frappe._dict]:
    """The record and the transition of `action`, once the user may take it, and has the permission
    its change of docstatus needs."""
    doc = writable_document(doctype, name, "read")
    workflow = _workflow(doc.doctype)
    transition = next((t for t in _actions(doc, workflow) if t.action == action), None)
    if transition is None:
        if any(t.action == action for t in _transitions(doc, workflow)):
            frappe.throw(_("Self approval is not allowed"), frappe.PermissionError)
        actions = ", ".join(t.action for t in _actions(doc, workflow))
        frappe.throw(
            _("{0} is not an action you can take on {1} {2} now. {3}").format(
                action,
                _(doc.doctype),
                doc.name,
                _("You can take: {0}.").format(actions) if actions else _("You can take none."),
            )
        )
    moves = _docstatus_change(doc, transition)
    if moves not in ACTION_PERMISSIONS:
        frappe.throw(_("Illegal Document Status for {0}").format(transition.next_state))
    doc.check_permission(ACTION_PERMISSIONS[moves])
    return doc, transition


def _docstatus_change(doc: Document, transition) -> tuple[int, int]:
    """The docstatus the record has, and the one the transition's next state gives it."""
    states = _workflow(doc.doctype).states
    next_status = next((state.doc_status for state in states if state.state == transition.next_state), 0)
    return int(doc.docstatus), cint(next_status)


def _described(doc: Document, transition) -> dict:
    """An action as get_workflow_actions gives it, with the docstatus it gives the record when it
    changes it."""
    action = {"action": transition.action, "next_state": transition.next_state}
    before, after = _docstatus_change(doc, transition)
    if after != before:
        action["docstatus"] = DOCSTATUS_NAMES.get(after)
    return action
