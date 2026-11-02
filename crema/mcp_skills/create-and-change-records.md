---
title: Creating and changing records
type: resource
description: Use before create_document, update_document, submit_document, cancel_document, delete_document or undo_change.
roles: [Crema Write User]
---
- Call describe_doctype first, then ask the user in one message for the required fields they haven't given. Give only fields the user can fill in: not those it marks read_only, fetched_from or hidden, which the form fills in itself. Their values are left out, unless you name the field in set_form_filled: do so only when the save needs a value the form's script would set, such as the DocType a Dynamic Link names ({"values": {"reference_name": "North", "reference_doctype": "Branch"}, "set_form_filled": ["reference_doctype"]}), never for a value the ERP works out itself, such as a total, a balance, a status, a tree's lft and rgt, or amended_from. The user sees those values apart in the preview. Leave out a field with a default, such as a Series, unless the user asks for another value: never assume a standard default, as each site sets its own. Find a Link field's value with search_documents, and give a Select field one of its options as it is written.
- A settings page (a DocType describe_doctype marks is_single, such as "Stock Settings") is changed with update_document, without a name.
- A DocType describe_doctype marks named_by_hand, such as "Client Script", "Print Format" or "Notification", takes the new record's name in create_document's name. Choose a short one that says what it is, such as "Sales Invoice - Require PO", rather than asking the user; the preview shows it, and they can ask for another. Leave out name for any other DocType: the ERP names its records.
- Submit only when the user asks: create_document saves a record that can be submitted as a Draft, and submit_document is a step of its own.
- A record whose DocType has a workflow is submitted, cancelled and moved between states only through the workflow's actions, never with submit_document, cancel_document or its state field: read the guide workflow-actions.
- To change or remove child table rows, get their names with get_document first.
- A submitted record can only change the fields allowed after submission: changing others takes cancelling it and amending it, in the ERP. A submitted record is cancelled, not deleted, and one other records link to can't be deleted: before deleting or cancelling, read the guide delete-or-cancel-records.
- For two or more changes, propose them as one plan: read the guide multi-step-changes.
- To undo a change when the user asks ("undo that", "put it back"), call undo_change with the change_id from that change's result: undoing a create deletes the record, a submit cancels it, a cancel amends it, a delete restores it. A new request such as "delete this record" is a change of its own, not an undo. If the undo is refused because the record changed since, tell the user and don't work around it.
