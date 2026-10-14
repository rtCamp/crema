"""
Constants module for the application.

This module should contain all the constants used throughout the application.
All constants should be declared in UPPERCASE following Python naming conventions.

Examples:
    API_KEY = "your-api-key"
    MAX_RETRIES = 3
    DEFAULT_TIMEOUT = 30
    BASE_URL = "https://api.example.com"

Note:
    - Constants should be meaningful and self-documenting
    - Group related constants together with comments
    - Avoid magic numbers in the code, define them here instead
"""

# MCP access
# Users need this role, on top of their normal permissions, to use the MCP server.
MCP_USER_ROLE = "MCP User"
# And this one as well for the AI to create or change data, within their own permissions: to
# prefill forms, which the user then saves, and to call the tools other apps add that change data.
MCP_WRITE_ROLE = "MCP Write User"

# The MCP endpoint: served at MCP_ROUTE, which rtcamp_mcp/endpoint.py hands to MCP_METHOD. The
# headers are the ones on which it also accepts a user's API key and secret.
MCP_ROUTE = "/mcp"
MCP_METHOD = "rtcamp_mcp.mcp.handle_mcp"
API_KEY_HEADER = "X-API-Key"
API_SECRET_HEADER = "X-API-Secret"

# The hooks in which other apps list their MCP tools, by dotted path: modules of MCPTool classes,
# single classes, or plain functions, e.g. rtcamp_mcp_tools = ["my_app.mcp.tools"] in their
# hooks.py. Plain functions in the second one change data. See mcp/registry.py.
APP_TOOLS_HOOK = "rtcamp_mcp_tools"
APP_WRITE_TOOLS_HOOK = "rtcamp_mcp_write_tools"

# MCP Settings, the Single DocType holding the limits below; see rtcamp_mcp/mcp/settings.py.
SETTINGS_DOCTYPE = "MCP Settings"

# Defaults of the limits in MCP Settings, and of its fields (lower-case, e.g. max_page_length).
# Longest a single database query may run inside a tool call before it is stopped. The web server's
# own request timeout (120 s on a default bench) can end the whole request sooner.
MAX_STATEMENT_SECONDS = 120
# Each tool call is logged to logs/<CALL_LOG>.log (file only, never the database).
CALL_LOG = "rtcamp_mcp"
# Rows returned when a tool call leaves out `limit`, and the most a call may ask for.
DEFAULT_PAGE_LENGTH = 50
MAX_PAGE_LENGTH = 500
# Most report rows run_report returns per call, and also what it returns when `limit` is left out:
# a report is computed in full on every run, so returning fewer rows saves nothing on the server.
MAX_REPORT_ROWS = 1000
# OAuth client registrations allowed per IP address per hour. Registration needs no login, so this
# bounds how many OAuth Client records anyone can create. A client registers once when it is first
# connected, but people in one office may share an IP address, hence more than a handful. Frappe 16
# counts each registration URL separately (see rtcamp_mcp/oauth.py).
MAX_CLIENT_REGISTRATIONS_PER_HOUR = 20
SETTINGS_DEFAULTS = {
    "max_statement_seconds": MAX_STATEMENT_SECONDS,
    "call_log": CALL_LOG,
    "default_page_length": DEFAULT_PAGE_LENGTH,
    "max_page_length": MAX_PAGE_LENGTH,
    "max_report_rows": MAX_REPORT_ROWS,
    "max_client_registrations_per_hour": MAX_CLIENT_REGISTRATIONS_PER_HOUR,
}

# Background (prepared) reports that one user may have queued or running at once through the MCP.
MAX_QUEUED_REPORT_RUNS = 3

FILTER_OPERATORS = frozenset({"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "between", "is"})

# MCP data exposure
# Hidden from MCP even for users who can read them: they hold live credentials in plain
# (non-Password) fields, and the MCP endpoint itself authenticates with OAuth bearer tokens.
BLOCKED_DOCTYPES = frozenset({"OAuth Bearer Token", "OAuth Authorization Code", "OAuth Client"})
BLOCKED_FIELDS = {"User": frozenset({"reset_password_key"})}

# Prefilled forms (prefill_form); see rtcamp_mcp/mcp/prefill.py.
# A draft is kept in the cache, never the database, for the user it was made for.
PREFILL_DRAFT_HOURS = 24
PREFILL_CACHE_KEY = "rtcamp_mcp:prefill"
# The desk page that opens a draft as a new, unsaved form: /app/mcp-prefill/<token>.
PREFILL_PAGE = "mcp-prefill"
# Most rows prefill_form takes for one child table.
MAX_PREFILL_ROWS = 100
# Field types prefill_form can fill in. Others are left for the user to fill in on the form:
# attachments, passwords, signatures, and Code, HTML Editor and JSON fields, which can hold code.
PREFILL_FIELDTYPES = frozenset(
    {
        "Autocomplete",
        "Check",
        "Color",
        "Currency",
        "Data",
        "Date",
        "Datetime",
        "Duration",
        "Dynamic Link",
        "Float",
        "Int",
        "Link",
        "Long Text",
        "Markdown Editor",
        "Percent",
        "Phone",
        "Rating",
        "Select",
        "Small Text",
        "Table",
        "Table MultiSelect",
        "Text",
        "Text Editor",
        "Time",
    }
)
# Never prefilled, whatever the user's permissions: once saved they run code or call other
# systems on their own, so a draft built from instructions planted in ERP data could do harm.
PREFILL_BLOCKED_DOCTYPES = frozenset(
    {"Client Script", "Scheduled Job Type", "Server Script", "System Console", "Webhook"}
)
