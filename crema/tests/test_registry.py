"""MCPTool classes (mcp/tool.py) and the tool registry (mcp/registry.py): how a class becomes a tool,
where tools come from, who gets which (the planner's tools included), and when a worker loads them
again.

Tool calls commit, so the ToDo fixture is committed in setUpClass and deleted by a class cleanup.
"""

from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import now

from crema.install import create_mcp_roles
from crema.mcp import tool as tool_module
from crema.mcp.access import can_write, may_use_planner
from crema.mcp.plans import step_tools
from crema.mcp.registry import REGISTRY_VERSION_KEY, bump_registry_version, get_server
from crema.mcp.tool import KINDS, MCPTool, check_tool, function_tool, register, registered_in
from crema.mcp.undo import change_tool
from crema.migrate import after_migrate
from crema.tests.test_mcp import (
    SAMPLE_APP_TOOLS,
    TOOLS,
    WRITE_TOOLS,
    call_tool,
    confirmed_call,
    delete_call_logs,
    hooked_tools,
    last_call_log,
    make_user,
    mcp_settings,
    rpc,
    tool_names,
    tools_switched_off,
)
from crema.utils.contants import (
    APP_TOOLS_HOOK,
    APP_WRITE_TOOLS_HOOK,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETTINGS_DOCTYPE,
)

READER = "mcp-registry-reader@example.com"
WRITER = "mcp-registry-writer@example.com"
PLANNER = "mcp-registry-planner@example.com"
# Has the planner's role, but may only read.
PLANNER_READER = "mcp-registry-planner-reader@example.com"
USERS = (READER, WRITER, PLANNER, PLANNER_READER)
TODO_PREFIX = "crema registry test"
CLASS_TOOLS = {"closed_todos", "close_todo", "count_todos"}
# The planner's tools in sample_app_tools, by their class names and as the server names them.
PLANNER_CLASSES = ("PlannedTodos", "PlanTodo")
PLANNER_TOOLS = {"planned_todos", "plan_todo"}


def planner_on(on: bool = True):
    """Have the planner's switch read as `on`, as if an admin had set it so in Crema Settings."""
    return patch("crema.mcp.access.planner_enabled", return_value=on)


class OpenTasks(MCPTool):
    """Tasks the user may see that are still open.

    Only the first page.
    """

    name = "open_tasks"

    def execute(self, project: str, limit: int | None = None) -> dict:
        """
        Args:
            project: The project's ID.
            limit: Most tasks to return.
        """
        return {"project": project, "limit": limit}


