"""
Workflow tools: the records waiting for the user's workflow action, the actions a record's workflow
offers the user now, such as Approve or Reject, and taking one.

A DocType with an active Workflow is submitted and cancelled through its actions, so
submit_document and cancel_document refuse it (see tools/documents.py), and the AI never sets the
workflow's state field itself (see changes.workflow_state_field). An action goes through Frappe's
own apply_workflow, as the desk's buttons do, so the user's roles, the transition's condition and
its self-approval rule apply, and then the permission its change of docstatus needs: write to save,
submit to submit or change a submitted record, cancel to cancel.

Two transitions from one state may have the same action, for different roles, and lead to different
states. apply_workflow takes the last of those the user's roles and conditions allow, and applies the
self-approval rule to that one alone, so the tools resolve an action the same way (_transition): what
get_workflow_actions lists and the preview shows is what apply_workflow does.

An action can't be undone through the AI assistant: what may come after it is the workflow's to say.

Records waiting for an action are Frappe's open Workflow Actions, which it keeps for every record
of a DocType with a workflow, for the roles that may take the next actions, and which its own
permission query limits to the user's roles. They don't apply the self-approval rule or the actions'
conditions, so a record listed may have no action left for the user: get_workflow_actions says. One
left open for a state the record has since left, as when a script moved it on, is left out.

Where Crema Settings hides the state field, the record's state is left out of what the tools return;
the actions, and the states they lead to, are the workflow's, not the record's, and stay.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.workflow import apply_workflow, get_transitions, get_workflow, get_workflow_name, has_approval_access
from frappe.utils import cint, get_url_to_form
from frappe.utils.scheduler import is_scheduler_inactive

from crema.mcp.changes import kept_read_only, record_version, workflow_state_field, writable_document
from crema.mcp.preview import make_preview, record_details, record_of, record_tables
from crema.mcp.query import get_listable_meta, get_readable_doc, get_readable_fieldnames, parse_page
from crema.mcp.settings import hidden_doctypes, hidden_fields
from crema.mcp.timeline import note_on_timeline
from crema.mcp.tool import MCPTool, register
from crema.mcp.tools.documents import check_not_linked, document_result

# The permission a workflow action needs, by the docstatus it moves the record from and to, as Frappe
# checks it when it saves, submits or cancels the record.
ACTION_PERMISSIONS = {(0, 0): "write", (0, 1): "submit", (1, 1): "submit", (1, 2): "cancel"}
DOCSTATUS_NAMES = {0: "Draft", 1: "Submitted", 2: "Cancelled"}
WORKFLOW_ACTION = "Workflow Action"
SUBMISSION_QUEUE = "Submission Queue"
# The most batches of Workflow Actions, each a page long, that get_pending_approvals reads to fill a
# page, as it leaves out those of records the user may not read or that have moved on.
MAX_BATCHES = 5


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
            offset: next_offset from the previous page.
        """
        limit, offset = parse_page(limit, offset)
        filters = {"status": "Open"}
        if doctype:
            filters["reference_doctype"] = get_listable_meta(doctype).name
        # Frappe keeps the actions waiting for Desk users only: none wait for anyone else.
        if not frappe.has_permission(WORKFLOW_ACTION, "read"):
            return {"data": [], "has_more": False}
        waiting, next_offset = _waiting(filters, limit, offset)
        data = [
            {
                "doctype": row.reference_doctype,
                "name": row.reference_name,
                **({"title": record.title} if record.title else {}),
                **({} if record.state_hidden else {"state": row.workflow_state}),
                "waiting_since": row.creation,
                "form_url": get_url_to_form(row.reference_doctype, row.reference_name),
            }
            for row, record in waiting
        ]
        if next_offset is None:
            return {"data": data, "has_more": False}
        return {"data": data, "has_more": True, "next_offset": next_offset}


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
        state_shown = not _state_hidden(doc.doctype, workflow)
        result = {
            "doctype": doc.doctype,
            "name": doc.name,
            "form_url": get_url_to_form(doc.doctype, doc.name),
            "workflow": workflow.name,
            **({"state": state or None} if state_shown else {}),
        }
        # apply_workflow_action refuses any action on it, as the record tools refuse any change.
        if kept_read_only(doc.doctype):
            note = _("{0} can't be changed through the AI assistant.").format(_(doc.doctype))
            return {**result, "actions": [], "note": note}
        result["actions"] = [_described(doc, transition) for transition in _actions(doc, workflow)]
        if state_shown and not state:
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
            # Frappe queues the submit of a DocType that is submitted in the background. The record
            # gets no note: the submit is made later, outside this call.
            note = _(
                "The record is being submitted in the background, as its DocType is. It stays as it is if "
                "the submit fails: check it later with get_workflow_actions."
            )
            return {**document_result(doc), "queued": True, "note": note}
        note_on_timeline(done, _("took the action {0}").format(_(transition.action)))
        workflow = _workflow(done.doctype)
        if _state_hidden(done.doctype, workflow):
            return document_result(done)
        return {**document_result(done), "state": done.get(workflow.workflow_state_field)}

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
        if moves == (0, 1) and _submits_in_background(doc):
            note = _(
                "It submits the record in the background, as its DocType does: the record shows as submitted "
                "once that is done, and stays as it is if the submit fails."
            )
        note = f"{note} {undone}" if note else undone
        workflow, details = _workflow(doc.doctype), record_details(doc)
        if not _state_hidden(doc.doctype, workflow):
            state = doc.get(workflow.workflow_state_field)
            details = [(_("State"), f"{_(state)} → {_(transition.next_state)}"), *details]
        action = f"{_(transition.action)} {_(doc.doctype)}"
        return make_preview(action, record_of(doc), details, note, record_tables(doc))

    def version(self, doctype: str, name: str, action: str) -> str:
        return record_version(doctype, name)

    def planned_removal(self, doctype: str, name: str, action: str) -> tuple[str, str, str] | None:
        """An action that cancels the record, whether or not the user may cancel it: known only once
        the record and the action are."""
        known = _known_action(doctype, name, action)
        if known and _docstatus_change(*known) == (1, 2):
            return known[0].doctype, known[0].name, "Cancel"
        return None

    def permissions_needed(self, **arguments) -> list[tuple[str, str]]:
        """The permission the action's change of docstatus needs, whether or not the user has it, or
        write until the record and the action are known."""
        doctype, name, action = (arguments.get(key) for key in ("doctype", "name", "action"))
        if not (isinstance(doctype, str) and doctype):
            return []
        known = _known_action(doctype, name, action)
        if not known:
            return [(doctype, "write")]
        return [(known[0].doctype, ACTION_PERMISSIONS.get(_docstatus_change(*known), "write"))]


