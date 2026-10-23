---
title: Importing records from a file
type: resource
description: Use when the user shares a spreadsheet or file of records, such as customers, items or contacts, to create or update them (import_documents).
roles: [Crema Planner]
---
- Read the file in the chat. Tell the user what it holds: its columns, how many rows, and the DocType the rows are, such as Customer. Ask if it isn't clear which.
- describe_doctype the DocType, and map each column to a field by its exact fieldname. Say which columns have no field and are left out. Ask the user about any column you can't map with certainty, all the questions in one message, before importing.
- Give each value as its field takes it, copied from the file: a Date as YYYY-MM-DD, a Check as 1 or 0, a Select as one of its options. A Link takes the linked record's ID: look the file's values up (search_documents, list_documents), and where the file names one differently, such as "Retail" for "Retail Customers", map it and tell the user. Change nothing else in the data.
- A record the rows link to must be there first, such as a customer group before its customers: make missing ones first, with the user's yes. A row can't link to a record an earlier row of the same import creates.
- If the ERP may have some of the records already, give match_on: a field whose value tells one record, such as email_id or item_code, or "name" for their IDs. A row whose value one record has updates that record, and any other row creates one. Ask the user which field, if it isn't clear.
- Call import_documents with the rows in the file's order and first_row, the file's number of the first row given, such as 2 below a row of headers. A file with more rows than one import takes goes in parts, each previewed and confirmed: tell the user how many parts.
- The preview lists every problem, by the file's rows. Fix your mapping, or ask the user about those rows, then preview again. Never leave a row out without saying so.
- Show the user the preview: how many records it creates and updates, and those left as they are. The rows are saved together: if one fails, none is, and the error names the row.
- Once done, say how many were created and updated, with the list's link. undo_change with the import's change_id deletes the records it created and puts back the values of those it updated.
- In a setup plan, the rows are a change of the plan that calls import_documents, made when its section is applied, so they may link to records the plan makes in an earlier section ("{{S-04.name}}"). revert_setup_step undoes it.
