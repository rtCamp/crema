---
title: Running reports
type: resource
description: Use when a saved report may answer the question, such as balances, ledgers, utilisation or summaries (list_reports, describe_report, run_report, list_report_runs).
---
- Look for a report before you compute figures yourself: `list_reports`, with a keyword, a module or a DocType. A report holds its owners' business rules.
- `describe_report` lists its filters. Filter values differ between reports, so take them from this report's filters, never from another report's. Dates are "YYYY-MM-DD", checks 0 or 1, and a multi-select filter takes a list.
- In `run_report`, leave out the filters you don't need: they get the ERP's defaults. Pass the required ones that have no default, taking the company and dates from `get_user_defaults`.
- From a wide report, ask only for the `columns` you need, and quote its totals row rather than adding rows up.
- Some reports are prepared in the background. If `run_report` returns the status "queued" or "preparing", tell the user to ask again in a few minutes; don't call it again in a loop. `run_now` runs a quick one straight away, and `refresh` starts a new run when the stored one is out of date. `list_report_runs` lists the user's earlier runs, which `stored_run` reads.
- Results follow the user's permissions: a report `list_reports` doesn't show is one they can't run.
