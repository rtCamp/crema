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
MCP_USER_ROLE = "Crema User"
# And this one as well for the AI to create or change data, within their own permissions: to call
# the tools that change data.
MCP_WRITE_ROLE = "Crema Write User"
# Edits the skills in Desk: the instructions, resources and prompts the MCP server serves.
MCP_MANAGER_ROLE = "Crema Manager"
# Who may open the admin console at all (Administrator too); its screens then follow the user's
# permissions on what each shows (crema/api/console/permissions.py).
CONSOLE_ROLES = (MCP_MANAGER_ROLE, "System Manager")
# And this one, with Crema User, for the planner's tools, which plan and apply a site's setup. They
# are served only on sites where an admin has turned the planner on in Crema Settings.
MCP_PLANNER_ROLE = "Crema Planner"

# The MCP endpoint: served at MCP_ROUTE, which crema/mcp/endpoint.py hands to MCP_METHOD. The
# headers are the ones on which it also accepts a user's API key and secret.
MCP_ROUTE = "/mcp"
MCP_METHOD = "crema.mcp.handle_mcp"
API_KEY_HEADER = "X-API-Key"
API_SECRET_HEADER = "X-API-Secret"

# The hooks in which other apps list their MCP tools, by dotted path: modules of MCPTool classes,
# single classes, or plain functions, e.g. crema_tools = ["my_app.mcp.tools"] in their
# hooks.py. Plain functions in the second one change data. See mcp/registry.py.
APP_TOOLS_HOOK = "crema_tools"
APP_WRITE_TOOLS_HOOK = "crema_write_tools"
# A record for each tool the site serves, for Crema Settings' Disabled Tools to link to.
TOOL_DOCTYPE = "Crema Tool"

# Skills: what the AI is told, served as server instructions, resources and prompts (mcp/skills.py).
SKILL_DOCTYPE = "Crema Skill"
SKILL_TYPES = ("Server Instructions", "Resource", "Prompt")
# The hook in which apps list folders of standard skills, as .md files, by path from the app's
# folder, e.g. crema_skills = ["my_app/mcp_skills"]. Migrate syncs them to Crema Skill.
APP_SKILLS_HOOK = "crema_skills"
# A resource is served at SKILL_URI_PREFIX + its slug.
SKILL_URI_PREFIX = "erp://crema/skills/"
# Most a skill's content may hold, and all enabled server instructions together, in bytes.
MAX_SKILL_BYTES = 32 * 1024
# Most a resource's or prompt's description may hold, in characters: the server instructions list
# every guide's description, in every conversation.
MAX_SKILL_DESCRIPTION = 300
MAX_INSTRUCTIONS_BYTES = 8 * 1024

# The Crema Action Log: one row per tool call (crema/mcp/log.py). Log Settings deletes rows older
# than ACTION_LOG_RETENTION_DAYS, unless a System Manager sets other days there.
ACTION_LOG_DOCTYPE = "Crema Action Log"
ACTION_LOG_RETENTION_DAYS = 90

# The planner's setup plans (crema/mcp/setup_plans.py): a plan, with its sections and
# requirements, and its steps, each with its changes.
SETUP_PLAN_DOCTYPE = "Crema Setup Plan"
SETUP_STEP_DOCTYPE = "Crema Setup Step"
SETUP_CHANGE_DOCTYPE = "Crema Setup Change"
SETUP_REQUIREMENT_DOCTYPE = "Crema Setup Requirement"
SETUP_SECTION_DOCTYPE = "Crema Setup Section"

# The approval card: the MCP Apps view in which the user confirms a change in the chat, which the
# tools that change data name (see crema/mcp/card.py).
APPROVAL_CARD_URI = "ui://crema/record-approval"
# The plan view: the MCP Apps view in which a consultant reviews and applies a setup plan, which the
# planner's tools name (see crema/mcp/plan_view.py).
SETUP_PLAN_VIEW_URI = "ui://crema/setup-plan"
MCP_APP_MIME_TYPE = "text/html;profile=mcp-app"
# The key of what a tool returns only for its view: it goes in the result's structured content,
# which MCP Apps clients give the view but not the model, and is left out of the text the model reads
# (see crema/mcp/server.py).
VIEW_ONLY = "view_only"

# The key, in a change's result, of the ID it is undone by: the Confirmation ID it was made with
# (see crema/mcp/undo.py).
CHANGE_ID = "change_id"

# Crema Settings, the Single DocType holding the limits and lists below; see crema/mcp/settings.py.
SETTINGS_DOCTYPE = "Crema Settings"

