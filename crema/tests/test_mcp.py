"""Read-only MCP server: who may connect, what each user sees, and that nothing can be written.

Each tool call commits whatever is pending before it starts its READ ONLY transaction, so the
fixtures are committed in setUpClass and deleted again by a class cleanup.
"""

import functools
import importlib
import json
import pkgutil
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.model.meta import Meta
from frappe.tests import IntegrationTestCase
from frappe.utils import now
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request, Response

import crema
from crema.install import create_mcp_roles
from crema.mcp import handle_mcp
from crema.mcp import settings as settings_module
from crema.mcp.access import (
    check_mcp_access,
    read_only_transaction,
    whitelist_for_permission,
    whitelist_for_roles,
)
from crema.mcp.registry import build_server, get_server, load_tools
from crema.mcp.server import MCPServer
from crema.mcp.skills import load_skills
from crema.mcp.tool import MCPTool
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    APP_TOOLS_HOOK,
    APP_WRITE_TOOLS_HOOK,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
)

READER = "mcp-reader@example.com"
WRITER = "mcp-writer@example.com"
# May read Prepared Reports, so may start background runs, but not other users' records.
PREPARER = "mcp-preparer@example.com"
OUTSIDER = "mcp-outsider@example.com"
TODO_PREFIX = "crema test"
SAMPLE_APP_TOOLS = "crema.tests.sample_app_tools"

TOOLS = {
    "get_current_user",
    "list_doctypes",
    "describe_doctype",
    "list_documents",
    "count_documents",
    "search_documents",
    "get_document",
    "list_reports",
    "describe_report",
    "run_report",
    "list_report_runs",
    "get_user_defaults",
    "aggregate_documents",
    "get_linked_documents",
    "get_document_history",
    "global_search",
    "get_tree",
    "get_skill",
    "get_workflow_actions",
    "get_pending_approvals",
    # Only the approval card calls them: MCP Apps clients hide them from the AI.
    "discard_confirmation",
    "get_plan_progress",
}
# This app's tools that change data, which users who may write get as well.
WRITE_TOOLS = {
    "add_comment",
    "assign_to",
    "remove_assignment",
    "complete_assignment",
    "add_tag",
    "remove_tag",
    "mark_notifications_read",
    "create_document",
    "update_document",
    "submit_document",
    "cancel_document",
    "delete_document",
    "apply_workflow_action",
    "undo_change",
    "start_plan",
    "run_plan",
}


def rpc(server: MCPServer, method: str, params: dict | None = None) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    request = Request(EnvironBuilder(method="POST", json=body).get_environ())
    return json.loads(server.handle(request, Response()).get_data())


def app_endpoints() -> dict:
    """Every whitelisted function this app defines, by the /api/method/ path it is served at.

    Found the way Frappe resolves a path, by module attribute, so endpoints are found whatever
    decorators wrap them. Frappe's own endpoints that a module imports, such as
    get_user_permissions, are left out: Frappe serves them at their own path anyway, with its own
    checks.
    """
    endpoints = {}
    for module_info in pkgutil.walk_packages(crema.__path__, "crema."):
        if ".tests" in module_info.name:
            continue
        module = importlib.import_module(module_info.name)
        for attribute, value in vars(module).items():
            if callable(value) and value in frappe.whitelisted and not value.__module__.startswith("frappe."):
                endpoints[f"{module_info.name}.{attribute}"] = value
    return endpoints


@functools.cache
def own_server(may_write: bool = False) -> MCPServer:
    """This app's own tools alone, whatever the site's hooks list, as a user who may only read (or
    who may write), and may not use the planner, gets them, with the site's skills."""
    tools = [tool for tool in load_tools((), ()) if (may_write or not tool.writes) and not tool.planner]
    return build_server(tools, load_skills())


def call_tool(tool: str, server: MCPServer | None = None, **arguments) -> dict:
    return rpc(server or own_server(), "tools/call", {"name": tool, "arguments": arguments})["result"]


def confirmed_call(tool: str, server: MCPServer | None = None, **arguments) -> dict:
    """Call a tool that changes data as a client does once the user has confirmed its preview: once
    for the preview and its token, then again with the token. A failed preview is returned as is."""
    preview = call_tool(tool, server, **arguments)
    if preview.get("isError"):
        return preview
    return call_tool(tool, server, **arguments, confirmation_token=preview["structuredContent"]["confirmation_token"])


def last_call_log(user: str = "Administrator") -> dict:
    """The newest Crema Action Log row of `user`'s calls."""
    return frappe.get_all(
        ACTION_LOG_DOCTYPE,
        filters={"user": user},
        fields=[
            "tool",
            "kind",
            "user",
            "result",
            "gate",
            "confirmation",
            "ref_doctype",
            "ref_name",
            "message",
            "arguments",
        ],
        order_by="creation desc",
        limit=1,
    )[0]


def delete_call_logs(since: str, users: tuple[str, ...]) -> None:
    """Delete the Crema Action Log rows of `users`' calls since `since`: tool calls commit them."""
    frappe.db.delete(ACTION_LOG_DOCTYPE, {"creation": (">=", since), "user": ("in", users)})
    frappe.db.commit()  # nosemgrep


