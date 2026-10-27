"""
The admin console (/crema, see crema/www/crema.py): what its page boots with, and the endpoints its
screens need that Frappe's own don't offer.

Every screen is gated by Frappe permissions on the DocType it shows, not by Crema's roles
(PERMISSIONS), so admins grant it with the Role Permission Manager. Each endpoint checks the
permissions it needs before it runs (crema.mcp.access.whitelist_for_permission), reads through
permission-aware calls, and returns a figure that needs another DocType's permission as null when
the user lacks it. What else the console shows and edits, such as the action log's rows, skills,
setup plans and Crema Settings, it reads and writes through Frappe's own endpoints (frappe.client),
which apply the user's permissions themselves.

One module per screen: overview, tools, access and users (the page of one user), with the boot
in boot, the permissions in permissions and what they share in common.

Dates and times are returned as "YYYY-MM-DD HH:MM:SS" text, days as "YYYY-MM-DD".
"""
