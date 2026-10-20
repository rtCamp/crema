---
title: Explain a record
type: prompt
description: What a record is, where it stands, what changed lately and what it links to.
arguments:
  - name: doctype
    description: The record's DocType, e.g. Project or Sales Invoice
    required: true
  - name: record
    description: The record's ID or name
    required: true
---
Explain the {{doctype}} {{record}} to me.

If I gave a name rather than an ID, find the record first. Then tell me briefly what it is, its status and key dates, who is involved, what changed in the last few weeks, and the main records it links to. Link it with its form_url.