# Defaults of the limits in Crema Settings, and of its fields (lower-case, e.g. max_page_length).
# Longest a single database query may run inside a tool call before it is stopped. The web server's
# own request timeout (120 s on a default bench) can end the whole request sooner.
MAX_STATEMENT_SECONDS = 120
# Rows returned when a tool call leaves out `limit`, and the most a call may ask for.
DEFAULT_PAGE_LENGTH = 50
MAX_PAGE_LENGTH = 500
# Most report rows run_report returns per call, and also what it returns when `limit` is left out:
# a report is computed in full on every run, so returning fewer rows saves nothing on the server.
MAX_REPORT_ROWS = 1000
# OAuth client registrations allowed per IP address per hour. Registration needs no login, so this
# bounds how many OAuth Client records anyone can create. A client registers once when it is first
# connected, but people in one office may share an IP address, hence more than a handful. Frappe 16
# counts each registration URL separately (see crema/mcp/oauth.py).
MAX_CLIENT_REGISTRATIONS_PER_HOUR = 20
# How long a confirmation token lasts: the time the user has to confirm a change the AI previewed
# (see crema/mcp/confirm.py).
CONFIRMATION_SECONDS = 300
# Most steps the AI may plan for the user to approve at once, and how long an approved plan lasts
# once no step has run (see crema/mcp/plans.py).
MAX_PLAN_STEPS = 20
PLAN_IDLE_MINUTES = 30
# The planner: most changes one section of a setup plan may apply on one approval, and most rows
# one import may create or update (see crema/mcp/imports.py).
MAX_SECTION_CHANGES = 200
MAX_IMPORT_ROWS = 500
# Whether the AI may create or change data at all: an admin pauses it in Crema Settings, or in the
# admin console, for every user at once (see access.can_write). Off until they do.
PAUSE_WRITES = 0
# Whether only the approval card may confirm a change: off, the AI gets each preview's confirmation
# token, to confirm once the user agrees in the chat; on, only the card does (see crema/mcp/confirm.py).
CONFIRM_IN_CARD_ONLY = 0
SETTINGS_DEFAULTS = {
    "max_statement_seconds": MAX_STATEMENT_SECONDS,
    "default_page_length": DEFAULT_PAGE_LENGTH,
    "max_page_length": MAX_PAGE_LENGTH,
    "max_report_rows": MAX_REPORT_ROWS,
    "max_client_registrations_per_hour": MAX_CLIENT_REGISTRATIONS_PER_HOUR,
    "confirmation_seconds": CONFIRMATION_SECONDS,
    "max_plan_steps": MAX_PLAN_STEPS,
    "plan_idle_minutes": PLAN_IDLE_MINUTES,
    "max_section_changes": MAX_SECTION_CHANGES,
    "max_import_rows": MAX_IMPORT_ROWS,
    "pause_writes": PAUSE_WRITES,
    "confirm_in_card_only": CONFIRM_IN_CARD_ONLY,
}

# How long one call applying a section of a setup plan runs before it stops, to be called again
# (see settings.plan_run_seconds): RUN_TIME_SHARE of the web server's request timeout, http_timeout
# in the site config (DEFAULT_HTTP_TIMEOUT, bench's default, when it isn't set), or of the AI
# client's cut-off for a tool call (Claude's), whichever is less. The rest is left for the change
# running when it stops.
DEFAULT_HTTP_TIMEOUT = 120
CLIENT_CALL_SECONDS = 240
RUN_TIME_SHARE = 0.75

# The lists in Crema Settings that keep data from the AI, and the rows new sites start with: install
# adds those the site has, once, as does a patch on sites that had the app before a list was added,
# and admins change the lists there (see crema/install.py).
# - Read-only DocTypes: the AI never creates, changes, submits, cancels or deletes their records.
#   The action layer's launch list.
# - Planner-only DocTypes: read-only too, but for users who may use the planner. Their records hold
#   code that runs in users' browsers or on the server.
# - Hidden DocTypes and fields: no tool returns them, even to users who can read them. These hold
#   live credentials in plain (non-Password) fields, and the MCP endpoint itself authenticates with
#   OAuth bearer tokens.
SETTINGS_LIST_DEFAULTS = {
    "read_only_doctypes": [{"document_type": doctype} for doctype in ("Salary Slip", "Payroll Entry", "Journal Entry")],
    "planner_only_doctypes": [{"document_type": doctype} for doctype in ("Client Script", "Server Script")],
    "hidden_doctypes": [
        {"document_type": doctype} for doctype in ("OAuth Bearer Token", "OAuth Authorization Code", "OAuth Client")
    ],
    "hidden_fields": [{"document_type": "User", "fieldname": "reset_password_key"}],
}

# The admin console: the page at CONSOLE_ROUTE (crema/www/crema.py) and its endpoints
# (crema/api/console/). The overview covers up to CONSOLE_MAX_DAYS days, as many as the action log
# keeps by default, and lists the CONSOLE_TOP_TOOLS most-called tools and the CONSOLE_RECENT_DENIALS
# latest refusals. The tools screen counts each tool's calls over the last CONSOLE_TOOL_STATS_DAYS.
CONSOLE_ROUTE = "/crema"
CONSOLE_MAX_DAYS = ACTION_LOG_RETENTION_DAYS
CONSOLE_DEFAULT_DAYS = 7
CONSOLE_TOP_TOOLS = 5
CONSOLE_RECENT_DENIALS = 5
CONSOLE_TOOL_STATS_DAYS = 7

# Background (prepared) reports that one user may have queued or running at once through the MCP.
MAX_QUEUED_REPORT_RUNS = 3

FILTER_OPERATORS = frozenset({"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "between", "is"})
