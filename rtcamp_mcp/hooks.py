app_name = "rtcamp_mcp"
app_title = "rtCamp MCP"
app_publisher = "rtCamp"
app_description = "rtCamp MCP app for Frappe."
app_email = "frappe@rtcamp.com"
app_license = "GNU AFFERO GENERAL PUBLIC LICENSE (v3)"

# Apps
# ------------------

required_apps = ["erpnext", "hrms"]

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

# Uninstallation
# ------------

# before_uninstall = "rtcamp_mcp.uninstall.before_uninstall"
# after_uninstall = "rtcamp_mcp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "rtcamp_mcp.utils.before_app_install"
# after_app_install = "rtcamp_mcp.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "rtcamp_mcp.utils.before_app_uninstall"
# after_app_uninstall = "rtcamp_mcp.utils.after_app_uninstall"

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
    # Also accept Claude Code's http://localhost sign-in callback; see rtcamp_mcp/oauth.py.
    "frappe.integrations.oauth2.register_client": "rtcamp_mcp.oauth.register_client",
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
before_request = ["rtcamp_mcp.endpoint.route_mcp_requests"]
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

auth_hooks = ["rtcamp_mcp.auth.authenticate_mcp_request"]

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# MCP tools
# ---------

# This app's tools that change data, served like the ones other apps list here: only to users with
# the MCP Write User role, each call checked again, then by Frappe's own permission checks.
rtcamp_mcp_write_tools = [
    "rtcamp_mcp.mcp.write_tools.add_comment",
    "rtcamp_mcp.mcp.write_tools.assign_to",
    "rtcamp_mcp.mcp.write_tools.remove_assignment",
    "rtcamp_mcp.mcp.write_tools.complete_assignment",
    "rtcamp_mcp.mcp.write_tools.add_tag",
    "rtcamp_mcp.mcp.write_tools.remove_tag",
    "rtcamp_mcp.mcp.write_tools.mark_notifications_read",
]
