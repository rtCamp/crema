# rtCamp MCP

A [Model Context Protocol](https://modelcontextprotocol.io) server for the rtCamp ERP. It lets MCP clients such as Claude, VS Code and Cursor read ERP data (records, reports, timesheets, capacity) as the user who connects, with that user's permissions. Its own tools are all read-only: to create or change a record, it gives the user a link that opens the form already filled in, for them to review and save (see [Prefilled forms](#prefilled-forms)). Other apps can add tools of their own, including tools that change data, which only users with the MCP Write User role get (see [Tools from other apps](#tools-from-other-apps)).

Built on [frappe-mcp](https://github.com/frappe/mcp). Scaffolded from [rtCamp/frappe-skeleton](https://github.com/rtCamp/frappe-skeleton).

**Endpoint:** `https://<site>/mcp` (Streamable HTTP, POST). The longer `https://<site>/api/method/rtcamp_mcp.mcp.handle_mcp` also works.

## Required apps

ERPNext, HRMS and Next PMS are listed in `required_apps` (`hooks.py`), so they must be on the bench, and installing rtcamp_mcp installs them on the site first if they are missing. rtcamp and Frappe Search are optional.

| App | Needed for |
| --- | --- |
| **[Frappe](https://github.com/frappe/frappe)** | Everything |
| **[ERPNext](https://github.com/frappe/erpnext)** | Required: `timesheet_summary`, `project_health` |
| **[HRMS](https://github.com/frappe/hrms)** | Required: `leave_balance` |
| **[Next PMS](https://github.com/rtCamp/next-pms)** | Required: `capacity`, and the budget and profit tracking in `project_health` |
| **[rtcamp](https://github.com/rtCamp/erp-rtcamp)** | Optional: `leave_balance` applies rtCamp's leave rules when it is installed |
| **[Frappe Search](https://github.com/rtCamp/frappe_search)** | Optional: `global_search` uses it when installed, and Frappe's own search otherwise |

## Installation

```bash
cd frappe-bench
bench get-app <repository-url>
bench --site <site> install-app rtcamp_mcp
```

## Giving someone access

1. **Assign the MCP User role.** It is created on install and migrate, and grants no data access by itself. Without it every request gets HTTP 403, even for System Managers. Administrator is the one exception and needs no role.
2. **To let the AI create or change data for them, also assign the MCP Write User role.** It covers both ways the server does that: [prefilled forms](#prefilled-forms), which the user reviews and saves, and the [tools other apps add](#tools-from-other-apps) that change data, which save when called. It needs MCP User too: MCP User alone only reads, and MCP Write User alone grants nothing. Without both, `prefill_form` tells them only that they are not allowed, and they don't get the tools that change data. Their own permissions still decide what they may create or change. It is created with MCP User, and grants nothing outside the MCP server. On sites that had its earlier name, MCP Prefill User, `migrate` renames it, and its users keep it.
3. **Choose how they sign in.** With [OAuth](#oauth) there is nothing to hand out: the client opens the ERP's login page. For an API key, generate one from **My Settings → API Access → Generate Keys**, or a System Manager does it from the User record. The key acts as that user, so treat it like a password.

What the user then sees is decided by their normal Frappe permissions: role permissions, user permissions, "only if creator", shared documents, permission query conditions and field permission levels. A user with only *select* permission on a DocType gets only its search fields.

## Connecting a client

A client can sign in with OAuth or use an API key. Both work at the same time, and either way the client acts as that user, with their permissions.

| Client | Options |
| --- | --- |
| Claude Code, VS Code, Cursor | [OAuth](#oauth), or an API key [over HTTP](#api-key-over-http) or [with the launcher](#api-key-with-the-launcher) |
| Claude Desktop, claude.ai | [OAuth](#oauth) as a custom connector (the site must be reachable from the internet), or an API key [with the launcher](#api-key-with-the-launcher) |
| Other clients that can only start a local command | An API key [with the launcher](#api-key-with-the-launcher) |

### OAuth

The client is given only the URL. It gets HTTP 401, reads the site's sign-in details, registers itself, and opens the ERP's login page in the browser. Once the user logs in and allows access, the client receives a token, which it renews on its own.

**Once per site**, in **OAuth Settings**, tick:

- **Show Auth Server Metadata** and **Show Protected Resource Metadata**, which publish the `/.well-known/` pages and the header on the 401 reply that tells clients where to sign in
- **Enable Dynamic Client Registration**, so clients register themselves

**Skip Authorization** skips the Allow screen for a client the user has already allowed (one holding an active token); a newly registered client always shows it. **Resource Name** is the name users see.

**Then connect:**

- **Claude Code:** add the server, then run `/mcp`, pick `rtcamp-erp` and choose **Authenticate**:

  ```bash
  claude mcp add --transport http rtcamp-erp https://<site>/mcp
  ```

- **Claude Desktop and claude.ai:** Settings → Connectors → **Add custom connector**, paste the endpoint URL, then **Connect**. On Team and Enterprise plans an owner adds it for the organisation.
- **Config files** (VS Code, Cursor): `{"type": "http", "url": "https://<site>/mcp"}`, with no headers.

Things to know:

- Custom connectors in Claude Desktop and claude.ai connect from Anthropic's servers, so the site must be reachable from the internet over HTTPS. Claude Code signs in from the user's machine.
- Claude Code receives the sign-in on the user's own machine, at `http://localhost:<port>/callback`. Frappe's registration refuses that address on sites not in developer mode, so rtcamp_mcp takes over the registration endpoint for this case (`rtcamp_mcp/oauth.py`). A registration whose callbacks are all https or loopback, one of them `http://localhost`, is accepted, with Frappe's other checks still applied. It works the same with or without developer mode, and every other registration goes to Frappe unchanged.
- Open `https://<site>/.well-known/oauth-protected-resource` and check that it shows `https://` addresses. Frappe builds them from the incoming request, so a proxy that forwards plain http produces http addresses.
- Like an API key, a Frappe OAuth token works on the whole Frappe API as that user. The MCP endpoint's guarantees, such as its read-only tools, cover only that endpoint.
- To cut a client off, set its **OAuth Bearer Token** to Revoked, or delete its **OAuth Client**.

### API key over HTTP

The client calls the endpoint directly and sends the key and secret as two headers, `X-API-Key` and `X-API-Secret`:

```json
{
  "mcpServers": {
    "rtcamp-erp": {
      "type": "http",
      "url": "https://<site>/mcp",
      "headers": {
        "X-API-Key": "<api_key>",
        "X-API-Secret": "<api_secret>"
      }
    }
  }
}
```

In Claude Code, add it from the terminal:

```bash
claude mcp add --transport http rtcamp-erp https://<site>/mcp \
  --header "X-API-Key: <api_key>" --header "X-API-Secret: <api_secret>"
```

The endpoint also accepts Frappe's standard `Authorization: token <api_key>:<api_secret>` header, an OAuth bearer token issued by the site, or a desk session cookie.

### API key with the launcher

Claude Desktop's config file only takes servers it starts as a local command, not a URL. For such clients the ERP serves a small launcher at `https://<site>/assets/rtcamp_mcp/client/rtcamp_erp_mcp.py`. The client starts it, and it passes each MCP message to the endpoint with the user's key and the ERP's reply back. It needs only [uv](https://docs.astral.sh/uv/), or Python 3.9 or later.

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

| Setting | Required | Meaning |
| --- | --- | --- |
| `RTCAMP_ERP_URL` | Yes | The site's address; the launcher adds `/mcp` |
| `RTCAMP_ERP_API_KEY` | Yes | The user's API key |
| `RTCAMP_ERP_API_SECRET` | Yes | The user's API secret |
| `RTCAMP_ERP_TIMEOUT` | No | Seconds to wait for a reply (default 130) |

- On macOS, desktop apps don't use your shell's `PATH`. If the client can't find `uv`, put its full path (from `which uv`) in `command`.
- `uv run <url>` fetches the launcher from the ERP each time the client starts it. To use a reviewed copy instead, download the file and set `"command": "python3", "args": ["/path/to/rtcamp_erp_mcp.py"]`.

In Claude Code:

```bash
claude mcp add --transport stdio \
  --env RTCAMP_ERP_URL=https://<site> --env RTCAMP_ERP_API_KEY=<api_key> --env RTCAMP_ERP_API_SECRET=<api_secret> \
  rtcamp-erp -- uv run https://<site>/assets/rtcamp_mcp/client/rtcamp_erp_mcp.py
```

### Where the config goes

| Client | File |
| --- | --- |
| Claude Desktop | Settings → Developer → Edit Config (`claude_desktop_config.json`), then restart the app |
| Claude Code | `.mcp.json` in the project, or `claude mcp add` as above |
| Cursor | `~/.cursor/mcp.json` |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` |
| VS Code | `.vscode/mcp.json`, with `"servers"` in place of `"mcpServers"` |

In a `.mcp.json` shared with a team, write `"${RTCAMP_ERP_API_KEY}"` and `"${RTCAMP_ERP_API_SECRET}"` in place of the values. Claude Code then takes each person's key from their own environment, not from the file.

### Checking a connection

Run [MCP Inspector](https://github.com/modelcontextprotocol/inspector) against the same config file the client uses:

```bash
npx @modelcontextprotocol/inspector --cli --config claude_desktop_config.json --server rtcamp-erp --method tools/list
```

Or call the endpoint with curl:

```bash
curl -X POST https://<site>/mcp \
  -H "X-API-Key: <api_key>" -H "X-API-Secret: <api_secret>" -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_current_user", "arguments": {}}}'
```

| Response | Cause |
| --- | --- |
| HTTP 401, "Login is required" | No credentials were recognised: none were sent, the header names are misspelled, or the header login is not active on the site yet (run `migrate` after deploying). OAuth clients start sign-in here |
| HTTP 401, other | Wrong API key or secret, one of the two headers missing, an invalid or expired OAuth token, or a disabled user's API key |
| HTTP 403, "The 'MCP User' role is required" or "is disabled" | The user lacks the MCP User role, or is disabled |
| HTTP 403, "Access not allowed for this URL" | The site sets Helpdesk's `block_endpoints`, whose check runs before the key headers are read and before logged-out requests reach the endpoint (so OAuth clients cannot start sign-in). Add `rtcamp_mcp.mcp.handle_mcp` to `allowed_custom_endpoints` |
| HTTP 404 (a web page), or 417 "Failed to get method" | The URL is wrong, rtcamp_mcp is not installed on that site, or the site has not been migrated since the app was updated (`/mcp` comes from a hook, and hooks are cached) |

Through the launcher, the same problems come back as MCP errors that say what to fix, and are also written to the client's MCP log.

## Tools

**Records**

| Tool | What it returns |
| --- | --- |
| `get_current_user` | The authenticated user and their roles |
| `list_doctypes` | DocTypes the user can read, filterable by name and module |
| `describe_doctype` | Fields of a DocType that the user can read, including child tables; whether the user may prepare a new one with `prefill_form` (`can_create`) and, if so, the required fields only they can fill in (`ask_user_for`); and which fields the form fills in itself (fetched, read-only or hidden) |
| `list_documents` | Records the user may see, with `fields`, `filters`, `order_by`, `limit` (≤500 by default), `offset` |
| `count_documents` | Number of records the user may see for the given filters |
| `search_documents` | Records of one DocType whose name, title or search fields contain some text |
| `get_document` | One record with its child tables (`data`), after a document-level permission check, its link in the ERP (`form_url`), kept apart from the record's fields so a field of the same name can't replace it, and whether the user may prepare changes to it with `prefill_form` (`can_change`) |

**Reports**

| Tool | What it returns |
| --- | --- |
| `list_reports` | Saved reports (Script, Query and Custom) the user may run, filterable by name, module and DocType |
| `describe_report` | A report's filters (name, type, options, required, default, and today's value of a computed default) |
| `run_report` | Report rows (up to 1000 per call, optionally fewer columns), total row, summary cards, chart data, and the filters used. For a background report with no stored run yet, it starts one and tells the client to wait |
| `list_report_runs` | The user's own stored runs of a background report, with the filters each ran with |

**Analytics**

| Tool | What it returns |
| --- | --- |
| `aggregate_documents` | Count, sum, avg, min or max of a DocType, grouped by up to 3 fields and/or by year, quarter or month |
| `get_user_defaults` | Today, the user's company, currency, fiscal year and employee ID |

**Record context**

| Tool | What it returns |
| --- | --- |
| `get_linked_documents` | Records connected to a document, as in its Connections section |
| `get_document_history` | Field changes, comments, assignments and emails on a document |
| `global_search` | Records of any type matching some text, like the search bar (via `frappe_search` when installed) |
| `get_tree` | A hierarchy such as Department, Account or Cost Center, up to 3 levels deep |

**Creating records**

| Tool | What it returns |
| --- | --- |
| `prefill_form` | A link that opens a new form already filled in with the given values, or with `name`, an existing record's form with the given changes made, after checking them as the form would. Nothing is saved: the user reviews the form and saves it. See [Prefilled forms](#prefilled-forms) |
| `prefill_status` | Whether the user has saved the form a `prefill_form` link opened, and as which record: its name, link and state (Saved, or Draft, Submitted or Cancelled) |

**rtCamp shortcuts**

| Tool | What it returns |
| --- | --- |
| `leave_balance` | Leave allocated, taken, pending and remaining per leave type, from HRMS (with rtCamp's leave rules) |
| `timesheet_summary` | Logged and billable hours for a period, grouped by project, employee, task, date or month. For day-level detail, the Next PMS reports *Timesheet Overview* and *Employee Billable Hour* run through `run_report` |
| `capacity` | Per employee or business unit: capacity, booked, logged, billable and spare hours, utilisation %. Uses Next PMS's resource-management rules and access check, so it matches its Resource Management views |
| `project_health` | A project's status, schedule, tasks by status, overdue tasks and hours, plus Next PMS project tracking (budget and invoice burn, profit, contracts) for its roles, with warning signals |

The rtcamp app changes some HRMS functions, such as how leave days are counted, when its hooks module is imported. Outside developer mode a worker that has only served API calls may not have imported it yet, so the endpoint imports every installed app's hooks module before running a tool, as a desk page load does.

**Prompt templates** (listed by MCP clients as ready-made prompts; in Claude Code, as slash commands): `monthly_billability_review`, `capacity_by_business_unit`, `project_health_check`, `my_week`.

**Server instructions**, sent when a client connects, tell the AI how to use the tools (`INSTRUCTIONS` in `rtcamp_mcp/mcp/__init__.py`). Clients such as Claude add them to the model's context. When other apps add tools that change data, the instructions sent to users who get them end by naming those tools. Before calling one, the AI looks up what it can (record IDs, the user's defaults), asks the user in one message for any other required argument they haven't given, never makes one up, then says what the tool will change and waits for the user to agree. If the tool returns `ask_user_for`, it asks for those and calls it again. For reading: call `get_user_defaults` for "me" and "today", find DocTypes, fields and IDs instead of guessing them, prefer saved reports, quote the numbers tools return and their notes, link to records with the `form_url` that `get_document` returns next to the record's data, and when the user may not see something, say only that. For a request that takes several records: go through them one at a time, each before the records that link to it, asking only what the record at hand needs, preparing it, and going on to the next once it's saved, with no plan or questions about later records up front. For creating, unless a tool that changes data does exactly what was asked: check that the records the user names exist (and create a missing one first if they asked), ask the user, in one short message, for the required fields they haven't given (`ask_user_for`, plus the required fields of rows it will add) and offer the choices, or don't ask when nothing is missing, never make up a value, then use `prefill_form`, never say a record was created or saved, ask the user to say when they've saved it and then check with `prefill_status`, and when the user is not allowed, say only that. For changing an existing record: read it with `get_document`, stop if its `can_change` is false, ask about anything unclear, then use `prefill_form` with the record's name and only the values to change. For submitting, cancelling or deleting that no tool does: send the user to the record's form. Rules that must always hold are also in the tool descriptions, which every client shows the model.

### Reports

Reports run through the same code as the desk report view. A user sees a report only if they have one of its roles and "report" permission on its DocType, and rows are filtered by their user permissions. A Link filter must name a record the user may read or select, as the desk checks, including when a background run is started (which doesn't go through the desk's report code).

- **Filters are sent the way the desk sends them.** Left-out filters get their defaults, including computed ones such as "a month ago" or the user's company. Only filters with a value are sent; an empty multi-select is sent as `[]`. Required filters without a default must be passed. Unknown filter names are refused when the report's filters are all known. The result echoes the filters used.
- **Background ("prepared") reports** are the ones the ERP generates in the background because they take long. `run_report` checks for one automatically:
  - **A stored run with the same filters exists:** it returns that, with `stored_run` and `prepared_at`, so the client can say how old it is. Only the user's own runs are used.
  - **None exists:** it starts one and returns no rows, just a status and a message telling the client to have the user wait, then ask again with the same filters:

    | Status | Meaning |
    | --- | --- |
    | `queued` | A run has just been started |
    | `preparing` | A run with these filters is already on its way |
    | `failed` | The last run with these filters failed; its error is included. `refresh: true` tries again |
    | `busy` | The user already has 3 runs on their way (`MAX_QUEUED_REPORT_RUNS`) |

  - **How a run is started:** the MCP request queues a small job on the short queue, running as the same user. That job does what the desk's **Generate New Report** button does: it creates a Prepared Report, which Frappe runs on the long queue with that user's permissions, for up to 25 minutes. The MCP request itself writes nothing to the database. A fixed job ID, plus a check for runs already on their way, means asking twice doesn't start two runs.
  - `refresh: true` starts a new run even when a stored one exists. `run_now: true` runs the report directly during the call instead, which suits only reports that finish in under about two minutes. `list_report_runs` shows the user's own runs, and `stored_run` reads one of them exactly. Runs started by other people are never listed or read: their output reflects that person's permissions (an HR user's run covers every employee), and Frappe itself would show them to anyone with the Prepared Report User role.
- **Report Builder reports** are saved list views; use `list_documents` on their DocType instead.
- **Filter values** containing quotes, backslashes, semicolons or SQL comments are refused, in case a report builds SQL from them by hand.

### Record context

Connections, trees and search results only include records the user can read. The desk's own Connections counts and tree view skip that check.

### Prefilled forms

`prefill_form` lets the AI prepare a new record without creating it, or changes to an existing record without making them. The user asks for something, such as a day of leave, and the AI calls the tool with the DocType and the values (and, to change a record, its name). The user gets a link that opens the new form with the values filled in, or the record's form with the changes made. Nothing is saved until they click Save, with their own permissions and the form's own validation.

It works for any DocType, from its metadata and the user's permissions, with no code for particular DocTypes.

- **Values are checked as the form would check them.** Each value that can't be used is reported with the reason, all at once, so the AI can fix them in one go:
  - a field that doesn't exist, is fetched from another field, read-only, hidden, or at a permission level the user can't edit;
  - a field type that can hold code or files (Code, HTML Editor, JSON, Password, Attach, Signature and so on). The user fills those in;
  - a value that isn't a valid number, date (`YYYY-MM-DD`), time, option or checkbox, or is too long;
  - a link to a DocType the user has no Select permission on, refused before anything is looked up, as the form's link check does (links to DocType itself are allowed, as on the form);
  - a linked record that doesn't exist, or that the user's user permissions don't allow, by the rule Frappe applies on save. Both get the same answer, so the tool never reveals whether a record exists. A link can name the record by its ID, or by its exact title (an employee's full name). A title shared by several records is refused, with their IDs.

  Child-table rows are checked the same way, under the parent's permissions.
- **Only users with both the MCP User and MCP Write User roles may prefill forms** (Administrator needs neither). Without them, the tool says only "You are not allowed to create or change records through the AI assistant.", whatever the DocType. Both roles are checked again when the link is opened.
- **A user who may not create the DocType** gets only "You are not allowed to create X."
- **The AI asks before it prefills.** `describe_doctype` lists, as `ask_user_for`, the required fields of a new record that only the user can fill in: those without a default for them (so not a default company, date or status, or an employee set as their user default), that the form doesn't fetch or fill in itself (read-only or hidden), and that they may edit, with the choices (a Select's options, or the DocType a Link points to). A required table lists the fields its rows need. The server instructions tell the AI to ask for the ones the user hasn't given, in one message, and not to make up values. When a request takes several records, it asks about each when it gets to it, after the one before is saved. `prefill_form` enforces it: while such a field (or one in a row given) is empty, it returns them as `ask_user_for` and no link, unless the AI passes `fill_rest_on_form` because the user said they'll fill them in on the form. Fields required only under a condition aren't asked for: the server can't evaluate the form's conditions, and the form asks for them on save. A required field it can't fill, such as an attachment, is listed as `on_form_only`.
- **Changing a record works the same way.** The AI reads it with `get_document`, whose `can_change` says whether the user may change it (write permission on the record, both roles, and not cancelled), and passes its `name` and only the values to change:
  - `null` (or `""`) empties a field, unless it is required.
  - A child table takes a list of row changes: `{"name": <row ID>, ...fields}` changes that row, `{"name": <row ID>, "remove": true}` removes it, and a row without a `name` is added. Rows not listed stay as they are. Row IDs are the `name` of each row `get_document` returns.
  - Besides the checks above, a change is refused when the form wouldn't take it: a field that can't change once saved (set only once) or, on a submitted record, a field that can't change after submitting (rows can then be added or removed only in a table that allows it). A cancelled record takes no changes.
  - A record the user can't read gets the same answer as one that doesn't exist; one they can read but not change gets only "You are not allowed to change X Y."
  - Values the record already has are left out and returned as `unchanged`. If nothing is left to change, there is no link.
  - A Single DocType (a settings page) is changed the same way, without a `name`.
  - The page opens the record as it is saved now, makes the changes the same way as on a new form, and removes rows as the grid's delete button does, so the form's scripts for them run. Its banner says "Changed by your AI assistant", lists the rows it removed, and warns when the record was saved again after the changes were prepared.
- **Some forms are never prefilled:** child tables on their own, the credential DocTypes in [Always hidden](#always-hidden), and DocTypes that run code or call other systems once saved: Server Script, Client Script, System Console, Scheduled Job Type and Webhook (`PREFILL_BLOCKED_DOCTYPES`).
- **The draft is kept in the cache, not the database**, so the tool call stays read-only. It expires after 24 hours (`PREFILL_DRAFT_HOURS`), and only the user it was made for can open it.
- **The link opens the desk page `/app/mcp-prefill/<token>`**, which only users with the MCP Write User role can load. The page checks that the user still has both roles and may still create the DocType (or change the record), then opens a new form, as the desk's own new-form route does (a required table starts with an empty row, which takes the first row given), and sets the values one by one, in form order. It waits for each value's fetches and scripts to finish before the next, as if the user typed them: a Link fills in the fields fetched from it, and a child row's item fills in its rate. A banner then says the form was filled in, and lists any value the form's own scripts changed or refused. Each field the assistant gave a value for is highlighted, as are the table cells of the rows it filled: blue when filled in as asked, yellow when the form's scripts changed the value, red when it couldn't be filled in. The banner has a key to the colours. The highlights go once the form shows another record, including this one after it is saved. Going back from the form doesn't reopen it.
- **The tool's result tells the AI** the values it used, the linked records it found by title, and the required fields left for the user to fill in on the form (`required_still_empty`).
- **Saving is reported back.** When the user saves the form, the page notes which record the link became (`record_prefill_saved`), so `prefill_status` can tell the AI, and it can follow up ("saved as HR-LAP-0012; submit it when you're ready") instead of guessing. The server notes it only for a record of the draft's DocType that the user created after the draft was made, or for changes, the draft's record last saved by the user after it, and only if they can read it. It ignores anything else without an error. It's kept for 24 hours. A form saved after its page was reloaded isn't tracked.
- **Not covered:** submitting, cancelling or deleting a record (the AI tells the user to do it on the record's form), steps that need a button (such as "Get Items From"), attachments, and screens that aren't desk forms (such as Next PMS's own timesheet screen).

The page is a standard Page, created by `migrate`. A site that sets Helpdesk's `block_endpoints` must also add `rtcamp_mcp.mcp.prefill.get_prefill_draft` and `rtcamp_mcp.mcp.prefill.record_prefill_saved` to `allowed_custom_endpoints`.

### Tools from other apps

Another app can add its own tools without changing this one. It lists functions, by dotted path, in its `hooks.py`: tools that only read in `rtcamp_mcp_tools`, and tools that change data in `rtcamp_mcp_write_tools`.

```python
rtcamp_mcp_tools = ["my_app.mcp.open_tasks"]
rtcamp_mcp_write_tools = ["my_app.mcp.complete_task"]
```

```python
# my_app/mcp.py
import frappe


def open_tasks(project: str, limit: int = 20) -> dict:
    """Open tasks of a project that the user may see, newest first.

    Args:
        project: The project's ID.
        limit: Most tasks to return.
    """
    tasks = frappe.get_list(
        "Task",
        filters={"project": project, "status": "Open"},
        fields=["name", "subject", "exp_end_date"],
        order_by="creation desc",
        limit=limit,
    )
    return {"tasks": tasks}


def complete_task(task: str) -> dict:
    """Mark a task as completed.

    Args:
        task: The task's ID.
    """
    doc = frappe.get_doc("Task", task)
    doc.status = "Completed"
    doc.save()  # checks the user's write permission
    return {"task": doc.name, "status": doc.status}
```

- **Each function becomes a tool named after it.** Its docstring is the description the AI reads (an `Args:` section describes the arguments), and its type hints give the arguments' types. Calls are checked against them, and any other argument is refused. The title clients show comes from the name (`open_tasks` is "Open Tasks").
- **A read tool runs like this app's own tools:** only for users with the MCP User role, in a read-only transaction (any write fails, even with `ignore_permissions`), under the query time limit, and logged in the call log.
- **A write tool is only for users who may write**, with both the MCP User and MCP Write User roles (see [Giving someone access](#giving-someone-access)). Others don't get it at all, and a call that reaches it anyway is told only "You are not allowed to create or change records through the AI assistant."
  - **The AI and the client ask first.** Its docstring is used as the app wrote it. The server instructions name it as a tool that changes data and tell the AI, as for prefilled forms, to ask the user in one message for every required argument it can't look up, never to make one up, and then to say what the tool will change and wait for the user to agree. The tool is also annotated as changing data (`readOnlyHint: false`, `destructiveHint: true`), so clients such as Claude ask the user too.
  - **It can ask for more.** Arguments without a default are required, and a call missing one is refused before the tool runs. When the tool finds, once called, that it needs more from the user, such as a field required only in some cases or a choice between several matching records, it returns `{"ask_user_for": [...]}` without saving anything, in the shape `prefill_form` uses: entries with `fieldname`, `label` and `fieldtype`, and `options` when there are choices. The AI asks the user for those and calls it again.
  - **Each call is its own transaction:** committed when the function returns, rolled back if it raises, so a failed call leaves nothing behind. Don't commit inside the function, which would keep a failed call's earlier writes.
  - Arguments, the time limit and the call log (with `"writes": true`) work as for read tools.
- **Results are converted to JSON.** Return a dict, which clients also receive as structured data.
- **The function must apply the user's permissions itself**, as Frappe's API does: use `frappe.get_list`, `frappe.has_permission` and `doc.check_permission` to read, and `doc.insert()`, `doc.save()` and `doc.submit()` without `ignore_permissions` to write, not `frappe.get_all`, `frappe.db` or `ignore_permissions`. Then the AI can never do more than the user could in the desk. The roles only let the user reach the tools.
- **It can't replace a tool that's already there**, this app's or another app's, and it must be a function with a docstring. A path that breaks either rule, or can't be imported, is left out and recorded in the Error Log ("MCP tool <path> was not added"). The other tools keep working.
- **Hooks belong to a site**, so a site lists only the tools of the apps installed on it, even when one bench serves several sites, and a user lists only the tools they may call.
- The app doesn't need to import or require rtcamp_mcp: on a site without it, the hook is ignored. Don't register tools on `rtcamp_mcp.mcp.mcp` directly, which skips all of the above. After deploying a new or changed tool, run `migrate`, which clears the cached hooks, and restart, as for any code change.

## How read-only is enforced

- This app's tools only read, and every one is annotated `readOnlyHint: true` except `run_report`. That one can start a background run of a prepared report (see [Reports](#reports)), although its own database access is read-only like every other tool's. `prefill_form` writes nothing to the database either: it keeps its draft in the cache, and the user saves the form themselves.
- **Tools that change data come only from other apps**, listed in `rtcamp_mcp_write_tools`, and only users with the MCP Write User role get them (see [Tools from other apps](#tools-from-other-apps)). Everything below applies to them too, except the read-only transaction: each of their calls is committed if it succeeds and rolled back if it fails. Read tools that other apps add are read-only like this app's.
- Each read tool call runs in a database `START TRANSACTION READ ONLY` transaction, the same way Frappe serves requests in maintenance mode. The database rejects any write, even from hooks or controllers the tool triggers, and a commit inside the tool only starts another read-only transaction.
- Any single query that runs longer than 120 seconds (`max_statement_seconds`) is stopped, so a heavy report cannot hold the database indefinitely. The web server's own request timeout (120 seconds on a default bench) can end the request sooner.
- Tool arguments are checked against each tool's schema, and extra arguments are rejected, so a client cannot pass something like `ignore_permissions`. Fields, filters, group-by and order-by must be plain fieldnames the user can read, and filter operators come from a fixed list. SQL expressions and functions are refused.
- Access (logged in, enabled, MCP User role) is checked once for the request and again on every tool call. Logged-out requests get HTTP 401 before any tool code is loaded.
- **Every endpoint the app adds is gated by role.** The MCP endpoint needs MCP User (`check_mcp_access`). The prefill endpoints, `get_prefill_draft` and `record_prefill_saved`, need MCP User and MCP Write User, checked by `whitelist_for_roles` before they run (HTTP 403 otherwise). The `mcp-prefill` page needs MCP Write User, so it isn't even served to others. The only endpoint open without a role is OAuth client registration, which clients use before anyone signs in, and which is rate-limited. A test lists every endpoint the app serves and fails on any that isn't gated.
- The `X-API-Key` and `X-API-Secret` headers are checked by the same Frappe function as the `Authorization` header, and only on the MCP endpoint; every other URL ignores them.

## Call log

Every tool call is logged as one JSON line in `sites/<site>/logs/rtcamp_mcp.log` (the name is set in [MCP Settings](#configuration)): user, tool, arguments, outcome (or error), duration and response size. It is written to the file only, never the database.

## Configuration

The limits are set in **MCP Settings** (`https://<site>/app/mcp-settings`), which System Managers can edit. It has a tab for each topic. The defaults below are stored when the app is installed, and on existing sites by patches that run once on migrate: `rtcamp_mcp.patches.v1_0.set_mcp_settings_defaults` for the original settings, and `set_client_registration_limit_default` for the registration limit, added later. Values already saved are kept.

| Field | Setting | Default | What it controls |
| --- | --- | --- | --- |
| Query Time Limit (Seconds) | `max_statement_seconds` | 120 | Longest a single database query in a tool call may run before it is stopped. The web server's own request timeout can end the request sooner |
| Default Rows | `default_page_length` | 50 | Rows returned by `list_documents` and `search_documents` when no `limit` is given |
| Max Rows | `max_page_length` | 500 | Most rows or groups any listing tool returns, whatever `limit` asks for |
| Max Report Rows | `max_report_rows` | 1000 | Most report rows `run_report` returns per call, and what it returns when no `limit` is given |
| Client Registrations per IP per Hour | `max_client_registrations_per_hour` | 20 | OAuth clients one IP address may register in an hour; further attempts get HTTP 429. Registration needs no login, so this bounds how many OAuth Client records anyone can create. Frappe 16 counts each registration URL separately; newer Frappe counts them together |
| Call Log Name | `call_log` | `rtcamp_mcp` | Name of the call log file, `sites/<site>/logs/<name>.log` |

- **Changes apply from the next tool call**, with no restart: saving clears Frappe's cached copy of the settings.
- **Saving refuses invalid values:** a limit of 0 or less, Default Rows above Max Rows, or a log name with anything but letters, digits, hyphens and underscores. The log name becomes a file name, so it can't point outside `logs/`.
- **Changes are recorded in the document's history** (Track Changes is on).
- **On a site not yet migrated since MCP Settings was added**, the server uses the defaults from `rtcamp_mcp/utils/contants.py`. So does any setting without a valid value.
- **The `rtcamp_mcp` block in `site_config.json` is no longer read.** Earlier versions used it, so move any changed values into MCP Settings and remove the block.

## Always hidden

Some data holds live credentials in plain-text fields, so it is never returned, whatever the user's permissions: `OAuth Bearer Token`, `OAuth Authorization Code`, `OAuth Client`, and `User.reset_password_key`. See `rtcamp_mcp/utils/contants.py`. Child-table DocTypes are read through their parent. Virtual DocTypes are not supported, because their controllers can run code outside the database's read-only guarantee.

## Development

### Tests

```bash
bench --site <site> run-tests --app rtcamp_mcp
```

If another app's test setup fails on the bench, add `--lightmode`.

| File | Covers |
| --- | --- |
| `test_mcp.py` | Tools, permissions, the read-only guarantee, the call log, that every endpoint is gated by role, and the read and write tools other apps add through the hooks (with `sample_app_tools.py` standing in for another app) |
| `test_prefill.py` | Prefilled forms, new and for changes: checking values, permissions and user permissions, child tables and row changes, and drafts kept for their user |
| `test_reports.py` | Report filters, defaults and result shaping |
| `test_settings.py` | Reading the limits from MCP Settings, and storing their defaults |
| `test_background_reports.py` | Starting and reporting background runs of prepared reports, and keeping stored runs to their owner |
| `test_auth.py` | Login with the `X-API-Key` and `X-API-Secret` headers |
| `test_client.py` | The launcher, run against a local stub of the endpoint |
| `test_endpoint.py` | Serving the server at `/mcp` |
| `test_patches.py` | Renaming the MCP Prefill User role to MCP Write User, so its users keep it |
| `test_oauth.py` | Registering clients with an `http://localhost` callback, and the registration rate limit |
| `rtcamp_mcp/doctype/mcp_settings/test_mcp_settings.py` | Validation when MCP Settings is saved |

`test_mcp.py` and `test_prefill.py` commit their fixtures (`@example.com` users, and ToDos with a comment and an edit) and delete them afterwards, because each tool call starts its own read-only transaction. `test_prefill.py` also removes the drafts it made from the cache. The other tests roll back or need no data.

### The frappe-mcp dependency

frappe-mcp is installed from a fork that relaxes its exact Werkzeug and pydantic pins, which conflict with Frappe's, and adds server instructions. `pyproject.toml` pins it to one commit, so a later push to the fork cannot change what `bench setup requirements` installs. To update it, review the new commit and change the hash. `build_server` copies the server for other apps' tools by reading frappe-mcp's tool and prompt registries, which it has no public way to copy, so run the tests after updating: `test_mcp.py` checks that the copy has every tool and prompt.

### Linting

The app uses ruff with the settings in `pyproject.toml`. The launcher runs on users' machines rather than in the bench, so ruff checks it as Python 3.9 code (`per-file-target-version`).

### File structure

```
rtcamp_mcp
├── auth.py                   # login with the X-API-Key and X-API-Secret headers on the MCP endpoint
├── endpoint.py               # serves the MCP server at /mcp
├── oauth.py                  # OAuth client registration: http://localhost callbacks and the rate limit
├── hooks.py                  # install and migrate hooks, the /mcp route, the auth hook and the registration override
├── install.py                # creates the MCP User and MCP Write User roles, stores the MCP Settings defaults
├── migrate.py                # re-creates the roles if they are missing
├── patches
│   └── v1_0
│       ├── set_mcp_settings_defaults.py  # stores the MCP Settings defaults on existing sites
│       ├── set_client_registration_limit_default.py  # stores the registration limit's default on them
│       └── rename_prefill_role.py  # renames MCP Prefill User to MCP Write User
├── mcp
│   ├── __init__.py           # MCP instance and endpoint; loads apps' hooks and the tools, and adds other apps' tools
│   ├── access.py             # role checks (and whitelist_for_roles), read-only and write tools and their transactions, time limit, call log
│   ├── analytics_tools.py    # aggregation and user defaults
│   ├── context_tools.py      # linked documents, history, global search, trees
│   ├── defaults.py           # server-side values for the desk's JS filter defaults
│   ├── prefill.py            # prefilled forms: checking values, the draft, and the API the form page reads it from
│   ├── prefill_tools.py      # the prefill_form and prefill_status tools
│   ├── prompts.py            # prompt templates
│   ├── query.py              # validation of fields, filters and order_by
│   ├── reports.py            # report discovery, filters, stored runs and result shaping
│   ├── rtcamp_tools.py       # leave balance, timesheets, capacity, project health
│   ├── settings.py           # reads the limits from MCP Settings, with fallbacks
│   └── tools.py              # record and report tools
├── public
│   └── client
│       └── rtcamp_erp_mcp.py # the launcher, served at /assets/rtcamp_mcp/client/
├── rtcamp_mcp
│   ├── doctype
│   │   └── mcp_settings      # the MCP Settings DocType, its validation and tests
│   └── page
│       └── mcp_prefill       # the page that opens a prefilled draft as a new form, or a record's form with its changes
├── tests                     # see Tests above
└── utils
    └── contants.py           # role and header names, default limits, always-hidden data
```

## References

- [Model Context Protocol](https://modelcontextprotocol.io)
- [frappe-mcp](https://github.com/frappe/mcp)
- [Frappe REST API and authentication](https://docs.frappe.io/framework/user/en/api/rest)
- [Frappe hooks](https://docs.frappe.io/framework/user/en/python-api/hooks)
