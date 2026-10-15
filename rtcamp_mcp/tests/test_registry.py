"""MCPTool classes (mcp/tool.py) and the tool registry (mcp/registry.py): how a class becomes a tool,
where tools come from, who gets which, and when a worker loads them again.

Tool calls commit, so the ToDo fixture is committed in setUpClass and deleted by a class cleanup.
"""

from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import now

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.mcp import tool as tool_module
from rtcamp_mcp.mcp.registry import REGISTRY_VERSION_KEY, bump_registry_version, get_server
from rtcamp_mcp.mcp.tool import KINDS, MCPTool, check_tool, function_tool, register, registered_in
from rtcamp_mcp.migrate import after_migrate
from rtcamp_mcp.tests.test_mcp import (
    SAMPLE_APP_TOOLS,
    TOOLS,
    WRITE_TOOLS,
    call_tool,
    confirmed_call,
    delete_call_logs,
    hooked_tools,
    make_user,
    rpc,
    tool_names,
)
from rtcamp_mcp.utils.contants import APP_TOOLS_HOOK, APP_WRITE_TOOLS_HOOK, MCP_USER_ROLE, MCP_WRITE_ROLE

READER = "mcp-registry-reader@example.com"
WRITER = "mcp-registry-writer@example.com"
TODO_PREFIX = "rtcamp_mcp registry test"
CLASS_TOOLS = {"closed_todos", "close_todo", "count_todos"}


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
        cls.addClassCleanup(delete_call_logs, now(), (READER, WRITER, "Administrator"))

        create_mcp_roles()
        make_user(READER, [MCP_USER_ROLE])
        make_user(WRITER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        todo = frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} to close"})
        cls.todo = todo.insert(ignore_permissions=True).name
        # Tool calls only see committed data (see the module docstring).
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        for name in frappe.get_all("ToDo", {"description": ["like", f"{TODO_PREFIX}%"]}, pluck="name"):
            frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
        for email in (READER, WRITER):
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
            patch.dict("rtcamp_mcp.mcp.registry._registries", clear=True),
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
