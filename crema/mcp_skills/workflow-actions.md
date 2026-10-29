---
title: Workflow actions
type: resource
description: Use before get_pending_approvals, get_workflow_actions or apply_workflow_action, or when the user asks what waits for their approval, or to approve, reject or move a record whose DocType has a workflow.
roles: [Crema User]
---
- A record whose DocType has a workflow moves between its states only through the workflow's actions, such as Approve or Reject. They also submit and cancel it: submit_document and cancel_document refuse it, and its state field can't be set with update_document. Each state lets only some roles edit the record: update_document refuses a change while the record is in a state the user may not edit, as its form does. Say so, and that the change can be made once the workflow moves it on, or by someone who may edit it.
- For what waits for the user ("what do I need to approve?"), call get_pending_approvals, with a doctype when the user names one. It lists the records waiting for an action from one of the user's roles, newest first, with their state and link. While has_more is true, there may be more, even when a page has few records or none: for the next page, call it again with offset set to its next_offset. It doesn't apply who may approve their own records or the actions' conditions: a record listed may have no action left for this user, which get_workflow_actions shows.
- Before acting on a record, call get_workflow_actions. It gives the record's state and the actions the user can take now, each with the state it leads to and whether it submits or cancels the record. Use an action's name exactly as it gives it. If the action the user asked for isn't there, say so, with the actions there are: don't look for another way.
- One apply_workflow_action call takes one action on one record, and the user confirms its preview. For the same action on two or more records, propose a plan (the guide multi-step-changes): each action asks the user to confirm it again when it is reached.
- A workflow action can't be undone through the assistant, nor with undo_change: what comes after it is up to the workflow. Say so before the user confirms an action that submits or cancels the record.
- The ERP may send the record on, notify people or run its own steps when an action is taken. If the result says the record is being submitted in the background, tell the user it will show as submitted shortly.
