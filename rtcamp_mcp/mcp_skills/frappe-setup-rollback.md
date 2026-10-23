---
title: Rolling back a setup plan
type: resource
description: Use when a section of a setup plan stops part-way, or before reverting a step, for what reverting each kind of change leaves on the site, and the ways on.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
- Reverting a step undoes each of its changes: a record it made is deleted, and one it changed gets its old values back, so a deleted Property Setter puts back the standard property.
- A record it submitted is cancelled, and stays, marked Cancelled: the step that made it can't be reverted then, as the record has changed since. A record it deleted is restored, and an import's records are deleted or get their old values back.
- A Custom Field's column, and any data in it, stays in the table when the field is deleted, until an admin runs `bench --site <site> trim-tables`. Say so before reverting one.
- A Workflow adds a hidden workflow_state field to its DocType, which stays when the Workflow is reverted. Only Administrator can delete that field.
- A Custom Field is added to its table as soon as its change runs, even if its step then fails. Saving the plan again (save_setup_plan with only the plan) then shows it as Exists, so it isn't added twice.
- When a section stops part-way, offer the user two ways on: fix the step that failed and apply the section again for the rest, or revert the section's applied steps, last first.