def _waiting(filters: dict, limit: int, offset: int) -> tuple[list[tuple], int | None]:
    """Up to `limit` open Workflow Actions from `offset` on, each with its record from
    _waiting_records, and the offset the next page starts from, or None when there are no more.

    Those of records the user may not read, or that have left the action's state, are left out, and
    a record is listed once. So the rows are read a batch at a time until the page is full, but no
    more than MAX_BATCHES: a page may come back short, or even empty, with more to come."""
    waiting, seen = [], set()
    for _batch in range(MAX_BATCHES):
        rows = frappe.get_list(
            WORKFLOW_ACTION,
            filters=filters,
            fields=["reference_doctype", "reference_name", "workflow_state", "creation"],
            order_by="creation desc",
            limit=limit + 1,
            offset=offset,
        )
        records = _waiting_records(rows)
        for row in rows:
            key = (row.reference_doctype, row.reference_name)
            record = records.get(key)
            # A record whose state the user may not read is taken to be in the action's.
            if record and key not in seen and record.state in (None, row.workflow_state):
                if len(waiting) == limit:
                    return waiting, offset
                seen.add(key)
                waiting.append((row, record))
            offset += 1
        if len(rows) <= limit:
            return waiting, None
    return waiting, offset


def _waiting_records(rows: list) -> dict[tuple[str, str], frappe._dict]:
    """The records `rows` name that the user may read, by DocType and name as text, as a Workflow
    Action names them whatever the DocType's naming (an autoincrement one's names are numbers). Each
    has its workflow state, where the user may read it, whether Crema Settings hides it, and its
    title, where its DocType has a title field they may read. One query per DocType, none for the
    DocTypes kept from the AI or no longer under an active workflow."""
    names: dict[str, set[str]] = {}
    for row in rows:
        names.setdefault(row.reference_doctype, set()).add(row.reference_name)
    hidden, records = hidden_doctypes(), {}
    for doctype, waiting in names.items():
        state_field = workflow_state_field(doctype)
        if doctype in hidden or not state_field:
            continue
        try:
            meta = get_listable_meta(doctype)
        except (frappe.ValidationError, frappe.PermissionError):
            continue
        title_field = meta.get_title_field()
        title_field = title_field if title_field != "name" and title_field in get_readable_fieldnames(meta) else None
        # The state is read even where Crema Settings hides it, to compare it with the action's,
        # and returned only where it doesn't.
        state_hidden = state_field in hidden_fields(doctype)
        found = frappe.get_list(
            doctype,
            filters={"name": ["in", list(waiting)]},
            fields=["name", state_field, *([title_field] if title_field else [])],
            limit=len(waiting),
        )
        for record in found:
            records[(doctype, str(record.name))] = frappe._dict(
                title=record.get(title_field) if title_field else None,
                # None where the user may not read it: Frappe leaves out a field at a permission
                # level they can't read.
                state=record.get(state_field) or None,
                state_hidden=state_hidden,
            )
    return records


