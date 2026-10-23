---
title: Setup plans
type: resource
description: Use when the user asks to plan the setup or implementation of a Frappe site, such as ERPNext, Frappe HR or CRM, from a client's requirements, or to save, show, apply, skip or revert a setup plan (save_setup_plan, show_setup_plan, apply_setup_section, skip_setup_section, revert_setup_step).
roles: [Crema Planner]
---
A setup plan turns a client's requirements into the changes a consultant would make in a Frappe site's UI, whichever apps it runs, applied one section at a time, in order. You read the requirements and propose the changes; the tools check them, save the plan and apply it.

A setup plan isn't for changes the user asks for now, such as making or closing records: those take their own tools, or start_plan for several at once (the guide multi-step-changes). A client's requirements, a requirement document, an implementation, or a setup plan the user asks for always take a setup plan. When it isn't clear which the user wants, ask them.

## Making a plan

- First read the guide frappe-setup-planner: how to read the requirements, find what the site has, and map each to a change.
- A plan has:
  - requirements, each {"requirement_id": "R-12", "requirement": "in plain words", "quote": "the client's exact words", "page": "4"};
  - sections, in the order they are applied, each {"section": "Masters", "description": "..."}. A record's section comes before the sections of what uses it;
  - steps. A step is the changes to one DocType's records in one section, such as {"step_id": "S-07", "section": "Custom Fields", "kind": "Change", "target_doctype": "Custom Field", "summary": "Sales Invoice: 4 Custom Fields", "changes": [...]}. Number steps S-01, S-02… in the order they are applied; "position" orders a section's steps.
- A change is the call you would make yourself, of a tool that changes data: {"tool": "create_document", "arguments": {...}, "requirement_id": "R-12"}. Most are create_document and update_document, but a change may also submit, cancel or delete a record (submit_document, cancel_document, delete_document), import records from a file the user shared (import_documents), or comment, assign or tag. Submit a record the plan makes in a step of its own, after the one that makes it: {"tool": "submit_document", "arguments": {"doctype": "Stock Entry", "name": "{{S-07.name}}"}}. A settings page is changed with update_document. A DocType named by hand takes the new record's "name" in create_document, which you choose. Give values as the guide create-and-change-records says, with set_form_filled in a change's arguments only for a value the save needs that the form's script would set.
- A step done by hand ("kind": "Manual") or by a developer ("kind": "Needs development") has "instructions" and "requirement_ids", and no changes: a Manual step's are a guide to follow, each action on a numbered line of its own. Such steps always go last, after every step with changes, in sections of their own at the end of the plan, such as Manual setup and then Development: save_setup_plan refuses them anywhere else. A Manual step's "target_doctype" is the DocType its work is done in, which the plan view links to.
- A change that uses a record the plan makes writes a reference in its place: "{{S-07.name}}" for the record step S-07 makes, and "{{S-07.2.name}}" for that of its second change, which a later change of S-07 may use too. Never write the name of a record the plan makes: it isn't there until its section is applied, so the plan's check refuses it as not found.
- Look before you plan: describe_doctype for each DocType you customise and each target DocType, and list_documents for what the site has already, such as a DocType's Custom Fields, Property Setters and scripts, and its masters. Change what is there with update_document rather than making it again.

## Saving it

- Call save_setup_plan without a confirmation_token. It checks the whole plan, each change as its tool would, and lists every problem by change, such as "S-07.2: ...": fix them all, then call it again. Save a long plan in parts: the requirements, sections and first steps, then the other steps, with the plan's ID.
- Show the user the preview and wait for a clear yes, then call it again with the token. The plan view shows the draft in full, and they may approve it there instead: you are then told. They may also drop a step there, which you are told: leave it out when you send the plan again. A message starting "Plan view:" is theirs, about one step: answer it, or change only that step. One about a requirement no step meets asks you to add steps for it, or to say why it needs none.
- Each change is marked New, Change, Exists (the record is there already, with those values, so it isn't made again) or Not checked (the user may not make it yet).
- Then, before anything else, tell the user what the result's prerequisites list: the roles they need for each DocType, and site settings such as server_script_enabled. No section can be applied until they are set up. When the user says they are, call show_setup_plan to check again, and save_setup_plan with only the plan to check its Not checked changes against the site.

## Revising it

- Call save_setup_plan with the plan's ID and only what changes, such as the one step to fix. Never send the whole plan again: without its ID that is a new plan, which is refused while this one has its title. A step replaces the one with its step_id: give it whole, all its changes in order. New requirements are added. Sections, when given, are the whole list, in order. drop_steps skips steps, which stay in the plan.
- A change that is applied can't be changed: revert its step first.
- In a new conversation, find the plan with list_documents on "Crema Setup Plan".

## Applying it

- Before applying, skipping or reverting a section or step, read the part setup-plans-applying.
