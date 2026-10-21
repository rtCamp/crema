---
title: Steps done by hand or by a developer in a setup plan
type: resource
description: Use when a setup plan has Manual or Needs development steps, for what makes a step Manual, and how to write its instructions so the consultant can follow them without working anything out.
roles: [MCP Planner]
part_of: erpnext-setup-planner
---
A Manual step is work the consultant does in the ERP by following its instructions alone. Write it so they don't have to work anything out or ask.

## What is Manual

- Only what the tools can't do: role permissions (Role Permission Manager), naming series (Document Naming Settings), uploading files such as a letter head's logo, opening balances, data imports, and installing apps. A record create_document or update_document can make is a Change step, also in accounting and HR, such as a Fiscal Year, Mode of Payment, Shift Type or Sales Taxes and Charges Template.
- When a change's values are the client's to give, such as a tax rate or a store's hours, ask the user for them. Only if they want to go on without them, make it a Manual step that says what to get from the client.
- A requirement ERPNext meets as it is, with nothing to set up, is a Manual step that says where the feature is and how to try it.

## One task a step

- One Manual step per task done in one place, such as "Sales Invoice naming series" or "Fiscal Year 2026-2027 for both companies", never a bundle such as "Accounting setup". Put them in the order they must be done.
- Give its target_doctype: the DocType the work is done in, such as Document Naming Settings, which the plan view links to. Leave it out only when the work isn't done in a DocType's form, such as in Role Permission Manager or on the server.

## Its instructions

One line each, in this order:

- Before you start: what to get from the client, and which steps must be applied first. Left out when there's nothing.
- Where: the page to open, by the name the search bar finds it under.
- 1., 2., 3.: one action a line, each field by its label on the form (describe_doctype gives them), with the exact value to enter or choose. Name records by the names the plan gives them, such as the companies', never "your company".
- Done when: what to look at to see that it worked.

Don't write links: the plan view links to the target_doctype.

Example: {"step_id": "S-24", "section": "Manual", "kind": "Manual", "target_doctype": "Document Naming Settings", "summary": "Sales Invoice naming series LF-", "requirement_ids": ["R-12"], "instructions": "Before you start: ask the client for their invoice number format, such as LF-2026-00001, and the last number they used.\nWhere: Document Naming Settings.\n1. In Select Transaction, choose Sales Invoice.\n2. In Series List for this Transaction, add LF-.YYYY.-.##### as the first line, so it is the default.\n3. Click Update.\n4. To go on from the client's last number: in Update Series Counter, set Prefix to LF-2026- and Current Value to that number, then click Update Series Number.\nDone when: a new Sales Invoice shows LF-2026- in its Series."}

## Needs development

- A spec a developer can estimate from, in a few lines: what to build, for which requirements, the DocTypes and records it uses, what the client must decide first, and "Works when:" how to tell it works.
