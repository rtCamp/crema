---
title: Finding records
type: resource
description: Use when the user names a record, a person or some text, to find the record's ID (search_documents, global_search, get_tree).
---
- Filters and Link fields take a record's ID (its `name`), not its title. Find the ID before you filter or link.
- If you know the DocType, use `search_documents`: it matches the ID, the title and the DocType's search fields. If not, use `global_search`, which needs at least 3 characters and can be limited to one DocType.
- A user's ID is their email. Other DocTypes can stand for people too: `describe_doctype` shows which one a Link field points to. `get_user_defaults` gives the current user's IDs.
- One match: use it. Several: ask which, one line each, with what tells them apart. None: say no such record exists, rather than that there are no results.
- For a hierarchy, such as Departments or Accounts, use `get_tree`, from the top or below a `parent`, up to 3 levels deep.
- Never guess an ID.
