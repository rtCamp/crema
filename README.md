# rtCamp MCP

An [MCP](https://modelcontextprotocol.io) server for the rtCamp ERP. MCP clients such as Claude, VS Code and Cursor use it to work with ERP data as the signed-in user, with that user's permissions.

- Most tools only read. The others change data, once the user has confirmed a preview of the change: they create, update, submit, cancel and delete records, and add comments, assignments, tags and notifications (see [Changing data](#changing-data)).
- Other apps can add their own tools (see [Tools from other apps](#tools-from-other-apps)).

**Endpoint:** `https://<site>/mcp`

The app implements the MCP server itself (JSON-RPC over HTTP POST, protocol versions 2025-06-18, 2025-03-26 and 2024-11-05), with no MCP library dependency.

## Requirements

[Frappe](https://github.com/frappe/frappe) only: the app needs no other app. On a site that has ERPNext or HRMS, `get_user_defaults` also gives the user's company, currency, fiscal year and employee, read from those DocTypes.

## Installation

```bash
bench get-app <repository-url>
bench --site <site> install-app rtcamp_mcp
```

## Access

| Role | What it allows |
| --- | --- |
| **MCP User** | Connecting and using the tools. Every request without it gets HTTP 403, even for System Managers (Administrator needs no role). |
| **MCP Write User** | Together with MCP User: the [tools that change data](#changing-data). |
| **MCP Manager** | Adding and editing [skills](#skills) in Desk. |
| **MCP Planner** | Together with MCP User: the planner's tools, which plan and apply a site's setup from a client's requirements. Served only where **Enable Planner** is on in MCP Settings, even to Administrator. Its tools that change data need MCP Write User as well. With both, the AI may also write the Planner-only DocTypes, such as Client Script. |

The roles are created on install and migrate, and grant no data access by themselves. What a user can see or change is decided by their normal Frappe permissions. On sites that had the older MCP Prefill User role, `migrate` renames it to MCP Write User.

## Connecting a client

| Client | Sign in with |
| --- | --- |
| Claude Code, VS Code, Cursor | [OAuth](#oauth) or an [API key](#api-key) |
| Claude Desktop, claude.ai | [OAuth](#oauth) as a custom connector (the site must be reachable from the internet), or an API key through the [launcher](#launcher) |

### OAuth

Once per site, in **OAuth Settings**, tick **Show Auth Server Metadata**, **Show Protected Resource Metadata** and **Enable Dynamic Client Registration**.

Then give the client only the URL. It opens the ERP's login page in the browser:

- **Claude Code:** `claude mcp add --transport http rtcamp-erp https://<site>/mcp`, then run `/mcp`, pick `rtcamp-erp` and choose **Authenticate**.
- **Claude Desktop, claude.ai:** Settings → Connectors → **Add custom connector**, and paste the URL.
- **VS Code, Cursor:** `{"type": "http", "url": "https://<site>/mcp"}`

To cut a client off, set its **OAuth Bearer Token** to Revoked or delete its **OAuth Client**.

### API key

Generate a key in **My Settings → API Access → Generate Keys**. It acts as that user, so treat it like a password.

```json
{
  "mcpServers": {
    "rtcamp-erp": {
      "type": "http",
      "url": "https://<site>/mcp",
      "headers": { "X-API-Key": "<api_key>", "X-API-Secret": "<api_secret>" }
    }
  }
}
```

Frappe's `Authorization: token <api_key>:<api_secret>` header works too. In VS Code, use `"servers"` in place of `"mcpServers"`.

### Launcher

Clients that can only start a local command, such as Claude Desktop's config file, use the launcher the ERP serves. It needs [uv](https://docs.astral.sh/uv/) (or Python 3.9+).

```json
{
  "mcpServers": {
    "rtcamp-erp": {
      "command": "uv",
      "args": ["run", "https://<site>/assets/rtcamp_mcp/client/rtcamp_erp_mcp.py"],
      "env": {
        "RTCAMP_ERP_URL": "https://<site>",
        "RTCAMP_ERP_API_KEY": "<api_key>",
        "RTCAMP_ERP_API_SECRET": "<api_secret>"
      }
    }
  }
}
```

`RTCAMP_ERP_TIMEOUT` sets the seconds to wait for a reply (default 130). On macOS, if the client can't find `uv`, use its full path (`which uv`).

### Troubleshooting

```bash
curl -X POST https://<site>/mcp \
  -H "X-API-Key: <api_key>" -H "X-API-Secret: <api_secret>" -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_current_user", "arguments": {}}}'
```

| Response | Fix |
| --- | --- |
| 401 "Login is required" | Send the credentials, check the header names, or run `migrate` after deploying |
| 401, other | Wrong key or secret, an expired OAuth token, or a disabled user |
| 403 "The 'MCP User' role is required" | Give the user the MCP User role |
| 403 "Access not allowed for this URL" | The site sets Helpdesk's `block_endpoints`: add `rtcamp_mcp.mcp.handle_mcp` to `allowed_custom_endpoints` |
| 404 or 417 | Wrong URL, the app isn't installed on the site, or the site needs `migrate` |

## Tools

Every tool returns only what the user may see.

| Tool | Returns |
| --- | --- |
| `get_current_user` | The user and their roles |
| `get_user_defaults` | Today, and the user's company, currency, fiscal year and employee ID where the site has them |
| `list_doctypes`, `describe_doctype` | DocTypes the user can read, and a DocType's fields, with what the form fills in itself: read-only, fetched and hidden fields, and defaults, and whether its records are named by hand |
| `list_documents`, `count_documents`, `search_documents` | Records, a count, or a text search |
| `get_document` | One record with its child tables, and its link in the ERP |
| `aggregate_documents` | Count, sum, average, min or max, grouped by fields or by period |
| `get_linked_documents`, `get_document_history` | A record's connections, and its changes, comments and emails |
| `global_search`, `get_tree` | Records of any type matching some text, and hierarchies such as Department |
| `list_reports`, `describe_report`, `run_report`, `list_report_runs` | Reports, their filters, their rows, and stored background runs |
| `get_skill` | A guide the server instructions list, with the parts it is split into, or one of those parts (see [Skills](#skills)) |
| `discard_confirmation` | Only the [approval card](#changing-data) calls it, when the user declines a change. Clients that support MCP Apps hide it from the AI |
| `get_plan_progress` | Only the approval card calls it, to show a [plan](#plans)'s steps as they run. Clients that support MCP Apps hide it from the AI |
| `show_setup_plan` | The planner's: a [setup plan](#setup-plans), what the user needs before applying it, and where each section and step stands |

**Server instructions** tell the AI how to use the tools. They are a standard [skill](#skills), `rtcamp_mcp/mcp_skills/erp-tools.md`, which admins can edit in Desk. For example: ask the user for missing values instead of guessing, confirm before changing data, and say so when no tool can do what the user asks.

### Changing data

Only users with the MCP Write User role get these tools. Each call checks that role first, then calls the function the desk uses for the same action, so Frappe's own permission checks, validations and workflows apply exactly as on the desk.

Nothing changes until the user confirms. Called without a `confirmation_token`, a tool returns a preview of the change (what it will do, the record, and the values) and a token. The AI shows the user the preview and, only once they agree, calls the tool again with the same arguments and the token. A token works once, for the same user, tool and arguments, within 5 minutes (**Confirmation Lifetime** in MCP Settings). When the user asks for something different, the AI previews again, and the newer preview replaces the older one, whose token then can't be used. Each preview checks the same permission as the tool, so the user is never asked to confirm a change that would be refused. Once it runs, the tool returns the ERP link to what changed.

In clients that support [MCP Apps](https://github.com/modelcontextprotocol/ext-apps), such as Claude, the preview appears in the chat as an **approval card** (`ui://rtcamp/record-approval/<version>`, a new URI whenever the card changes, since clients keep a card by its URI): the record, the values and any child rows, with Confirm and Decline and the time left to confirm. Confirm makes the change and shows the link to it, with **Undo** when it can be undone; Decline discards the token. (Not "Cancel", since the change may itself be to cancel a record.) Either way the card tells the AI what the user chose. The card takes the client's colours and fonts, and its text is in the user's language. In other clients, the AI shows the preview as text and the user replies in the chat.

| Tool | Does | Frappe checks |
| --- | --- | --- |
| `add_comment` | Comments on a record, as the user | The user can read the record |
| `assign_to` | Assigns a record to people, who are notified | The user can read the record. Someone who can't read it is given read access, as on the desk (needs share permission) |
| `remove_assignment` | Removes someone's assignment | The user can read the record |
| `complete_assignment` | Closes the user's own assignment | The user is the assignee and can read the record |
| `add_tag`, `remove_tag` | Adds or removes a tag | The user can change the record |
| `mark_notifications_read` | Marks one or all of the user's notifications read | Only the user's own |
| `create_document` | Creates a record with its child rows, as a Draft if it can be submitted. A record of a DocType named by hand, such as Client Script or Print Format, takes the name the AI gives | The user can create it, with their user permissions on the records it links to |
| `update_document` | Changes fields of a record or a settings page, and adds, changes or removes child rows | The user can change the record. Once submitted, only fields allowed after submission; once cancelled, nothing |
| `submit_document`, `cancel_document` | Submits a Draft, or cancels a submitted record | The user can submit or cancel it. Not for records with a workflow, which go through it in the ERP |
| `delete_document` | Deletes a Draft, keeping a copy in Deleted Documents | The user can delete it, and no other record links to it |
| `undo_change` | Undoes a change made through the AI, by the `change_id` in its result | Whatever undoing it does (below) |
| `start_plan` | Previews two or more changes as one plan, and starts it once the user approves | What each step's tool checks (below) |
| `run_plan` | Runs an approved plan's steps in order, in one call, as far as they go | What each step's tool checks |
| `save_setup_plan` | The planner's: saves a [setup plan](#setup-plans) made from a client's requirements, or revises one | The user can create or change the plan; every change is checked as its tool checks it |
| `apply_setup_section` | The planner's: makes the changes of a setup plan's next section, once the user approves them, as far as a call goes | The plan's prerequisites are met; what each change's tool checks |
| `skip_setup_section` | The planner's: skips a setup plan's next section | The user can change the plan |
| `revert_setup_step` | The planner's: undoes the changes a step of a setup plan applied, last first | What undoing each change checks |

The record tools work on any DocType the user may change in the desk, with these exceptions:

- Never the **Read-only DocTypes** in MCP Settings (see [Configuration](#configuration)). New sites start with Salary Slip, Payroll Entry and Journal Entry, where the site has them.
- The **Planner-only DocTypes** only for users who may use the planner (MCP Planner, where **Enable Planner** is on); for anyone else they are read-only. Sites start with Client Script and Server Script, whose code runs in users' browsers and on the server.
- Nor the **Hidden DocTypes**, which no tool reads, nor MCP Settings itself, so the AI can never loosen its own limits or lists.
- Settings pages (Single DocTypes, such as Stock Settings or Document Naming Settings) are changed with `update_document`, as the user, like any record, but never created or deleted. To keep one from the AI, add it to the Read-only DocTypes.
- They set only the fields the user could fill in on the form: not read-only, fetched, hidden or password fields, those at a permission level the user can't write, a Hidden Field, or a field that is set only once. A value given for a field the form fills in itself (read-only, fetched or hidden there), such as a Series a site has made read-only, is left out rather than refused: the change goes ahead with what the form fills in, and the preview says what was left out. Any other field is refused, saying why. The AI may still set a field the form fills in itself where a change needs it, as the form's script would, since the tools don't run form scripts: such as an Accounting Dimension's Reference Document, the DocType its Default Dimension names. It names the field in `set_form_filled`, the preview shows those values apart for the user to approve, and an admin can keep such fields from the AI (**Keep Fields the Form Fills In from the AI** in MCP Settings). It is the AI's call for each change; never a password, a Hidden Field or one at a permission level the user can't write. A Dynamic Link given without its DocType is refused, saying to give it.
- Customisations say what undoing them leaves. Creating a Custom Field adds its column to the table at once, and undoing or deleting it leaves the column and its data until an admin runs `bench trim-tables`. A Workflow adds a hidden state field to its DocType, which stays. Only Administrator can delete a Custom Field Administrator added, such as that one. A new Property Setter for a property that one already sets is refused, as Frappe would silently replace it: the existing one is updated instead.

Before the user confirms, the preview checks the values as the form would: their types, Select options, required fields and links to records that exist. It shows a new record's values, an update as each field's old and new value, and for submit, cancel and delete, what sums the record up and its child rows. A confirmation is refused if someone has changed the record since its preview.

#### Undo

Every change these tools make can be undone, when the user asks in the chat or clicks **Undo** on the approval card. The change's result has a `change_id` (its Confirmation ID in the action log), which `undo_change` takes. The undo is previewed and confirmed like any change, runs as the user, and is logged.

| The change | Undoing it | Also needs |
| --- | --- | --- |
| `create_document` | Deletes the record | Delete permission, and no record linking to it |
| `update_document` | Puts back the old values, and the child rows as they were | Write permission |
| `submit_document` | Cancels the record | Cancel permission, and no submitted record linking to it |
| `cancel_document` | Amends it into a new Draft copy, such as `-1` | Amend and create permission |
| `delete_document` | Restores the Draft from Deleted Documents, under its own name | Create permission, and the name still free |
| `add_comment` | Deletes the comment | Permission to delete comments, which most users don't have |
| `assign_to`, `remove_assignment`, `complete_assignment` | Removes the new assignments, or reopens the to-do | Read permission on the record |
| `add_tag`, `remove_tag` | Removes the tag, or adds it back | Write permission on the record |
| `mark_notifications_read` | Marks them unread | Only the user's own |

Only the user who made a change can undo it, once. Nothing is undone, and the user is told why, if what the change touched has changed since: the record was edited, the assignment or tag changed again, or the comment was edited. Emails and notifications a change sent stay sent. An undo can't itself be undone.

#### Plans

A request that takes two or more changes ("create a project, add three tasks to it, and submit my timesheet") runs as one **plan**, so the user approves it once instead of change by change, and the AI doesn't lose track halfway. Setting a site up from a client's requirements is a setup plan instead (below): for users who have both, the server instructions say which a request takes, and to ask when it isn't clear.

1. The AI proposes every step at once with `start_plan`: for each, a tool that changes data and its arguments, in the order they run. A step that needs an earlier step's result, such as the name of the project step 1 creates, writes `{{step1.name}}` in its place.
2. The preview is the whole plan: each step's own preview, checked as the tool checks it, with the problems of every step listed at once. A step that uses an earlier result is checked as far as it can be without it, such as which fields it sets and their other values, so the plan isn't approved only to stop there, and in full when it runs; its preview shows what it is given. Each step is checked as it will be after the steps before it: a record an earlier step deletes no longer stops deleting or cancelling what it links to, nor, for cancelling, one an earlier step cancels. So a plan can delete or cancel what links to a record, then the record itself, as the guide `delete-or-cancel-records` tells the AI. The approval card lists the steps; other clients get them as text.
3. The user approves the plan once. If they want something changed, the AI proposes a new plan, which replaces the old one.
4. `run_plan` then runs the steps in order, in one call. Creates and updates run on the plan's approval. It stops before a step that submits, cancels, deletes or removes something: called again, it returns that step's own preview, for the user to confirm as they would on its own, and once they do, it runs that step and goes on with the rest. It returns where each step stands, with the record each done step made or changed and its `change_id`.
5. When the user approves the plan in the approval card, the card runs it there, calling `run_plan` itself, so the user doesn't have to say anything in the chat. The card shows how many steps are done, with a bar that fills as they are, and each step as pending, running, done (with a link to its record) or not done, asking the server where the plan stands (`get_plan_progress`) every 2 seconds while steps run. Each step keeps the preview the user approved, folded under its line, and a step that fails opens on it, under why it failed. A step that asks again shows its preview in the same card, among the steps, with its own Confirm. The AI is told what came of the plan. When the user approves in the chat instead, the AI calls `run_plan`, and its card follows the steps the same way, without their previews, which stay in the card that proposed the plan.

Each step runs as a call of its tool would on its own: in a transaction of its own, as the user, logged as that tool's call with the plan's ID, and with its own `change_id` for **Undo**. Only the steps the user approved run, in their order, each once, and only for that user. A step is refused if the record its preview showed has changed since the approval, unless an earlier step of the plan changed it.

A step that fails or is refused stops the plan: the steps done stay done, and the AI tells the user which are done and proposes the rest as a new plan if they still want them. A plan no step of which has run for 30 minutes (**Plan Idle Lifetime** in MCP Settings) expires the same way, and approving a new plan ends the user's earlier one. A plan has at most 20 steps (**Max Steps per Plan**). To undo a whole plan, the AI proposes a plan of `undo_change` steps, last step first: undoing a create or an update runs on its approval, and undoing anything else asks again.

#### Setup plans

With the planner on (**Enable Planner** in MCP Settings, and the MCP Planner role), the AI turns a client's requirements into a **setup plan** of the changes a consultant would make in the site's UI: settings, masters, Custom Fields, Property Setters, scripts, workflows, print formats, notifications. It works on any Frappe site, whichever apps it runs, such as ERPNext, Frappe HR, CRM or the client's own: the AI finds what the site has first, and reads the planner's part on ERPNext only where the site runs it. The AI reads the requirements in the chat; the server never receives the document. A setup plan is saved, reviewed and applied a section at a time, unlike a plan of changes the user asks for now (`start_plan`, above), which runs at once: the server instructions, both tools' descriptions and their guides tell the AI that a client's requirements, a requirement document, an implementation or a setup plan the user asks for always take a setup plan.

1. `save_setup_plan` saves the plan: the requirements, each with the client's words and page, the sections it is applied in, in order, and its steps, each the changes to one DocType's records in one section, such as four Custom Fields of Sales Invoice, or work left to the user (Manual) or a developer (Needs development), which always comes last, in sections after every one with changes. A Manual step's instructions are a step-by-step guide, each action on a numbered line of its own, such as "1. In Select Transaction, choose Sales Invoice.": a call that gives one written otherwise is refused. A change may use the record an earlier change makes, as `{{S-07.name}}`. The preview checks the plan as a whole, each change as its tool checks it, on the site as it is, and lists every problem at once, by change (`S-07.2: ...`). Each change is marked New, Change, or Exists (the record is there already with its values, so it isn't made again). Every field a change names, in `insert_after`, `fetch_from`, a `depends_on`, a Property Setter, or `doc.X` and `frm.set_value("X")` in a script, condition or template, must be one its DocType has, or one an earlier change adds: Frappe would save such a change without a word, and it would fail or do nothing later. A Custom Field's fieldname is the one its form gives it, `custom_` and its label (`Customer PO Date` is `custom_customer_po_date`), which the preview lists under **Fields it adds**; another is refused, in the chat too, as is any other name for the field. Once a field is there, made by the plan or found on the site, the plan uses the fieldname it has: when a section is applied, each Custom Field's fieldname is read back from the field, and if it was made under another name than expected, the plan's later changes about that DocType use it instead, and the result says so. Saving changes nothing on the site, and can be undone, which deletes the new plan. Called again with the plan, it revises it by step, or checks it again against the site. No two plans share a title, so a plan sent again without its ID, rather than revised, is refused.
2. `show_setup_plan` lists what the user needs first: the roles each change needs, by its DocType's permissions, and site settings such as `server_script_enabled` for Server Scripts. Then each section, Done, Ready or Waiting, and each step and change, and where it stands.
3. `apply_setup_section` makes the next section's changes once the user approves them, in order, each as a call of its tool, with its own undo, and logged so. A call stops between changes once it has run for three quarters of the web server's timeout (`http_timeout`, at most 240 seconds); called again, it carries on, on the same approval. A change that fails stops the section; those made stay, and a new approval covers the rest. `skip_setup_section` skips a section instead, which can be undone until a later section has changes applied.
4. `revert_setup_step` undoes a step's applied changes, last first, refused while later records link to them. Custom Fields' columns stay until `bench trim-tables`.

In clients that support MCP Apps, such as Claude, these tools' results open in the **plan view** rather than the approval card. It shows the whole plan: what the user needs first, with **Check again**, then each section in order, its steps, and each change with the requirement it meets (the client's words and page), what it would do on the site, where it stands, its values, and scripts and templates in full. A step done by hand links to the page it is done on, and shows its instructions as a guide: its actions as a numbered list, with labels such as Where and Done when in bold. The next section has **Apply** and **Skip**, and a step with changes applied has **Revert**. Each button shows its tool's preview in the view to approve or decline, carries on a section's run until it is done, and tells the AI what the user did. Other clients get the same as text.

Before a plan is saved, the view shows it in full as a **draft**, above which the consultant saves it or declines it. On a draft or a saved plan, each step has **Drop**, which previews the plan without it (a step with changes applied is reverted instead), and **Change…** and **Ask…**, which send what the consultant writes about the step to the chat as their message, for Claude to revise only that step or answer. Only the view gets the draft: the AI's own result stays a summary.

Above the plan, an overview shows where it stands at a glance: tiles for the requirements covered, the changes applied, the steps by hand and what needs attention (failed steps, and requirements no step meets), each of which filters the plan, and the sections in order, each opening its section. Tabs show the plan **by section**, **by requirement** (each with the client's words, where it stands, and the steps that meet it, which open the step; one no step meets has **Ask to cover…**), or its steps **by hand** and for a developer, and the list can be searched and filtered by kind and state.

### Reports

- `run_report` applies the desk's checks: the report's roles, the user's user permissions, and Link filter values the user may read.
- Filters left out get the same defaults as on the desk.
- For a background ("prepared") report, it returns the user's own stored run with the same filters. If there is none, it starts one and returns a status (`queued`, `preparing`, `failed`, or `busy` when the user already has 3 runs going). `refresh: true` starts a new run, and `run_now: true` runs the report during the call.

### Tools from other apps

An app writes each tool as an `MCPTool` class, marks it with `@register`, and lists the module in its `hooks.py`.

```python
# my_app/hooks.py
rtcamp_mcp_tools = ["my_app.mcp"]
```

```python
# my_app/mcp.py
import frappe
from frappe import _
from frappe.utils import get_url_to_form

from rtcamp_mcp.mcp.preview import make_preview, record_preview
from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class OpenTasks(MCPTool):
    """Open tasks of a project, newest first."""

    name = "my_app_open_tasks"

    def execute(self, project: str, limit: int = 20) -> dict:
        """
        Args:
            project: The project's ID.
            limit: Most tasks to return.
        """
        tasks = frappe.get_list("Task", filters={"project": project, "status": "Open"}, limit=limit)
        return {"tasks": tasks}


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
        return {"task": doc.name, "status": doc.status, "form_url": get_url_to_form("Task", doc.name)}

    def preview(self, task: str) -> dict:
        """What the user confirms first. Checks the permission execute() needs."""
        return make_preview(_("Complete a task"), record_preview("Task", task, "write"), [(_("Status"), "Completed")])
```

- **The class docstring is what the AI reads.** `execute()`'s type hints and its `Args:` give the arguments. Set `input_schema` (a JSON Schema) for what type hints can't express, such as a list of allowed values.
- **Keep it short:** what the tool does and what each argument takes. Every conversation carries every tool's description, while a guide (a Resource skill) is read only when needed, so how and when to use the tool go in a guide.
- **`kind`** says what the tool does to data: `read` (the default), `write`, `irreversible` (can't be undone, such as submitting) or `destructive` (deletes or removes). It sets the annotations clients see.
- **Read tools** need MCP User and run in a read-only transaction.
- **`planner = True`** marks one of the planner's tools: it also needs MCP Planner, on a site where **Enable Planner** is on, and only those users are offered it. Plans can't run it as a step.
- **Every other kind** also needs MCP Write User, and only those users are offered it. It runs only once the user has confirmed its preview. Each call is committed if it succeeds and rolled back if it fails, so a tool never commits.
- **`preview()`** describes the change the user confirms. It takes `execute()`'s arguments, runs read-only, and should check the permission `execute()` will need, as `record_preview` does. Child rows go in `make_table()`. Without one, the user is shown the tool's arguments as they are.
- **Return the ERP link** to what changed, as `form_url` for a record (`frappe.utils.get_url_to_form`).
- **Make it undoable** by calling `remember_undo(...)` (`rtcamp_mcp.mcp.undo`) in `execute()` once the change is made, with what reverting it needs, and implementing `undo_preview()` and `undo()`, which take those arguments. `undo_preview()` should refuse, saying why, if the record has changed since. The result then gets a `change_id`, and the card an Undo button.
- **Apply the user's permissions** with `frappe.get_list`, `doc.check_permission` and `doc.save()`. Don't use `frappe.get_all` or `ignore_permissions`.
- Start tool names with the app's name. A tool can't replace an existing one: one that can't be used is skipped and logged in the Error Log.
- A hook entry can also name one class (`"my_app.mcp.OpenTasks"`), or a plain function, for an app that doesn't import rtcamp_mcp. A function in `rtcamp_mcp_tools` is a read tool, and one in `rtcamp_mcp_write_tools` changes data (annotated as destructive), and its preview shows its arguments as they are. Its docstring and type hints describe it, as for `execute()`.
- Run `migrate` after adding or changing a tool: it has every worker load the tools again.

## Skills

Skills are what the AI is told beyond each tool's own description. Admins add and edit them in Desk, as **MCP Skill** records (MCP Manager or System Manager). A change reaches clients on their next request.

| Type | How the AI gets it |
| --- | --- |
| Server Instructions | In every conversation: clients add them when they connect. All enabled ones together may hold 8 KB. |
| Resource | Listed, and read when the AI needs it, at `erp://rtcamp/skills/<slug>`. |
| Prompt | A template the user picks in their client. Each `{{argument}}` in it is replaced with what they enter. |

- **Roles** limit who gets a skill. Leave them empty for every MCP user.
- The server instructions list every guide (Resource) the user gets, by slug and description, and the AI reads one with the `get_skill` tool when a request calls for it. Clients such as Claude.ai and ChatGPT don't let the AI open MCP resources itself, so the description should say when to use it, e.g. "Use when...".
- A long guide can be split into **parts**: guides whose **Part of** links to the main guide, each with its own description and its own 32 KB. A file names the guide by its slug, in `part_of`. The server instructions list only the main guide. `get_skill` returns it with its parts and their descriptions, and the AI reads a part only when the request needs it. A part is served only with its guide, so disabling the guide disables its parts too. Guides for the planner on other apps or kinds of business, for example, can be added this way in Desk as parts of `frappe-setup-planner`.

This app ships these standard skills (in `rtcamp_mcp/mcp_skills/`):

| Skill | Type | For |
| --- | --- | --- |
| `erp-tools` | Server Instructions | How to use the tools at all |
| `describe-doctype` | Resource | Fieldnames and field types (`list_doctypes`, `describe_doctype`) |
| `list-documents` | Resource | Filters, paging, drafts versus submitted (`list_documents`) |
| `count-and-aggregate` | Resource | Counts, totals and trends (`count_documents`, `aggregate_documents`) |
| `search-records` | Resource | Finding a record's ID (`search_documents`, `global_search`, `get_tree`) |
| `find-test-records` | Resource | Telling test, dummy and sample records from real ones, for finding or cleaning them up |
| `read-a-record` | Resource | A record, its history and its links |
| `run-reports` | Resource | Saved reports, including background ones |
| `comments-assignments-tags` | Resource | Comments, assignments, tags and notifications (MCP Write User only) |
| `create-and-change-records` | Resource | Creating, updating, submitting, cancelling and deleting records (MCP Write User only) |
| `multi-step-changes` | Resource | Requests that take two or more changes, as a plan (MCP Write User only) |
| `delete-or-cancel-records` | Resource | What links to a record before it is deleted or cancelled, and what each linked record needs, as a plan when it takes several changes (MCP Write User only) |
| `setup-plans` | Resource | Making, saving and revising setup plans, on any Frappe site (MCP Planner only, where the planner is on) |
| `setup-plans-applying` | Part of `setup-plans` | Applying, skipping and reverting a plan's sections and steps |
| `frappe-setup-planner` | Resource | Turning a client's requirements into a setup plan for a Frappe site, whichever apps it runs: reading them, finding what the site has, mapping each to settings, masters and customisations, sections and naming (MCP Planner only, where the planner is on) |
| `frappe-setup-fields`, `frappe-setup-scripts`, `frappe-setup-workflows`, `frappe-setup-messages` | Parts of `frappe-setup-planner` | The arguments of each kind of change, with examples: settings, Custom Fields and Property Setters; Client and Server Scripts; workflows; email templates, notifications and print formats |
| `frappe-setup-rollback` | Part of `frappe-setup-planner` | What reverting each kind of change leaves, and the ways on when a section stops part-way |
| `frappe-setup-manual` | Part of `frappe-setup-planner` | What is done by hand, one task a step, and instructions as a step-by-step guide: what to get first, where, each action on a numbered line with each field and value, and how to tell it's done; and a developer's spec |
| `frappe-setup-erpnext` | Part of `frappe-setup-planner` | On a site that runs ERPNext: its settings pages, masters and trees, the accounting and HR records the tools make, and what is done by hand |
| `explain-record` | Prompt | What a record is and where it stands |
- Content is Markdown, up to 32 KB. Each change to what the AI reads raises the skill's version, and the form's history shows who changed what.

### Standard skills

Apps ship skills as `.md` files, in folders they list in their `hooks.py`. `migrate` syncs them to MCP Skill records marked standard, and so does installing or uninstalling an app.

```python
# my_app/hooks.py
rtcamp_mcp_skills = ["my_app/mcp_skills"]  # from the app's folder
```

```markdown
---
title: Timesheet rules
type: resource            # instructions, resource or prompt
description: How to log time at rtCamp.
roles: [Employee]         # optional
part_of: timesheets       # optional, a resource's: the guide it is a part of
arguments:                # a prompt's
  - name: project
    description: The project's name
    required: true
---
Log time daily, against the project's tasks.
```

- The file name is the skill's slug: lowercase letters, digits and hyphens.
- Standard skills stay generic: how to use the tools, for any DocType. Rules for particular DocTypes or business processes are added in Desk, or shipped by the app they belong to. The one exception is `frappe-setup-erpnext`, the planner's part on ERPNext; the planner's other guides use ERPNext's DocTypes in their examples.
- Admins may disable a standard skill or change its roles, and migrate keeps that. Editing anything else marks it **Customised**, and migrate stops updating it until someone clicks **Reset to Standard** on its form.
- A standard skill can't be deleted; disable it instead. When an app stops shipping one, migrate deletes it, unless it was customised: then it stays, as the admin's own.

## Security

- Read tools run in a read-only database transaction, so any write fails.
- Tools that change data need the MCP Write User role, then pass Frappe's permission checks. Each call is its own transaction, rolled back if it fails.
- Tools that change data first return a preview and change nothing. They run only when called again with the confirmation token, which works once, for the same user, tool and arguments, and only if the record hasn't changed since the preview.
- Only the user who made a change can undo it, and only while what it touched is unchanged. The undo is previewed, confirmed and permission-checked like any change.
- The AI never writes the Read-only DocTypes in MCP Settings, nor settings pages (see [Changing data](#changing-data)), and writes the Planner-only DocTypes, such as Client Script, only for users who may use the planner. Otherwise the user's own permissions decide what it may change.
- The approval card loads nothing from outside and connects to nothing: it reaches the server only through the client. It shows every value as text, never as HTML.
- A query that runs longer than the time limit (120 seconds by default) is stopped.
- Arguments are checked against each tool's schema. Fields and filters must be fieldnames the user can read; SQL is refused.
- No tool returns the Hidden DocTypes and Fields in MCP Settings, even to users who can read them. New sites start with OAuth tokens, authorization codes and clients, and password reset keys.
- Every endpoint the app adds needs a role, except OAuth client registration, which is rate-limited.
- Every tool call is recorded in the MCP Action Log, refused and failed calls included, apart from the approval card's successful checks of a plan's progress (see [Action log](#action-log)).
- Skills are text. A prompt's arguments are filled in by plain text replacement: no template code runs.

## Configuration

System Managers set the limits, and what the AI may change or read, in **MCP Settings** (`/app/mcp-settings`). Changes apply from the next call. `migrate` gives a setting added since the site installed the app its default. Nothing about which DocTypes or fields are kept from the AI is fixed in code: installing the app fills in the lists below (and for a list added since, the next `migrate` does, once), and admins may change or clear them.

| Setting | Default | Controls |
| --- | --- | --- |
| Query Time Limit (Seconds) | 120 | Longest a single query may run |
| Default Rows | 50 | Rows returned when no `limit` is given |
| Max Rows | 500 | Most rows any listing returns |
| Max Report Rows | 1000 | Most report rows per call |
| Client Registrations per IP per Hour | 20 | OAuth client registrations allowed from one IP |
| Confirmation Lifetime (Seconds) | 300 | How long the user has to confirm a change the AI has previewed |
| Max Steps per Plan | 20 | Most changes the AI may plan for the user to approve at once (see [Plans](#plans)) |
| Plan Idle Lifetime (Minutes) | 30 | When no step of an approved plan has run for this long, the plan expires |
| Keep Fields the Form Fills In from the AI | Off | When on, the AI's values for read-only, hidden and fetched fields are always left out, even where it names them in `set_form_filled` |
| Read-only DocTypes | Salary Slip, Payroll Entry, Journal Entry | DocTypes the AI may read but never create, change, submit, cancel or delete |
| Planner-only DocTypes | Client Script, Server Script | DocTypes the AI may write only for users who may use the planner; read-only for anyone else |
| Hidden DocTypes | OAuth Bearer Token, OAuth Authorization Code, OAuth Client | DocTypes no tool reads, lists or searches, even for users who may read them |
| Hidden Fields | User: reset_password_key | Fields no tool returns, filters or sorts on, even for users who may read them |
| Enable Planner | Off | Serves the planner's tools to users with the MCP Planner role. Turn it on only on demo and staging sites |
| Max Changes per Section | 200 | Most changes one section of a setup plan may apply on one approval |

The `rtcamp_mcp` block in `site_config.json` is no longer read.

## Action log

Every tool call is recorded in the **MCP Action Log** (`/app/mcp-action-log`), which only System Managers can read. The one exception is `get_plan_progress`, which the approval card calls every few seconds while a plan runs: its calls are logged only when they are refused or fail. Each row has the user, the client (the OAuth app's name, or API key or session), the tool and its kind, the record it was about, and the result: Success; Preview, when a tool that changes data returned a preview to confirm; Denied with the gate that refused the call (MCP access, Write access, Planner, Confirmation or Frappe permission); or Error with its message. It also has the duration, the response size, and the arguments. A preview and the call that confirmed it share a Confirmation ID; the token itself is never logged. A change that can be undone keeps what undoing it needs (**Undo**), and once undone, the undo's Confirmation ID (**Undone By**). A step of a plan is logged as a call of the tool it ran, with the plan's ID (**Plan**) and the step's number; so are the plan's approval, as `start_plan`, and each call that ran it, as `run_plan`. Arguments named like passwords, secrets, tokens or keys are masked, as are values given for a Password field whatever its name, and long text is cut.

Rows are written even when a call fails or is refused. **Log Settings** deletes rows after 90 days; change the days there.

## Development

```bash
bench --site <site> run-tests --app rtcamp_mcp
```

- Lint with ruff, using the settings in `pyproject.toml`.

```
rtcamp_mcp
├── hooks.py           # install and migrate hooks, the /mcp route, auth and OAuth overrides
├── mcp
│   ├── __init__.py    # the endpoint
│   ├── endpoint.py    # the /mcp route
│   ├── auth.py        # API key headers
│   ├── oauth.py       # OAuth client registration
│   ├── server.py      # the MCP protocol: JSON-RPC, tools, prompts, resources
│   ├── tool.py        # the MCPTool base class and @register
│   ├── registry.py    # which tools and skills a site serves, and to whom
│   ├── skills.py      # skills: standard files, their sync, and serving them
│   ├── instructions.py # the server instructions, from the skills
│   ├── schema.py      # tool descriptions and input schemas from docstrings and type hints
│   ├── access.py      # role checks, read-only and write transactions
│   ├── confirm.py     # confirmation tokens for the tools that change data
│   ├── undo.py        # undoing changes: what tools record, and finding the change to undo
│   ├── plans.py       # plans: two or more changes approved at once, and running their steps
│   ├── preview.py     # the previews the user confirms
│   ├── changes.py     # which DocTypes and fields the record tools may write, and checking values
│   ├── field_references.py # the fields a setup plan's changes name, checked against their DocTypes
│   ├── card.py        # the approval card, an MCP Apps view (its HTML is in ui/)
│   ├── plan_view.py   # the plan view, the planner's MCP Apps view (its HTML is in ui/)
│   ├── log.py         # the MCP Action Log
│   ├── query.py       # validation of untrusted fields, filters and ordering
│   ├── reports.py     # report runs
│   ├── ...            # other helpers
│   └── tools          # the tools, one module per topic
│       ├── user.py          # the current user and their defaults
│       ├── documents.py     # DocTypes and records: reading, creating, updating, submitting, cancelling, deleting
│       ├── context.py       # linked records, history, search, trees
│       ├── analytics.py     # aggregation
│       ├── reports.py       # saved reports
│       ├── collaboration.py # comments, assignments, tags, notifications
│       ├── confirmation.py  # the approval card's Decline
│       ├── undo.py          # undo_change
│       ├── plans.py         # start_plan, run_plan, and get_plan_progress for the card
│       └── setup.py         # the planner's: setup plans
├── mcp_skills         # this app's standard skills
├── public/client      # the launcher
├── rtcamp_mcp         # the MCP Settings, MCP Skill, MCP Action Log and setup plan DocTypes
└── tests
```
