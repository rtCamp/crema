---
title: Changes in several steps
type: resource
description: Use when a request takes two or more changes the user asks for now (start_plan, run_plan), but not to set a site up from a client's requirements, which is a setup plan.
roles: [Crema Write User]
---
- First find what every step needs (describe_doctype, search_documents, the user's defaults) and ask the user, in one message, for the values only they can give. Then call start_plan once with all the steps, in the order they must run: each record before the records that link to it.
- A step is {"tool": "create_document", "arguments": {...}, "summary": "Create the project"}. Where a step needs an earlier step's result, such as the name of a record it creates, write "{{step1.name}}" in its place.
- start_plan returns the plan as a preview: show it as a numbered list and wait for a clear yes, then call it again with the same steps and the confirmation_token. If the user wants something changed, call start_plan again with the new steps: the new plan replaces the old one.
- Once it is approved, call run_plan with the plan_id: it runs the steps in order, in one call, and returns where each stands. If the user approved it in the approval card, the card runs it and you are told what came of it: don't call run_plan for it then. Tell the user in a few lines what was done, with each record's link.
- run_plan stops before a step that submits, cancels or deletes, or takes a workflow action. Call it again for that step's preview, show it, wait for the user to confirm it, then call run_plan with its confirmation_token: it runs that step and goes on with the rest.
- A step that fails or is refused stops the plan, and the steps done stay done. Tell the user which steps are done and which aren't, and if they still want the rest, propose them as a new plan, with the done steps' results in place of their references. A plan left unused for a while expires the same way.
- Every done step has its own change_id for undo_change, in its result. To undo the whole plan, propose a new plan of undo_change steps, last step first.
- A single change isn't a plan: call its tool directly.
- Setting a site up or customising it from a client's requirements, a requirement document or an implementation isn't this kind of plan either: where the planner is on, it is a setup plan (the guide setup-plans), saved and applied a section at a time.
