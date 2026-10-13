# rtCamp MCP

An [MCP](https://modelcontextprotocol.io) server for the rtCamp ERP. MCP clients such as Claude, VS Code and Cursor use it to work with ERP data as the signed-in user, with that user's permissions.

- Most tools only read. A few change data directly: comments, assignments, tags and notifications (see [Changing data](#changing-data)).
- To create or change a record, the AI prepares the form and the user saves it (see [Prefilled forms](#prefilled-forms)).
- Other apps can add their own tools (see [Tools from other apps](#tools-from-other-apps)).

**Endpoint:** `https://<site>/mcp`

Built on [frappe-mcp](https://github.com/frappe/mcp).

## Requirements

| App | |
| --- | --- |
| [Frappe](https://github.com/frappe/frappe) | Required |
| [ERPNext](https://github.com/frappe/erpnext) | Required: report filters that default to the fiscal year |
| [HRMS](https://github.com/frappe/hrms) | Required: `leave_balance` |
| [rtcamp](https://github.com/rtCamp/erp-rtcamp) | Optional: rtCamp's leave rules in `leave_balance` |
| [Frappe Search](https://github.com/rtCamp/frappe_search) | Optional: used by `global_search` when installed |
| [Next PMS](https://github.com/rtCamp/next-pms) | Optional: the prompts `monthly_billability_review`, `capacity_by_business_unit`, `project_health_check` and `my_week` use tools it adds |

## Installation

```bash
bench get-app <repository-url>
bench --site <site> install-app rtcamp_mcp
```

## Access

| Role | What it allows |
| --- | --- |
| **MCP User** | Connecting and using the tools. Every request without it gets HTTP 403, even for System Managers (Administrator needs no role). |
| **MCP Write User** | Together with MCP User: [prefilled forms](#prefilled-forms) and the [tools that change data](#changing-data). |

Both roles are created on install and grant no data access by themselves. What a user can see or change is decided by their normal Frappe permissions. On sites that had the older MCP Prefill User role, `migrate` renames it to MCP Write User.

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
| `get_user_defaults` | Today, and the user's company, currency, fiscal year and employee ID |
| `list_doctypes`, `describe_doctype` | DocTypes the user can read, and a DocType's fields |
| `list_documents`, `count_documents`, `search_documents` | Records, a count, or a text search |
| `get_document` | One record with its child tables, and its link in the ERP |
| `aggregate_documents` | Count, sum, average, min or max, grouped by fields or by period |
| `get_linked_documents`, `get_document_history` | A record's connections, and its changes, comments and emails |
| `global_search`, `get_tree` | Records of any type matching some text, and hierarchies such as Department |
| `list_reports`, `describe_report`, `run_report`, `list_report_runs` | Reports, their filters, their rows, and stored background runs |
| `prefill_form`, `prefill_status` | A link to a prefilled form, and whether the user saved it |
| `leave_balance` | Leave allocated, taken and remaining per leave type |

**Prompts:** `monthly_billability_review`, `capacity_by_business_unit`, `project_health_check`, `my_week`.

**Server instructions** tell the AI how to use the tools (`INSTRUCTIONS` in `rtcamp_mcp/mcp/__init__.py`). For example: ask the user for missing values instead of guessing, take a request for several records one record at a time, and never say a prefilled record was saved.

### Changing data

Only users with the MCP Write User role get these tools. Each call checks that role first, then calls the function the desk uses for the same action, so Frappe's own permission checks apply exactly as on the desk. The AI asks the user before calling one.

| Tool | Does | Frappe checks |
| --- | --- | --- |
| `add_comment` | Comments on a record, as the user | The user can read the record |
| `assign_to` | Assigns a record to people, who are notified | The user can read the record. Someone who can't read it is given read access, as on the desk (needs share permission) |
| `remove_assignment` | Removes someone's assignment | The user can read the record |
| `complete_assignment` | Closes the user's own assignment | The user is the assignee and can read the record |
| `add_tag`, `remove_tag` | Adds or removes a tag | The user can change the record |
| `mark_notifications_read` | Marks one or all of the user's notifications read | Only the user's own |

### Reports

- `run_report` applies the desk's checks: the report's roles, the user's user permissions, and Link filter values the user may read.
- Filters left out get the same defaults as on the desk.
- For a background ("prepared") report, it returns the user's own stored run with the same filters. If there is none, it starts one and returns a status (`queued`, `preparing`, `failed`, or `busy` when the user already has 3 runs going). `refresh: true` starts a new run, and `run_now: true` runs the report during the call.

### Prefilled forms

`prefill_form` saves nothing. It returns a link that opens the form filled in, for a new record or with changes to an existing one, and the user reviews it and clicks Save.

- It needs the MCP User and MCP Write User roles, and permission to create or change the record.
- Values are checked as the form would check them, and every problem is reported at once.
- `describe_doctype` lists, as `ask_user_for`, the required fields only the user can fill in. `prefill_form` makes no link while they are empty.
- `prefill_status` tells the AI which record the link became once the user saves it.
- Drafts are kept in the cache for 24 hours.
- It can't submit, cancel or delete a record, add attachments, or press form buttons.
- On a site that sets Helpdesk's `block_endpoints`, add `rtcamp_mcp.mcp.prefill.get_prefill_draft` and `rtcamp_mcp.mcp.prefill.record_prefill_saved` to `allowed_custom_endpoints`.

### Tools from other apps

An app lists functions in its `hooks.py`: tools that only read in `rtcamp_mcp_tools`, and tools that change data in `rtcamp_mcp_write_tools`.

```python
# my_app/hooks.py
rtcamp_mcp_tools = ["my_app.mcp.open_tasks"]
rtcamp_mcp_write_tools = ["my_app.mcp.complete_task"]
```

```python
# my_app/mcp.py
import frappe


def open_tasks(project: str, limit: int = 20) -> dict:
    """Open tasks of a project, newest first.

    Args:
        project: The project's ID.
        limit: Most tasks to return.
    """
    tasks = frappe.get_list("Task", filters={"project": project, "status": "Open"}, limit=limit)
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

- **Each function becomes a tool with its name.** The docstring is what the AI reads, and the type hints define the arguments.
- **Read tools** need MCP User and run in a read-only transaction.
- **Write tools** also need MCP Write User. Each call is committed if it succeeds and rolled back if it fails. To ask the user for more, return `{"ask_user_for": [...]}` without saving.
- **Apply the user's permissions** with `frappe.get_list`, `doc.check_permission` and `doc.save()`. Don't use `frappe.get_all` or `ignore_permissions`.
- A tool can't replace an existing one. A path that can't be used is skipped and logged in the Error Log.
- Run `migrate` after adding or changing a tool.

## Security

- Read tools run in a read-only database transaction, so any write fails.
- Tools that change data need the MCP Write User role, then pass Frappe's permission checks. Each call is its own transaction, rolled back if it fails.
- A query that runs longer than the time limit (120 seconds by default) is stopped.
- Arguments are checked against each tool's schema. Fields and filters must be fieldnames the user can read; SQL is refused.
- OAuth tokens, authorization codes and clients, and password reset keys, are never returned.
- Every endpoint the app adds needs a role, except OAuth client registration, which is rate-limited.

## Configuration

System Managers set the limits in **MCP Settings** (`/app/mcp-settings`). Changes apply from the next call.

| Setting | Default | Controls |
| --- | --- | --- |
| Query Time Limit (Seconds) | 120 | Longest a single query may run |
| Default Rows | 50 | Rows returned when no `limit` is given |
| Max Rows | 500 | Most rows any listing returns |
| Max Report Rows | 1000 | Most report rows per call |
| Client Registrations per IP per Hour | 20 | OAuth client registrations allowed from one IP |
| Call Log Name | `rtcamp_mcp` | The call log file, `sites/<site>/logs/<name>.log` |

Every tool call is logged as one JSON line in the call log. The `rtcamp_mcp` block in `site_config.json` is no longer read.

## Development

```bash
bench --site <site> run-tests --app rtcamp_mcp
```

- Lint with ruff, using the settings in `pyproject.toml`.
- frappe-mcp is installed from a fork pinned to one commit in `pyproject.toml`. After changing the commit, run the tests.

```
rtcamp_mcp
├── hooks.py           # install and migrate hooks, the /mcp route, auth and OAuth overrides
├── auth.py            # API key headers
├── oauth.py           # OAuth client registration
├── mcp
│   ├── __init__.py    # the server, its instructions, and other apps' tools
│   ├── access.py      # role checks, read-only and write transactions, call log
│   ├── tools.py       # record and report tools
│   ├── prefill.py     # prefilled forms
│   ├── reports.py     # report runs
│   ├── write_tools.py # comments, assignments, tags, notifications
│   └── ...            # other tools, prompts and helpers
├── public/client      # the launcher
├── rtcamp_mcp         # the MCP Settings DocType and the prefill page
└── tests
```
