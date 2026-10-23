---
title: Email templates, notifications and print formats in a setup plan
type: resource
description: Use when a setup plan adds Email Templates, Notifications or Print Formats, for their arguments, with examples save_setup_plan accepts.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
Look at each DocType's fields with describe_doctype before writing its changes.

- Email Template: {"doctype": "Email Template", "name": "Payment Reminder", "values": {"subject": "Payment due for {{ doc.name }}", "response": "..."}}. It comes before the Notifications that use it.
- Notification: {"doctype": "Notification", "name": "Sales Invoice - Overdue - Customer", "values": {"document_type": "Sales Invoice", "event": "Days After", "date_changed": "due_date", "days_in_advance": 1, "channel": "Email", "subject": "...", "message": "...", "condition": "doc.outstanding_amount > 0", "recipients": [{"receiver_by_document_field": "contact_email"}]}}. A role is {"receiver_by_role": "Accounts Manager"}. event is one of New, Save, Submit, Cancel, Days After, Days Before, Value Change.
- Print Format: {"doctype": "Print Format", "name": "Sales Invoice - Acme", "values": {"doc_type": "Sales Invoice", "standard": "No", "custom_format": 1, "print_format_type": "Jinja", "html": "..."}}. Keep the HTML short and plain.
