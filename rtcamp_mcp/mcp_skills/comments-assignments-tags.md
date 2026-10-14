---
title: Comments, assignments, tags and notifications
type: resource
description: Use before add_comment, assign_to, remove_assignment, complete_assignment, add_tag, remove_tag or mark_notifications_read.
roles: [MCP Write User]
---
- A comment is posted as the user, and everyone who can see the record sees it. Show the exact text and get a yes first. Write plain text, not HTML.
- Assign people by their User ID (email); find it with `search_documents` on User. Each gets a ToDo and a notification, so agree the description and due date with the user first.
- When the user has finished their own work on a record, use `complete_assignment`. `remove_assignment` takes someone off it, for a mistake or a hand-over.
- Before adding a tag, check how existing tags are spelt (`search_documents` on Tag), so you don't create a near-duplicate.
- Mark notifications read only when the user asks.
