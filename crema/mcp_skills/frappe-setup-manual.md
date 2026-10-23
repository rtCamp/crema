---
title: Steps done by hand or by a developer in a setup plan
type: resource
description: Use when a setup plan has Manual or Needs development steps, for what makes a step Manual, and how to write its instructions as a step-by-step guide the consultant can follow without working anything out.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
A Manual step is work the consultant does on the site by following its instructions alone: a step-by-step guide. Write it so they don't have to work anything out or ask.

## What is Manual

- Only what the tools can't do: role permissions (Role Permissions Manager), naming series (Document Naming Settings), uploading files such as a letter head's logo, importing data the user hasn't shared in the chat (data they share is imported with import_documents, as the guide import-records says), installing apps, and what an app does in tools of its own, such as ERPNext's opening balances. A record create_document or update_document can make is a Change step, whichever app it is in.
- When a change's values are the client's to give, such as a tax rate or a store's hours, ask the user for them. Only if they want to go on without them, make it a Manual step that says what to get from the client.
- A requirement the site's apps meet as they are, with nothing to set up, is a Manual step that says where the feature is and how to try it.

## One task a step

- One Manual step per task done in one place, such as "Sales Invoice naming series" or "Fiscal Year 2026-2027 for both companies", never a bundle such as "Accounting setup". Put them in the order they must be done.
- Give its target_doctype: the DocType the work is done in, such as Document Naming Settings, which the plan view links to. Leave it out only when the work isn't done in a DocType's form, such as in Role Permissions Manager or on the server.

## Its instructions

A guide someone who has never done the task can follow on the site, one action at a time. Plain text, without Markdown, a line each, in this order:

- Before you start: what to get from the client, and which steps must be applied first. Left out when there's nothing.
- Where: the page to open, by the name the search bar finds it under, and the record on it to open, if any.
- 1., 2., 3.: each action on a numbered line of its own, in the order it is done: choose, type, tick, add a table row, click a button. Each field and button by its label on the form (describe_doctype gives the fields'), with the exact value to enter or choose, and a table row with each of its values. Name records by the names the plan gives them, such as the companies', never "your company". End with what saves the work, such as Save or Submit. save_setup_plan refuses a Manual step without numbered lines.
- Done when: what to look at to see that it worked.

Write only what to do: not why the tools can't do it, nor fieldnames or other internals. Don't write links: the plan view links to the target_doctype.

Example: {"step_id": "S-24", "section": "Manual setup", "kind": "Manual", "target_doctype": "Document Naming Settings", "summary": "Sales Invoice naming series LF-", "requirement_ids": ["R-12"], "instructions": "Before you start: ask the client for their invoice number format, such as LF-2026-00001, and the last number they used.\nWhere: Document Naming Settings.\n1. In Select Transaction, choose Sales Invoice.\n2. In Series List for this Transaction, add LF-.YYYY.-.##### as the first line, so it is the default.\n3. Click Update.\n4. To go on from the client's last number: in Update Series Counter, set Prefix to LF-2026- and Current Value to that number, then click Update Series Number.\nDone when: a new Sales Invoice shows LF-2026- in its Series."}

Example, done on a page that isn't a DocType's form, so without a target_doctype: {"step_id": "S-25", "section": "Manual setup", "kind": "Manual", "summary": "Store Manager may submit Sales Invoices", "requirement_ids": ["R-14"], "instructions": "Before you start: step S-09, which makes the Store Manager role, is applied.\nWhere: Role Permissions Manager.\n1. In Document Type, choose Sales Invoice.\n2. Click Add A New Rule.\n3. In the dialog, choose Store Manager in Role, leave Permission Level at 0, and click Add.\n4. In the Store Manager row, tick Select, Read, Write, Create, Submit and Print. Each tick is saved as you make it.\nDone when: a user with the Store Manager role sees Submit on a draft Sales Invoice."}

## Needs development

- A spec a developer can estimate from, in a few lines: what to build, for which requirements, the DocTypes and records it uses, what the client must decide first, and "Works when:" how to tell it works.
