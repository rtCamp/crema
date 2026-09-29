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

# The MCP endpoint: served at MCP_ROUTE, which rtcamp_mcp/endpoint.py hands to MCP_METHOD. The
# headers are the ones on which it also accepts a user's API key and secret.
MCP_ROUTE = "/mcp"
MCP_METHOD = "rtcamp_mcp.mcp.handle_mcp"
API_KEY_HEADER = "X-API-Key"
API_SECRET_HEADER = "X-API-Secret"

# Site config key under which a site can override the limits below; see rtcamp_mcp/mcp/settings.py.
CONFIG_KEY = "rtcamp_mcp"

# Defaults of the site-configurable limits (lower-case names in the config, e.g. max_page_length).
# Longest a single database query may run inside a tool call before it is stopped.
# Kept below the 120 s web worker timeout, so a slow query fails cleanly instead of killing the worker.
MAX_STATEMENT_SECONDS = 90
# Each tool call is logged to logs/<CALL_LOG>.log (file only, never the database).
CALL_LOG = "rtcamp_mcp"
# Rows returned when a tool call leaves out `limit`, and the most a call may ask for.
DEFAULT_PAGE_LENGTH = 50
MAX_PAGE_LENGTH = 500
DEFAULT_REPORT_ROWS = 100
MAX_REPORT_ROWS = 1000

FILTER_OPERATORS = frozenset({"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "between", "is"})

# MCP data exposure
# Hidden from MCP even for users who can read them: they hold live credentials in plain
# (non-Password) fields, and the MCP endpoint itself authenticates with OAuth bearer tokens.
BLOCKED_DOCTYPES = frozenset({"OAuth Bearer Token", "OAuth Authorization Code", "OAuth Client"})
BLOCKED_FIELDS = {"User": frozenset({"reset_password_key"})}