def tool_names(server: MCPServer) -> set[str]:
    return {tool["name"] for tool in rpc(server, "tools/list")["result"]["tools"]}


@contextmanager
def hooked_tools(*names: str, write: tuple[str, ...] = ()):
    """Have get_server load the tools afresh, as if the site's apps listed these paths in
    sample_app_tools in their crema_tools hook, and those in `write` in crema_write_tools.
    An empty name stands for the module itself."""
    paths = {
        APP_TOOLS_HOOK: [f"{SAMPLE_APP_TOOLS}.{name}".rstrip(".") for name in names],
        APP_WRITE_TOOLS_HOOK: [f"{SAMPLE_APP_TOOLS}.{name}".rstrip(".") for name in write],
    }
    get_hooks = frappe.get_hooks

    def hooks(hook=None, *args, **kwargs):
        return paths[hook] if hook in paths else get_hooks(hook, *args, **kwargs)

    with patch("frappe.get_hooks", side_effect=hooks), patch.dict("crema.mcp.registry._registries", clear=True):
        yield


class TestMCP(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (READER, WRITER, PREPARER, OUTSIDER, "Administrator"))

        create_mcp_roles()
        make_user(READER, [MCP_USER_ROLE])
        make_user(WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(PREPARER, [MCP_USER_ROLE, "Prepared Report User"])
        make_user(OUTSIDER, [])
        todo = make_todo(READER)
        cls.reader_todo, cls.admin_todo = todo.name, make_todo("Administrator").name
        # An edit and a comment, for the history tool. Frappe skips versions in tests unless asked.
        todo.description += " (edited)"
        todo.save(ignore_permissions=True, ignore_version=False)
        todo.add_comment("Comment", f"{TODO_PREFIX} comment")
        # Tool calls only see committed data (see the module docstring).
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        todos = frappe.get_all("ToDo", {"description": ["like", f"{TODO_PREFIX}%"]}, pluck="name")
        if todos:
            frappe.db.delete("Version", {"ref_doctype": "ToDo", "docname": ("in", todos)})
            frappe.db.delete("Comment", {"reference_doctype": "ToDo", "reference_name": ("in", todos)})
        for name in todos:
            frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
        for email in (READER, WRITER, PREPARER, OUTSIDER):
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
            for contact in frappe.get_all("Contact", {"email_id": email}, pluck="name"):
                frappe.delete_doc("Contact", contact, force=True, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def tool_data(self, tool: str, **arguments) -> dict:
        result = call_tool(tool, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def tool_error(self, tool: str, **arguments) -> str:
        result = call_tool(tool, **arguments)
        self.assertTrue(result.get("isError"), f"{tool} should have failed")
        return result["content"][0]["text"]

    # Access

    def test_guest_is_asked_to_log_in(self):
        # Guests must reach the endpoint's own check, which answers 401 so clients start OAuth.
        self.assertIn(handle_mcp, frappe.guest_methods)
        frappe.set_user("Guest")
        self.assertRaises(frappe.AuthenticationError, check_mcp_access)
        self.assertRaises(frappe.AuthenticationError, handle_mcp)

    def test_user_without_mcp_role_is_rejected_at_endpoint_and_tool(self):
        frappe.set_user(OUTSIDER)
        self.assertRaises(frappe.PermissionError, handle_mcp)
        self.assertIn(MCP_USER_ROLE, self.tool_error("list_documents", doctype="ToDo"))
        logged = last_call_log(OUTSIDER)
        self.assertEqual((logged["result"], logged["gate"]), ("Denied", "MCP access"))

    def test_disabled_user_is_rejected(self):
        frappe.set_user(READER)
        with patch("frappe.get_cached_value", return_value=0):
            self.assertRaises(frappe.PermissionError, check_mcp_access)

    def test_administrator_does_not_need_the_mcp_role(self):
        with patch("frappe.get_roles", return_value=[]):
            check_mcp_access("Administrator")

    def test_mcp_user_is_allowed(self):
        frappe.set_user(READER)
        data = self.tool_data("get_current_user")
        self.assertEqual(data["user"], READER)
        self.assertIn(MCP_USER_ROLE, data["roles"])

    # Read-only

    def test_only_read_only_tools_are_listed(self):
        tools = rpc(own_server(), "tools/list")["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, TOOLS)
        for tool in tools:
            # run_report can start a background run of a prepared report, so it does not claim to
            # be read-only, although its own database access is.
            self.assertEqual(tool["annotations"]["readOnlyHint"], tool["name"] != "run_report", tool["name"])
            self.assertFalse(tool["annotations"]["destructiveHint"], tool["name"])

    def test_write_tools_do_not_exist(self):
        for name in ("insert_document", "update_document", "delete_document", "set_value"):
            self.assertIn("not found", self.tool_error(name, doctype="ToDo"))

    def test_write_inside_a_tool_is_rejected(self):
        class SneakyWrite(MCPTool):
            """A read tool that tries to write."""

            name = "sneaky_write"

            def execute(self):
                frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} sneaky"}).insert()

        result = call_tool("sneaky_write", server=build_server([SneakyWrite()]))
        self.assertTrue(result["isError"])
        self.assertIn("read-only", result["content"][0]["text"])
        self.assertFalse(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} sneaky"}))

    def test_commit_inside_read_only_transaction_stays_read_only(self):
        with self.assertRaises(frappe.PermissionError), read_only_transaction():
            frappe.db.commit()  # nosemgrep
            frappe.db.sql("update `tabToDo` set description = description where name = %s", (self.reader_todo,))

    def test_writes_work_again_after_read_only_transaction(self):
        with read_only_transaction():
            pass
        self.assertFalse(frappe.flags.read_only)
        make_todo("Administrator")
        frappe.db.rollback()

    def test_permission_bypass_arguments_are_rejected(self):
        frappe.set_user(READER)
        error = self.tool_error("list_documents", doctype="ToDo", ignore_permissions=True)
        self.assertIn("Invalid arguments", error)

    # Permission-filtered results

    def test_list_documents_returns_only_permitted_rows(self):
        frappe.set_user(READER)
        data = self.tool_data("list_documents", doctype="ToDo", filters={"description": ["like", f"{TODO_PREFIX}%"]})
        self.assertEqual([row["name"] for row in data["data"]], [self.reader_todo])

    def test_count_documents_counts_only_permitted_rows(self):
        filters = [["description", "like", f"{TODO_PREFIX}%"]]
        self.assertEqual(self.tool_data("count_documents", doctype="ToDo", filters=filters)["count"], 2)
        frappe.set_user(READER)
        self.assertEqual(self.tool_data("count_documents", doctype="ToDo", filters=filters)["count"], 1)

    def test_search_documents_returns_only_permitted_rows(self):
        frappe.set_user(READER)
        data = self.tool_data("search_documents", doctype="ToDo", text=TODO_PREFIX)
        self.assertEqual([row["name"] for row in data["data"]], [self.reader_todo])

    def test_get_document_checks_document_permission(self):
        frappe.set_user(READER)
        self.assertEqual(
            self.tool_data("get_document", doctype="ToDo", name=self.reader_todo)["data"]["name"], self.reader_todo
        )
        self.assertIn("permission", self.tool_error("get_document", doctype="ToDo", name=self.admin_todo))

    def test_every_endpoint_of_the_app_is_gated_by_role(self):
        # Gated by Crema's roles (whitelist_for_roles), or, for the admin console's, by permissions on
        # the DocTypes it shows (whitelist_for_permission).
        # The two endpoints that can't require a role, because they answer before anyone signs in.
        open_endpoints = {
            # OAuth clients register before sign-in; it is rate-limited (crema/mcp/oauth.py).
            "crema.mcp.oauth.register_client",
            # Lets guests through only to answer 401, which starts OAuth sign-in; check_mcp_access
            # then requires the Crema User role for everything else.
            "crema.mcp.handle_mcp",
        }
        endpoints = app_endpoints()
        self.assertTrue(open_endpoints <= set(endpoints), set(endpoints))
        for path, fn in endpoints.items():
            if path not in open_endpoints:
                gated = getattr(fn, "required_roles", None) or getattr(fn, "required_permissions", None)
                self.assertTrue(gated, f"{path} is not gated by role or permission")

    def test_an_endpoint_for_roles_refuses_everyone_else(self):
        @whitelist_for_roles(MCP_USER_ROLE, MCP_WRITE_ROLE, methods=["POST"])
        def endpoint() -> str:
            return "ran"

        self.assertIn(endpoint, frappe.whitelisted)
        self.assertEqual(endpoint.required_roles, (MCP_USER_ROLE, MCP_WRITE_ROLE))
        frappe.set_user(WRITER)
        self.assertEqual(endpoint(), "ran")
        frappe.set_user(READER)  # Crema User alone: refused before the endpoint runs
        self.assertRaises(frappe.PermissionError, endpoint)

    def test_an_endpoint_for_permissions_refuses_everyone_else(self):
        permissions = (("ToDo", "read"), ("Crema Settings", "write"))

        @whitelist_for_permission(*permissions, methods=["POST"])
        def endpoint() -> str:
            return "ran"

        self.assertIn(endpoint, frappe.whitelisted)
        self.assertEqual(endpoint.required_permissions, permissions)
        self.assertEqual(endpoint(), "ran")
        frappe.set_user(WRITER)  # every permission is needed: refused before the endpoint runs
        self.assertRaises(frappe.PermissionError, endpoint)

    def test_clients_are_told_how_to_read(self):
        instructions = rpc(own_server(), "initialize", {"clientInfo": {"name": "test"}})["result"]["instructions"]
        for rule in (
            "call get_user_defaults first",
            "rather than guessing names",
            "Quote the numbers tools return",
            "give the form_url get_document returns next to the record's data, never a field of the record",
            "tell them only that they are not allowed, without suggesting workarounds",
            "They only read, apart from any listed at the end as changing data.",
            "If no tool does what the user asks",
        ):
            self.assertIn(rule, instructions)

    def test_get_document_links_to_the_record(self):
        frappe.set_user(READER)
        data = self.tool_data("get_document", doctype="ToDo", name=self.reader_todo)
        self.assertEqual(data["form_url"], frappe.utils.get_url_to_form("ToDo", self.reader_todo))
        self.assertTrue(data["form_url"].endswith(f"/todo/{self.reader_todo}"))

        frappe.set_user("Administrator")
        settings = self.tool_data("get_document", doctype="System Settings")
        self.assertTrue(settings["form_url"].endswith("/system-settings"))

    def test_a_field_called_form_url_stays_in_the_data_apart_from_the_link(self):
        frappe.set_user(READER)
        todo = frappe.get_doc("ToDo", self.reader_todo)
        fields = {**todo.as_dict(), "form_url": "https://example.com/not-the-erp"}
        with (
            patch("crema.mcp.tools.documents.get_readable_doc", return_value=todo),
            patch.object(todo, "as_dict", return_value=fields),
        ):
            result = self.tool_data("get_document", doctype="ToDo", name=self.reader_todo)
        self.assertEqual(result["form_url"], frappe.utils.get_url_to_form("ToDo", self.reader_todo))
        self.assertEqual(result["data"]["form_url"], "https://example.com/not-the-erp")
        self.assertEqual((result["doctype"], result["name"]), ("ToDo", self.reader_todo))

    def test_unreadable_doctype_is_refused(self):
        frappe.set_user(READER)
        for tool in ("list_documents", "count_documents", "describe_doctype"):
            self.assertIn("permission", self.tool_error(tool, doctype="Role Profile"))
        names = [d["name"] for d in self.tool_data("list_doctypes", search="Role Profile")["doctypes"]]
        self.assertNotIn("Role Profile", names)
        self.assertIn("ToDo", [d["name"] for d in self.tool_data("list_doctypes", search="ToDo")["doctypes"]])

    def test_select_permission_exposes_only_search_fields(self):
        frappe.set_user(READER)
        with patch("frappe.only_has_select_perm", return_value=True):
            rows = self.tool_data("list_documents", doctype="ToDo", fields=["*"], filters={"name": self.reader_todo})
            self.assertIn("description", rows["data"][0])
            self.assertNotIn("allocated_to", rows["data"][0])
            self.tool_error("list_documents", doctype="ToDo", fields=["allocated_to"])

    def test_fields_above_users_permlevel_are_refused(self):
        with patch.object(Meta, "get_permlevel_access", return_value=[0]):
            self.tool_error("list_documents", doctype="User", fields=["api_key"])
            self.tool_error("list_documents", doctype="User", filters={"api_key": "x"})
            self.tool_error("list_documents", doctype="User", order_by="api_key desc")
            fields = {f["fieldname"] for f in self.tool_data("describe_doctype", doctype="User")["fields"]}
            self.assertNotIn("api_key", fields)
            self.assertIn("email", fields)

    def test_credential_doctypes_and_fields_are_hidden_as_new_sites_start(self):
        self.assertIn("not available", self.tool_error("list_documents", doctype="OAuth Bearer Token"))
        self.assertNotIn(
            "reset_password_key", self.tool_data("get_document", doctype="User", name="Administrator")["data"]
        )
        self.tool_error("list_documents", doctype="User", fields=["reset_password_key"])

    def test_admins_choose_the_doctypes_and_fields_hidden(self):
        with mcp_lists(
            hidden_doctypes=[{"document_type": "ToDo"}], hidden_fields=[{"document_type": "User", "fieldname": "bio"}]
        ):
            self.assertIn("not available", self.tool_error("list_documents", doctype="ToDo"))
            doctypes = self.tool_data("list_doctypes", search="ToDo")["doctypes"]
            self.assertNotIn("ToDo", [doctype["name"] for doctype in doctypes])
            self.assertNotIn("bio", self.tool_data("get_document", doctype="User", name="Administrator")["data"])
            self.tool_error("list_documents", doctype="User", fields=["bio"])
        # Only what the lists hold: nothing is hidden in code.
        with mcp_lists():
            self.assertIn(
                "OAuth Bearer Token", [d["name"] for d in self.tool_data("list_doctypes", search="OAuth")["doctypes"]]
            )
            self.assertIn(
                "reset_password_key", self.tool_data("get_document", doctype="User", name="Administrator")["data"]
            )

    def test_sql_in_arguments_is_refused(self):
        self.tool_error("list_documents", doctype="ToDo", fields=["count(*)"])
        self.tool_error("list_documents", doctype="ToDo", fields=["name from `tabUser` --"])
        self.tool_error("list_documents", doctype="ToDo", filters=[["1=1) or (1", "=", "1"]])
        self.tool_error("list_documents", doctype="ToDo", filters=[["name", "regexp", ".*"]])
        self.tool_error("list_documents", doctype="ToDo", order_by="name; drop table `tabToDo`")

    def test_results_are_plain_json(self):
        data = self.tool_data("get_document", doctype="ToDo", name=self.reader_todo)["data"]
        self.assertIsInstance(data["creation"], str)

    # Reports

    def report_names(self) -> set[str]:
        return {r["report"] for r in self.tool_data("list_reports", search="ToDo", limit=100)["reports"]}

    def test_reports_follow_report_roles(self):
        self.assertIn("ToDo", self.report_names())

        # The ToDo report is restricted to System Manager.
        frappe.set_user(READER)
        self.assertNotIn("ToDo", self.report_names())
        self.assertIn("access", self.tool_error("run_report", report="ToDo"))
        self.assertIn("access", self.tool_error("describe_report", report="ToDo"))

    def test_run_report_returns_columns_rows_and_total_row(self):
        data = self.tool_data(
            "run_report", report="Database Storage Usage By Tables", columns=["table", "size"], limit=3
        )
        self.assertEqual([c["fieldname"] for c in data["columns"]], ["table", "size"])
        self.assertLessEqual(len(data["rows"]), 3)
        self.assertEqual(data["total_row"]["table"], "Total")

    def test_report_builder_reports_point_to_list_documents(self):
        self.assertIn("list_documents", self.tool_error("run_report", report="Document Share Report"))

    def test_unknown_report_filters_are_refused(self):
        error = self.tool_error("run_report", report="ToDo", filters={"business_unit": ["Jupiter"]})
        self.assertIn("Unknown filters", error)

    def test_report_filter_values_are_checked(self):
        self.assertIn("quotes", self.tool_error("run_report", report="ToDo", filters={"status": "x' or 1=1 --"}))

    def test_run_now_runs_a_background_report_directly(self):
        not_prepared = {"prepared_report": True, "doc": None}
        with (
            background_report(stored=None),
            patch("crema.mcp.reports.run_query_report", return_value=not_prepared) as run,
        ):
            self.tool_data("run_report", report="ToDo")
            self.assertFalse(run.call_args.kwargs["ignore_prepared_report"])
            self.tool_data("run_report", report="ToDo", run_now=True)
            self.assertTrue(run.call_args.kwargs["ignore_prepared_report"])

    # Analytics

    def test_aggregate_counts_only_permitted_rows(self):
        filters = {"description": ["like", f"{TODO_PREFIX}%"]}
        groups = self.tool_data("aggregate_documents", doctype="ToDo", group_by=["status"], filters=filters)["groups"]
        self.assertEqual(sum(g["count"] for g in groups), 2)
        frappe.set_user(READER)
        groups = self.tool_data("aggregate_documents", doctype="ToDo", group_by=["status"], filters=filters)["groups"]
        self.assertEqual(sum(g["count"] for g in groups), 1)

    def test_aggregate_groups_by_month(self):
        data = self.tool_data(
            "aggregate_documents",
            doctype="ToDo",
            date_field="creation",
            interval="month",
            filters={"description": ["like", f"{TODO_PREFIX}%"]},
        )
        self.assertEqual([(g["period"], g["count"]) for g in data["groups"]], [(frappe.utils.today()[:7], 2)])

    def test_aggregate_validates_its_arguments(self):
        self.assertIn("numeric", self.tool_error("aggregate_documents", doctype="ToDo", metrics=["sum:description"]))
        self.assertIn("order_by", self.tool_error("aggregate_documents", doctype="ToDo", order_by="count; drop"))
        self.assertIn("together", self.tool_error("aggregate_documents", doctype="ToDo", interval="month"))
        with patch.object(Meta, "get_permlevel_access", return_value=[]):
            self.tool_error("aggregate_documents", doctype="User", group_by=["api_key"])

    def test_aggregates_never_take_a_masked_field(self):
        # Its values would come back under the aggregate's names, which Frappe doesn't mask.
        with masked("ToDo", "date", "status"):
            for arguments in (
                {"metrics": ["max:date"]},
                {"date_field": "date", "interval": "month"},
                {"group_by": ["status"]},
            ):
                self.assertIn("permission", self.tool_error("aggregate_documents", doctype="ToDo", **arguments))
            filters = {"description": ["like", f"{TODO_PREFIX}%"]}
            groups = self.tool_data("aggregate_documents", doctype="ToDo", filters=filters)["groups"]
        self.assertEqual(groups, [{"count": 2}])

    def test_user_defaults(self):
        self.assertEqual(self.tool_data("get_user_defaults")["today"], frappe.utils.today())

    # Context

    def test_history_shows_changes_comments_and_hides_unreadable_fields(self):
        frappe.set_user(READER)
        history = self.tool_data("get_document_history", doctype="ToDo", name=self.reader_todo)
        changed = [f["field"] for change in history["changes"] for f in change["fields"]]
        self.assertIn("description", changed)
        self.assertIn(f"{TODO_PREFIX} comment", [c["text"] for c in history["comments"]])

        with patch.object(Meta, "get_permlevel_access", return_value=[]):
            history = self.tool_data("get_document_history", doctype="ToDo", name=self.reader_todo)
        self.assertNotIn("description", [f["field"] for change in history["changes"] for f in change["fields"]])

        # A masked field's changes are shown masked, as the field is on the form.
        with masked("ToDo", "description"):
            history = self.tool_data("get_document_history", doctype="ToDo", name=self.reader_todo)
        values = [
            value
            for change in history["changes"]
            for field in change["fields"]
            if field["field"] == "description"
            for value in (field["from"], field["to"])
            if value
        ]
        self.assertTrue(values)
        self.assertEqual(set(values), {"XXXXXXXX"})

    def test_context_tools_check_document_permission(self):
        frappe.set_user(READER)
        self.assertIn("connections", self.tool_data("get_linked_documents", doctype="ToDo", name=self.reader_todo))
        for tool in ("get_linked_documents", "get_document_history"):
            self.assertIn("permission", self.tool_error(tool, doctype="ToDo", name=self.admin_todo))

    def test_global_search_needs_three_characters(self):
        self.assertIn("3 characters", self.tool_error("global_search", text="ab"))

    def test_tree(self):
        self.assertIsInstance(self.tool_data("get_tree", doctype="Department")["nodes"], list)
        self.assertIn("not a tree", self.tool_error("get_tree", doctype="ToDo"))

    # Tools from other apps

    def test_endpoint_loads_every_apps_hooks(self):
        # Some apps patch other apps' functions when their hooks module is imported.
        with (
            patch("crema.mcp.frappe.get_module") as get_module,
            patch("crema.mcp.get_server") as server,  # so no HTTP request is needed
        ):
            handle_mcp()
        imported = {call.args[0] for call in get_module.call_args_list}
        self.assertEqual(imported, {f"{app}.hooks" for app in frappe.get_installed_apps()})
        server.return_value.handle.assert_called_once()

    def test_other_apps_add_tools_through_their_hooks(self):
        with hooked_tools("open_todos", "add_todo"):
            server = get_server()
            self.assertIs(get_server(), server)  # built once
        tools = {tool["name"]: tool for tool in rpc(server, "tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), TOOLS | WRITE_TOOLS | {"open_todos", "add_todo"})
        open_todos = tools["open_todos"]
        self.assertEqual(open_todos["description"], "ToDos the user may see that are still open.")
        self.assertEqual(open_todos["inputSchema"]["properties"]["limit"]["description"], "Most ToDos to return.")
        self.assertEqual(open_todos["annotations"]["title"], "Open Todos")
        self.assertTrue(open_todos["annotations"]["readOnlyHint"])

        # They run like this app's own tools: with the user's permissions, read-only, for Crema Users.
        frappe.set_user(READER)
        todos = call_tool("open_todos", server=server, limit=50)["structuredContent"]["todos"]
        self.assertIn(self.reader_todo, todos)
        self.assertNotIn(self.admin_todo, todos)
        added = call_tool("add_todo", server=server, description=f"{TODO_PREFIX} from another app")
        self.assertIn("read-only", added["content"][0]["text"])
        self.assertFalse(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} from another app"}))
        bypass = call_tool("open_todos", server=server, ignore_permissions=1)
        self.assertIn("Invalid arguments", bypass["content"][0]["text"])
        frappe.set_user(OUTSIDER)
        self.assertIn(MCP_USER_ROLE, call_tool("open_todos", server=server)["content"][0]["text"])

        # A site has only the tools its own apps list (here for OUTSIDER, who may not write).
        with hooked_tools("add_todo"):
            self.assertEqual(tool_names(get_server()), TOOLS | {"add_todo"})
        with hooked_tools():
            self.assertEqual(tool_names(get_server()), TOOLS)

    def test_other_apps_add_write_tools_for_users_who_may_write(self):
        with hooked_tools("open_todos", "AddTodo", "AddTodoThenFail"):
            frappe.set_user(READER)
            reader_server = get_server()
            frappe.set_user(WRITER)
            server = get_server()
        self.assertEqual(tool_names(reader_server), TOOLS | {"open_todos"})  # Crema User alone only reads
        tools = {tool["name"]: tool for tool in rpc(server, "tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), TOOLS | WRITE_TOOLS | {"open_todos", "add_todo", "add_todo_then_fail"})
        add_todo = tools["add_todo"]
        self.assertTrue(add_todo["description"].startswith("Add a ToDo."))  # as the app wrote it
        self.assertFalse(add_todo["annotations"]["readOnlyHint"])
        self.assertFalse(add_todo["annotations"]["destructiveHint"])

        # The instructions name the tools that change data, for those who get them.
        def instructions(server):
            return rpc(server, "initialize", {"clientInfo": {"name": "test"}})["result"]["instructions"]

        for rule in (
            f"Tools that change data: {', '.join(sorted(WRITE_TOOLS, key=list(tools).index))}, add_todo, "
            "add_todo_then_fail. Before calling one",
            "ask the user in one message for any other required value they haven't given",
            "never make up a value",
            "Called without confirmation_token, it changes nothing and returns a preview",
            "wait for a clear yes",
            "never confirm for them",
            "If they want something changed, call it again without the token, with the new values",
            "the user may confirm or cancel it there instead: you are then told what they chose",
            "If it lists problems with values, fix them or ask the user",
            "When a request takes two or more changes, propose them all as one plan with start_plan",
            "Once the user approves it, call run_plan once with its plan_id",
            "but for one that submits, cancels or deletes, or takes a workflow action, which run_plan previews",
        ):
            self.assertIn(rule, instructions(server))
        self.assertNotIn("Tools that change data", instructions(reader_server))
        # Only planners have two kinds of plan to tell apart.
        self.assertNotIn("two kinds of plan", instructions(server))

        # A call that succeeds is committed...
        added = confirmed_call("add_todo", server=server, description=f"{TODO_PREFIX} written")
        self.assertEqual(
            {key: last_call_log(WRITER)[key] for key in ("tool", "kind", "result")},
            {"tool": "add_todo", "kind": "write", "result": "Success"},
        )
        frappe.db.rollback()  # the log row too: the request would commit it
        self.assertTrue(frappe.db.exists("ToDo", added["structuredContent"]["name"]))
        # ...and one that fails leaves nothing behind but its log row, though Frappe commits the request.
        failed = confirmed_call("add_todo_then_fail", server=server, description=f"{TODO_PREFIX} half-written")
        self.assertIn("Something went wrong after the ToDo was added", failed["content"][0]["text"])
        self.assertFalse(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} half-written"}))
        logged = last_call_log(WRITER)
        self.assertEqual((logged["tool"], logged["result"]), ("add_todo_then_fail", "Error"))
        self.assertEqual(logged["message"], "Something went wrong after the ToDo was added")

        # Users who may not write are told only that, even when they reach the tool.
        frappe.set_user(READER)
        refused = call_tool("add_todo", server=server, description=f"{TODO_PREFIX} refused")
        self.assertEqual(
            refused["content"][0]["text"],
            "Error calling tool 'add_todo': You are not allowed to create or change records through the AI assistant.",
        )
        self.assertFalse(frappe.db.exists("ToDo", {"description": f"{TODO_PREFIX} refused"}))
        logged = last_call_log(READER)
        self.assertEqual((logged["tool"], logged["result"], logged["gate"]), ("add_todo", "Denied", "Write access"))

    def test_a_hooked_tool_that_cannot_be_added_is_left_out_and_logged(self):
        bad = ("get_document", "undocumented", "NOT_A_TOOL", "missing")
        with hooked_tools("open_todos", *bad, "open_todos"), patch("frappe.log_error") as log_error:
            server = get_server()
        self.assertEqual(tool_names(server), TOOLS | WRITE_TOOLS | {"open_todos"})
        self.assertEqual(
            [call.args[0] for call in log_error.call_args_list],
            [f"MCP tool {SAMPLE_APP_TOOLS}.{name} was not added" for name in bad],
        )
        # This app's own get_document is still the one that runs.
        result = call_tool("get_document", server=server, doctype="ToDo", name=self.admin_todo)
        self.assertEqual(result["structuredContent"]["data"]["name"], self.admin_todo)

    # Guard rails and logging

    def test_a_background_report_without_a_stored_run_is_started(self):
        with background_report(stored=None) as enqueue:
            data = self.tool_data("run_report", report="ToDo")
        self.assertEqual((data["status"], data["filters"]), ("queued", {}))
        self.assertIn("call run_report again with the same filters", data["message"])
        self.assertEqual(enqueue.call_args.kwargs["report_name"], "ToDo")

    def test_a_stored_run_is_returned_and_refresh_starts_a_new_one(self):
        stored = frappe._dict(name="stored-run-1", modified="2026-09-29 10:00:00")
        with background_report(stored=stored) as enqueue:
            data = self.tool_data("run_report", report="ToDo")
            self.assertEqual((data["stored_run"], data["rows"]), ("stored-run-1", [{"name": "A"}]))
            enqueue.assert_not_called()

            self.assertEqual(self.tool_data("run_report", report="ToDo", refresh=True)["status"], "queued")
            enqueue.assert_called_once()

    def test_refresh_refuses_link_filter_values_the_user_may_not_read(self):
        # Frappe's query_report.run refuses them before running a report, on the other paths. A refresh
        # queues a background run without going through it, so it must refuse them as well.
        user_filter = {"fieldname": "user", "fieldtype": "Link", "options": "User", "label": "User"}
        filters = {"user": "Administrator"}
        with (
            background_report(stored=None) as enqueue,
            patch("crema.mcp.reports.get_report_filters", return_value=([user_filter], False)),
        ):
            frappe.set_user(PREPARER)
            message = self.tool_error("run_report", report="ToDo", filters=filters, refresh=True)
            self.assertIn("You do not have permission to access User: Administrator", message)
            enqueue.assert_not_called()

            frappe.set_user("Administrator")
            self.assertEqual(
                self.tool_data("run_report", report="ToDo", filters=filters, refresh=True)["status"], "queued"
            )
            enqueue.assert_called_once()

    def test_slow_queries_are_stopped(self):
        before = frappe.db.sql("select @@session.max_statement_time")[0][0]
        with mcp_settings(max_statement_seconds=1):
            with self.assertRaises(frappe.QueryTimeoutError), read_only_transaction():
                frappe.db.sql("select sleep(3)")
        self.assertEqual(frappe.db.sql("select @@session.max_statement_time")[0][0], before)

    def test_page_limits_come_from_mcp_settings(self):
        filters = {"description": ["like", f"{TODO_PREFIX}%"]}
        with mcp_settings(default_page_length=1, max_page_length=1):
            for limit in (None, 50):
                arguments = {"limit": limit} if limit else {}
                data = self.tool_data("list_documents", doctype="ToDo", filters=filters, **arguments)
                self.assertEqual((len(data["data"]), data["has_more"]), (1, True), limit)

    def test_report_rows_come_from_mcp_settings(self):
        report = "Database Storage Usage By Tables"
        with mcp_settings(max_report_rows=2):
            self.assertEqual(len(self.tool_data("run_report", report=report)["rows"]), 2)
            self.assertEqual(len(self.tool_data("run_report", report=report, limit=1)["rows"]), 1)
            self.assertEqual(len(self.tool_data("run_report", report=report, limit=10)["rows"]), 2)

    def test_tool_calls_are_logged(self):
        self.tool_data("get_current_user")
        logged = last_call_log()
        self.assertEqual(
            {key: logged[key] for key in ("tool", "kind", "result", "gate", "message")},
            {"tool": "get_current_user", "kind": "read", "result": "Success", "gate": "", "message": None},
        )

        # An error, with its message and the record it was about.
        self.tool_error("run_report", report="ToDo", stored_run="missing")
        logged = last_call_log()
        self.assertEqual((logged["result"], logged["ref_doctype"], logged["ref_name"]), ("Error", "Report", "ToDo"))
        self.assertIn("runs live", logged["message"])
        self.assertEqual(json.loads(logged["arguments"]), {"report": "ToDo", "stored_run": "missing"})

        # A refusal, with the gate that refused it.
        frappe.set_user(READER)
        self.tool_error("get_document", doctype="ToDo", name=self.admin_todo)
        logged = last_call_log(READER)
        self.assertEqual(
            {key: logged[key] for key in ("result", "gate", "ref_doctype", "ref_name")},
            {"result": "Denied", "gate": "Frappe permission", "ref_doctype": "ToDo", "ref_name": self.admin_todo},
        )

    def test_a_call_that_cannot_be_logged_still_answers(self):
        with patch("crema.mcp.log.arguments_json", side_effect=Exception("log table missing")):
            with patch("crema.mcp.log.frappe.log_error") as log_error:
                self.assertEqual(self.tool_data("get_current_user")["user"], "Administrator")
        log_error.assert_called_once_with("MCP call to get_current_user was not logged")


@contextmanager
def background_report(stored):
    """Treat the ToDo report as a background report whose stored run for the user is `stored`."""
    output = {
        "prepared_report": True,
        "doc": stored,
        "columns": [{"fieldname": "name", "label": "Name"}],
        "result": [{"name": "A"}] if stored else [],
    }
    with (
        patch("crema.mcp.reports.get_permitted_report", return_value=frappe._dict(prepared_report=1)),
        patch("crema.mcp.reports.run_query_report", return_value=output),
        patch("crema.mcp.reports.is_job_enqueued", return_value=False),
        patch("crema.mcp.reports.frappe.enqueue") as enqueue,
    ):
        yield enqueue


def mcp_settings(**values):
    """Temporarily use these Crema Settings values (without saving them)."""
    return patch("crema.mcp.settings.stored_settings", return_value=values)


def masked(doctype: str, *fieldnames: str):
    """Temporarily have Frappe mask these fields of `doctype` for every user, as its Mask property does
    for users without the mask permission."""
    return patch.object(
        Meta,
        "get_masked_fields",
        autospec=True,
        side_effect=lambda meta, parenttype=None: (
            [meta.get_field(fieldname) for fieldname in fieldnames] if meta.name == doctype else []
        ),
    )


def mcp_lists(**lists: list[dict]):
    """Temporarily use these lists in Crema Settings, as rows by field, and leave the others empty."""
    return patch(
        "crema.mcp.settings.listed",
        side_effect=lambda fieldname: [frappe._dict(row) for row in lists.get(fieldname, ())],
    )


def tools_switched_off(*tools: str):
    """Temporarily have these tools listed in Crema Settings' Disabled Tools (without saving them)."""
    listed = settings_module.listed
    return patch(
        "crema.mcp.settings.listed",
        side_effect=lambda fieldname: (
            [frappe._dict(tool=tool) for tool in tools] if fieldname == "disabled_tools" else listed(fieldname)
        ),
    )


def make_user(email: str, roles: list[str]) -> None:
    frappe.get_doc(
        {
            "doctype": "User",
            "email": email,
            "first_name": "MCP Test",
            "send_welcome_email": 0,
            "roles": [{"role": role} for role in roles],
        }
    ).insert(ignore_permissions=True)


def make_todo(allocated_to: str):
    return frappe.get_doc(
        {"doctype": "ToDo", "description": f"{TODO_PREFIX} for {allocated_to}", "allocated_to": allocated_to}
    ).insert(ignore_permissions=True)
