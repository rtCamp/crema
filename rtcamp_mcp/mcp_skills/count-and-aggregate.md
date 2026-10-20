---
title: Counting and totalling
type: resource
description: Use when the user asks how many, how much, or for a total, average or trend (count_documents, aggregate_documents).
---
- How many records match: `count_documents`, with the same filters as `list_documents`.
- Totals, averages, minimums and maximums: `aggregate_documents`. Its `metrics` are `"count"`, `"sum:<field>"`, `"avg:<field>"`, `"min:<field>"` or `"max:<field>"`, and its results are named `count`, `sum_<field>` and so on.
- Group with `group_by` (up to 3 fields), and over time with `date_field` and `interval` ("month", "quarter" or "year"), which adds a `period` to each group.
- Sort with `order_by` on a group field or a result name, e.g. `"sum_total desc"`.
- In a submittable DocType, total submitted records only (`{"docstatus": 1}`) unless the user asks otherwise: drafts and cancelled records still hold amounts.
- Only fields the user can read can be grouped, summed or averaged.
- If a saved report gives the figure, prefer it (see run-reports): it holds its owners' business rules.
