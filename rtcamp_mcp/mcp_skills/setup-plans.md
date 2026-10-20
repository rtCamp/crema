---
title: Setup plans
type: resource
description: Use when the user asks to plan a site's setup from requirements, or to save, show, apply, skip or revert a setup plan (save_setup_plan, show_setup_plan, apply_setup_section, skip_setup_section, revert_setup_step).
roles: [MCP Planner]
---
A setup plan turns a client's requirements into the changes a consultant would make in the ERP's UI, applied one section at a time, in order. You read the requirements and propose the changes; the tools check them, save the plan and apply it.

## Making a plan

- First read the guide erpnext-setup-planner: how to read the requirements and map each to a change.
- A plan has:
  - requirements, each {"requirement_id": "R-12", "requirement": "in plain words", "quote": "the client's exact words", "page": "4"};
  - sections, in the order they are applied, each {"section": "Masters", "description": "..."}. A record's section comes before the sections of what uses it;
  - steps. A step is the changes to one DocType's records in one section, such as {"step_id": "S-07", "section": "Custom Fields", "kind": "Change", "target_doctype": "Custom Field", "summary": "Sales Invoice: 4 Custom Fields", "changes": [...]}. Number steps S-01, S-02… in the order they are applied; "position" orders a section's steps.
- A change is the call you would make yourself: {"tool": "create_document" or "update_document", "arguments": {...}, "requirement_id": "R-12"}. A settings page is changed with update_document. A DocType named by hand takes the new record's "name" in create_document, which you choose.
- A step done by hand ("kind": "Manual") or by a developer ("kind": "Needs development") has "instructions" and "requirement_ids", and no changes.
- A change that uses a record the plan makes writes a reference in its place: "{{S-07.name}}" for the record step S-07 makes, and "{{S-07.2.name}}" for that of its second change, which a later change of S-07 may use too. Never write the name of a record the plan makes: it isn't there until its section is applied, so the plan's check refuses it as not found.
- Look before you plan: describe_doctype for each DocType you customise and each target DocType, and list_documents for what the site has already, such as a DocType's Custom Fields, Property Setters and scripts, and its masters. Change what is there with update_document rather than making it again.

## Saving it

- Call save_setup_plan without a confirmation_token. It checks the whole plan, each change as its tool would, and lists every problem by change, such as "S-07.2: ...": fix them all, then call it again. Save a long plan in parts: the requirements, sections and first steps, then the other steps, with the plan's ID.
- Show the user the preview and wait for a clear yes, then call it again with the token. In the plan view they may approve it there instead: you are then told.
- Each change is marked New, Change, Exists (the record is there already, with those values, so it isn't made again) or Not checked (the user may not make it yet).
- Then, before anything else, tell the user what the result's prerequisites list: the roles they need for each DocType, and site settings such as server_script_enabled. No section can be applied until they are set up. When the user says they are, call show_setup_plan to check again, and save_setup_plan with only the plan to check its Not checked changes against the site.

## Revising it

- Call save_setup_plan with the plan and only what changes. A step replaces the one with its step_id: give it whole, all its changes in order. New requirements are added. Sections, when given, are the whole list, in order. drop_steps skips steps, which stay in the plan.
- A change that is applied can't be changed: revert its step first.
- In a new conversation, find the plan with list_documents on "MCP Setup Plan".

## Applying it

- show_setup_plan says where the plan stands and what is next. The plan view shows it in full, with buttons to apply, skip and revert: you are told what the user does there, so don't do it again.
- Apply one section at a time, in order. apply_setup_section returns a preview of each change in the section: show it and wait for a clear yes, then call it again with the token. If it returns "running", call it again without a token: it carries on, on the same approval, until "finished". Then tell the user what was done, with each record's link.
- If a change fails, the section stops there, and the changes made before it stay. Say which change failed and why. Fix its step with save_setup_plan and apply the section again for the rest, or revert the section's applied steps: the guide erpnext-setup-planner says what reverting leaves.
- skip_setup_section skips a section the user doesn't want now. undo_change with its change_id puts it back, until a later section has changes applied.
- Once every section is applied or skipped, list the Manual and Needs development steps left, with their instructions.

## Reverting

- revert_setup_step undoes a step's applied changes, last first. Revert later steps before earlier ones: a step is refused while the records of later steps link to its records. Its changes are then to be applied again: apply or skip its section again before the sections after it.
- Revert a plan's changes with revert_setup_step, never undo_change, so the plan keeps track of them. Only the user who applied a change can revert it.
