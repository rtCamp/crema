---
title: Approval workflows in a setup plan
type: resource
description: Use when a setup plan adds an approval Workflow, for its states and actions, made as masters first, and the Workflow's arguments, with an example save_setup_plan accepts.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
Look at each DocType's fields with describe_doctype before writing its changes.

- Workflow: its states and actions are masters first, in an earlier section: Workflow State {"workflow_state_name": "Pending Approval", "style": "Warning"} and Workflow Action Master {"workflow_action_name": "Send for Approval"}, for those the site doesn't have (list_documents; most sites have Pending, Approved, Rejected and the actions Approve, Reject and Review). Then {"doctype": "Workflow", "values": {"workflow_name": "Purchase Order Approval", "document_type": "Purchase Order", "is_active": 1, "workflow_state_field": "workflow_state", "states": [{"state": "Pending", "doc_status": "0", "allow_edit": "Purchase User"}, {"state": "Approved", "doc_status": "1", "allow_edit": "Purchase Manager"}], "transitions": [{"state": "Pending", "action": "Approve", "next_state": "Approved", "allowed": "Purchase Manager"}]}}. On a DocType that can be submitted, doc_status is 0 for drafts, 1 once submitted, 2 once cancelled. Its roles must be there already.
