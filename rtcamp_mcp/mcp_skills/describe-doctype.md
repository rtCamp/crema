---
title: Describing a DocType
type: resource
description: Use before you filter, sort or read the fields of a DocType you haven't described yet in this conversation (list_doctypes, describe_doctype).
---
- Not sure of a DocType's name? `list_doctypes`, with part of the name as `search`, or a `module`.
- `describe_doctype` lists only the fields the user can read. Use their `fieldname`s in `filters`, `fields` and `order_by`; labels don't work there.
- A field's `fieldtype` says what its values look like:
  - Link: the ID of a record of the DocType named in `options`.
  - Select: one of the values in `options`, exactly as written.
  - Check: 0 or 1. Date: "YYYY-MM-DD". Datetime: "YYYY-MM-DD HH:MM:SS".
  - Table: child rows, described in `child_fields`. Read them with `get_document`.
- `is_submittable` means its records are Draft, Submitted or Cancelled: `docstatus` 0, 1 or 2.
- A field missing from the description is one the user can't read: don't ask for it or filter on it.
- Describe a DocType once per conversation, not before every call.
