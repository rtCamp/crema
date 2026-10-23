---
title: Settings, Custom Fields and Property Setters in a setup plan
type: resource
description: Use when a setup plan changes settings pages, adds Custom Fields or sets Property Setters, for the arguments of each, with examples save_setup_plan accepts.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
Look at each DocType's fields with describe_doctype before writing its changes.

- Settings page: {"tool": "update_document", "arguments": {"doctype": "Selling Settings", "values": {"so_required": "Yes"}}}, with only the fields that change.
- Custom Field: {"doctype": "Custom Field", "values": {"dt": "Sales Invoice", "label": "Customer PO Date", "fieldtype": "Date", "insert_after": "po_no"}}. Also options (a Link's DocType, or a Select's options one per line), reqd, in_list_view, depends_on, fetch_from, description. Leave out fieldname: Frappe makes it from the label, as custom_ and the label in lowercase, spaces as underscores and other characters dropped, so this one is custom_customer_po_date, and its record "Sales Invoice-custom_customer_po_date". save_setup_plan's preview lists each under "Fields it adds". insert_after is a field the DocType has, or one an earlier change adds.
- Property Setter: {"doctype": "Property Setter", "values": {"doctype_or_field": "DocField", "doc_type": "Sales Invoice", "field_name": "po_no", "property": "reqd", "property_type": "Check", "value": "1"}}. For the DocType itself, doctype_or_field "DocType" and no field_name. Its record is named "Sales Invoice-po_no-reqd" ("Sales Invoice-main-…" for the DocType): if one is there, change its value with update_document by that name, as a new one for the same property is refused.
