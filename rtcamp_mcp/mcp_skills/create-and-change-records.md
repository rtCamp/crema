---
title: Creating and changing records
type: resource
description: Use before create_document, update_document, submit_document, cancel_document, delete_document or undo_change.
roles: [MCP Write User]
---
- Call describe_doctype first, then ask the user in one message for the required fields they haven't given. Give only fields the user can fill in: not those it marks read_only, fetched_from or hidden, which the form fills in itself. Find a Link field's value with search_documents, and give a Select field one of its options as it is written.
- Submit only when the user asks: create_document saves a record that can be submitted as a Draft, and submit_document is a step of its own.
- To change or remove child table rows, get their names with get_document first.
- A submitted record can only change the fields allowed after submission: changing others takes cancelling it and amending it, in the ERP. A submitted record is cancelled, not deleted, and one other records link to can't be deleted.
- For several records, make them one at a time, each before the records that link to it, with the new record's name where the next one links to it.
- To undo a change when the user asks ("undo that", "put it back"), call undo_change with the change_id from that change's result: undoing a create deletes the record, a submit cancels it, a cancel amends it, a delete restores it. A new request such as "delete this record" is a change of its own, not an undo. If the undo is refused because the record changed since, tell the user and don't work around it.
