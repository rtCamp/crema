---
title: Deleting or cancelling a record
type: resource
description: Use when the user asks to delete, cancel or remove a record, before delete_document or cancel_document, to find what links to it and what each of those needs first.
roles: [Crema Write User]
---
- Read the record with get_document first. If its DocType has a workflow, it is cancelled through the workflow's actions: read the guide workflow-actions. Otherwise its docstatus says how it is removed:
  - 0, a Draft, or any record of a DocType that can't be submitted: delete it with delete_document.
  - 1, Submitted: it can't be deleted. Cancel it with cancel_document; it stays, marked Cancelled.
  - 2, Cancelled: there is nothing left to cancel, and deleting it is done in the ERP.
- Find what links to it with get_linked_documents (limit 20), then the docstatus of each linked record with list_documents, filtered on their names, with fields ["name", "docstatus"].
- What stands in the way:
  - Of deleting a record: every record that links to it, whatever its docstatus. A linked Draft can be deleted first. A linked Submitted record can be cancelled, but it still links to it once cancelled, as a linked Cancelled record does: those are deleted in the ERP, or the record is kept.
  - Of cancelling a record: only the Submitted records that link to it. Cancel those first, each after the Submitted records that link to it in turn. Drafts that link to it don't stop it, but they would point to a cancelled record: ask whether to delete them too.
- Tell the user, in one message, what links to the record, what each needs (cancel, delete, or done in the ERP) and in what order, and ask before you cancel or delete any record they didn't name. If the record has history worth keeping, mention closing or disabling it instead, where its DocType has a Status or Disabled field.
- get_linked_documents shows the links the record's form does, not always every one. Call delete_document or cancel_document without a confirmation_token: its preview checks every link and, if a record still stands in the way, names it. Add that record to what you propose, and check again.
- Two or more cancels or deletes make one plan: read the guide multi-step-changes. Order the steps so that each record comes before the records it links to, and the record the user named comes last. Each cancel and delete asks the user to confirm it again when it is reached.
- Each done step can be undone with its change_id: a deleted Draft is restored, and a cancelled record is amended into a new Draft.
- Say what is left to the ERP, with the record's form_url: deleting cancelled records, and linked records beyond those get_linked_documents lists (when its count is more than it listed).
