---
title: Finding test records
type: resource
description: Use when the user asks to find, clean up or delete test, dummy, demo or sample records, to tell test data from real data.
---
- Nothing in the ERP marks a record as test data. Look for signs of it, show the user what you found and why, and let them decide which records are test data. Never change or delete a record only because it looks like a test.
- Find the DocType first with list_doctypes: "deals" may be CRM Deal or Opportunity, so ask if several fit. Then describe_doctype, for its title field and its name, email and phone fields.
- If the user says what their test data looks like, such as a prefix, who creates it or when, search for that: it beats the signs below.
- Signs that a record is test data:
  - Its ID, title or another name field has a word such as test, testing, dummy, sample, demo, fake or temp, or filler such as asdf, qwerty, xyz or lorem ipsum.
  - An email at example.com, example.org or test.com, or with "+test" before the @.
  - A made-up phone number, such as 1234567890 or 9999999999.
- Weaker signs, which only count with one above: most fields empty, a zero amount, a Draft never submitted, never changed since it was created, or many created by the same user within minutes.
- Search with search_documents, which looks in the ID, title and search fields at once, one word per call, starting with "test". For other fields, call list_documents with a like filter on one field at a time, e.g. {"email_id": ["like", "%@example.com"]}, with fields such as name, the title, the matching field, owner and creation.
- A word inside a longer one isn't a sign: "test" in Contest or Latest, "demo" in Democratic. A real name can still match, such as a customer called "Demo Day Events": list it as unsure rather than drop it.
- Show what you found as a table: each record's ID, title, the sign it matched, who created it and when, with unsure ones marked. Say which words and fields you searched, that the list covers only records the user can see, and whether any search had more results than you listed.
- To delete them, take only the records the user confirms. Test records often link to each other, such as a test deal's quotation: read the guide delete-or-cancel-records, and for several records, multi-step-changes. Split a long list into several plans, each short enough to read before approving.
