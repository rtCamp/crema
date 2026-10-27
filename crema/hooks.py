app_name = "crema"
app_title = "Crema"
app_publisher = "rtCamp"
app_description = "Crema MCP app for Frappe."
app_email = "frappe@rtcamp.com"
app_license = "GNU AFFERO GENERAL PUBLIC LICENSE (v3)"

# Apps
# ------------------

# Works on any Frappe site: no other app is required.
required_apps = []

# The admin console (crema/www/crema.py), on the apps page for users who may see any of its screens.
add_to_apps_screen = [
    {
        "name": "crema",
        "logo": "/assets/crema/logo.svg",
        "title": "Crema",
        "route": "/crema",
        "has_permission": "crema.api.console.permissions.has_app_permission",
    }
]

# The console is a single-page app: every path under /crema is its page, and its router shows the screen.
website_route_rules = [{"from_route": "/crema/<path:app_path>", "to_route": "crema"}]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/crema/css/crema.css"
# app_include_js = "/assets/crema/js/crema.js"

# include js, css files in header of web template
# web_include_css = "/assets/crema/css/crema.css"
# web_include_js = "/assets/crema/js/crema.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "crema/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "crema/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "crema.utils.jinja_methods",
# 	"filters": "crema.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "crema.install.before_install"
after_install = "crema.install.after_install"

# Migration
# ------------

after_migrate = "crema.migrate.after_migrate"

# Cache
# ------------

# Redis keys that hold state, not cache, so frappe.clear_cache() (bench clear-cache) keeps them:
# previews waiting for the user's confirmation (mcp/confirm.py) and approved plans (mcp/plans.py).
# crema:registry_version is left out on purpose: clearing it has every worker load the tools
# again (mcp/registry.py).
persistent_cache_keys = ["crema:confirmation:*", "crema:plan:*"]

# Uninstallation
# ------------

# before_uninstall = "crema.uninstall.before_uninstall"
# after_uninstall = "crema.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "crema.utils.before_app_install"
# Another app's standard skills (crema_skills) and tools are synced when it is installed.
after_app_install = ["crema.mcp.skills.after_app_change", "crema.mcp.registry.after_app_change"]

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "crema.utils.before_app_uninstall"
# ...and removed when it is uninstalled, apart from the skills an admin has edited and the tools
# switched off in Crema Settings.
after_app_uninstall = ["crema.mcp.skills.after_app_change", "crema.mcp.registry.after_app_change"]

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "crema.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# A setup plan, and its steps, are the planner's who made it, or shared with others: another planner
# may not read them, nor plant a change for its planner to apply with their own permissions.
permission_query_conditions = {
    "Crema Setup Plan": "crema.crema.doctype.crema_setup_plan.crema_setup_plan.get_permission_query_conditions",
    "Crema Setup Step": "crema.crema.doctype.crema_setup_step.crema_setup_step.get_permission_query_conditions",
}

has_permission = {
    "Crema Setup Plan": "crema.crema.doctype.crema_setup_plan.crema_setup_plan.has_permission",
    "Crema Setup Step": "crema.crema.doctype.crema_setup_step.crema_setup_step.has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"crema.tasks.all"
# 	],
# 	"daily": [
# 		"crema.tasks.daily"
# 	],
# 	"hourly": [
# 		"crema.tasks.hourly"
# 	],
# 	"weekly": [
# 		"crema.tasks.weekly"
# 	],
# 	"monthly": [
# 		"crema.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "crema.install.before_tests"

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
    # Also accept Claude Code's http://localhost sign-in callback; see crema/mcp/oauth.py.
    "frappe.integrations.oauth2.register_client": "crema.mcp.oauth.register_client",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "crema.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
before_request = ["crema.mcp.endpoint.route_mcp_requests"]
# after_request = ["crema.utils.after_request"]

# Job Events
# ----------
# before_job = ["crema.utils.before_job"]
# after_job = ["crema.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

auth_hooks = ["crema.mcp.auth.authenticate_mcp_request"]

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# Days to keep each log's rows. Log Settings deletes older ones daily, and System Managers can change
# the days there. Keep in step with ACTION_LOG_RETENTION_DAYS in utils/contants.py.
default_log_clearing_doctypes = {"Crema Action Log": 90}
# Log rows link to users and records, but must not stop them from being deleted.
ignore_links_on_delete = ["Crema Action Log"]

# MCP tools
# ---------

# This app's own tools are MCPTool classes in the modules OWN_TOOL_MODULES lists (mcp/registry.py).
# Other apps list theirs in crema_tools and crema_write_tools.

# MCP skills
# ----------

# Folders of standard skills, as .md files: the server instructions this app ships. Other apps can
# list theirs too. See mcp/skills.py.
crema_skills = ["crema/mcp_skills"]
