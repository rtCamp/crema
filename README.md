## rtCamp MCP

rtCamp MCP app for Frappe.

Scaffolded from [rtCamp/frappe-skeleton](https://github.com/rtCamp/frappe-skeleton), and follows its recommended project structure.

### Installation

```bash
cd frappe-bench
bench get-app <repository-url>
bench --site <site-name> install-app rtcamp_mcp
```

## Read-only MCP server

A [Model Context Protocol](https://modelcontextprotocol.io) server, built on [frappe-mcp](https://github.com/frappe/mcp), that lets MCP clients read ERP data as the logged-in user. It cannot create, change or delete anything.

**Endpoint:** `https://<site>/api/method/rtcamp_mcp.mcp.handle_mcp` (Streamable HTTP, POST)

### Giving someone access

1. Assign the **MCP User** role to the user. The role is created on install and migrate, and it grants no data access by itself. Without it, every request gets HTTP 403, even for System Managers. Administrator is the one exception and needs no role.
2. The client authenticates like any Frappe API client: an OAuth bearer token, `Authorization: token <api_key>:<api_secret>`, or a session cookie. When protected-resource metadata is enabled in OAuth Settings, Frappe adds the `WWW-Authenticate` discovery header that MCP clients use to start OAuth.

What the user then sees is decided by their normal Frappe permissions: role permissions, user permissions, "only if creator", shared documents, permission query conditions, and field permission levels. A user with only *select* permission on a DocType gets only its search fields.

### Connecting a client

Each user connects with their own API key, from **My Settings → API Access → Generate Keys**. The key acts as that user, so treat it like a password.

**Claude Desktop, Cursor, Windsurf and other clients that start a local command** use the launcher the ERP serves at `/assets/rtcamp_mcp/client/rtcamp_erp_mcp.py`. It needs only [uv](https://docs.astral.sh/uv/) (or Python 3.9 or later):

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

| Client | Where the config goes |
| --- | --- |
| Claude Desktop | Settings → Developer → Edit Config (`claude_desktop_config.json`), then restart the app |
| Cursor | `~/.cursor/mcp.json` |
| Windsurf | `~/.codeium/windsurf/mcp_config.json` |
| VS Code | `.vscode/mcp.json`, with `"servers"` in place of `"mcpServers"` |
| Claude Code | `.mcp.json` in the project, or `claude mcp add` as below |

- Desktop apps on macOS don't use your shell's `PATH`. If the client can't find `uv`, put its full path (from `which uv`) in `command`.
- `uv run <url>` fetches the launcher from the ERP each time the client starts it. To pin a reviewed copy instead, download the file and use `"command": "python3", "args": ["/path/to/rtcamp_erp_mcp.py"]`.
- `RTCAMP_ERP_URL` is the site's address; the launcher adds the endpoint path. Set `RTCAMP_ERP_TIMEOUT` to wait longer than the default 130 seconds for a reply.
- A wrong key, a missing MCP User role or a wrong URL comes back as an MCP error that says what to fix, and is also written to the client's MCP log.

In Claude Code:

```bash
claude mcp add --transport stdio \
  --env RTCAMP_ERP_URL=https://<site> --env RTCAMP_ERP_API_KEY=<api_key> --env RTCAMP_ERP_API_SECRET=<api_secret> \
  rtcamp-erp -- uv run https://<site>/assets/rtcamp_mcp/client/rtcamp_erp_mcp.py
```

In a shared `.mcp.json`, write `"${RTCAMP_ERP_API_KEY}"` and `"${RTCAMP_ERP_API_SECRET}"` so each person's key comes from their own environment rather than the file.

**Clients that support HTTP servers** (Claude Code, VS Code, Cursor) can also skip the launcher and call the endpoint directly:

```bash
claude mcp add --transport http rtcamp-erp https://<site>/api/method/rtcamp_mcp.mcp.handle_mcp \
  --header "Authorization: token <api_key>:<api_secret>"
```

To check a config before opening the client, run [MCP Inspector](https://github.com/modelcontextprotocol/inspector) against the same file:

```bash
npx @modelcontextprotocol/inspector --cli --config claude_desktop_config.json --server rtcamp-erp --method tools/list
```

### Tools

**Records**

| Tool | What it returns |
| --- | --- |
| `get_current_user` | The authenticated user and their roles |
| `list_doctypes` | DocTypes the user can read, filterable by name and module |
| `describe_doctype` | Fields of a DocType that the user can read, including child tables |
| `list_documents` | Records the user may see, with `fields`, `filters`, `order_by`, `limit` (≤500 by default), `offset` |
| `count_documents` | Number of records the user may see for the given filters |
| `search_documents` | Records of one DocType whose name, title or search fields contain some text |
| `get_document` | One record with its child tables, after a document-level permission check |

**Reports**

| Tool | What it returns |
| --- | --- |
| `list_reports` | Saved reports (Script, Query and Custom) the user may run, filterable by name, module and DocType |
| `describe_report` | A report's filters (name, type, options, required, default, and today's value of a computed default) |
| `run_report` | Report rows (up to 1000 per page by default, optionally fewer columns), total row, summary cards, chart data, and the filters used |
| `list_report_runs` | Stored runs of a background report, with the filters each ran with |

**Analytics and KPIs**

| Tool | What it returns |
| --- | --- |
| `aggregate_documents` | Count, sum, avg, min or max of a DocType, grouped by up to 3 fields and/or by year, quarter or month |
| `get_user_defaults` | Today, the user's company, currency, fiscal year and employee ID |
| `list_dashboards` | Dashboards the user can see, with their number cards and charts |
| `get_number_card` | A number card's current value (and change against the previous period, if the card shows it) |
| `get_dashboard_chart` | A dashboard chart's labels and data series, optionally for another period or grouping |

**Record context**

| Tool | What it returns |
| --- | --- |
| `get_linked_documents` | Records connected to a document, as in its Connections section |
| `get_document_history` | Field changes, comments, assignments and emails on a document |
| `global_search` | Records of any type matching some text, like the search bar (via `frappe_search` when installed) |
| `get_tree` | A hierarchy such as Department, Account or Cost Center, up to 3 levels deep |

**rtCamp shortcuts**

| Tool | What it returns |
| --- | --- |
| `leave_balance` | Leave allocated, taken, pending and remaining per leave type, from hrms (with rtCamp's leave rules) |
| `timesheet_summary` | Logged and billable hours for a period, grouped by project, employee, task, date or month. For day-level detail, the Next PMS reports *Timesheet Overview* and *Employee Billable Hour* run through `run_report` |
| `capacity` | Per employee or business unit: capacity, booked, logged, billable and spare hours, utilisation %. Uses Next PMS's resource-management rules and access check, so it matches its Resource Management views |
| `project_health` | A project's status, schedule, tasks by status, overdue tasks and hours, plus Next PMS project tracking (budget and invoice burn, profit, contracts) for its roles, with warning signals |

**Prompt templates** (listed by MCP clients as ready-made prompts; in Claude Code, as slash commands): `monthly_billability_review`, `capacity_by_business_unit`, `project_health_check`, `my_week`.

#### Reports

Reports run through the same code as the desk report view. A user sees a report only if they have one of its roles and "report" permission on its DocType, and rows are filtered by their user permissions.

- **Filters are sent the way the desk sends them.** Left-out filters get their defaults, including computed ones such as "a month ago" or the user's company. Only filters with a value are sent; an empty multi-select is sent as `[]`. Required filters without a default must be passed. Unknown filter names are refused when the report's filters are all known. The result echoes the filters used.
- **Background ("prepared") reports** return a stored run. `list_report_runs` shows the runs and their filters, and `stored_run` reads one exactly. With no matching run, the client can pass `run_now: true` to run the report directly. That is still read-only, but can be slow.
- **Report Builder reports** are saved list views; use `list_documents` on their DocType instead.
- **Filter values** containing quotes, backslashes, semicolons or SQL comments are refused, in case a report builds SQL from them by hand.

#### KPIs and context

- Number cards and charts are computed fresh as the calling user. The desk caches chart results per chart for everyone, which would show numbers computed with someone else's permissions. Heatmap charts are refused because the desk builds them with a query that skips permissions.
- Dynamic card and chart filters (e.g. the user's company) are resolved server-side. Any that cannot be resolved are listed in `unresolved_dynamic_filters`.
- Connections, trees and search results only include records the user can read. The desk's own Connections counts and tree view skip that check.

### How read-only is enforced

- Only read tools exist, and every one is annotated `readOnlyHint: true`.
- Each tool call runs in a database `START TRANSACTION READ ONLY` transaction, the same way Frappe serves requests in maintenance mode. The database rejects any write, even from hooks or controllers the tool triggers, and a commit inside the tool only starts another read-only transaction.
- Any single query that runs longer than 90 seconds (`max_statement_seconds`) is stopped, so a heavy report cannot hold a web worker.
- Tool arguments are checked against each tool's schema, and extra arguments are rejected, so a client cannot pass something like `ignore_permissions`. Fields, filters, group-by and order-by must be plain fieldnames the user can read, and filter operators come from a fixed list. SQL expressions and functions are refused.
- Access (logged in, enabled, MCP User role) is checked once for the request and again on every tool call.

### Call log

Every tool call is logged as one JSON line in `sites/<site>/logs/rtcamp_mcp.log`: user, tool, arguments, outcome (or error), duration and response size. It is written to the file only, never the database.

### Configuration

These limits can be changed per site in `sites/<site>/site_config.json`, or for every site on the bench in `sites/common_site_config.json`, under an `rtcamp_mcp` key. Only list the ones you want to change:

```json
"rtcamp_mcp": {
    "max_statement_seconds": 90,
    "call_log": "rtcamp_mcp",
    "default_page_length": 50,
    "max_page_length": 500,
    "default_report_rows": 100,
    "max_report_rows": 1000
}
```

| Setting | Default | What it controls |
| --- | --- | --- |
| `max_statement_seconds` | 90 | Longest a single database query in a tool call may run before it is stopped |
| `call_log` | `rtcamp_mcp` | Name of the call log file (`sites/<site>/logs/<call_log>.log`) |
| `default_page_length` | 50 | Rows returned by `list_documents` and `search_documents` when no `limit` is given |
| `max_page_length` | 500 | Most rows or groups any listing tool returns, whatever `limit` asks for |
| `default_report_rows` | 100 | Report rows `run_report` returns when no `limit` is given |
| `max_report_rows` | 1000 | Most report rows `run_report` returns per call |

Or from the command line: `bench --site <site> set-config -p rtcamp_mcp '{"max_page_length": 50}'`.

Changes apply within a minute, with no restart, because Frappe re-reads config files every 60 seconds. Invalid values (not a positive number, or an empty log name) fall back to the default. A site's `rtcamp_mcp` block replaces the bench-wide one as a whole, so repeat any bench-wide values the site should keep. The defaults live in `rtcamp_mcp/utils/contants.py`.

### Always hidden

Some data holds live credentials in plain-text fields, so it is never returned, whatever the user's permissions: `OAuth Bearer Token`, `OAuth Authorization Code`, `OAuth Client`, and `User.reset_password_key`. See `rtcamp_mcp/utils/contants.py`. Child-table DocTypes are read through their parent. Virtual DocTypes are not supported, because their controllers can run code outside the database's read-only guarantee.

### Tests

```bash
bench --site <site-name> run-tests --app rtcamp_mcp
```

The tests commit their fixtures (two `@example.com` users, some ToDos with a comment and an edit, and two number cards) and delete them afterwards, because each tool call starts its own read-only transaction. The launcher's tests run it against a local stub of the endpoint.


## File and Directory Structure

```
.
├── rtcamp_mcp
│   ├── api
│   │   ├── __init__.py
│   │   └── utils.py
│   ├── config
│   │   └── __init__.py
│   ├── doc_events
│   │   ├── doctype.py
│   │   └── __init__.py
│   ├── rtcamp_mcp
│   │   └── __init__.py
│   ├── hooks.py
│   ├── __init__.py
│   ├── install.py
│   ├── mcp
│   │   ├── __init__.py          # MCP instance, endpoint and load_tools()
│   │   ├── access.py            # MCP User check, read-only transaction, time limit, call log
│   │   ├── analytics_tools.py   # aggregation, user defaults, dashboards, number cards, charts
│   │   ├── context_tools.py     # linked documents, history, global search, trees
│   │   ├── defaults.py          # server-side values for the desk's JS filter defaults
│   │   ├── prompts.py           # prompt templates
│   │   ├── query.py             # validation of fields, filters and order_by
│   │   ├── reports.py           # report discovery, filters, stored runs and result shaping
│   │   ├── rtcamp_tools.py      # leave balance, timesheets, capacity, project health
│   │   ├── settings.py          # limits a site can override under "rtcamp_mcp" in its config
│   │   └── tools.py             # record and report tools
│   ├── migrate.py
│   ├── modules.txt
│   ├── overrides
│   │   ├── doctype.py
│   │   └── __init__.py
│   ├── patches
│   │   └── __init__.py
│   ├── patches.txt
│   ├── permissions.py
│   ├── public
│   │   ├── client
│   │   │   └── rtcamp_erp_mcp.py  # launcher for clients that start a local command
│   │   ├── css
│   │   └── js
│   │       ├── app.js
│   │       ├── form
│   │       │   └── doctype.js
│   │       ├── list
│   │       │   └── doctype.js
│   │       ├── override
│   │       │   └── className.js
│   │       └── tree
│   │           └── doctype.js
│   ├── query_permissions.py
│   ├── session_auth.py
│   ├── tasks
│   │   └── __init__.py
│   ├── tests
│   │   ├── test_client.py
│   │   ├── test_mcp.py
│   │   ├── test_reports.py
│   │   └── test_settings.py
│   ├── templates
│   │   ├── includes
│   │   ├── __init__.py
│   │   └── pages
│   │       └── __init__.py
│   ├── utils
│   │   ├── contants.py
│   │   └── __init__.py
│   └── www
├── license.txt
├── pyproject.toml
└── README.md

20 directories, 31 files
```

### File Usage

#### Configuration and Setup
1. **hooks.py** - App configuration.
2. **install.py** - Installation setup and initialization( Install/Un-install hook).
3. **migrate.py** - To execute method on migrate hook.
4. **modules.txt** - Module declaration file.
5. **patches.txt** - Database patch version execution tracking. 

#### API and Backend
1. **api/** - REST API endpoints and utility functions.
2. **utils/** - Common utility functions and helpers.
3. **tasks/** - Background jobs and scheduled tasks.

#### Authorization and Security
1. **permissions.py** - Permission rules and access control.
2. **query_permissions.py** - Query-level permission handlers.
3. **session_auth.py** - Session authentication logic.

#### Document Handling
1. **doc_events/** - Document lifecycle event handlers.
2. **overrides/** - Core DocType behavior overrides.
3. **patches/** - Database migration patches.

#### Frontend Assets
1. **public/**- Static assets directory.
    - **css/** - Stylesheets.
    - **js/** - JavaScript files.
       - **form/** - Form view customizations.
       - **list/** - List view customizations.
       - **tree/** - Tree view customizations.
       - **override/**- JS behavior/class overrides.


## References
- [Frappe Hooks](https://docs.frappe.io/framework/user/en/python-api/hooks)
- [Asset Bundling](https://docs.frappe.io/framework/v14/user/en/basics/asset-bundling)
- [REST API](https://docs.frappe.io/framework/user/en/api/rest)

> **Note**: This structure can/should be replicated for each module/s within the frappe app, engineers may create the file as they develop.

> **Note**: Engineers should always first try to put related code together within specific module/s. When it is app specific it should be placed in base module.

