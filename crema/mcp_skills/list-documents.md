---
title: Listing documents
type: resource
description: Use when you call list_documents, for its filters and paging, and to tell drafts from submitted records.
---
- Filters take either form:
  - `{"status": "Open", "priority": ["in", ["High", "Urgent"]]}`
  - `[["status", "=", "Open"], ["modified", ">", "2026-01-01"]]`
- Operators: `=`, `!=`, `>`, `<`, `>=`, `<=`, `like` and `not like` (with `%`, e.g. `"%design%"`), `in` and `not in` (with a list), `between` (with `["<from>", "<to>"]`), and `is` (with `"set"` or `"not set"`).
- A Link field is filtered on the linked record's ID: find it first with `search_documents`.
- `fields` defaults to the ID and title. Ask for the fields you need; `["*"]` returns every field the user can read and is rarely needed.
- In a submittable DocType, drafts and cancelled records are listed too. Filter on `{"docstatus": 1}` for submitted ones only, and say which you showed.
- `has_more: true` means there are more: page with `offset`, or narrow the filters. If you stop, tell the user the list is partial.
- An empty result can mean a filter value doesn't exist: check it before saying there are none.
- Don't add up numbers from the rows: use `aggregate_documents`.
