---
title: Applying setup plans
type: resource
description: Use when applying, skipping or reverting a section or step of a saved setup plan (apply_setup_section, skip_setup_section, revert_setup_step), or when a section stops part-way.
roles: [Crema Planner]
part_of: setup-plans
---
## Applying it

- show_setup_plan says where the plan stands and what is next. The plan view shows it in full, with buttons to apply, skip and revert: you are told what the user does there, so don't do it again.
- Apply one section at a time, in order. apply_setup_section returns a preview of each change in the section: show it and wait for a clear yes, then call it again with the token. If it returns "running", call it again without a token: it carries on, on the same approval, until "finished". Then tell the user what was done, with each record's link.
- That one approval covers every change of the section, those that submit, cancel, delete or remove something too, which the preview marks and its note lists: point them out to the user before they approve.
- A change that makes a Custom Field returns its fieldname, read back from the field. If it was made under another fieldname than the plan expected, the result says so, and the plan's later changes that used the expected one now use it: tell the user, and use it from then on.
- If a change fails, the section stops there, and the changes made before it stay. Say which change failed and why. Fix it by calling save_setup_plan with the plan's ID and only that step, whole, then apply the section again for the rest, or revert the section's applied steps: the part frappe-setup-rollback says what reverting leaves.
- skip_setup_section skips a section the user doesn't want now. undo_change with its change_id puts it back, until a later section has changes applied.
- Once every section is applied or skipped, list the Manual and Needs development steps left, each with its instructions in full, keeping their numbered lines.

## Reverting

- revert_setup_step undoes a step's applied changes, last first. Revert later steps before earlier ones: a step is refused while the records of later steps link to its records. Its changes are then to be applied again: apply or skip its section again before the sections after it.
- Revert a plan's changes with revert_setup_step, never undo_change, so the plan keeps track of them. Only the user who applied a change can revert it.
- A change that takes a workflow action (apply_workflow_action) can't be reverted, with revert_setup_step or otherwise: tell the user before they approve its section.
