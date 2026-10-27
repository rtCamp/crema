"""The admin console (crema/api/console/, crema/www/crema.py): who may open it and each endpoint,
what each returns, and that a user sees only the action log rows, users and tokens they may read.

Every endpoint is tried as the three users the standards call for: CALLER owns the action log rows
and tokens but has none of the permissions an endpoint needs, Guest isn't signed in, and LIMITED is a
System Manager whose User Permission lets them read only CALLER. ADMIN, a System Manager with no such
limit, sees everything.

Switching a tool off is checked through the server, whose calls commit, so the fixtures are
committed in setUpClass and deleted by a class cleanup, by their unique emails and prefix.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, getdate, now_datetime, nowdate

from crema.api.console.access import check_user_access, get_access_overview
from crema.api.console.boot import get_console_boot
from crema.api.console.overview import get_overview_stats
from crema.api.console.permissions import PERMISSIONS, SECTIONS, has_app_permission
from crema.api.console.tools import get_tools, update_tool_status
from crema.api.console.users import get_user_access, revoke_user_connections, update_user_access
from crema.install import create_mcp_roles
from crema.mcp import access
from crema.mcp.registry import get_registry, get_server
from crema.tests.test_mcp import (
    call_tool,
    last_call_log,
    make_user,
    mcp_lists,
    mcp_settings,
    own_server,
    tool_names,
    tools_switched_off,
)
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    MCP_MANAGER_ROLE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETTINGS_DOCTYPE,
)
from crema.www import crema as console_page

ADMIN = "crema-console-admin@example.com"
LIMITED = "crema-console-limited@example.com"
CALLER = "crema-console-caller@example.com"
OTHER = "crema-console-other@example.com"
# May read setup plans, the Planner screen's DocType, but is no admin; and one who edits skills.
PLANNER = "crema-console-planner@example.com"
MANAGER = "crema-console-manager@example.com"
USERS = (ADMIN, LIMITED, CALLER, OTHER, PLANNER, MANAGER)
TOKEN_PREFIX = "crema-console-test"
CLIENT_NAME = "crema console test client"
# The tool the console switches off in a test, and back on.
SWITCHED_TOOL = "get_user_defaults"

ENDPOINTS = {
    get_overview_stats: {},
    get_tools: {},
    update_tool_status: {"tool": SWITCHED_TOOL, "enabled": False},
    get_access_overview: {},
    check_user_access: {"user": CALLER, "tool": "get_document"},
    revoke_user_connections: {"user": CALLER},
    get_user_access: {"user": CALLER},
    update_user_access: {"user": CALLER, "role": MCP_PLANNER_ROLE, "enabled": True},
}


def log_rows(user: str, tool: str, kind: str, result: str, gate: str | None = None, count: int = 1, days_ago=0):
    """Add `count` Crema Action Log rows of `user`'s calls, made `days_ago` days ago (at this time of
    day), owned by the user as the rows of their real calls are."""
    frappe.set_user(user)
    names = [
        frappe.get_doc(
            {"doctype": ACTION_LOG_DOCTYPE, "tool": tool, "kind": kind, "user": user, "result": result, "gate": gate}
        )
        .insert(ignore_permissions=True, ignore_links=True)
        .name
        for _ in range(count)
    ]
    frappe.set_user("Administrator")
    if days_ago:
        log = frappe.qb.DocType(ACTION_LOG_DOCTYPE)
        created = add_to_date(now_datetime(), days=-days_ago)
        frappe.qb.update(log).set(log.creation, created).where(log.name.isin(names)).run()


def make_token(user: str, suffix: str, client: str | None = None, status: str = "Active") -> str:
    return (
        frappe.get_doc(
            {
                "doctype": "OAuth Bearer Token",
                "access_token": f"{TOKEN_PREFIX}-{suffix}",
                "client": client,
                "user": user,
                "scopes": "all",
                "expires_in": 3600,
                "status": status,
            }
        )
        .insert(ignore_permissions=True)
        .name
    )


class TestConsole(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)

        create_mcp_roles()
        make_user(ADMIN, ["System Manager"])
        make_user(LIMITED, ["System Manager"])
        make_user(CALLER, [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(OTHER, [MCP_USER_ROLE])
        make_user(PLANNER, [MCP_USER_ROLE, MCP_PLANNER_ROLE])
        make_user(MANAGER, [MCP_MANAGER_ROLE])
        frappe.get_doc(
            {
                "doctype": "User Permission",
                "user": LIMITED,
                "allow": "User",
                "for_value": CALLER,
                "apply_to_all_doctypes": 1,
            }
        ).insert(ignore_permissions=True)

        # CALLER's calls: 8 today, 2 three days ago, 2 a week ago. OTHER's: 5 today.
        log_rows(CALLER, "get_document", "read", "Success", count=3)
        log_rows(CALLER, "get_document", "read", "Error")
        log_rows(CALLER, "create_document", "write", "Success", count=2)
        log_rows(CALLER, "create_document", "write", "Preview")
        log_rows(CALLER, "delete_document", "destructive", "Denied", gate="Write access")
        log_rows(CALLER, "list_documents", "read", "Success", days_ago=3)
        log_rows(CALLER, "update_document", "write", "Denied", gate="Frappe permission", days_ago=3)
        log_rows(CALLER, "get_document", "read", "Success", count=2, days_ago=7)
        log_rows(OTHER, "get_document", "read", "Success", count=4)
        log_rows(OTHER, "get_document", "read", "Denied", gate="MCP access")

        client = frappe.get_doc(
            {
                "doctype": "OAuth Client",
                "app_name": CLIENT_NAME,
                "scopes": "all",
                "default_redirect_uri": "https://example.com/callback",
                "redirect_uris": "https://example.com/callback",
            }
        ).insert(ignore_permissions=True)
        cls.client = client.name
        make_token(CALLER, "caller-1", client.name)
        make_token(CALLER, "caller-2", client.name)
        make_token(CALLER, "caller-revoked", client.name, status="Revoked")
        make_token(OTHER, "other-1", client.name)
        # The server's calls see only committed data.
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        settings = frappe.get_single(SETTINGS_DOCTYPE)
        if any(row.tool == SWITCHED_TOOL for row in settings.disabled_tools):
            settings.set(
                "disabled_tools", [{"tool": r.tool} for r in settings.disabled_tools if r.tool != SWITCHED_TOOL]
            )
            settings.save(ignore_permissions=True)
        frappe.db.delete(ACTION_LOG_DOCTYPE, {"user": ("in", USERS)})
        frappe.db.delete("OAuth Bearer Token", {"access_token": ("like", f"{TOKEN_PREFIX}%")})
        frappe.db.delete("OAuth Client", {"app_name": CLIENT_NAME})
        frappe.db.delete("User Permission", {"user": ("in", USERS)})
        for email in USERS:
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        # The fixtures were committed, so their removal must be too.
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    # Who may use the console

    def test_guests_and_users_without_permissions_are_refused_every_endpoint(self):
        for user in ("Guest", CALLER):
            frappe.set_user(user)
            for endpoint, arguments in ENDPOINTS.items():
                with self.assertRaises(frappe.PermissionError, msg=f"{endpoint.__name__} as {user}"):
                    endpoint(**arguments)

    def test_every_endpoint_names_the_permissions_it_needs(self):
        for endpoint in ENDPOINTS:
            self.assertIn(endpoint, frappe.whitelisted)
            self.assertTrue(endpoint.required_permissions, endpoint.__name__)
        self.assertEqual(get_tools.required_permissions, PERMISSIONS["tools"])
        self.assertEqual(update_tool_status.required_permissions, PERMISSIONS["tools_write"])
        # Every desk user may read User, so the Access screen also needs Crema Settings read.
        self.assertEqual(check_user_access.required_permissions, PERMISSIONS["access"])
        self.assertIn((SETTINGS_DOCTYPE, "read"), PERMISSIONS["access"])
        self.assertIn((SETTINGS_DOCTYPE, "read"), PERMISSIONS["access_write"])

    def test_the_console_opens_for_users_who_may_see_a_screen(self):
        frappe.set_user("Guest")
        self.assertFalse(has_app_permission())
        frappe.set_user(CALLER)  # owns log rows and tokens, but may read none of the console's DocTypes
        self.assertFalse(has_app_permission())
        frappe.set_user(ADMIN)
        self.assertTrue(has_app_permission())

    def test_only_admins_and_crema_managers_open_the_console(self):
        frappe.set_user(PLANNER)
        self.assertTrue(access.has_permissions(*PERMISSIONS["planner"]))
        self.assertFalse(has_app_permission())
        self.assertRaises(frappe.PermissionError, console_page.get_context, frappe._dict())
        # Nor may they call an endpoint, even with every permission it needs.
        with patch("crema.mcp.access.has_permissions", return_value=True):
            for endpoint, arguments in ENDPOINTS.items():
                with self.assertRaises(frappe.PermissionError, msg=endpoint.__name__):
                    endpoint(**arguments)

        frappe.set_user(MANAGER)
        self.assertTrue(has_app_permission())
        self.assertTrue(get_console_boot()["permissions"]["skills"])

    def test_guests_are_sent_to_sign_in_and_others_refused(self):
        frappe.set_user("Guest")
        frappe.local.flags.redirect_location = None
        with self.assertRaises(frappe.Redirect) as redirect:
            console_page.get_context(frappe._dict())
        self.assertEqual(redirect.exception.http_status_code, 302)
        self.assertEqual(frappe.local.flags.redirect_location, "/login?redirect-to=/crema")

        frappe.set_user(CALLER)
        self.assertRaises(frappe.PermissionError, console_page.get_context, frappe._dict())

    def test_the_page_boots_with_the_users_permissions(self):
        frappe.set_user(ADMIN)
        context = console_page.get_context(frappe._dict())
        self.assertTrue(context.csrf_token)
        boot = context.boot
        self.assertEqual(boot["user"]["name"], ADMIN)
        self.assertTrue(boot["mcp_url"].endswith("/mcp"))
        self.assertEqual(set(boot["permissions"]), set(PERMISSIONS))
        self.assertTrue(all(boot["permissions"][section] for section in SECTIONS))
        self.assertIsInstance(boot["translations"], dict)
        self.assertTrue(boot["desk_access"])
        with mcp_settings(pause_writes=1):
            self.assertTrue(get_console_boot()["writes_paused"])

        # Without a permission, its screen and changes are left out.
        with denied(ACTION_LOG_DOCTYPE, "OAuth Bearer Token"):
            permissions = get_console_boot()["permissions"]
        self.assertFalse(permissions["overview"] or permissions["activity"] or permissions["revoke"])
        self.assertTrue(permissions["tools"] and permissions["settings"])

    def test_only_a_system_user_is_offered_desk(self):
        frappe.set_user(CALLER)  # Crema's own roles give no Desk access
        self.assertFalse(get_console_boot()["desk_access"])

    # Overview

    def test_the_overview_counts_only_the_rows_the_user_may_read(self):
        frappe.set_user(LIMITED)  # CALLER's rows only
        stats = get_overview_stats(days=7)
        self.assertEqual(
            stats["kpis"],
            {
                "calls_today": 8,
                "calls_same_day_last_week": 2,
                "writes_today": 2,
                "previews_today": 1,
                "denied_today": 1,
                "errors_today": 1,
                "active_users": 1,
                "users_with_access": 1,
                "connections": 2,
                "clients": 1,
            },
        )
        today, three_days_ago = getdate(nowdate()), add_days(getdate(nowdate()), -3)
        self.assertEqual([day["date"] for day in stats["daily"]], [str(add_days(today, -n)) for n in range(6, -1, -1)])
        by_day = {day["date"]: day for day in stats["daily"]}
        self.assertEqual(by_day[str(today)], {"date": str(today), "reads": 3, "writes": 2, "denied": 1, "errors": 1})
        self.assertEqual(
            by_day[str(three_days_ago)],
            {"date": str(three_days_ago), "reads": 1, "writes": 0, "denied": 1, "errors": 0},
        )
        self.assertEqual(sum(day["reads"] + day["writes"] + day["denied"] + day["errors"] for day in stats["daily"]), 9)
        self.assertEqual(
            stats["top_tools"][:2], [{"tool": "get_document", "calls": 4}, {"tool": "create_document", "calls": 3}]
        )
        self.assertEqual(
            sorted(stats["denials_by_gate"], key=lambda row: row["gate"]),
            [{"gate": "Frappe permission", "count": 1}, {"gate": "Write access", "count": 1}],
        )
        self.assertEqual({row["user"] for row in stats["recent_denials"]}, {CALLER})
        denial = stats["recent_denials"][0]
        self.assertEqual(
            set(denial), {"name", "creation", "user", "tool", "ref_doctype", "ref_name", "gate", "message"}
        )
        self.assertRegex(denial["creation"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")

    def test_the_overview_covers_every_users_rows_for_those_who_may_read_them(self):
        frappe.set_user(ADMIN)
        stats = get_overview_stats(days=1)
        self.assertEqual(len(stats["daily"]), 1)
        self.assertGreaterEqual(stats["kpis"]["calls_today"], 13)
        self.assertGreaterEqual(stats["kpis"]["active_users"], 2)
        self.assertGreaterEqual(stats["kpis"]["connections"], 3)
        self.assertIn(OTHER, {row["user"] for row in stats["recent_denials"]})

    def test_the_overview_clamps_its_days_and_leaves_out_what_the_user_may_not_read(self):
        frappe.set_user(ADMIN)
        self.assertEqual(len(get_overview_stats(days=0)["daily"]), 1)
        self.assertEqual(len(get_overview_stats(days=500)["daily"]), 90)
        with denied("User", "OAuth Bearer Token"):
            kpis = get_overview_stats()["kpis"]
        self.assertEqual((kpis["users_with_access"], kpis["connections"], kpis["clients"]), (None, None, None))

    # Tools

    def test_tools_are_listed_with_their_roles_source_and_calls(self):
        frappe.set_user(LIMITED)  # counts CALLER's calls only
        data = get_tools()
        tools = {tool["name"]: tool for tool in data["tools"]}
        self.assertEqual(set(tools), {tool.name for tool in get_registry().tools})
        self.assertFalse(data["writes_paused"])

        document = tools["get_document"]
        self.assertEqual(
            {
                key: document[key]
                for key in ("kind", "planner", "source", "roles", "enabled", "calls", "errors", "denied")
            },
            {
                "kind": "read",
                "planner": False,
                "source": "crema",
                "roles": [MCP_USER_ROLE],
                "enabled": True,
                "calls": 4,  # the week-old ones are left out
                "errors": 1,
                "denied": 0,
            },
        )
        self.assertTrue(document["title"] and document["description"])
        self.assertNotIn("\n", document["description"])
        self.assertEqual(tools["delete_document"]["roles"], [MCP_USER_ROLE, MCP_WRITE_ROLE])
        self.assertEqual((tools["delete_document"]["calls"], tools["delete_document"]["denied"]), (1, 1))
        planner = next(tool for tool in tools.values() if tool["planner"])
        self.assertIn("Crema Planner", planner["roles"])

        with denied(ACTION_LOG_DOCTYPE), tools_switched_off("get_document"):
            unread = {tool["name"]: tool for tool in get_tools()["tools"]}["get_document"]
        self.assertEqual(
            (unread["calls"], unread["errors"], unread["denied"], unread["enabled"]), (None, None, None, False)
        )

    def test_a_tool_switched_off_in_the_console_is_neither_served_nor_called(self):
        if SWITCHED_TOOL in {row.tool for row in frappe.get_single(SETTINGS_DOCTYPE).disabled_tools}:
            self.skipTest(f"{SWITCHED_TOOL} is switched off on this site already")
        frappe.set_user(ADMIN)
        self.assertEqual(
            update_tool_status(tool=SWITCHED_TOOL, enabled=False), {"tool": SWITCHED_TOOL, "enabled": False}
        )
        update_tool_status(tool=SWITCHED_TOOL, enabled=False)  # listed once
        self.assertEqual(
            [row.tool for row in frappe.get_single(SETTINGS_DOCTYPE).disabled_tools].count(SWITCHED_TOOL), 1
        )
        tools = {tool["name"]: tool for tool in get_tools()["tools"]}
        self.assertFalse(tools[SWITCHED_TOOL]["enabled"])

        frappe.set_user(CALLER)
        self.assertNotIn(SWITCHED_TOOL, tool_names(get_server()))
        refused = call_tool(SWITCHED_TOOL, server=own_server())
        self.assertIn(f"not allowed to use {SWITCHED_TOOL}", refused["content"][0]["text"])
        logged = last_call_log(CALLER)
        self.assertEqual((logged["tool"], logged["result"], logged["gate"]), (SWITCHED_TOOL, "Denied", "Tool"))

        frappe.set_user(ADMIN)
        self.assertEqual(update_tool_status(tool=SWITCHED_TOOL, enabled=True), {"tool": SWITCHED_TOOL, "enabled": True})
        frappe.set_user(CALLER)
        self.assertIn(SWITCHED_TOOL, tool_names(get_server()))
        # The refused call's row, which the other tests don't count.
        frappe.db.delete(ACTION_LOG_DOCTYPE, {"user": CALLER, "tool": SWITCHED_TOOL})

    def test_only_tools_the_site_serves_can_be_switched(self):
        frappe.set_user(ADMIN)
        for tool in ("no_such_tool", "", "  "):
            self.assertRaises(frappe.ValidationError, update_tool_status, tool=tool, enabled=False)

    # Access

    def test_access_lists_only_the_users_the_user_may_read(self):
        frappe.set_user(LIMITED)
        users = get_access_overview()["users"]
        self.assertEqual(len(users), 1)
        caller = users[0]
        self.assertEqual(
            {key: value for key, value in caller.items() if key != "last_used"},
            {
                "user": CALLER,
                "full_name": "MCP Test",
                "enabled": True,
                "roles": [MCP_USER_ROLE, MCP_WRITE_ROLE],
                "can_write": True,
                "may_plan": False,
                "clients": [CLIENT_NAME],
                "active_tokens": 2,
                "calls_7d": 10,
            },
        )
        self.assertRegex(caller["last_used"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        with mcp_settings(pause_writes=1):
            self.assertFalse(get_access_overview()["users"][0]["can_write"])

    def test_access_lists_every_crema_user_for_those_who_may_read_them(self):
        frappe.set_user(ADMIN)
        users = {user["user"]: user for user in get_access_overview()["users"]}
        self.assertLessEqual({CALLER, OTHER}, set(users))
        self.assertNotIn(ADMIN, users)  # no Crema role
        other = users[OTHER]
        active = frappe.db.count("OAuth Bearer Token", {"user": OTHER, "status": "Active"})
        self.assertEqual((other["roles"], other["can_write"], other["active_tokens"]), ([MCP_USER_ROLE], False, active))
        with denied(ACTION_LOG_DOCTYPE, "OAuth Bearer Token"):
            other = {user["user"]: user for user in get_access_overview()["users"]}[OTHER]
        self.assertEqual(
            (other["clients"], other["active_tokens"], other["last_used"], other["calls_7d"]), (None, None, None, None)
        )

    def test_a_users_access_to_a_tool_is_checked_gate_by_gate(self):
        frappe.set_user(ADMIN)
        checked = check_user_access(user=CALLER, tool="create_document", doctype="ToDo")
        gates = {gate["gate"]: gate for gate in checked["gates"]}
        self.assertEqual(
            list(gates),
            ["MCP access", "Tool", "Write access", "Planner", "DocType rules", "Frappe permission", "Confirmation"],
        )
        may_create = frappe.has_permission("ToDo", "create", user=CALLER)
        self.assertEqual(checked["verdict"], "needs_confirmation" if may_create else "blocked")
        self.assertEqual(gates["Write access"]["status"], "pass")
        self.assertEqual(gates["Confirmation"]["status"], "confirm" if may_create else "skipped")
        self.assertTrue(all(gate["detail"] for gate in checked["gates"]))

        read = check_user_access(user=CALLER, tool="get_document")
        self.assertEqual(read["verdict"], "allowed")
        self.assertEqual(
            [(gate["gate"], gate["status"]) for gate in read["gates"]][2:],
            [
                ("Write access", "pass"),
                ("Planner", "pass"),
                ("DocType rules", "skipped"),
                ("Frappe permission", "skipped"),
                ("Confirmation", "pass"),
            ],
        )
        self.assertEqual(read["gates"][2]["detail"], "Reads need no write access")

    def test_the_first_gate_that_blocks_skips_the_rest(self):
        frappe.set_user(ADMIN)

        def statuses(**arguments) -> list[str]:
            checked = check_user_access(**arguments)
            self.assertEqual(checked["verdict"], "blocked")
            return [gate["status"] for gate in checked["gates"]]

        # OTHER may only read.
        self.assertEqual(statuses(user=OTHER, tool="delete_document")[:4], ["pass", "pass", "blocked", "skipped"])
        # ADMIN has no Crema role.
        self.assertEqual(statuses(user=ADMIN, tool="get_document")[:2], ["blocked", "skipped"])
        self.assertEqual(statuses(user=CALLER, tool="no_such_tool")[1:3], ["blocked", "skipped"])
        with tools_switched_off("get_document"):
            self.assertEqual(statuses(user=CALLER, tool="get_document")[1], "blocked")
        with mcp_settings(pause_writes=1):
            self.assertEqual(statuses(user=CALLER, tool="create_document")[2], "blocked")
        with mcp_lists(hidden_doctypes=[{"document_type": "ToDo"}]):
            self.assertEqual(statuses(user=CALLER, tool="get_document", doctype="ToDo")[4], "blocked")
        with mcp_lists(read_only_doctypes=[{"document_type": "ToDo"}]):
            self.assertEqual(statuses(user=CALLER, tool="update_document", doctype="ToDo")[4], "blocked")

    def test_access_is_checked_only_for_users_the_user_may_read(self):
        frappe.set_user(LIMITED)
        self.assertEqual(check_user_access(user=CALLER, tool="get_document")["gates"][0]["status"], "pass")
        self.assertRaises(frappe.DoesNotExistError, check_user_access, user=OTHER, tool="get_document")
        frappe.set_user(ADMIN)
        self.assertRaises(frappe.DoesNotExistError, check_user_access, user="nobody@example.com", tool="get_document")
        self.assertRaises(frappe.ValidationError, check_user_access, user=CALLER, tool="get_document", doctype="Nope")
        self.assertRaises(frappe.ValidationError, check_user_access, user=" ", tool="get_document")

    def test_revoking_signs_out_only_the_tokens_the_user_may_read(self):
        tokens = [make_token(OTHER, "revoke-1"), make_token(OTHER, "revoke-2")]

        frappe.set_user(LIMITED)  # may read CALLER only
        self.assertEqual(revoke_user_connections(user=OTHER), {"revoked": 0})
        self.assertEqual({frappe.db.get_value("OAuth Bearer Token", name, "status") for name in tokens}, {"Active"})

        frappe.set_user(ADMIN)
        self.assertEqual(revoke_user_connections(user=OTHER), {"revoked": 3})  # with the fixture's
        self.assertEqual({frappe.db.get_value("OAuth Bearer Token", name, "status") for name in tokens}, {"Revoked"})
        self.assertEqual(revoke_user_connections(user=OTHER), {"revoked": 0})
        self.assertEqual(frappe.db.count("OAuth Bearer Token", {"user": CALLER, "status": "Active"}), 2)
        self.assertRaises(frappe.ValidationError, revoke_user_connections, user="")

    def test_a_users_page_shows_their_roles_connections_and_calls(self):
        frappe.set_user(LIMITED)
        page = get_user_access(user=CALLER)
        self.assertEqual(
            {key: page[key] for key in ("user", "enabled", "roles", "can_connect", "can_write", "may_plan")},
            {
                "user": CALLER,
                "enabled": True,
                "roles": [MCP_USER_ROLE, MCP_WRITE_ROLE],
                "can_connect": True,
                "can_write": True,
                "may_plan": False,
            },
        )
        self.assertEqual(
            [(c["client"], c["app_name"], c["active_tokens"]) for c in page["connections"]],
            [(self.client, CLIENT_NAME, 2)],
        )
        activity = page["activity"]
        self.assertEqual((activity["calls_7d"], activity["denied_7d"], activity["errors_7d"]), (10, 2, 1))
        self.assertEqual(activity["top_tools"][0], {"tool": "get_document", "calls": 4})
        self.assertRegex(activity["last_used"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")

        # LIMITED may read CALLER only.
        self.assertRaises(frappe.DoesNotExistError, get_user_access, user=OTHER)
        with denied(ACTION_LOG_DOCTYPE, "OAuth Bearer Token"):
            page = get_user_access(user=CALLER)
        self.assertEqual((page["connections"], page["activity"]), (None, None))

    def test_crema_roles_are_given_and_taken_away_through_frappe(self):
        frappe.set_user(ADMIN)
        try:
            given = update_user_access(user=OTHER, role=MCP_WRITE_ROLE, enabled=True)
            self.assertEqual(given, {"user": OTHER, "roles": [MCP_USER_ROLE, MCP_WRITE_ROLE]})
            self.assertTrue(get_user_access(user=OTHER)["can_write"])
            # Given as text, as a form posts it; giving a role twice changes nothing.
            self.assertEqual(update_user_access(user=OTHER, role=MCP_WRITE_ROLE, enabled="1"), given)
            taken = update_user_access(user=OTHER, role=MCP_WRITE_ROLE, enabled="0")
            self.assertEqual(taken["roles"], [MCP_USER_ROLE])
            self.assertNotIn(MCP_WRITE_ROLE, frappe.get_roles(OTHER))
        finally:
            frappe.set_user("Administrator")
            frappe.get_doc("User", OTHER).remove_roles(MCP_WRITE_ROLE)

        frappe.set_user(ADMIN)
        for role in ("System Manager", ""):
            self.assertRaises(frappe.ValidationError, update_user_access, user=OTHER, role=role, enabled=True)
        frappe.set_user(LIMITED)  # may read CALLER only
        self.assertRaises(frappe.DoesNotExistError, update_user_access, user=OTHER, role=MCP_WRITE_ROLE, enabled=True)
        self.assertNotIn(MCP_WRITE_ROLE, frappe.get_roles(OTHER))

    def test_revoking_one_client_leaves_the_others_signed_in(self):
        other_client = make_token(CALLER, "client-none")
        frappe.set_user(ADMIN)
        try:
            self.assertEqual(revoke_user_connections(user=CALLER, client=self.client), {"revoked": 2})
            self.assertEqual(frappe.db.get_value("OAuth Bearer Token", other_client, "status"), "Active")
        finally:
            frappe.set_user("Administrator")
            token = frappe.qb.DocType("OAuth Bearer Token")
            frappe.qb.update(token).set(token.status, "Active").where(
                token.access_token.isin([f"{TOKEN_PREFIX}-caller-1", f"{TOKEN_PREFIX}-caller-2"])
            ).run()
            frappe.delete_doc("OAuth Bearer Token", other_client, force=True, ignore_permissions=True)


def denied(*doctypes: str):
    """Have the session user's roles give them no permission on these DocTypes."""
    has_doctype_permission = access.has_doctype_permission

    def check(doctype: str, ptype: str, user: str | None = None) -> bool:
        return doctype not in doctypes and has_doctype_permission(doctype, ptype, user=user)

    return patch("crema.mcp.access.has_doctype_permission", side_effect=check)
