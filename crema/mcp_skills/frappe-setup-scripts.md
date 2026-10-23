---
title: Client and Server Scripts in a setup plan
type: resource
description: Use when a setup plan adds Client Scripts or Server Scripts, for their arguments, with examples save_setup_plan accepts, and what Server Scripts need on the site.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
Look at each DocType's fields with describe_doctype before writing its changes. A script uses each field by its exact fieldname: the one describe_doctype gives, or for a field the plan adds, custom_ and its label (frappe-setup-fields). In a script, doc is the record of the script's DocType: call any other record something else.

- Client Script: {"doctype": "Client Script", "name": "Sales Invoice - Require PO", "values": {"dt": "Sales Invoice", "view": "Form", "script": "frappe.ui.form.on('Sales Invoice', {...});"}}. It is created enabled. Wrap messages in __().
- Server Script: {"doctype": "Server Script", "name": "Sales Invoice - PO Before Submit", "values": {"script_type": "DocType Event", "reference_doctype": "Sales Invoice", "doctype_event": "Before Submit", "script": "if not doc.po_no:\n    frappe.throw(_(\"Enter the customer's PO number.\"))"}}. It runs only where Server Scripts are enabled for the bench, which the plan's prerequisites then list. Its Python is restricted: no imports.
