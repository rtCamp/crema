"""Prefilled forms: prefill_form checks values like the form would and keeps a draft for its user.

Only core DocTypes are used (ToDo, Contact, Custom Field, ...), as the feature has no code for
particular DocTypes. Fixtures are committed, because tool calls commit before their READ ONLY
transaction, and deleted by a class cleanup. Drafts made by the tests are removed from the cache.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.mcp.access import can_write
from rtcamp_mcp.mcp.prefill import (
    ValueProblem,
    cache_key,
    check_field,
    clean_value,
    fields_to_ask_for,
    get_prefill_draft,
    prefill_link_status,
    prepare_draft,
    record_prefill_saved,
    record_state,
    resolve_link,
    saved_key,
)
from rtcamp_mcp.mcp.tools import DescribeDoctype, GetDocument
from rtcamp_mcp.tests.test_mcp import call_tool, own_server, rpc
from rtcamp_mcp.utils.contants import MCP_USER_ROLE, MCP_WRITE_ROLE, PREFILL_DRAFT_HOURS, PREFILL_PAGE

PREFILLER = "mcp-prefiller@example.com"
READER = "mcp-prefill-reader@example.com"
WRITE_ROLE_ONLY = "mcp-write-role-only@example.com"
TARGET = "mcp-prefill-target@example.com"
TWINS = ("mcp-prefill-twin1@example.com", "mcp-prefill-twin2@example.com")
USERS = (PREFILLER, READER, WRITE_ROLE_ONLY, TARGET, *TWINS)
TODO_PREFIX = "rtcamp_mcp prefill test"


class TestPrefill(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)

        create_mcp_roles()
        make_user(PREFILLER, "Prefill", "Maker", [MCP_USER_ROLE, MCP_WRITE_ROLE])
        make_user(READER, "Prefill", "Reader", [MCP_USER_ROLE])
        make_user(WRITE_ROLE_ONLY, "Write", "Role Only", [MCP_WRITE_ROLE])
        make_user(TARGET, "Prefill", "Target Unique", [])
        for twin in TWINS:
            make_user(twin, "Prefill", "Twin", [])
        cls.todo = frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} reference"}).insert(
            ignore_permissions=True
        )
        # Records the tests prepare changes to, and one they save.
        cls.to_change, cls.to_save = (
            frappe.get_doc(
                {"doctype": "ToDo", "description": f"{TODO_PREFIX} {what}", "priority": "Medium", "date": "2026-10-01"}
            )
            .insert(ignore_permissions=True)
            .name
            for what in ("to change", "to save")
        )
        cls.contact = frappe.get_doc(
            {
                "doctype": "Contact",
                "first_name": f"{TODO_PREFIX} contact",
                "email_ids": [{"email_id": "one@example.com", "is_primary": 1}, {"email_id": "two@example.com"}],
            }
        ).insert(ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        for name in frappe.get_all("ToDo", {"description": ["like", f"{TODO_PREFIX}%"]}, pluck="name"):
            frappe.delete_doc("ToDo", name, force=True, ignore_permissions=True)
        for name in frappe.get_all("Contact", {"first_name": ["like", f"{TODO_PREFIX}%"]}, pluck="name"):
            frappe.delete_doc("Contact", name, force=True, ignore_permissions=True)
        for email in USERS:
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        frappe.db.commit()  # nosemgrep

    def setUp(self):
        self.tokens = []

    def tearDown(self):
        frappe.cache.delete_value([key(token) for token in self.tokens for key in (cache_key, saved_key)])
        frappe.set_user("Administrator")
        super().tearDown()

    def prefill(self, doctype: str, values: dict, user: str = "Administrator", **options) -> dict:
        frappe.set_user(user)
        result = prepare_draft(doctype, values, **options)
        if result.get("url"):
            self.tokens.append(token_of(result))
        return result

    def problems(self, doctype: str, values: dict, user: str = "Administrator", **options) -> str:
        frappe.set_user(user)
        with self.assertRaises(frappe.ValidationError) as context:
            prepare_draft(doctype, values, **options)
        return str(context.exception)

    # The link and the draft

    def test_link_opens_a_draft_with_the_values_in_form_order(self):
        result = self.prefill(
            "ToDo",
            {"description": f"{TODO_PREFIX} new", "date": "2026-10-09", "priority": "High", "allocated_to": TARGET},
        )
        self.assertTrue(result["allowed"])
        self.assertIn(f"/app/{PREFILL_PAGE}/", result["url"])
        self.assertIn("Nothing has been saved", result["note"])

        draft = get_prefill_draft(token_of(result))
        self.assertEqual(draft["doctype"], "ToDo")
        form_order = [df.fieldname for df in frappe.get_meta("ToDo").fields]
        fieldnames = [fieldname for fieldname, _value in draft["fields"]]
        self.assertEqual(fieldnames, sorted(fieldnames, key=form_order.index))
        self.assertEqual(dict(draft["fields"])["date"], "2026-10-09")
        self.assertEqual(dict(draft["fields"])["allocated_to"], TARGET)

    def test_a_draft_lasts_a_day_and_is_not_in_the_database(self):
        before = frappe.db.count("ToDo")
        result = self.prefill("ToDo", {"description": f"{TODO_PREFIX} cached"})
        self.assertEqual(frappe.db.count("ToDo"), before)
        seconds_left = frappe.cache.ttl(frappe.cache.make_key(cache_key(token_of(result))))
        self.assertGreater(seconds_left, (PREFILL_DRAFT_HOURS - 1) * 3600)
        self.assertLessEqual(seconds_left, PREFILL_DRAFT_HOURS * 3600)

    def test_a_draft_opens_only_for_its_user(self):
        token = token_of(self.prefill("ToDo", {"description": f"{TODO_PREFIX} mine"}))
        frappe.set_user(PREFILLER)
        with self.assertRaises(frappe.DoesNotExistError):
            get_prefill_draft(token)
        for bad_token in ("", "not-a-token", "0" * 32):
            with self.assertRaises(frappe.DoesNotExistError):
                get_prefill_draft(bad_token)

    def test_create_permission_is_checked_again_when_the_link_is_opened(self):
        token = token_of(self.prefill("ToDo", {"description": f"{TODO_PREFIX} revoked"}))
        with patch("rtcamp_mcp.mcp.prefill.frappe.has_permission", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                get_prefill_draft(token)

    # Asking the user first

    def test_no_link_while_required_fields_only_the_user_can_fill_in_are_empty(self):
        result = self.prefill("ToDo", {"priority": "Low"})
        self.assertEqual((result["allowed"], result["complete"]), (True, False))
        self.assertNotIn("url", result)
        self.assertEqual(
            result["ask_user_for"], [{"fieldname": "description", "label": "Description", "fieldtype": "Text Editor"}]
        )
        self.assertIn("Ask the user", result["note"])
        self.assertEqual(result["values"], {"priority": "Low"})

        complete = self.prefill("ToDo", {"priority": "Low", "description": "x"})
        self.assertEqual((complete["complete"], complete["required_still_empty"]), (True, []))

    def test_the_user_may_leave_required_fields_for_the_form(self):
        result = self.prefill("ToDo", {"priority": "Low"}, fill_rest_on_form=True)
        self.assertTrue(result["complete"])
        self.assertIn(f"/app/{PREFILL_PAGE}/", result["url"])
        self.assertEqual(result["required_still_empty"], ["Description (description)"])

    def test_fields_with_defaults_or_filled_by_the_form_are_not_asked_for(self):
        asked = {field["fieldname"] for field in fields_to_ask_for(frappe.get_meta("ToDo"))}
        # status and priority have defaults; the rest are optional, fetched or read-only.
        self.assertEqual(asked, {"description"})
        with patch("rtcamp_mcp.mcp.prefill.get_new_doc", return_value={"description": "From a default"}):
            self.assertEqual(fields_to_ask_for(frappe.get_meta("ToDo")), [])

    def test_rows_are_asked_for_the_fields_they_need(self):
        result = self.prefill(
            "Contact", {"first_name": "Prefill", "email_ids": [{"is_primary": 1}, {"email_id": "two@example.com"}]}
        )
        self.assertFalse(result["complete"])
        self.assertEqual(
            result["ask_user_for"],
            [{"fieldname": "email_id", "label": "Email ID", "fieldtype": "Data", "table": "email_ids", "row": 1}],
        )

    def test_a_required_table_lists_what_its_rows_need(self):
        meta = frappe.get_meta("Contact")
        email_ids = frappe._dict(meta.get_field("email_ids").as_dict())
        with patch.object(meta, "fields", [frappe._dict({**email_ids, "reqd": 1})]):
            (table,) = fields_to_ask_for(meta)
        self.assertEqual((table["fieldname"], table["options"]), ("email_ids", "Contact Email"))
        self.assertEqual([field["fieldname"] for field in table["row_fields"]], ["email_id"])

    def test_describe_doctype_lists_what_to_ask_for_when_the_user_may_prefill(self):
        described = DescribeDoctype().execute("ToDo")
        self.assertTrue(described["can_create"])
        self.assertEqual([field["fieldname"] for field in described["ask_user_for"]], ["description"])

        frappe.set_user(READER)  # MCP User alone: may read, not prefill
        described = DescribeDoctype().execute("ToDo")
        self.assertFalse(described["can_create"])
        self.assertNotIn("ask_user_for", described)

    # Telling the AI which record the form became

    def test_a_saved_form_is_reported_as_its_record(self):
        result = self.prefill("ToDo", {"description": f"{TODO_PREFIX} saved"})
        link, token = result["url"], token_of(result)
        before = prefill_link_status(link)
        self.assertEqual((before["saved"], before["doctype"]), (False, "ToDo"))
        self.assertIn("hasn't been saved yet", before["note"])

        todo = frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} saved"}).insert()
        self.assertTrue(record_prefill_saved(token, todo.name))
        after = prefill_link_status(link)
        self.assertEqual((after["saved"], after["name"], after["state"]), (True, todo.name, "Saved"))
        self.assertEqual(after["form_url"], frappe.utils.get_url_to_form("ToDo", todo.name))
        self.assertEqual(prefill_link_status(token)["name"], todo.name)  # the token alone works too

        todo.delete()
        self.assertIn("since been deleted", prefill_link_status(link)["note"])

    def test_only_the_record_the_link_made_is_noted(self):
        result = self.prefill("ToDo", {"description": f"{TODO_PREFIX} not saved"})
        link, token = result["url"], token_of(result)
        frappe.set_user(TARGET)
        someone_elses = frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} someone else's"}).insert(
            ignore_permissions=True
        )
        frappe.set_user("Administrator")
        for name in (self.todo.name, someone_elses.name, "no-such-todo"):  # older, not theirs, missing
            self.assertFalse(record_prefill_saved(token, name), name)
        self.assertFalse(prefill_link_status(link)["saved"])

        # Another user can neither note nor read anything about the link.
        mine = frappe.get_doc({"doctype": "ToDo", "description": f"{TODO_PREFIX} mine"}).insert()
        frappe.set_user(PREFILLER)
        self.assertFalse(record_prefill_saved(token, mine.name))
        self.assertEqual(
            prefill_link_status(link), {"saved": False, "note": "This link has expired, or was made for another user."}
        )
        self.assertFalse(prefill_link_status("https://example.com/not-a-link")["saved"])

    def test_a_record_s_state_says_whether_it_still_needs_submitting(self):
        submittable, plain = frappe._dict(is_submittable=1), frappe._dict(is_submittable=0)
        self.assertEqual(
            [record_state(submittable, status) for status in (0, 1, 2)], ["Draft", "Submitted", "Cancelled"]
        )
        self.assertEqual(record_state(plain, 0), "Saved")

    # Who may prefill what

    def test_prefilling_needs_both_roles(self):
        self.assertTrue(can_write(PREFILLER))
        self.assertTrue(can_write("Administrator"))
        self.assertFalse(can_write(READER))  # MCP User alone only reads
        self.assertFalse(can_write(WRITE_ROLE_ONLY))  # the write role alone grants nothing

        refused = {
            "allowed": False,
            "message": "You are not allowed to create or change records through the AI assistant.",
        }
        for user in (READER, WRITE_ROLE_ONLY):
            # Checked before anything else, whatever the DocType.
            self.assertEqual(self.prefill("ToDo", {"description": "x"}, user=user), refused)
            self.assertEqual(self.prefill("Custom Field", {"label": "x"}, user=user), refused)
            self.assertEqual(self.prefill("No Such DocType", {"x": 1}, user=user), refused)

    def test_the_roles_grant_no_desk_access(self):
        roles = frappe.get_all("Role", {"name": ["in", [MCP_USER_ROLE, MCP_WRITE_ROLE]]}, ["name", "desk_access"])
        self.assertEqual({role.name: role.desk_access for role in roles}, {MCP_USER_ROLE: 0, MCP_WRITE_ROLE: 0})

    def test_the_write_role_is_checked_again_when_the_link_is_opened(self):
        token = token_of(self.prefill("ToDo", {"description": f"{TODO_PREFIX} role removed"}))
        with patch("rtcamp_mcp.mcp.access.has_roles", return_value=False):
            with self.assertRaises(frappe.PermissionError):
                get_prefill_draft(token)

    def test_the_form_page_and_its_endpoints_need_both_roles(self):
        self.assertEqual(
            {get_prefill_draft.required_roles, record_prefill_saved.required_roles}, {(MCP_USER_ROLE, MCP_WRITE_ROLE)}
        )
        token = token_of(self.prefill("ToDo", {"description": f"{TODO_PREFIX} gated"}))
        page = frappe.get_doc("Page", PREFILL_PAGE)
        for user in (READER, WRITE_ROLE_ONLY):
            frappe.set_user(user)
            # Refused for the role, before the token is even looked at.
            with self.assertRaises(frappe.PermissionError, msg=user):
                get_prefill_draft(token)
            with self.assertRaises(frappe.PermissionError, msg=user):
                record_prefill_saved(token, "anything")
            self.assertEqual(prefill_link_status(token)["allowed"], False)
        # The page needs the write role; its draft endpoint then needs MCP User as well (above).
        self.assertTrue(page.is_permitted())  # as WRITE_ROLE_ONLY
        frappe.set_user(READER)
        self.assertFalse(page.is_permitted())
        frappe.set_user(PREFILLER)
        self.assertTrue(page.is_permitted())

    def test_users_not_allowed_to_create_are_told_only_that(self):
        result = self.prefill("Custom Field", {"label": "Anything"}, user=PREFILLER)
        self.assertEqual(result, {"allowed": False, "message": "You are not allowed to create Custom Field."})

    def test_forms_that_cannot_be_prefilled_are_refused(self):
        refused = {
            "Server Script": "can't be prefilled",  # runs code once saved
            "Has Role": "child table",  # filled in through its parent
            "OAuth Client": "not available over MCP",  # holds credentials
            "No Such DocType": "not found",
        }
        frappe.set_user("Administrator")
        for doctype, message in refused.items():
            with self.subTest(doctype):
                with self.assertRaises((frappe.ValidationError, frappe.PermissionError)) as context:
                    prepare_draft(doctype, {"name": "x"})
                self.assertIn(message, str(context.exception))

    # Checking values

    def test_every_problem_is_reported_at_once(self):
        message = self.problems(
            "ToDo",
            {
                "description": "x",
                "nope": 1,
                "status": "Maybe",
                "date": "09-10-2026",
                "assigned_by_full_name": "Someone",
                "sender": "a@example.com",
                "assignment_rule": "Any",
                "allocated_to": "nobody@example.com",
            },
        )
        for expected in (
            "ToDo has no field 'nope'",
            "Status (status): must be one of: Open, Closed, Cancelled",
            "Due Date (date): must be written as YYYY-MM-DD",
            "(assigned_by_full_name): the form fills it in from assigned_by.full_name",
            "(sender): it is hidden on the form",
            "(assignment_rule): it is read-only",
            "Allocated To (allocated_to): there is no User 'nobody@example.com' that you may link here",
        ):
            self.assertIn(expected, message)

    def test_values_are_stored_as_the_fields_store_them(self):
        meta = frappe.get_meta("ToDo")
        cases = [
            ("Check", "1", 1),
            ("Check", False, 0),
            ("Int", "3", 3),
            ("Float", "2.50", 2.5),
            ("Currency", 450, 450.0),
            ("Rating", 0.6, 0.6),
            ("Date", "2026-10-09", "2026-10-09"),
            ("Datetime", "2026-10-09T10:30", "2026-10-09 10:30:00"),
            ("Time", "09:05", "09:05:00"),
            ("Data", 42, "42"),
        ]
        for fieldtype, value, expected in cases:
            with self.subTest(fieldtype=fieldtype, value=value):
                df = frappe._dict(fieldtype=fieldtype)
                self.assertEqual(clean_value(meta, df, value, {}, [], "label", "ToDo"), expected)

    def test_values_a_field_cannot_hold_are_refused(self):
        meta = frappe.get_meta("ToDo")
        cases = [
            ("Check", 2),
            ("Int", "3.5"),
            ("Int", True),
            ("Float", "abc"),
            ("Float", "nan"),
            ("Rating", 3),
            ("Duration", -5),
            ("Date", "09-10-2026"),
            ("Date", 20261009),
            ("Datetime", "2026-10-09 10:30:00+05:30"),
            ("Time", "9am"),
            ("Data", "x" * 141),
            ("Data", ["a", "list"]),
        ]
        for fieldtype, value in cases:
            with self.subTest(fieldtype=fieldtype, value=value), self.assertRaises(ValueProblem):
                clean_value(meta, frappe._dict(fieldtype=fieldtype), value, {}, [], "label", "ToDo")

    def test_fields_users_could_not_fill_in_are_refused(self):
        editable = {0}
        for df, reason in (
            (frappe._dict(fieldtype="Attach", permlevel=0), "can't be prefilled"),
            (frappe._dict(fieldtype="Code", permlevel=0), "can't be prefilled"),
            (frappe._dict(fieldtype="Password", permlevel=0), "can't be prefilled"),
            (frappe._dict(fieldtype="Data", permlevel=0, fetch_from="customer.name"), "fills it in"),
            (frappe._dict(fieldtype="Data", permlevel=0, read_only=1), "read-only"),
            (frappe._dict(fieldtype="Data", permlevel=0, hidden=1), "hidden"),
            (frappe._dict(fieldtype="Data", permlevel=1), "not allowed to edit"),
        ):
            with self.subTest(df=df), self.assertRaises(ValueProblem) as context:
                check_field(df, editable)
            self.assertIn(reason, str(context.exception))
        # Fetched only when empty, so the user may set it.
        check_field(frappe._dict(fieldtype="Data", permlevel=0, fetch_from="x.y", fetch_if_empty=1), editable)

    # Linked records

    def test_a_linked_record_is_found_by_its_title(self):
        result = self.prefill("ToDo", {"description": "x", "allocated_to": "Prefill Target Unique"})
        self.assertEqual(result["values"]["allocated_to"], TARGET)
        self.assertIn(f"'Prefill Target Unique' is User {TARGET}", result["matched"][0])

    def test_a_title_shared_by_several_records_asks_for_the_id(self):
        message = self.problems("ToDo", {"description": "x", "allocated_to": "Prefill Twin"})
        self.assertIn("User records with that name", message)
        for twin in TWINS:
            self.assertIn(twin, message)

    def test_user_permissions_apply_to_links_as_on_save(self):
        allowed = frappe.get_all("Role", pluck="name", limit=2)
        restricted = {"Role": [{"doc": allowed[0]}], "User": [{"doc": TARGET}]}
        with patch("rtcamp_mcp.mcp.prefill.get_user_permissions", return_value=restricted):
            self.assertEqual(
                self.prefill("ToDo", {"description": "x", "role": allowed[0]})["values"]["role"], allowed[0]
            )
            # A record the user permissions exclude gets the same answer as one that doesn't exist.
            self.assertIn(
                f"there is no Role '{allowed[1]}' that you may link here",
                self.problems("ToDo", {"description": "x", "role": allowed[1]}),
            )
            self.assertIn(
                "there is no Role 'No Such Role' that you may link here",
                self.problems("ToDo", {"description": "x", "role": "No Such Role"}),
            )
            # allocated_to ignores user permissions, as it does on save.
            self.assertEqual(
                self.prefill("ToDo", {"description": "x", "allocated_to": TWINS[0]})["values"]["allocated_to"],
                TWINS[0],
            )
            # A restriction that applies only to another DocType doesn't apply here.
            other = {"Role": [{"doc": allowed[0], "applicable_for": "Custom Field"}]}
            with patch("rtcamp_mcp.mcp.prefill.get_user_permissions", return_value=other):
                df = frappe.get_meta("ToDo").get_field("role")
                self.assertEqual(resolve_link("Role", allowed[1], df, "ToDo", [], "role"), allowed[1])

    def test_links_need_select_permission_before_anything_is_looked_up(self):
        df = frappe.get_meta("ToDo").get_field("role")
        existing = frappe.get_all("Role", pluck="name", limit=1)[0]
        with (
            patch("rtcamp_mcp.mcp.prefill.frappe.has_permission", return_value=False),
            patch("rtcamp_mcp.mcp.prefill.frappe.db.exists", wraps=frappe.db.exists) as exists,
        ):
            # The same answer whether the record exists or not, and no lookup to tell them apart.
            for value in (existing, "No Such Role"):
                with self.assertRaises(ValueProblem) as context:
                    resolve_link("Role", value, df, "ToDo", [], "role")
                self.assertEqual(str(context.exception), "you are not allowed to link Role records")
            exists.assert_not_called()

            # As on the form, anyone may link a DocType.
            reference_type = frappe.get_meta("ToDo").get_field("reference_type")
            self.assertEqual(resolve_link("DocType", "ToDo", reference_type, "ToDo", [], "reference_type"), "ToDo")

    def test_a_dynamic_link_takes_its_doctype_from_its_field(self):
        self.assertIn(
            "set reference_type too", self.problems("ToDo", {"description": "x", "reference_name": self.todo.name})
        )
        result = self.prefill("ToDo", {"description": "x", "reference_type": "ToDo", "reference_name": self.todo.name})
        self.assertEqual(result["values"]["reference_name"], self.todo.name)

    # Child tables

    def test_child_table_rows_are_checked_and_kept_in_order(self):
        result = self.prefill(
            "Contact",
            {
                "first_name": "Prefill",
                "email_ids": [{"email_id": "one@example.com", "is_primary": 1}, {"email_id": "two@example.com"}],
                "links": [{"link_doctype": "User", "link_name": TARGET}],
            },
        )
        self.assertEqual(result["rows"], {"email_ids": 2, "links": 1})
        tables = {table["fieldname"]: table["rows"] for table in get_prefill_draft(token_of(result))["tables"]}
        self.assertEqual(tables["email_ids"][0], [["email_id", "one@example.com"], ["is_primary", 1]])
        self.assertEqual(tables["links"][0], [["link_doctype", "User"], ["link_name", TARGET]])

    def test_problems_in_rows_say_which_row(self):
        message = self.problems(
            "Contact",
            {
                "first_name": "Prefill",
                "email_ids": [{"email_id": "ok@example.com"}, {"nope": 1}],
                "links": [{"link_name": TARGET}],
                "phone_nos": "not a list",
            },
        )
        self.assertIn("row 2: Contact Email has no field 'nope'", message)
        self.assertIn("row 1: Link Name (link_name): set link_doctype too", message)
        self.assertIn("must be a list of rows", message)

    # Changing a record

    def test_changes_open_the_record_with_only_what_changes(self):
        result = self.prefill(
            "ToDo",
            {"description": f"{TODO_PREFIX} to change", "priority": "High", "date": None},
            name=self.to_change,
        )
        self.assertTrue(result["complete"])
        self.assertEqual((result["doctype"], result["name"]), ("ToDo", self.to_change))
        self.assertEqual(result["values"], {"date": None, "priority": "High"})  # null empties the date
        self.assertEqual(result["unchanged"], ["Description (description)"])
        self.assertIn(f"opens ToDo {self.to_change} with these changes made", result["note"])

        draft = get_prefill_draft(token_of(result))
        self.assertEqual((draft["name"], draft["changed_since"]), (self.to_change, False))
        self.assertEqual(dict(draft["fields"]), {"date": None, "priority": "High"})
        self.assertEqual(frappe.db.get_value("ToDo", self.to_change, "priority"), "Medium")  # nothing saved

    def test_values_the_record_already_has_give_no_link(self):
        result = self.prefill("ToDo", {"priority": "Medium", "date": "2026-10-01"}, name=self.to_change)
        self.assertFalse(result["complete"])
        self.assertNotIn("url", result)
        self.assertEqual(result["unchanged"], ["Priority (priority)", "Due Date (date)"])  # in form order

    def test_a_required_field_cant_be_emptied(self):
        message = self.problems("ToDo", {"description": ""}, name=self.to_change)
        self.assertIn("Description (description): it is required, so it can't be emptied", message)

    def test_changes_need_write_permission_on_a_record_the_user_can_see(self):
        # A record the user can't read gets the same answer as one that doesn't exist.
        frappe.set_user(PREFILLER)
        for name in (self.to_change, "no-such-todo"):
            with self.assertRaises(frappe.DoesNotExistError) as context:
                prepare_draft("ToDo", {"priority": "Low"}, name=name)
            self.assertEqual(str(context.exception), f"There is no ToDo {name!r} that you may change")

        with patch(
            "frappe.has_permission", side_effect=lambda doctype, ptype="read", *args, **kwargs: ptype != "write"
        ):
            result = self.prefill("ToDo", {"priority": "Low"}, name=self.to_change)
        self.assertEqual(result, {"allowed": False, "message": f"You are not allowed to change ToDo {self.to_change}."})

        # And the role, before anything else.
        self.assertFalse(self.prefill("ToDo", {"priority": "Low"}, user=READER, name=self.to_change)["allowed"])

    def test_rows_are_changed_added_and_removed_by_their_name(self):
        first, second = (row.name for row in self.contact.email_ids)
        result = self.prefill(
            "Contact",
            {
                "email_ids": [
                    {"name": first, "email_id": "uno@example.com"},
                    {"name": second, "remove": True},
                    {"email_id": "three@example.com"},
                ]
            },
            name=self.contact.name,
        )
        self.assertEqual(result["rows"], {"email_ids": {"added": 1, "changed": 1, "removed": 1}})
        (table,) = get_prefill_draft(token_of(result))["tables"]
        self.assertEqual(
            table,
            {
                "fieldname": "email_ids",
                "rows": [
                    {"name": first, "remove": False, "fields": [["email_id", "uno@example.com"]]},
                    {"name": second, "remove": True, "fields": []},
                    {"name": None, "remove": False, "fields": [["email_id", "three@example.com"]]},
                ],
            },
        )

    def test_row_changes_must_name_rows_of_the_record(self):
        first = self.contact.email_ids[0].name
        message = self.problems(
            "Contact",
            {
                "email_ids": [
                    {"name": "not-a-row", "email_id": "x@example.com"},
                    {"name": first, "remove": True, "email_id": "y@example.com"},
                    {"name": first, "email_id": "z@example.com"},
                    {"remove": True},
                ]
            },
            name=self.contact.name,
        )
        self.assertIn("Email IDs, entry 1: there is no row 'not-a-row'", message)
        self.assertIn("Email IDs row 1: a row to remove takes only its name and remove", message)
        self.assertIn("Email IDs, entry 3: this row is listed twice", message)
        self.assertIn("Email IDs, new row 4: remove needs the name of the row to remove", message)

    def test_a_submitted_record_takes_only_changes_allowed_after_submitting(self):
        todo = frappe.get_doc("ToDo", self.to_change)
        todo.docstatus = 1
        priority = frappe.get_meta("ToDo").get_field("priority")
        with patch("frappe.get_doc", return_value=todo), patch.object(priority, "allow_on_submit", 1):
            message = self.problems("ToDo", {"priority": "Low", "date": "2026-11-01"}, name=self.to_change)
        self.assertIn("Date (date): it can't be changed once the record is submitted", message)
        self.assertNotIn("Priority", message)

        todo.docstatus = 2
        with patch("frappe.get_doc", return_value=todo):
            message = self.problems("ToDo", {"priority": "Low"}, name=self.to_change)
        self.assertIn("is cancelled, so it can't be changed", message)

    def test_a_field_set_only_once_cant_change(self):
        priority = frappe.get_meta("ToDo").get_field("priority")
        with patch.object(priority, "set_only_once", 1):
            message = self.problems("ToDo", {"priority": "Low"}, name=self.to_change)
        self.assertIn("Priority (priority): it can't be changed once the record is saved", message)

    def test_a_settings_page_is_changed_without_a_name(self):
        result = self.prefill("MCP Settings", {"call_log": "mcp_prefill_test"})
        self.assertEqual((result["name"], result["values"]), ("MCP Settings", {"call_log": "mcp_prefill_test"}))
        self.assertFalse(get_prefill_draft(token_of(result))["changed_since"])

    def test_saved_changes_are_reported_as_their_record(self):
        result = self.prefill("ToDo", {"priority": "High"}, name=self.to_save)
        token = token_of(result)
        self.assertFalse(record_prefill_saved(token, self.to_save))  # not saved since the link was made
        self.assertFalse(prefill_link_status(result["url"])["saved"])

        todo = frappe.get_doc("ToDo", self.to_save)
        todo.priority = "High"
        todo.save()
        self.assertFalse(record_prefill_saved(token, self.to_change))  # another record
        self.assertTrue(record_prefill_saved(token, self.to_save))
        status = prefill_link_status(result["url"])
        self.assertEqual((status["saved"], status["name"], status["state"]), (True, self.to_save, "Saved"))

    def test_get_document_says_whether_the_record_can_change(self):
        self.assertTrue(GetDocument().execute("ToDo", self.to_change)["can_change"])
        with patch("rtcamp_mcp.mcp.tools.can_write", return_value=False):
            self.assertFalse(GetDocument().execute("ToDo", self.to_change)["can_change"])

    # Through the MCP server

    def test_the_tool_works_through_the_mcp_server(self):
        tool = next(t for t in rpc(own_server(), "tools/list")["result"]["tools"] if t["name"] == "prefill_form")
        self.assertTrue(tool["annotations"]["readOnlyHint"])

        # Administrator may create anything, whatever the site has done to the DocType's permissions.
        result = call_tool("prefill_form", doctype="ToDo", values={"description": f"{TODO_PREFIX} via MCP"})
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        self.tokens.append(token_of(result["structuredContent"]))
        self.assertTrue(result["structuredContent"]["allowed"])

        frappe.set_user(PREFILLER)
        refused = call_tool("prefill_form", doctype="Custom Field", values={"label": "x"})
        self.assertEqual(refused["structuredContent"]["message"], "You are not allowed to create Custom Field.")

        frappe.set_user(READER)
        refused = call_tool("prefill_form", doctype="ToDo", values={"description": "x"})
        self.assertFalse(refused["structuredContent"]["allowed"])
        self.assertIn("not allowed to create or change records", refused["structuredContent"]["message"])

    def test_the_status_tool_works_through_the_mcp_server(self):
        tool = next(t for t in rpc(own_server(), "tools/list")["result"]["tools"] if t["name"] == "prefill_status")
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        result = self.prefill("ToDo", {"description": f"{TODO_PREFIX} status via MCP"})
        status = call_tool("prefill_status", link=result["url"])
        self.assertFalse(status.get("isError"), status["content"][0]["text"])
        self.assertFalse(status["structuredContent"]["saved"])

    def test_changes_go_through_the_mcp_server(self):
        result = call_tool(
            "prefill_form", doctype="ToDo", name=self.to_change, values={"priority": "Low", "date": None}
        )
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        changes = result["structuredContent"]
        self.tokens.append(token_of(changes))
        self.assertEqual((changes["name"], changes["values"]), (self.to_change, {"date": None, "priority": "Low"}))

    def test_clients_are_told_how_to_use_prefill_form(self):
        instructions = rpc(own_server(), "initialize", {"clientInfo": {"name": "test"}})["result"]["instructions"]
        self.assertIn("prefill_form", instructions)
        self.assertIn("Never say the record was created or saved", instructions)
        self.assertIn("tell them only that they are not allowed", instructions)
        self.assertIn("for the ones they haven't given", instructions)
        self.assertIn("the required child_fields of any table rows you will add", instructions)
        self.assertIn("If nothing is missing, go on without asking", instructions)
        self.assertIn("never make up a value", instructions)
        self.assertIn("call prefill_status with the link", instructions)
        self.assertIn("and no tool that changes data does it, you cannot do it or prepare it", instructions)
        self.assertIn("If its can_change is false, tell the user only that they are not", instructions)
        self.assertIn("Never say the record was changed or saved", instructions)
        # A request that takes several records goes through them one at a time.
        self.assertIn("Go through them one at a time, each before the records that link to it", instructions)
        self.assertIn("Don't lay out a plan or ask about later records up front", instructions)
        self.assertIn("ask them to tell you when they have saved it", instructions)
        self.assertIn("Then go on to the next record, if there is one", instructions)


def token_of(result: dict) -> str:
    return result["url"].rsplit("/", 1)[1]


def make_user(email: str, first_name: str, last_name: str, roles: list[str]) -> None:
    frappe.get_doc(
        {
            "doctype": "User",
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "send_welcome_email": 0,
            "roles": [{"role": role} for role in roles],
        }
    ).insert(ignore_permissions=True)