class TestTool(UnitTestCase):
    def test_the_docstrings_and_execute_describe_the_tool(self):
        description, schema = OpenTasks().describe()
        self.assertEqual(description, "Tasks the user may see that are still open.\n\nOnly the first page.")
        self.assertEqual(
            schema,
            {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "The project's ID."},
                    "limit": {"type": ["integer", "null"], "description": "Most tasks to return."},
                },
                "required": ["project"],
            },
        )
        self.assertEqual(OpenTasks().get_annotations()["title"], "Open Tasks")

    def test_an_input_schema_replaces_the_one_from_execute(self):
        class WithSchema(OpenTasks):
            """Tasks with a status."""

            name = "tasks_with_status"
            input_schema: ClassVar[dict] = {"type": "object", "properties": {"status": {"enum": ["Open", "Closed"]}}}

        schema = WithSchema().describe()[1]
        self.assertEqual(schema, WithSchema.input_schema)
        schema["properties"].clear()  # the server changes the copy it gets, never the class's schema
        self.assertIn("status", WithSchema.input_schema["properties"])

    def test_the_kind_decides_the_annotations(self):
        annotations = {}
        for kind in KINDS:

            class Tool(OpenTasks):
                """A tool."""

            Tool.kind = kind
            annotations[kind] = Tool().get_annotations()
            self.assertEqual(Tool().writes, kind != "read", kind)

        self.assertTrue(annotations["read"]["readOnlyHint"])
        self.assertFalse(annotations["write"]["readOnlyHint"])
        self.assertFalse(annotations["write"]["destructiveHint"])
        self.assertTrue(annotations["destructive"]["destructiveHint"])

        class StartsWork(OpenTasks):
            """Reads, and may start background work."""

            annotations: ClassVar[dict[str, bool]] = {"readOnlyHint": False}

        self.assertFalse(StartsWork().get_annotations()["readOnlyHint"])
        self.assertTrue(StartsWork().get_annotations()["idempotentHint"])  # the rest still comes from the kind

    def test_tools_that_cannot_be_served_are_refused(self):
        class NoDocstring(MCPTool):
            name = "no_docstring"

            def execute(self) -> dict:
                return {}

        class NoExecute(MCPTool):
            """Does nothing."""

            name = "no_execute"

        class BadName(OpenTasks):
            """A tool."""

            name = "Open Tasks"

        class BadKind(OpenTasks):
            """A tool."""

            kind = "admin"

        for cls, message in (
            (NoDocstring, "needs a docstring"),
            (NoExecute, "must implement execute()"),
            (BadName, "lower_snake_case"),
            (BadKind, "kind must be one of read, write, irreversible, destructive"),
        ):
            with self.assertRaises(TypeError) as raised:
                check_tool(cls())
            self.assertIn(message, str(raised.exception), cls)
        check_tool(OpenTasks())

    def test_a_plain_function_becomes_a_tool(self):
        def open_bugs(product: str) -> dict:
            """Bugs still open for a product.

            Args:
                product: The product's name.
            """
            return {"product": product}

        tool = function_tool(open_bugs, "destructive")
        check_tool(tool)
        self.assertEqual((tool.name, tool.kind, tool.writes), ("open_bugs", "destructive", True))
        description, schema = tool.describe()
        self.assertEqual(description, "Bugs still open for a product.")
        self.assertEqual(schema["properties"]["product"], {"type": "string", "description": "The product's name."})
        self.assertEqual(tool.execute(product="ERP"), {"product": "ERP"})
        self.assertRaises(TypeError, function_tool, "not a function", "read")

    def test_register_keeps_a_modules_classes_once_each(self):
        def define():
            @register
            class Registered(OpenTasks):
                """A tool."""

            return Registered

        try:
            first, second = define(), define()  # as a module reload defines the class again
            classes = [cls for cls in registered_in(__name__) if cls.__qualname__.endswith("Registered")]
            self.assertEqual(classes, [second])
            self.assertIsNot(first, second)
            self.assertRaises(TypeError, register, dict)
        finally:
            tool_module._registered.pop(__name__, None)


