app_name = "rtcamp_mcp"
app_title = "rtCamp MCP"
app_publisher = "rtCamp"
app_description = "rtCamp MCP app for Frappe."
app_email = "frappe@rtcamp.com"
app_license = "GNU AFFERO GENERAL PUBLIC LICENSE (v3)"

# Apps
# ------------------

# Works on any Frappe site: no other app is required.
required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "rtcamp_mcp",
# 		"logo": "/assets/rtcamp_mcp/logo.png",
# 		"title": "rtCamp MCP",
# 		"route": "/rtcamp_mcp",
# 		"has_permission": "rtcamp_mcp.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/rtcamp_mcp/css/rtcamp_mcp.css"
# app_include_js = "/assets/rtcamp_mcp/js/rtcamp_mcp.js"

# include js, css files in header of web template
# web_include_css = "/assets/rtcamp_mcp/css/rtcamp_mcp.css"
# web_include_js = "/assets/rtcamp_mcp/js/rtcamp_mcp.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "rtcamp_mcp/public/scss/website"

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
# app_include_icons = "rtcamp_mcp/public/icons.svg"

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
# 	"methods": "rtcamp_mcp.utils.jinja_methods",
# 	"filters": "rtcamp_mcp.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "rtcamp_mcp.install.before_install"
after_install = "rtcamp_mcp.install.after_install"

# Migration
# ------------

after_migrate = "rtcamp_mcp.migrate.after_migrate"

# Cache
# ------------

# Redis keys that hold state, not cache, so frappe.clear_cache() (bench clear-cache) keeps them:
# previews waiting for the user's confirmation (mcp/confirm.py) and approved plans (mcp/plans.py).
# rtcamp_mcp:registry_version is left out on purpose: clearing it has every worker load the tools
# again (mcp/registry.py).
persistent_cache_keys = ["rtcamp_mcp:confirmation:*", "rtcamp_mcp:plan:*"]

# Uninstallation
# ------------

# before_uninstall = "rtcamp_mcp.uninstall.before_uninstall"
# after_uninstall = "rtcamp_mcp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "rtcamp_mcp.utils.before_app_install"
# Another app's standard skills (rtcamp_mcp_skills) are synced when it is installed.
after_app_install = "rtcamp_mcp.mcp.skills.after_app_change"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "rtcamp_mcp.utils.before_app_uninstall"
# ...and removed when it is uninstalled, apart from the ones an admin has edited.
after_app_uninstall = "rtcamp_mcp.mcp.skills.after_app_change"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "rtcamp_mcp.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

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
# 		"rtcamp_mcp.tasks.all"
# 	],
# 	"daily": [
# 		"rtcamp_mcp.tasks.daily"
# 	],
# 	"hourly": [
# 		"rtcamp_mcp.tasks.hourly"
# 	],
# 	"weekly": [
# 		"rtcamp_mcp.tasks.weekly"
# 	],
# 	"monthly": [
# 		"rtcamp_mcp.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "rtcamp_mcp.install.before_tests"

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
    # Also accept Claude Code's http://localhost sign-in callback; see rtcamp_mcp/mcp/oauth.py.
    "frappe.integrations.oauth2.register_client": "rtcamp_mcp.mcp.oauth.register_client",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "rtcamp_mcp.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
before_request = ["rtcamp_mcp.mcp.endpoint.route_mcp_requests"]
# after_request = ["rtcamp_mcp.utils.after_request"]

# Job Events
# ----------
# before_job = ["rtcamp_mcp.utils.before_job"]
# after_job = ["rtcamp_mcp.utils.after_job"]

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

auth_hooks = ["rtcamp_mcp.mcp.auth.authenticate_mcp_request"]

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
# Other apps list theirs in rtcamp_mcp_tools and rtcamp_mcp_write_tools.

# MCP skills
# ----------

# Folders of standard skills, as .md files: the server instructions this app ships. Other apps can
# list theirs too. See mcp/skills.py.
rtcamp_mcp_skills = ["rtcamp_mcp/mcp_skills"]