def _workflow(doctype: str):
    """The DocType's active Workflow, or raise if it has none."""
    if not get_workflow_name(doctype):
        frappe.throw(_("{0} records have no workflow.").format(_(doctype)))
    return get_workflow(doctype)


def _state_hidden(doctype: str, workflow) -> bool:
    """Whether Crema Settings hides the workflow's state field, which the tools then don't return."""
    return workflow.workflow_state_field in hidden_fields(doctype)


def _transitions(doc: Document, workflow) -> list:
    """The transitions from the record's state that the user's roles and their conditions allow."""
    if not doc.get(workflow.workflow_state_field):
        return []
    return get_transitions(doc, workflow)


def _transition(transitions: list, action: str) -> frappe._dict | None:
    """The transition apply_workflow takes for `action`: the last of `transitions` with it."""
    return next((transition for transition in reversed(transitions) if transition.action == action), None)


def _actions(doc: Document, workflow) -> list:
    """The transitions the user can take now, one for each action, in the workflow's order: the one
    apply_workflow takes for it, where the self-approval rule, which Frappe's get_transitions doesn't
    check, lets them take it, and they have the permission its change of docstatus needs."""
    transitions = _transitions(doc, workflow)
    taken = [_transition(transitions, action) for action in dict.fromkeys(t.action for t in transitions)]
    return [transition for transition in taken if _may_take(doc, transition)]


def _may_take(doc: Document, transition) -> bool:
    """Whether the self-approval rule lets the user take the transition, and they have the permission
    its change of docstatus needs."""
    moves = _docstatus_change(doc, transition)
    return bool(
        has_approval_access(frappe.session.user, doc, transition)
        and moves in ACTION_PERMISSIONS
        and doc.has_permission(ACTION_PERMISSIONS[moves])
    )


def _resolved(doctype: str, name: str, action: str) -> tuple[Document, frappe._dict | None]:
    """The record, once the user may read it and its DocType may be changed through the AI, and the
    transition apply_workflow takes for `action`, or None if it takes none, before any check of the
    user's own."""
    doc = writable_document(doctype, name, "read")
    return doc, _transition(_transitions(doc, _workflow(doc.doctype)), action)


def _known_action(doctype: str, name: str | None, action: str | None) -> tuple[Document, frappe._dict] | None:
    """The record and the transition of `action`, as _resolved finds them, or None while they can't be
    known: a name an earlier step of a plan gives, a record the user may not read, or an action they
    aren't offered."""
    if not (name and action):
        return None
    try:
        doc, transition = _resolved(doctype, name, action)
    except (frappe.ValidationError, frappe.PermissionError):
        return None
    return (doc, transition) if transition else None


def _action_on(doctype: str, name: str, action: str) -> tuple[Document, frappe._dict]:
    """The record and the transition of `action`, once the user may take it: the self-approval rule
    allows it, they have the permission its change of docstatus needs, and a submit that Frappe
    would queue isn't queued already."""
    doc, transition = _resolved(doctype, name, action)
    if transition is None:
        actions = ", ".join(t.action for t in _actions(doc, _workflow(doc.doctype)))
        frappe.throw(
            _("{0} is not an action you can take on {1} {2} now. {3}").format(
                action,
                _(doc.doctype),
                doc.name,
                _("You can take: {0}.").format(actions) if actions else _("You can take none."),
            )
        )
    if not has_approval_access(frappe.session.user, doc, transition):
        frappe.throw(_("Self approval is not allowed"), frappe.PermissionError)
    moves = _docstatus_change(doc, transition)
    if moves not in ACTION_PERMISSIONS:
        frappe.throw(_("Illegal Document Status for {0}").format(transition.next_state))
    doc.check_permission(ACTION_PERMISSIONS[moves])
    if moves == (0, 1) and _queued_for_submission(doc):
        frappe.throw(_("{0} {1} is already queued for submission.").format(_(doc.doctype), doc.name))
    return doc, transition


def _submits_in_background(doc: Document) -> bool:
    """Whether Frappe submits the record in a background job, as it does for a DocType set to Queue in
    Background while the scheduler runs, rather than in the call."""
    return bool(doc.meta.queue_in_background) and not is_scheduler_inactive(verbose=False)


def _queued_for_submission(doc: Document) -> bool:
    """Whether the record's submit is queued already, where Frappe queues its DocType's submits in the
    background. It would then only say so, and take no action."""
    if not _submits_in_background(doc):
        return False
    # Whether there is one, as Frappe itself checks it, for a record the user may submit.
    queued = {"ref_doctype": doc.doctype, "ref_docname": doc.name, "status": "Queued"}
    return bool(frappe.db.exists(SUBMISSION_QUEUE, queued))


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