class TestRegistry(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))

        create_mcp_roles()
        make_user(READER, [MCP_USER_ROLE])
        make_user(WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(PLANNER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE])
        make_user(PLANNER_READER, [MCP_USER_ROLE, MCP_PLANNER_ROLE])
        todo = frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} to close"})
        cls.todo = todo.insert(ignore_permissions=True).name
        # Tool calls only see committed data (see the module docstring).
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        for name in frappe.get_all("ToDo", {"description": ["like", f"{TODO_PREFIX}%"]}, pluck="name"):
            frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
        for email in USERS:
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        # The fixtures were committed, so their removal must be too.
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def test_a_module_in_the_hook_serves_its_registered_classes(self):
        with hooked_tools(""), patch("frappe.log_error") as log_error:
            server = get_server()
        tools = {tool["name"]: tool for tool in rpc(server, "tools/list")["result"]["tools"]}

        # Its marked classes only: not its plain functions, nor an unmarked class.
        self.assertEqual(set(tools), TOOLS | WRITE_TOOLS | CLASS_TOOLS)
        self.assertEqual(
            [call.args[0] for call in log_error.call_args_list],
            [f"MCP tool {SAMPLE_APP_TOOLS}.AdminOnly was not added"],
        )

        closed = tools["closed_todos"]
        self.assertEqual(closed["description"], "ToDos the user may see that are closed.")
        self.assertEqual(closed["inputSchema"]["properties"]["limit"]["description"], "Most ToDos to return.")
        self.assertEqual(
            (closed["annotations"]["title"], closed["annotations"]["readOnlyHint"]), ("Closed Todos", True)
        )
        close = tools["close_todo"]["annotations"]
        self.assertEqual((close["readOnlyHint"], close["destructiveHint"]), (False, False))
        count = tools["count_todos"]["inputSchema"]
        self.assertEqual(count["properties"]["status"]["enum"], ["Open", "Closed", "Cancelled"])
        self.assertFalse(count["additionalProperties"])

    def test_a_class_listed_by_its_path_is_served_unmarked(self):
        with hooked_tools("NotRegistered", "ClosedTodos"):
            self.assertEqual(tool_names(get_server()), TOOLS | WRITE_TOOLS | {"not_registered", "closed_todos"})

    def test_only_users_who_may_write_get_class_tools_that_change_data(self):
        with hooked_tools(""), patch("frappe.log_error"):
            frappe.set_user(READER)
            reader_server = get_server()
            frappe.set_user(WRITER)
            writer_server = get_server()
        self.assertEqual(tool_names(reader_server), TOOLS | {"closed_todos", "count_todos"})
        self.assertLessEqual(CLASS_TOOLS, tool_names(writer_server))
        instructions = rpc(writer_server, "initialize")["result"]["instructions"]
        self.assertIn("close_todo. Before calling one", instructions)

        frappe.set_user(READER)  # reaching the tool anyway, they are told only that they may not
        refused = call_tool("close_todo", server=writer_server, todo=self.todo)
        self.assertIn("not allowed to create or change records", refused["content"][0]["text"])

    def test_class_tools_run_like_the_apps_own(self):
        with hooked_tools(""), patch("frappe.log_error"):
            server = get_server()

        counted = call_tool("count_todos", server=server, status="Open")
        self.assertIsInstance(counted["structuredContent"]["count"], int)
        self.assertIn("Invalid arguments", call_tool("count_todos", server=server, status="Done")["content"][0]["text"])

        closed = confirmed_call("close_todo", server=server, todo=self.todo)
        self.assertEqual(closed["structuredContent"], {"todo": self.todo, "status": "Closed"})
        frappe.db.rollback()  # it was committed by the tool, not left to the request
        self.assertEqual(frappe.db.get_value("ToDo", self.todo, "status"), "Closed")

    def test_tools_are_loaded_once_until_the_version_or_the_hooks_change(self):
        entries = {APP_TOOLS_HOOK: [], APP_WRITE_TOOLS_HOOK: []}
        get_hooks = frappe.get_hooks

        def hooks(hook=None, *args, **kwargs):
            return list(entries[hook]) if hook in entries else get_hooks(hook, *args, **kwargs)

        with (
            patch("frappe.get_hooks", side_effect=hooks),
            patch.dict("crema.mcp.registry._registries", clear=True),
        ):
            server = get_server()
            self.assertIs(get_server(), server)

            bump_registry_version()
            reloaded = get_server()
            self.assertIsNot(reloaded, server)
            self.assertIs(get_server(), reloaded)

            entries[APP_TOOLS_HOOK].append(f"{SAMPLE_APP_TOOLS}.open_todos")
            self.assertIn("open_todos", tool_names(get_server()))

    def test_migrate_has_every_worker_load_the_tools_again(self):
        before = frappe.cache.get_value(REGISTRY_VERSION_KEY)
        after_migrate()
        self.assertNotEqual(frappe.cache.get_value(REGISTRY_VERSION_KEY), before)

    # The planner

    def test_only_users_who_may_use_the_planner_get_its_tools(self):
        def planner_tools(user: str, on: bool) -> set[str]:
            frappe.set_user(user)
            with planner_on(on):
                return tool_names(get_server()) & PLANNER_TOOLS

        with hooked_tools(*PLANNER_CLASSES):
            self.assertEqual(planner_tools(PLANNER, on=False), set())
            self.assertEqual(planner_tools(PLANNER, on=True), PLANNER_TOOLS)
            # Its tools that change data need what any such tool does.
            self.assertEqual(planner_tools(PLANNER_READER, on=True), {"planned_todos"})
            self.assertEqual(planner_tools(WRITER, on=True), set())
            # Administrator needs no role, but the switch still applies.
            self.assertEqual(planner_tools("Administrator", on=True), PLANNER_TOOLS)
            self.assertEqual(planner_tools("Administrator", on=False), set())

    def test_a_planner_call_is_refused_once_the_planner_is_turned_off(self):
        with hooked_tools(*PLANNER_CLASSES), planner_on():
            frappe.set_user(PLANNER)
            server = get_server()
            self.assertFalse(call_tool("planned_todos", server=server).get("isError"))

        with planner_on(False):
            refused = call_tool("planned_todos", server=server)
        self.assertIn("not allowed to use the planner", refused["content"][0]["text"])
        logged = last_call_log(PLANNER)
        self.assertEqual((logged["result"], logged["gate"]), ("Denied", "Planner"))

        frappe.set_user(WRITER)  # nor does a user without the role reach it
        with planner_on():
            refused = call_tool("planned_todos", server=server)
        self.assertIn("not allowed to use the planner", refused["content"][0]["text"])

    def test_plans_and_undo_leave_the_planners_tools_to_its_users(self):
        with hooked_tools(*PLANNER_CLASSES):
            # A plan's steps are run by any user who may write, so its tools can't be steps.
            self.assertNotIn("plan_todo", step_tools())
            self.assertIn("create_document", step_tools())

            change = frappe._dict(tool="plan_todo")
            frappe.set_user(PLANNER)
            with planner_on():
                self.assertEqual(change_tool(change).name, "plan_todo")
            with planner_on(False):
                self.assertRaises(frappe.PermissionError, change_tool, change)
            frappe.set_user(WRITER)
            with planner_on():
                self.assertRaises(frappe.PermissionError, change_tool, change)

    def test_the_switch_in_mcp_settings_turns_the_planner_on(self):
        frappe.set_user(PLANNER)
        try:
            for on in (0, 1):
                frappe.db.set_single_value(SETTINGS_DOCTYPE, "enable_planner", on)
                self.assertEqual(may_use_planner(), bool(on))
                self.assertFalse(may_use_planner(WRITER))
        finally:
            frappe.db.rollback()
            frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)

    # Pausing writes and switching tools off

    def test_while_writes_are_paused_no_one_gets_the_tools_that_change_data(self):
        with hooked_tools(), planner_on(False):  # this app's tools alone, the planner's left out
            for user in (WRITER, "Administrator"):
                frappe.set_user(user)
                self.assertTrue(can_write())
                self.assertLessEqual(WRITE_TOOLS, tool_names(get_server()))
                with mcp_settings(pause_writes=1):
                    self.assertFalse(can_write())
                    self.assertEqual(tool_names(get_server()), TOOLS)

    def test_a_write_call_is_refused_while_writes_are_paused(self):
        frappe.set_user(WRITER)
        server = get_server()  # served before the pause
        with mcp_settings(pause_writes=1):
            refused = call_tool("create_document", server=server, doctype="ToDo", values={"description": "paused"})
        self.assertIn("not allowed to create or change records", refused["content"][0]["text"])
        logged = last_call_log(WRITER)
        self.assertEqual(
            (logged["tool"], logged["result"], logged["gate"]), ("create_document", "Denied", "Write access")
        )
        # Reads go on as before.
        with mcp_settings(pause_writes=1):
            self.assertFalse(call_tool("get_current_user", server=server).get("isError"))

    def test_a_tool_switched_off_is_served_to_no_one(self):
        for user in (READER, WRITER, "Administrator"):
            frappe.set_user(user)
            with tools_switched_off("get_current_user", "create_document"):
                served = tool_names(get_server())
            self.assertFalse({"get_current_user", "create_document"} & served, user)
            self.assertIn("get_current_user", tool_names(get_server()))

    def test_a_call_to_a_tool_switched_off_is_refused(self):
        frappe.set_user(WRITER)
        server = get_server()  # served before it was switched off
        with tools_switched_off("get_current_user"):
            refused = call_tool("get_current_user", server=server)
        self.assertIn("not allowed to use get_current_user", refused["content"][0]["text"])
        logged = last_call_log(WRITER)
        self.assertEqual((logged["tool"], logged["result"], logged["gate"]), ("get_current_user", "Denied", "Tool"))
        self.assertFalse(call_tool("get_current_user", server=server).get("isError"))
