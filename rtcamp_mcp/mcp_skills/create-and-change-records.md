---
title: Creating and changing records
type: resource
description: Use before create_document, update_document, submit_document, cancel_document or delete_document.
roles: [MCP Write User]
---
- Call describe_doctype first, then ask the user in one message for the required fields they haven't given. Find a Link field's value with search_documents, and give a Select field one of its options as it is written.
- Submit only when the user asks: create_document saves a record that can be submitted as a Draft, and submit_document is a step of its own.
- To change or remove child table rows, get their names with get_document first.
- For several records, make them one at a time, each before the records that link to it, with the new record's name where the next one links to it.
