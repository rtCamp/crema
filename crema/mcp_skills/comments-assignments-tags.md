---
title: Comments, assignments, tags and notifications
type: resource
description: Use before add_comment, assign_to, remove_assignment, complete_assignment, add_tag, remove_tag or mark_notifications_read.
roles: [Crema Write User]
---
- A comment is posted as the user, and everyone who can see the record sees it. Write plain text, not HTML. The preview shows the exact text.
- Assign people by their User ID (email); find it with `search_documents` on User. Each gets a ToDo and a notification. The preview shows the description and due date it will use; if the user wants others, call it again with them.
- When the user has finished their own work on a record, use `complete_assignment`. `remove_assignment` takes someone off it, for a mistake or a hand-over.
- Before adding a tag, check how existing tags are spelt (`search_documents` on Tag), so you don't create a near-duplicate.
- Mark notifications read only when the user asks.
