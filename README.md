# Crema

Lets an AI assistant in Claude, VS Code, Cursor or another [MCP](https://modelcontextprotocol.io) client work with the ERP. The assistant works as you: it sees only what you can see in the ERP, and does only what you could do there yourself.

- **Ask about your data:** find records, read their details, history and links, count and total them, and run saved reports.
- **Make changes once you approve them:** create, update, submit, cancel and delete records, see what waits for your approval and take workflow actions such as Approve, and comment, assign and tag. Nothing changes until you confirm a preview, and most changes can be undone.
- **Make several changes at once:** the assistant proposes them as one plan, which you approve once.
- **Plan a site's setup from a client's requirements:** for consultants, the planner turns a requirement document into a setup plan that you review, then apply one section at a time.

Admins decide who may use it and what the assistant may read or change, and every call is logged.

## Getting started

### Install

```bash
bench get-app <repository-url>
bench --site <site> install-app crema
```

The app needs only Frappe. On a site with ERPNext or Frappe HR, the assistant also knows each user's company, currency, fiscal year and employee.

### Give people access

| Role | Lets a user |
| --- | --- |
| **Crema User** | Connect and use the assistant to read. Needed by everyone, System Managers included (not Administrator). |
| **Crema Write User** | Also have the assistant change data, with Crema User. |
| **Crema Planner** | Also use the planner, with Crema User, on a site where **Enable Planner** is on in Crema Settings. Saving and applying setup plans also needs Crema Write User. |
| **Crema Manager** | Edit the assistant's [skills](#skills) in Desk. Give it only to people you trust as you trust a System Manager: see below. |

The roles grant no data access by themselves: a user's own permissions in the ERP decide what the assistant can see and change for them.

### Connect an AI client

The address is `https://<site>/mcp`.

**Sign in with your ERP account (OAuth).** Once per site, an admin ticks **Show Auth Server Metadata**, **Show Protected Resource Metadata** and **Enable Dynamic Client Registration** in **OAuth Settings**. Then give your client only the address, and it opens the ERP's login page:

- **Claude (claude.ai and Claude Desktop):** Settings → Connectors → **Add custom connector**, and paste the address. The site must be reachable from the internet.
- **Claude Code:** `claude mcp add --transport http crema-erp https://<site>/mcp`, then run `/mcp`, pick `crema-erp` and choose **Authenticate**.
- **VS Code, Cursor:** `{"type": "http", "url": "https://<site>/mcp"}`

To cut a client off, set its **OAuth Bearer Token** to Revoked, or delete its **OAuth Client**.

**Or use an API key.** Generate one in **My Settings → API Access → Generate Keys**. It acts as you, so keep it like a password.

```json
{
  "mcpServers": {
    "crema-erp": {
      "type": "http",
      "url": "https://<site>/mcp",
      "headers": { "X-API-Key": "<api_key>", "X-API-Secret": "<api_secret>" }
    }
  }
}
```

In VS Code, use `"servers"` in place of `"mcpServers"`.

**Claude Desktop with an API key** uses the launcher the ERP serves, which needs [uv](https://docs.astral.sh/uv/). On macOS, if Claude can't find `uv`, give its full path (`which uv`).

```json
{
  "mcpServers": {
    "crema-erp": {
      "command": "uv",
      "args": ["run", "https://<site>/assets/crema/client/crema_erp_mcp.py"],
      "env": {
        "CREMA_ERP_URL": "https://<site>",
        "CREMA_ERP_API_KEY": "<api_key>",
        "CREMA_ERP_API_SECRET": "<api_secret>"
      }
    }
  }
}
```

### If it doesn't connect

| What you see | What to do |
| --- | --- |
| 401 "Login is required" | Send the key and secret with the header names above, or run `migrate` after deploying the app |
| 401, another message | The key, secret or sign-in is wrong or has expired, or the user is disabled |
| 403 "The 'Crema User' role is required" | Give the user the Crema User role |
| 403 "Access not allowed for this URL" | The site blocks endpoints for Helpdesk: add `crema.mcp.handle_mcp` to `allowed_custom_endpoints` |
| 404 or 417 | Check the address, that the app is installed on the site, and run `migrate` |

## Using it

### Approving changes

When you ask for a change, the assistant first shows you a preview: what it will do, to which record, and with which values. It goes ahead only once you agree. In Claude, the preview is an **approval card** in the chat with **Confirm** and **Decline**. Elsewhere, you reply in the chat.

- You have 5 minutes to confirm, and each preview can be confirmed once. If you ask for something different, a new preview replaces the old one.
- If someone changes the record after the preview, the change is refused rather than overwriting their edit.
- Once done, you get a link to what changed, and **Undo** on the card when it can be undone.
- The record's timeline in the ERP notes the change under your name, such as "submitted this through Crema (AI), change 3f9a1c2b7d4e", so anyone looking at the record can tell what the assistant did. Undos are noted too.

### Undoing a change

Ask the assistant, or click **Undo** on the card. The undo is previewed and confirmed like any change.

| The change | Undoing it |
| --- | --- |
| Create a record | Deletes it |
| Update a record | Puts back the old values and child rows |
| Submit a record | Cancels it |
| Cancel a record | Amends it into a new draft |
| Delete a draft | Restores it from Deleted Documents |
| Add a comment | Deletes it, if you may delete comments, which most users may not |
| Assign, tag, mark notifications read | Reverses it |
| Take a workflow action, such as Approve | Can't be undone: what comes next is up to the workflow |

Only you can undo your own change, and only once. It is refused if what it touched has changed since, and emails or notifications it sent stay sent.

### Several changes at once

A request such as "create a project, add three tasks to it, and submit my timesheet" becomes one **plan**: you see every step and approve them all at once. Creates and updates then run straight away. A step that submits, cancels, deletes, removes something or takes a workflow action asks you again first. The approval card shows each step as it runs.

If a step fails, the plan stops there: the steps already done stay done, and the assistant offers the rest as a new plan. A plan has at most 20 steps, and expires if nothing runs for 30 minutes.

### Setup plans (the planner)

For consultants setting up a Frappe site, whichever apps it runs, such as ERPNext, Frappe HR, CRM or the client's own. The planner turns a client's requirements into the settings, masters, custom fields, property setters, scripts, workflows, notifications and print formats a consultant would set up in the ERP. A change in a plan can use any tool that changes data, so a plan can also import the client's records from a file you share, submit records such as opening entries, or delete and tag records. Admins turn it on with **Enable Planner** in Crema Settings, on demo and staging sites only, and give consultants the Crema Planner role.

1. **Share the requirements** in the chat and ask for a setup plan. The document stays in the chat: the ERP never receives it. If it isn't clear whether you want a setup plan or a quick change, the assistant asks.
2. **Review the draft.** The plan view in Claude shows each requirement in the client's words, the sections in the order they will be applied, and every change with what it would do on this site: make something new, change something, or nothing because it's there already. Problems are listed before anything is saved. On each step, **Drop** leaves it out, and **Change…** and **Ask…** send your note about it to the assistant. A requirement that no step covers has **Ask to cover…**.
3. **Save the plan.** It then lists what you need before applying it, such as roles for some changes, or Server Scripts enabled on the site.
4. **Apply it one section at a time**, with **Apply** or **Skip**, each on your approval. One approval covers every change in the section, including any that submit, cancel, delete or remove something: the preview marks those, so check them before you approve. While it runs, each step shows Applying… as it's made and Waiting until its turn. If a change fails, the section stops there: ask the assistant to fix that step, then apply the section again.
5. **Do the steps left by hand.** Steps the assistant can't do, such as role permissions, naming series or data imports, come last, each as a numbered step-by-step guide, with a link to the page where it's done. Work that needs a developer comes last too, as a short spec.
6. **Revert a step** with **Revert** if you need to, later steps before earlier ones. A custom field's column and its data stay in the database until an admin runs `bench trim-tables`. Reverting a submit cancels the record, which then stays, as Cancelled.

### Importing records from a file (the planner)

Share a spreadsheet or CSV in the chat, such as the client's customers or items, and ask the assistant to import it. It tells you which DocType the rows are and how it maps each column to a field, asking about anything unclear, then shows a preview: how many records it creates, how many it updates, and every problem by the file's row number, before anything is saved.

- Rows that match an existing record, by a field such as an email or item code, update that record; the others create new ones.
- The rows are saved together: if one fails, none is. A long file is imported in parts of up to 500 rows, each confirmed on its own.
- Undo deletes the records the import created and puts back the values of those it updated.
- In a setup plan, an import is a change of the plan, applied with its section and reverted with its step.

The plan view's overview shows how many requirements are covered and changes applied, the steps left by hand, and anything that needs attention. Its tabs show the plan by section, by requirement or by the steps left by hand, with search and filters. Clients without the plan view get the same as text.

## Tools

| For | Tools |
| --- | --- |
| Reading | `get_current_user`, `get_user_defaults`, `list_doctypes`, `describe_doctype`, `list_documents`, `count_documents`, `search_documents`, `get_document`, `get_linked_documents`, `get_document_history`, `global_search`, `get_tree`, `aggregate_documents`, `get_pending_approvals`, `get_workflow_actions`, `list_reports`, `describe_report`, `run_report`, `list_report_runs`, `get_skill` |
| Changing data (Crema Write User) | `create_document`, `update_document`, `submit_document`, `cancel_document`, `delete_document`, `apply_workflow_action`, `add_comment`, `assign_to`, `remove_assignment`, `complete_assignment`, `add_tag`, `remove_tag`, `mark_notifications_read`, `undo_change` |
| Plans (Crema Write User) | `start_plan`, `run_plan` |
| The planner (Crema Planner) | `show_setup_plan`, and with Crema Write User, `save_setup_plan`, `apply_setup_section`, `skip_setup_section`, `revert_setup_step`, `import_documents` |
| The approval card and plan view only | `discard_confirmation` (Decline), `get_plan_progress` (a plan's steps as they run), `get_section_progress` (a setup plan section's changes as they're made) |

Admins can switch any tool off, in **Crema Settings** or the admin console: it is then offered to no one, and calls to it, plan steps included, are refused.

## What the assistant can and can't change

- Only what the user could change in the ERP themselves, through the ERP's own permission checks, validations and workflows.
- A record whose DocType has a workflow moves only through its actions, as in the ERP: the user's roles, each action's condition and the workflow's self-approval rule apply.
- Such a record is changed only by the role its state allows to edit it (the state's **Only Allow Edit For**), as its form allows. The ERP's own API doesn't check this, but the assistant does.
- Never the **Read-only DocTypes** (to start with: Salary Slip, Payroll Entry and Journal Entry), and never Crema Settings.
- **Planner-only DocTypes** (to start with: Client Script and Server Script) only for users who may use the planner.
- No tool reads the **Hidden DocTypes** and **Hidden Fields**, such as OAuth tokens and password reset keys, even for users who could read them.
- Settings pages can be changed, but not created or deleted.
- Only fields the user could fill in on the form. Where a change needs a field the form fills in by itself, the assistant may set it, and the preview shows that value separately for you to approve. Admins can turn this off.

## Settings

System Managers set these in **Crema Settings**. Changes apply from the next call.

| Setting | Default | What it does |
| --- | --- | --- |
| Query Time Limit (Seconds) | 120 | Stops any single query that runs longer |
| Default Rows | 50 | Rows a listing returns when no limit is given |
| Max Rows | 500 | Most rows any listing returns |
| Max Report Rows | 1000 | Most report rows per call |
| Client Registrations per IP per Hour | 20 | OAuth client sign-ups allowed from one IP |
| Pause writes over MCP | Off | Stops the assistant creating or changing anything, for every user, until it is turned off. Reading goes on |
| Confirmation Lifetime (Seconds) | 300 | How long you have to confirm a preview |
| Confirm Changes Only in the Approval Card | Off | Gives each preview's confirmation only to the approval card, so the assistant can't confirm a change by itself. Changes can then be made only from AI clients that show the card |
| Max Steps per Plan | 20 | Most changes in one plan |
| Plan Idle Lifetime (Minutes) | 30 | When an approved plan with nothing running expires |
| Keep Fields the Form Fills In from the AI | Off | Never lets the assistant set fields the form fills in by itself |
| Read-only DocTypes | Salary Slip, Payroll Entry, Journal Entry | Read, but never changed |
| Planner-only DocTypes | Client Script, Server Script | Changed only for users who may use the planner |
| Disabled Tools | None | Tools offered to no one, and refused if called |
| Hidden DocTypes | OAuth Bearer Token, OAuth Authorization Code, OAuth Client | Never read, listed or searched |
| Hidden Fields | User: reset_password_key | Never returned, filtered or sorted on |
| Enable Planner | Off | Serves the planner to users with the Crema Planner role. Only for demo and staging sites |
| Max Changes per Section | 200 | Most changes one section of a setup plan applies on one approval |
| Max Rows per Import | 500 | Most rows one import creates or updates; a longer file is imported in parts |

## Admin console

`/crema` (also on the apps screen) shows what the assistant has been doing and lets admins manage it: an overview of calls, the activity log, who has access and their connected clients, the tools, skills, settings and setup plans. Only **Administrator**, **Crema Managers** and **System Managers** can open it. Each screen then follows the user's permissions on what it shows, set in the Role Permission Manager:

| Screen | Shown to users who may | Changes need |
| --- | --- | --- |
| Overview, Activity | Read Crema Action Log | |
| Access | Read User | Read and delete OAuth Bearer Token, to revoke a user's connections |
| Tools, Settings | Read Crema Settings | Write Crema Settings |
| Skills | Read Crema Skill | Write, or create, Crema Skill |
| Planner | Read Crema Setup Plan | |

A screen's figures from another DocType, such as the calls on the Tools screen, are left out for users who may not read it. Guests are sent to sign in. Other users, and admins who may see no screen, are refused: planners use the planner from their AI client instead.

## Action log

Every call the assistant makes is recorded in the **Crema Action Log**, which only System Managers can read: who made it, from which client, which tool and record, and what happened (done, previewed, refused, or failed with its error). Passwords, secrets and tokens are masked. Rows are deleted after 90 days, which **Log Settings** can change.

## Skills

Skills tell the assistant how to work with the ERP, beyond each tool's own description. Admins edit them in Desk as **Crema Skill** records (Crema Manager or System Manager), and changes reach clients on their next request.

**Skills are instructions every user's assistant follows, System Managers' included.** Whoever edits them steers what the assistant does for each of those users, with that user's permissions. So treat **Crema Manager** as an admin role: give it only to System Managers, or to people you trust as much. Turning on **Confirm Changes Only in the Approval Card** in Crema Settings keeps a skill from having the assistant confirm a change by itself: each user still clicks Confirm.

| Type | How the assistant gets it |
| --- | --- |
| Server Instructions | In every conversation |
| Resource (a guide) | Listed by name and "Use when…" description, and read when a request needs it. A long guide can be split into parts, read only when needed |
| Prompt | A template you pick in your client |

**Roles** on a skill limit who gets it; leave them empty for everyone. A skill holds up to 32 KB, and all Server Instructions together up to 8 KB. The app ships standard skills: general rules (`erp-tools`), guides to reading, searching, reporting and changing records, and for the planner, `setup-plans` and `frappe-setup-planner` with their parts. Migrate keeps the standard skills up to date. If you edit one, it is marked **Customised** and migrate leaves it alone until you click **Reset to Standard**. A standard skill can't be deleted: disable it instead. Guides for other apps or kinds of business can be added in Desk as parts of `frappe-setup-planner`.

## For developers

### Tools from other apps

An app adds tools by listing their module in its `hooks.py`:

```python
# my_app/hooks.py
crema_tools = ["my_app.mcp"]
```

```python
# my_app/mcp.py
import frappe
from frappe import _
from frappe.utils import get_url_to_form

from crema.mcp.preview import make_preview, record_preview
from crema.mcp.tool import MCPTool, register


@register
class CompleteTask(MCPTool):
    """Mark a task as completed."""

    name = "my_app_complete_task"
    kind = "write"

    def execute(self, task: str) -> dict:
        """
        Args:
            task: The task's ID.
        """
        doc = frappe.get_doc("Task", task)
        doc.status = "Completed"
        doc.save()  # checks the user's write permission
        return {"task": doc.name, "form_url": get_url_to_form("Task", doc.name)}

    def preview(self, task: str) -> dict:
        """What the user confirms first."""
        return make_preview(_("Complete a task"), record_preview("Task", task, "write"), [(_("Status"), "Completed")])
```

- The class docstring is what the assistant reads; `execute()`'s type hints and `Args:` describe the arguments. Keep both short.
- `kind` is `read` (the default), `write`, `irreversible` or `destructive`. Any kind but `read` is offered only to Crema Write Users, and runs only once the user confirms its `preview()`.
- Work as the user: `frappe.get_list`, `doc.check_permission`, `doc.save()`, never `ignore_permissions`.
- Start tool names with the app's name, and run `migrate` after adding or changing a tool.
- A plain function works too: list it in `crema_tools` to read, or `crema_write_tools` to change data.

### Skills from other apps

Apps ship skills as `.md` files in folders listed in their `hooks.py`, and migrate syncs them. The file name is the skill's slug.

```python
# my_app/hooks.py
crema_skills = ["my_app/mcp_skills"]
```

```markdown
---
title: Timesheet rules
type: resource            # instructions, resource or prompt
description: Use when logging time, for the rules at rtCamp.
roles: [Employee]         # optional
part_of: timesheets       # optional: the guide this is a part of
---
Log time daily, against the project's tasks.
```

### Working on this app

```bash
bench --site <site> run-tests --app crema
```

Lint with ruff, using the settings in `pyproject.toml`. How the app is built, and the rules for changing it, are in [AGENTS.md](AGENTS.md).

### The admin console (frontend)

The console at `/crema` is a Vue 3 single-page app built with [frappe-ui](https://github.com/frappe/frappe-ui),
Vite and Tailwind, in `frontend/`. Its build goes to `crema/public/frontend/` (served at
`/assets/crema/frontend/`) and its HTML entry to `crema/www/crema.html`; both are generated, and left out of git.
`crema/www/crema.py` renders that entry with the boot data (`window.crema_boot`): the user, the MCP URL, the
translations and which sections the user may see and change.

`bench build --app crema` builds it through the root `package.json`, as `bench setup requirements` installs it.
To build it by hand (Node 24, as `.nvmrc` says, and Yarn 1):

```bash
cd frontend
yarn install
yarn build
```

To work on it with hot reload, sign in to the site in the browser first, then:

```bash
cd frontend
FRAPPE_WEB_SERVER_PORT=80 yarn dev   # the port the site is served on; 80 under Frappe Manager
```

and open `http://<site>:8080/crema`. Vite proxies API and asset requests to the site. The dev server serves
`index.html` without rendering its Jinja, so there is no boot data and no CSRF token: the console shows every
section (the server still refuses what the user may not do), and POST requests need `"ignore_csrf": 1` in the
site's config while you develop.

- Every dependency in `frontend/package.json` is pinned to an exact version; `yarn.lock` is committed.
- The UI follows Frappe Helpdesk: frappe-ui `1.0.0-beta.24` (the version Helpdesk pins, with its ListView family) and
  Vite 4, a port of Helpdesk's `ListViewBuilder` and view controls for every list, and its record-page layout (main
  content on the left, details in a panel on the right).
- Every user-facing string goes through `__()` (`frontend/src/boot.js`), which reads the boot translations.
- Values from records are shown as text, never with `v-html`; skill content and JSON are shown in `<pre>`.
- Use frappe-ui's components and its Tailwind tokens (`ink-gray-*`, `surface-*`, `outline-*`), which follow the
  light or dark theme (`data-theme` on `<html>`).
- `src/pages/<screen>/` holds each screen and its own parts, `src/api/` the server calls per screen,
  `src/components/` what screens share, and `src/composables/` list paging, URL-synced filters and loading.
- Everything opens inside the console: never link to Desk (`/app`).
- `.js` and `.vue` files are checked by the Prettier and ESLint pre-commit hooks.
