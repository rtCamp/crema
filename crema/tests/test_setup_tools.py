"""The planner's tools (mcp/tools/setup.py), called as a client calls them: saving and revising a
setup plan, showing it, applying and skipping its sections, and reverting its steps.

The plans change the document tools' test DocTypes: orders, named by the ERP, and templates, named
by hand. Tool calls commit, so the fixtures are committed in setUpClass and deleted by a class
cleanup.
"""

import json
import re
from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_url_to_list, now

from crema.install import create_mcp_roles
from crema.mcp.card import TOOL_META
from crema.mcp.changes import custom_fieldname
from crema.mcp.plan_view import VIEW_META, VIEW_URI, view_labels
from crema.mcp.plans import FAILED, STOPPED
from crema.mcp.registry import get_server
from crema.mcp.server import RESOURCE_NOT_FOUND
from crema.mcp.setup_runs import section_run
from crema.mcp.skills import sync_standard_skills
from crema.mcp.tools.setup import after_section
from crema.tests.test_document_tools import CLERK_ROLE, ORDER, TEMPLATE, delete_test_records, make_doctypes
from crema.tests.test_mcp import call_tool, delete_call_logs, make_user, rpc, tool_names
from crema.utils.contants import (
    ACTION_LOG_DOCTYPE,
    MCP_APP_MIME_TYPE,
    MCP_PLANNER_ROLE,
    MCP_USER_ROLE,
    MCP_WRITE_ROLE,
    SETUP_CHANGE_DOCTYPE,
    SETUP_PLAN_DOCTYPE,
    SETUP_PLAN_VIEW_URI,
    SETUP_REQUIREMENT_DOCTYPE,
    SETUP_SECTION_DOCTYPE,
    SETUP_STEP_DOCTYPE,
)

PLANNER = "mcp-setup-planner@example.com"
# A planner without the role that may create orders and templates.
NEWCOMER = "mcp-setup-newcomer@example.com"
USERS = (PLANNER, NEWCOMER)
PLAN_TITLE = "crema setup tools test"
SECTIONS = [{"section": "Orders"}, {"section": "Templates", "description": "Mail"}, {"section": "Follow-ups"}]
REQUIREMENTS = [{"requirement_id": "R-01", "requirement": "Orders and templates", "quote": "We need", "page": "2"}]
# A step done by hand's instructions: a guide to follow.
GUIDE = "Where: Document Naming Settings.\n1. In Select Transaction, choose Sales Invoice.\n2. Click Update."
PLANNER_GUIDES = {"setup-plans", "frappe-setup-planner"}
PLANNER_GUIDE_PARTS = {
    "setup-plans-applying",
    "frappe-setup-fields",
    "frappe-setup-scripts",
    "frappe-setup-workflows",
    "frappe-setup-messages",
    "frappe-setup-rollback",
    "frappe-setup-manual",
    "frappe-setup-erpnext",
}
PLANNER_TOOLS = {"save_setup_plan", "show_setup_plan", "apply_setup_section", "skip_setup_section", "revert_setup_step"}


def create(doctype: str, name: str | None = None, **values) -> dict:
    arguments = {"doctype": doctype, "values": values, **({"name": name} if name else {})}
    return {"tool": "create_document", "arguments": arguments}


def update(doctype: str, name: str, **values) -> dict:
    return {"tool": "update_document", "arguments": {"doctype": doctype, "name": name, "values": values}}


def step(step_id: str, section: str, doctype: str, *changes: dict, **values) -> dict:
    return {
        "step_id": step_id,
        "section": section,
        "kind": "Change",
        "summary": f"{doctype}: {len(changes)}",
        "target_doctype": doctype,
        "changes": list(changes),
        **values,
    }


def planner_on():
    return patch("crema.mcp.access.planner_enabled", return_value=True)


class TestSetupTools(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.delete_fixtures()
        cls.addClassCleanup(cls.delete_fixtures)
        cls.addClassCleanup(delete_call_logs, now(), (*USERS, "Administrator"))
        cls.enterClassContext(planner_on())

        create_mcp_roles()
        frappe.get_doc({"doctype": "Role", "role_name": CLERK_ROLE}).insert(ignore_permissions=True)
        make_doctypes()
        make_user(PLANNER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE, CLERK_ROLE])
        make_user(NEWCOMER, [MCP_USER_ROLE, MCP_WRITE_ROLE, MCP_PLANNER_ROLE])
        frappe.get_doc({"doctype": TEMPLATE, "subject": "Hi"}).insert(set_name="Setup tools there")
        cls.kept = frappe.get_doc({"doctype": ORDER, "customer_name": "Setup kept", "amount": 1}).insert().name
        # The planner's guides, as migrate syncs them.
        sync_standard_skills()
        frappe.db.commit()  # nosemgrep

    @classmethod
    def delete_fixtures(cls):
        frappe.set_user("Administrator")
        plans_made = frappe.get_all(SETUP_PLAN_DOCTYPE, {"title": ["like", f"{PLAN_TITLE}%"]}, pluck="name")
        if plans_made:
            steps = frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": ("in", plans_made)}, pluck="name")
            if steps:
                frappe.db.delete(SETUP_CHANGE_DOCTYPE, {"parent": ("in", steps)})
                frappe.db.delete(SETUP_STEP_DOCTYPE, {"name": ("in", steps)})
            for doctype in (SETUP_SECTION_DOCTYPE, SETUP_REQUIREMENT_DOCTYPE):
                frappe.db.delete(doctype, {"parent": ("in", plans_made)})
            frappe.db.delete(SETUP_PLAN_DOCTYPE, {"name": ("in", plans_made)})
            frappe.db.delete("DocShare", {"share_doctype": SETUP_PLAN_DOCTYPE, "share_name": ("in", plans_made)})
        for email in USERS:
            if frappe.db.exists("User", email):
                frappe.delete_doc("User", email, force=True, ignore_permissions=True)
        delete_test_records()
        frappe.db.commit()  # nosemgrep

    def tearDown(self):
        frappe.set_user("Administrator")
        super().tearDown()

    def call(self, tool: str, as_user: str = PLANNER, **arguments) -> dict:
        frappe.set_user(as_user)
        return call_tool(tool, server=get_server(), **arguments)

    def ask(self, tool: str, as_user: str = PLANNER, **arguments) -> dict:
        result = self.call(tool, as_user, **arguments)
        self.assertFalse(result.get("isError"), result["content"][0]["text"])
        return result["structuredContent"]

    def confirm(self, tool: str, as_user: str = PLANNER, **arguments) -> dict:
        token = self.ask(tool, as_user, **arguments)["confirmation_token"]
        return self.ask(tool, as_user, **arguments, confirmation_token=token)

    def refused(self, tool: str, *messages: str, as_user: str = PLANNER, **arguments) -> str:
        result = self.call(tool, as_user, **arguments)
        self.assertTrue(result.get("isError"), result)
        text = result["content"][0]["text"]
        for message in messages:
            self.assertIn(message, text)
        return text

    def save(self, *steps: dict, **arguments) -> dict:
        """Save a new plan with the test sections and requirement, once the user confirms it, with a
        title of its own: no two plans share one."""
        title = f"{PLAN_TITLE} {frappe.generate_hash(length=8)}"
        plan = {"title": title, "requirements": REQUIREMENTS, "sections": SECTIONS, "steps": list(steps)}
        return self.confirm("save_setup_plan", **plan | arguments)

    def share(self, plan: str, user: str = NEWCOMER, write: int = 1) -> None:
        """Share the plan with another planner, as its planner does."""
        frappe.set_user(PLANNER)
        frappe.share.add(SETUP_PLAN_DOCTYPE, plan, user, write=write)
        frappe.db.commit()  # nosemgrep

    def changes(self, plan: str, step_id: str) -> list:
        return frappe.get_doc(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": step_id}).changes

    def test_only_planners_get_the_planner_tools(self):
        frappe.set_user(PLANNER)
        self.assertLessEqual(PLANNER_TOOLS, tool_names(get_server()))
        with patch("crema.mcp.access.planner_enabled", return_value=False):
            self.assertFalse(PLANNER_TOOLS & tool_names(get_server()))

    def read_view(self, uri: str = VIEW_URI) -> dict:
        frappe.set_user(PLANNER)
        return rpc(get_server(), "resources/read", {"uri": uri})

    def test_the_planners_tools_are_shown_in_the_plan_view(self):
        frappe.set_user(PLANNER)
        tools = {tool["name"]: tool for tool in rpc(get_server(), "tools/list")["result"]["tools"]}
        self.assertEqual(
            {name: tools[name]["_meta"] for name in PLANNER_TOOLS}, dict.fromkeys(PLANNER_TOOLS, VIEW_META)
        )
        self.assertEqual(tools["create_document"]["_meta"], TOOL_META)
        self.assertRegex(VIEW_URI, rf"^{re.escape(SETUP_PLAN_VIEW_URI)}/[0-9a-f]{{12}}$")

        with patch("crema.mcp.plan_view._", lambda text: f"[{text}]"):
            [view] = self.read_view()["result"]["contents"]
        self.assertEqual((view["mimeType"], view["_meta"]), (MCP_APP_MIME_TYPE, {"ui": {"prefersBorder": False}}))
        labels = json.loads(re.search(r"const L = (\{.*\});", view["text"]).group(1))
        self.assertEqual(set(labels), set(view_labels()))
        # Every text the view uses is there.
        self.assertLessEqual(set(re.findall(r"\bL\.(\w+)", view["text"])), set(labels))
        self.assertEqual((labels["apply"], labels["values"]["Partly applied"]), ("[Apply]", "[Partly applied]"))
        # Views in earlier chats ask for the URI of their version.
        [older] = self.read_view(f"{SETUP_PLAN_VIEW_URI}/0123456789ab")["result"]["contents"]
        self.assertEqual(older["text"], self.read_view()["result"]["contents"][0]["text"])
        resources = rpc(get_server(), "resources/list")["result"]["resources"]
        self.assertNotIn(VIEW_URI, [resource["uri"] for resource in resources])

    def test_no_text_can_close_the_plan_views_script(self):
        with patch("crema.mcp.plan_view._", lambda text: "</script><img src=x onerror=alert(1)>"):
            text = self.read_view()["result"]["contents"][0]["text"]
        self.assertEqual(text.count("</script>"), 1)
        self.assertIn("\\u003c/script>\\u003cimg", text)

    def test_only_planners_get_the_plan_view(self):
        with patch("crema.mcp.access.planner_enabled", return_value=False):
            self.assertEqual(self.read_view()["error"]["code"], RESOURCE_NOT_FOUND)
        frappe.set_user(NEWCOMER)
        # A planner who may only read gets show_setup_plan, and the view it is shown in.
        with patch("crema.mcp.registry.can_write", return_value=False):
            self.assertEqual(
                rpc(get_server(), "resources/read", {"uri": VIEW_URI})["result"]["contents"][0]["uri"], VIEW_URI
            )

    def test_the_planners_guides_go_only_to_those_who_get_its_tools(self):
        def guides() -> set[str]:
            frappe.set_user(PLANNER)
            return {resource["name"] for resource in rpc(get_server(), "resources/list")["result"]["resources"]}

        self.assertLessEqual(PLANNER_GUIDES | PLANNER_GUIDE_PARTS, guides())
        # Only the guides are listed; get_skill offers their parts.
        instructions = rpc(get_server(), "initialize")["result"]["instructions"]
        self.assertIn("- frappe-setup-planner: Use before save_setup_plan", instructions)
        self.assertIn("There are two kinds of plan. A setup plan (save_setup_plan)", instructions)
        self.assertFalse([part for part in PLANNER_GUIDE_PARTS if part in instructions])
        parts = self.ask("get_skill", slug="frappe-setup-planner")["parts"]
        self.assertEqual({part["slug"] for part in parts}, PLANNER_GUIDE_PARTS - {"setup-plans-applying"})
        with patch("crema.mcp.access.planner_enabled", return_value=False):
            self.assertFalse((PLANNER_GUIDES | PLANNER_GUIDE_PARTS) & guides())
            self.assertNotIn("two kinds of plan", rpc(get_server(), "initialize")["result"]["instructions"])
            # Nor are they read by name.
            self.refused("get_skill", "There is no guide named setup-plans", slug="setup-plans")

    def test_a_plan_is_checked_as_a_whole_before_it_is_saved(self):
        self.refused(
            "save_setup_plan",
            "Step S-01 uses records it can't: S-03 is applied after S-01.",
            "Step S-03 names requirements the plan doesn't list: R-09.",
            "Step S-02: the plan has no section Billing.",
            title=PLAN_TITLE,
            requirements=REQUIREMENTS,
            sections=SECTIONS,
            steps=[
                step("S-01", "Orders", ORDER, create(ORDER, customer_name="{{S-03.name}}")),
                step("S-02", "Billing", ORDER, create(ORDER, customer_name="B")),
                step("S-03", "Follow-ups", ORDER, create(ORDER, customer_name="C"), requirement_ids=["R-09"]),
            ],
        )
        # Then each change, on the site as it is.
        self.refused(
            "save_setup_plan",
            "S-01.2: Amount takes a number.",
            "S-02.2: S-02.1 makes MCP Test Template Twice already.",
            "S-03: There is already a MCP Test Template named Setup tools there, with other values",
            title=PLAN_TITLE,
            requirements=REQUIREMENTS,
            sections=SECTIONS,
            steps=[
                step("S-01", "Orders", ORDER, create(ORDER, customer_name="A"), create(ORDER, amount="lots")),
                step("S-02", "Templates", TEMPLATE, create(TEMPLATE, "Twice", subject="x"), create(TEMPLATE, "Twice")),
                step("S-03", "Follow-ups", TEMPLATE, create(TEMPLATE, "Setup tools there", subject="Other")),
            ],
        )
        self.assertFalse(frappe.db.exists(SETUP_PLAN_DOCTYPE, {"title": PLAN_TITLE}))

    def test_a_plan_uses_each_field_by_the_name_it_will_have(self):
        def field(label: str, **values) -> dict:
            return create("Custom Field", dt=ORDER, label=label, fieldtype="Date", **values)

        def script(text: str) -> dict:
            return create("Client Script", "Setup tools fields", dt=ORDER, view="Form", script=text)

        def setter(field_name: str) -> dict:
            values = {"doctype_or_field": "DocField", "property": "reqd", "property_type": "Check", "value": "1"}
            return create("Property Setter", doc_type=ORDER, field_name=field_name, **values)

        wrong = (
            "frappe.ui.form.on('MCP Test Order', {\n  validate(frm) {\n"
            "    if (!frm.doc.setup_po_date) frm.set_value('amout', 1);\n"
            "    frappe.model.set_value(cdt, cdn, 'qty', frm.doc.custom_setup_po_dat);\n  }\n});"
        )
        plan = {"title": PLAN_TITLE, "requirements": REQUIREMENTS, "sections": SECTIONS}
        self.refused(
            "save_setup_plan",
            "S-01: The ERP names this field custom_setup_po_date, from its label, not setup_po_date",
            f"S-01: remarkz isn't a field of {ORDER}, and no earlier change adds it. Did you mean remarks?",
            "S-02: setup_po_date won't be a field: the ERP names it custom_setup_po_date, from its label.",
            f"S-02: amout isn't a field of {ORDER}, and no earlier change adds it. Did you mean amount?",
            f"S-02: custom_setup_po_dat isn't a field of {ORDER}, and no earlier change adds it. Did you mean "
            "custom_setup_po_date?",
            # A field is used only once an earlier change adds it.
            f"S-03: custom_setup_follow_up isn't a field of {ORDER}, and no earlier change adds it.",
            **plan,
            steps=[
                step(
                    "S-01",
                    "Orders",
                    "Custom Field",
                    field("Setup PO Date", fieldname="setup_po_date", insert_after="remarkz"),
                ),
                step("S-02", "Templates", "Client Script", script(wrong)),
                step("S-03", "Templates", "Property Setter", setter("custom_setup_follow_up")),
                step("S-04", "Follow-ups", "Custom Field", field("Setup Follow Up")),
            ],
        )

        right = (
            "frappe.ui.form.on('MCP Test Order Item', {\n  qty(frm, cdt, cdn) {\n"
            "    if (!frm.doc.custom_setup_po_date) frm.set_value('amount', 1);\n"
            "    frappe.model.set_value(cdt, cdn, 'item', frm.doc.customer_name);\n  }\n});"
        )
        steps = [
            step("S-01", "Orders", "Custom Field", field("Setup PO Date", insert_after="remarks")),
            step("S-02", "Templates", "Client Script", script(right)),
            step("S-03", "Templates", "Property Setter", setter("custom_setup_po_date")),
            # A field may fetch one of the linked DocType's standard fields.
            step(
                "S-04",
                "Follow-ups",
                "Custom Field",
                create(
                    "Custom Field",
                    dt=ORDER,
                    label="Setup Previous Order",
                    fieldtype="Data",
                    fetch_from="previous_order.name",
                ),
            ),
        ]
        plan["title"] = f"{PLAN_TITLE} fields"
        result = self.call("save_setup_plan", **plan, steps=steps)
        preview = result["structuredContent"]
        [added] = [table for table in preview["preview"]["tables"] if table["label"] == "Fields it adds"]
        self.assertEqual(
            added["rows"],
            [
                ["S-01", ORDER, "custom_setup_po_date", "Setup PO Date"],
                ["S-04", ORDER, "custom_setup_previous_order", "Setup Previous Order"],
            ],
        )
        # The plan view shows it with the change.
        [change] = result["_meta"]["view_only"]["draft"]["sections"][0]["steps"][0]["changes"]
        self.assertEqual(change["fieldname"], "custom_setup_po_date")

    def test_a_field_is_used_by_the_name_it_has_once_it_is_there(self):
        # The site has the field, with the values the plan gives it, under a fieldname of its own.
        frappe.set_user("Administrator")
        values = {"dt": ORDER, "label": "Setup PO Ref", "fieldtype": "Data"}
        frappe.get_doc({"doctype": "Custom Field", "fieldname": "setup_po_ref", **values}).insert()
        frappe.db.commit()  # nosemgrep
        reqd = {"doctype_or_field": "DocField", "property": "reqd", "property_type": "Check", "value": "1"}

        def steps(field_name: str) -> list[dict]:
            setter = create("Property Setter", doc_type=ORDER, field_name=field_name, **reqd)
            return [
                step("S-01", "Orders", "Custom Field", create("Custom Field", **values)),
                step("S-02", "Templates", "Property Setter", setter),
            ]

        plan = {"title": f"{PLAN_TITLE} there", "requirements": REQUIREMENTS, "sections": SECTIONS}
        self.refused(
            "save_setup_plan",
            "S-02: custom_setup_po_ref isn't the name of the field S-01 adds: it is setup_po_ref. Use setup_po_ref.",
            as_user="Administrator",
            **plan,
            steps=steps("custom_setup_po_ref"),
        )
        preview = self.ask("save_setup_plan", "Administrator", **plan, steps=steps("setup_po_ref"))["preview"]
        [added] = [table for table in preview["tables"] if table["label"] == "Fields it adds"]
        self.assertEqual(added["rows"], [["S-01", ORDER, "setup_po_ref", "Setup PO Ref"]])

    def test_a_field_made_under_another_name_is_used_by_it(self):
        """As when a hook names Custom Fields its own way: the plan expects one fieldname, and the
        field is made with another, which the plan's later changes then use."""
        real = custom_fieldname

        def expected(values: dict) -> str | None:
            return "custom_setup_expected" if values.get("label") == "Setup Made" else real(values)

        bold = {"doctype_or_field": "DocField", "property": "bold", "property_type": "Check", "value": "1"}
        uses = "frappe.ui.form.on('MCP Test Order', {\n  refresh(frm) {\n    frm.toggle_reqd('custom_setup_expected', 1);\n  }\n});"
        steps = [
            step(
                "S-01", "Orders", "Custom Field", create("Custom Field", dt=ORDER, label="Setup Made", fieldtype="Data")
            ),
            step(
                "S-02",
                "Orders",
                "Property Setter",
                create("Property Setter", doc_type=ORDER, field_name="custom_setup_expected", **bold),
            ),
            step(
                "S-03",
                "Templates",
                "Client Script",
                create("Client Script", "Setup tools made", dt=ORDER, view="Form", script=uses),
            ),
        ]
        with ExitStack() as stack:
            for module in ("changes", "field_references", "setup_proposals", "setup_runs", "tools.setup"):
                stack.enter_context(patch(f"crema.mcp.{module}.custom_fieldname", expected))
            plan = {"title": f"{PLAN_TITLE} made", "requirements": REQUIREMENTS, "sections": SECTIONS}
            saved = self.confirm("save_setup_plan", "Administrator", **plan, steps=steps)
            applied = self.confirm("apply_setup_section", "Administrator", plan=saved["plan"], section="Orders")

        self.assertEqual(applied["changes"][0]["result"]["fieldname"], "custom_setup_made")
        self.assertIn(
            "S-01 made its field as custom_setup_made, not custom_setup_expected. The plan's changes that used "
            "custom_setup_expected use custom_setup_made now: S-02, S-03.",
            applied["message"],
        )
        # The change in the same run was made with it; the later section's uses it, edited.
        self.assertTrue(frappe.db.exists("Property Setter", {"doc_type": ORDER, "field_name": "custom_setup_made"}))
        [script] = self.changes(saved["plan"], "S-03")
        self.assertIn("frm.toggle_reqd('custom_setup_made', 1)", json.loads(script.arguments)["values"]["script"])
        self.assertEqual(script.edited, 1)

    def test_the_plan_view_shows_a_plan_in_full_before_it_is_saved(self):
        first = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup draft"))
        manual = {
            "step_id": "S-02",
            "section": "Follow-ups",
            "kind": "Manual",
            "summary": "By hand",
            "instructions": GUIDE,
        }
        plan = {"title": f"{PLAN_TITLE} draft", "requirements": REQUIREMENTS, "sections": SECTIONS}
        frappe.set_user(PLANNER)
        result = call_tool("save_setup_plan", server=get_server(), **plan, steps=[first, manual])
        # The model is given the preview; the view, the plan as it would be saved.
        self.assertNotIn("view_only", result["content"][0]["text"])
        self.assertNotIn("view_only", result["structuredContent"])
        draft = result["_meta"]["view_only"]["draft"]
        self.assertEqual((draft["title"], draft["may_change"]), (plan["title"], True))
        self.assertNotIn("plan", draft)
        orders, _templates, follow_ups = draft["sections"]
        [saved_first], [saved_manual] = orders["steps"], follow_ups["steps"]
        self.assertEqual(saved_first["changes"][0]["arguments"]["values"], {"customer_name": "Setup draft"})
        self.assertEqual((saved_first["changes"][0]["site_state"], saved_first["saved"]), ("New", False))
        self.assertEqual((saved_manual["kind"], saved_manual["instructions"]), ("Manual", GUIDE))
        self.assertEqual([item["requirement_id"] for item in draft["requirements"]], ["R-01"])

        # A revision shows the whole plan, with the steps it gives or drops.
        saved = self.confirm("save_setup_plan", **plan, steps=[first, manual])
        frappe.set_user(PLANNER)
        revised = call_tool("save_setup_plan", server=get_server(), plan=saved["plan"], drop_steps=["S-02"])
        draft = revised["_meta"]["view_only"]["draft"]
        shown = {item["step_id"]: item for section in draft["sections"] for item in section["steps"]}
        self.assertEqual(draft["plan"], saved["plan"])
        self.assertEqual((shown["S-01"]["saved"], shown["S-01"].get("revised")), (True, None))
        self.assertEqual((shown["S-02"]["status"], shown["S-02"]["revised"]), ("Skipped", True))

    def test_steps_by_hand_and_for_a_developer_go_last(self):
        manual = {"kind": "Manual", "summary": "Naming", "instructions": GUIDE}
        developer = {"kind": "Needs development", "summary": "Sync", "instructions": "Build it."}
        steps = [
            step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup by hand first")),
            {**manual, "step_id": "S-02", "section": "Orders"},
            {**developer, "step_id": "S-03", "section": "Templates"},
            step("S-04", "Follow-ups", ORDER, create(ORDER, customer_name="Setup by hand later")),
        ]
        self.refused(
            "save_setup_plan",
            "Step S-02 is done by hand, so it goes after every step with changes: put it in a section at the end "
            "of the plan, such as Manual setup.",
            "Step S-03 is for a developer, so it goes after every step with changes: put it in a section at the "
            "end of the plan, such as Development.",
            title=f"{PLAN_TITLE} by hand",
            requirements=REQUIREMENTS,
            sections=SECTIONS,
            steps=steps,
        )
        # At the end of the plan, after every section with changes, they are saved.
        steps = [
            step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup by hand first")),
            step("S-02", "Templates", ORDER, create(ORDER, customer_name="Setup by hand later")),
            {**manual, "step_id": "S-03", "section": "Follow-ups"},
            {**developer, "step_id": "S-04", "section": "Follow-ups"},
        ]
        self.save(*steps)
        # A step dropped from the plan doesn't count.
        plan = self.save(
            step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup kept first")),
            step("S-02", "Follow-ups", ORDER, create(ORDER, customer_name="Setup dropped")),
        )["plan"]
        added = {**manual, "step_id": "S-03", "section": "Follow-ups"}
        self.refused("save_setup_plan", "Step S-03 is done by hand", plan=plan, steps=[added])
        self.confirm("save_setup_plan", plan=plan, steps=[added], drop_steps=["S-02"])

    def test_a_step_done_by_hand_is_a_guide_to_follow(self):
        orders = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup guide"))
        by_hand = {"step_id": "S-02", "section": "Follow-ups", "kind": "Manual", "summary": "Naming"}
        developer = {"step_id": "S-03", "section": "Follow-ups", "kind": "Needs development", "summary": "Sync"}
        developer["instructions"] = "Build a nightly sync of orders."
        # A paragraph, or actions numbered on one line, is refused. A developer's spec isn't a guide.
        for instructions in (
            "In Document Naming Settings, choose Sales Invoice in Select Transaction, then click Update.",
            "Where: Document Naming Settings.\n1. Choose Sales Invoice. 2. Click Update.",
        ):
            self.refused(
                "save_setup_plan",
                "Step S-02 is done by hand, so its instructions are a guide to follow: put each action on a "
                'numbered line of its own, such as "1. In Select Transaction, choose Sales Invoice.", as the part '
                "frappe-setup-manual shows.",
                title=f"{PLAN_TITLE} guide",
                requirements=REQUIREMENTS,
                sections=SECTIONS,
                steps=[orders, {**by_hand, "instructions": instructions}, developer],
            )
        plan = self.save(orders, {**by_hand, "instructions": GUIDE}, developer)["plan"]

        # One written in Desk isn't checked, nor held to it when the plan is revised, until it is given.
        frappe.set_user("Administrator")
        written = {"step_id": "S-04", "section": "Follow-ups", "kind": "Manual", "summary": "Desk", "position": 4}
        written["instructions"] = "Set the naming series as the client asks."
        frappe.get_doc({"doctype": SETUP_STEP_DOCTYPE, "plan": plan, **written}).insert()
        self.confirm("save_setup_plan", plan=plan, steps=[{**developer, "instructions": "Build an hourly sync."}])
        self.refused("save_setup_plan", "Step S-04 is done by hand", plan=plan, steps=[written])
        # Nor when it is dropped.
        self.confirm("save_setup_plan", plan=plan, drop_steps=["S-04"])

    def test_a_plan_is_revised_by_its_id_not_saved_again(self):
        saved = self.save(step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup once")))
        again = {"title": saved["title"], "requirements": REQUIREMENTS, "sections": SECTIONS}
        self.refused(
            "save_setup_plan",
            f"There is already a setup plan titled {saved['title']} ({saved['plan']}). Revise that plan",
            **again,
        )
        # Revised by its ID, with only what changes.
        fixed = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup fixed"))
        self.confirm("save_setup_plan", plan=saved["plan"], steps=[fixed])
        self.assertEqual(frappe.db.count(SETUP_PLAN_DOCTYPE, {"title": saved["title"]}), 1)

    def test_a_failed_change_says_how_to_fix_only_its_step(self):
        stopped = {"status": STOPPED, "changes": [{"change": "S-03.2", "status": FAILED, "error": "No good."}]}
        message = after_section("plan-1", "Orders", stopped)
        self.assertIn("S-03.2 failed, so section Orders stopped: No good.", message)
        self.assertIn("call save_setup_plan with plan plan-1 and only step S-03, whole", message)

    def test_saving_a_plan_keeps_what_each_change_would_do_on_the_site(self):
        steps = [
            step(
                "S-01",
                "Orders",
                ORDER,
                create(ORDER, customer_name="Setup fresh"),
                create(ORDER, customer_name="Setup kept", amount=1),
            ),
            step(
                "S-02",
                "Templates",
                TEMPLATE,
                create(TEMPLATE, "Setup tools there", subject="Hi"),
                # Uses the record of a change not made yet: checked as far as it can be.
                create(TEMPLATE, "Setup tools new", subject="{{S-01.1.name}}"),
            ),
            step("S-03", "Templates", ORDER, update(ORDER, self.kept, amount=1), update(ORDER, self.kept, amount=2)),
            {
                "step_id": "S-04",
                "section": "Follow-ups",
                "kind": "Manual",
                "summary": "Naming",
                "instructions": GUIDE,
            },
        ]
        preview = self.ask(
            "save_setup_plan", title=PLAN_TITLE, requirements=REQUIREMENTS, sections=SECTIONS, steps=steps
        )["preview"]
        details = {detail["label"]: detail["value"] for detail in preview["details"]}
        self.assertEqual((preview["action"], preview["subject"]), ("Save setup plan", PLAN_TITLE))
        self.assertEqual(details["Changes to apply"], "2 New, 3 Exists, 1 Change")
        self.assertEqual([table["label"] for table in preview["tables"]], ["Orders", "Templates", "Follow-ups"])
        self.assertEqual(preview["tables"][0]["rows"], [["S-01", f"{ORDER}: 2", "1 New, 1 Exists"]])
        self.assertIn("changes nothing on the site", preview["note"])

        saved = self.save(*steps)
        plan = saved["plan"]
        self.assertTrue(saved["prerequisites"]["met"])
        self.assertIn("Next is section Orders: 1 to apply.", saved["message"])
        states = {
            (step_id, row.idx): (row.site_state, row.result_name)
            for step_id in ("S-01", "S-02", "S-03")
            for row in self.changes(plan, step_id)
        }
        self.assertEqual(
            states,
            {
                ("S-01", 1): ("New", None),
                ("S-01", 2): ("Exists", self.kept),
                ("S-02", 1): ("Exists", "Setup tools there"),
                ("S-02", 2): ("New", None),
                ("S-03", 1): ("Exists", self.kept),
                ("S-03", 2): ("Change", None),
            },
        )
        logged = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            {"tool": "save_setup_plan", "result": "Success", "user": PLANNER},
            ["ref_doctype", "ref_name"],
        )
        self.assertEqual((logged[0].ref_doctype, logged[0].ref_name), (SETUP_PLAN_DOCTYPE, plan))

        # Undoing it deletes the new plan, with its steps.
        undo = self.ask("undo_change", change_id=saved["change_id"])["preview"]
        self.assertEqual((undo["action"], undo["details"][0]["value"]), ("Delete setup plan", "4"))
        self.confirm("undo_change", change_id=saved["change_id"])
        self.assertFalse(frappe.db.exists(SETUP_PLAN_DOCTYPE, plan))
        self.assertFalse(frappe.db.exists(SETUP_STEP_DOCTYPE, {"plan": plan}))

    def test_a_plan_is_revised_by_step(self):
        first = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup revised"))
        template = step("S-02", "Templates", TEMPLATE, create(TEMPLATE, "Setup tools revised", subject="Hi"))
        plan = self.save(first, template)["plan"]
        self.confirm("apply_setup_section", plan=plan, section="Orders")

        changed = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Other"))
        self.refused(
            "save_setup_plan",
            "Change 1 of step S-01 is applied: revert it before changing or removing it.",
            plan=plan,
            steps=[changed],
        )
        # Kept as it is, with one more.
        more = step("S-01", "Orders", ORDER, *first["changes"], create(ORDER, customer_name="Setup more"))
        self.confirm("save_setup_plan", plan=plan, steps=[more], drop_steps=["S-02"])
        step_doc = frappe.get_doc(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": "S-01"})
        self.assertEqual(
            (step_doc.status, [row.status for row in step_doc.changes]), ("Partly applied", ["Applied", "Proposed"])
        )
        self.assertEqual(
            frappe.db.get_value(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": "S-02"}, "status"), "Skipped"
        )

        uses_dropped = step(
            "S-03", "Follow-ups", ORDER, create(ORDER, customer_name="Setup C", previous_order="{{S-02.name}}")
        )
        self.refused(
            "save_setup_plan", "S-02 is skipped, so the record it makes isn't there.", plan=plan, steps=[uses_dropped]
        )

        # Proposed again, and checked again on the site as it is now: the template is there already.
        frappe.set_user("Administrator")
        frappe.get_doc({"doctype": TEMPLATE, "subject": "Hi"}).insert(set_name="Setup tools revised")
        frappe.db.commit()  # nosemgrep
        self.confirm("save_setup_plan", plan=plan, steps=[template])
        [row] = self.changes(plan, "S-02")
        self.assertEqual((row.status, row.site_state, row.result_name), ("Proposed", "Exists", "Setup tools revised"))

    def test_steps_that_use_each_others_records_are_moved_together(self):
        first = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup moved"))
        using = step(
            "S-02", "Templates", ORDER, create(ORDER, customer_name="Setup after", previous_order="{{S-01.name}}")
        )
        plan = self.save(first, using)["plan"]
        # Saved one by one, S-01 is applied after S-02 for a moment: the plan is checked as a whole.
        moved = [{**first, "section": "Follow-ups", "position": 1}, {**using, "section": "Follow-ups", "position": 2}]
        self.confirm("save_setup_plan", plan=plan, steps=moved)
        saved = frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": plan}, ["step_id", "section"], order_by="step_id")
        self.assertEqual(
            [(row.step_id, row.section) for row in saved], [("S-01", "Follow-ups"), ("S-02", "Follow-ups")]
        )

    def test_a_plan_is_its_planners_unless_they_share_it(self):
        plan = self.save(step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup mine")))["plan"]
        step_name = frappe.db.get_value(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": "S-01"})
        planted = step("S-02", "Orders", ORDER, create(ORDER, customer_name="Setup planted"))

        # Another planner finds none of it, and may neither read nor change it.
        frappe.set_user(NEWCOMER)
        self.assertFalse(frappe.get_list(SETUP_PLAN_DOCTYPE, {"name": plan}))
        self.assertFalse(frappe.get_list(SETUP_STEP_DOCTYPE, {"plan": plan}))
        for doctype, name in ((SETUP_PLAN_DOCTYPE, plan), (SETUP_STEP_DOCTYPE, step_name)):
            self.assertFalse(frappe.has_permission(doctype, "read", name))
        # Nor plant a change in it, through Desk or the REST API, for its planner to apply.
        self.assertRaises(frappe.PermissionError, frappe.get_doc(SETUP_STEP_DOCTYPE, step_name).save)
        new_step = frappe.get_doc({"doctype": SETUP_STEP_DOCTYPE, "plan": plan})
        self.assertFalse(frappe.has_permission(SETUP_STEP_DOCTYPE, "create", new_step))
        # Nor through the planner's tools.
        self.refused("show_setup_plan", as_user=NEWCOMER, plan=plan)
        self.refused("save_setup_plan", as_user=NEWCOMER, plan=plan, steps=[planted])
        self.refused("apply_setup_section", as_user=NEWCOMER, plan=plan, section="Orders")
        self.refused("skip_setup_section", as_user=NEWCOMER, plan=plan, section="Orders")
        self.refused("revert_setup_step", as_user=NEWCOMER, plan=plan, step="S-01")
        # Nor a guest.
        frappe.set_user("Guest")
        self.assertFalse(frappe.has_permission(SETUP_PLAN_DOCTYPE, "read", plan))

        # Shared to read, the plan and its steps are read but not changed.
        self.share(plan, write=0)
        frappe.set_user(NEWCOMER)
        self.assertEqual(frappe.get_list(SETUP_STEP_DOCTYPE, {"plan": plan}, pluck="name"), [step_name])
        self.assertFalse(frappe.has_permission(SETUP_STEP_DOCTYPE, "write", step_name))
        self.assertEqual(self.ask("show_setup_plan", as_user=NEWCOMER, plan=plan)["plan"], plan)
        self.refused("save_setup_plan", as_user=NEWCOMER, plan=plan, steps=[planted])

        # Shared to change, the other planner works on it too.
        self.share(plan)
        self.confirm("save_setup_plan", as_user=NEWCOMER, plan=plan, steps=[planted])
        self.assertEqual(len(frappe.get_all(SETUP_STEP_DOCTYPE, {"plan": plan})), 2)

    def test_a_plan_shared_to_read_cant_be_taken_over(self):
        plan = self.save(step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup held")))["plan"]
        step_name = frappe.db.get_value(SETUP_STEP_DOCTYPE, {"plan": plan, "step_id": "S-01"})
        own = self.save(as_user=NEWCOMER)["plan"]
        self.share(plan, write=0)

        # Naming themselves its owner, as Desk or the REST API would send it, doesn't make it theirs.
        frappe.set_user(NEWCOMER)
        taken = frappe.get_doc(SETUP_PLAN_DOCTYPE, plan)
        taken.owner = NEWCOMER
        self.assertFalse(frappe.has_permission(SETUP_PLAN_DOCTYPE, "write", taken))
        self.assertRaises(frappe.PermissionError, taken.save)
        # Nor does moving its step into a plan of their own.
        moved = frappe.get_doc(SETUP_STEP_DOCTYPE, step_name)
        moved.plan = own
        self.assertFalse(frappe.has_permission(SETUP_STEP_DOCTYPE, "write", moved))
        self.assertRaises(frappe.PermissionError, moved.save)

        frappe.set_user("Administrator")
        self.assertEqual(frappe.db.get_value(SETUP_PLAN_DOCTYPE, plan, "owner"), PLANNER)
        self.assertEqual(frappe.db.get_value(SETUP_STEP_DOCTYPE, step_name, "plan"), plan)

    def test_a_section_is_applied_on_its_approval_as_far_as_each_call_goes(self):
        names = ("Setup one", "Setup two", "Setup three")
        orders = step("S-01", "Orders", ORDER, *(create(ORDER, customer_name=name) for name in names))
        plan = self.save(orders, step("S-02", "Templates", TEMPLATE, create(TEMPLATE, "Setup tools later")))["plan"]

        # A planner the plan is shared with, without the roles its changes need.
        self.share(plan)
        self.refused(
            "apply_setup_section",
            "Set up what the plan needs first:",
            f"To create {ORDER}, one of these roles: {CLERK_ROLE}, System Manager.",
            as_user=NEWCOMER,
            plan=plan,
            section="Orders",
        )
        self.refused("apply_setup_section", "Apply or skip Orders first", plan=plan, section="Templates")

        preview = self.ask("apply_setup_section", plan=plan, section="Orders")["preview"]
        self.assertEqual(preview["action"], "Apply Orders")
        self.assertEqual(
            [item["action"] for item in preview["steps"]][:2], [f"S-01.1: Create {ORDER}", f"S-01.2: Create {ORDER}"]
        )

        with patch("crema.mcp.setup_runs.plan_run_seconds", return_value=0):
            progress = self.confirm("apply_setup_section", plan=plan, section="Orders")
            self.assertEqual((progress["status"], progress["done"], progress["of"]), ("running", 1, 3))
            self.assertIn("Call apply_setup_section again to carry on", progress["message"])
            # The plan view follows the run, change by change; only the user who runs it may.
            watched = self.ask("get_section_progress", plan=plan, section="Orders")
            self.assertEqual(
                (watched["status"], [(item["change"], item["status"]) for item in watched["changes"]]),
                ("running", [("S-01.1", "done"), ("S-01.2", "pending"), ("S-01.3", "pending")]),
            )
            self.refused(
                "get_section_progress",
                "Section Orders has no run of yours.",
                as_user=NEWCOMER,
                plan=plan,
                section="Orders",
            )
            # Only the planner's tools go on with its run, which run_plan doesn't take.
            run = section_run(plan, "Orders")[0].plan_id
            for tool in ("run_plan", "get_plan_progress"):
                self.refused(tool, f"There is no plan {run} of yours.", plan_id=run)
            # Without a token: it carries on, on the approval.
            self.assertEqual(self.ask("apply_setup_section", plan=plan, section="Orders")["done"], 2)
            progress = self.ask("apply_setup_section", plan=plan, section="Orders")
        self.assertEqual(progress["status"], "finished")
        self.assertTrue(progress["message"].startswith("Section Orders is applied. Next is section Templates"))
        self.assertEqual(self.ask("get_section_progress", plan=plan, section="Orders")["status"], "finished")
        # Asked over and over, it isn't logged.
        self.assertFalse(
            frappe.db.exists(ACTION_LOG_DOCTYPE, {"user": PLANNER, "tool": "get_section_progress", "result": "Success"})
        )
        # The planner reverts its changes a step at a time.
        self.assertNotIn("change_id", progress["changes"][0]["result"])
        self.assertEqual({row.status for row in self.changes(plan, "S-01")}, {"Applied"})

        logged = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            {"user": PLANNER, "result": "Success", "ref_name": plan, "tool": "apply_setup_section"},
            pluck="plan",
        )
        made = frappe.get_all(
            ACTION_LOG_DOCTYPE, {"plan": ("in", logged), "tool": "create_document"}, pluck="ref_doctype"
        )
        self.assertEqual(made, [ORDER] * 3)

    def test_a_skipped_section_is_put_back_until_a_later_one_is_applied(self):
        plan = self.save(
            step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup skipped")),
            step("S-02", "Templates", TEMPLATE, create(TEMPLATE, "Setup tools after skip")),
        )["plan"]
        preview = self.ask("skip_setup_section", plan=plan, section="Orders")["preview"]
        self.assertEqual((preview["action"], preview["tables"][0]["rows"]), ("Skip Orders", [["S-01", f"{ORDER}: 1"]]))
        skipped = self.confirm("skip_setup_section", plan=plan, section="Orders")
        self.assertEqual(skipped["skipped"], ["S-01"])
        self.assertIn("Next is section Templates", skipped["message"])

        self.assertEqual(
            self.ask("undo_change", change_id=skipped["change_id"])["preview"]["action"], "Put back Orders"
        )
        self.assertEqual(self.confirm("undo_change", change_id=skipped["change_id"])["put_back"], ["S-01"])
        self.assertEqual(self.changes(plan, "S-01")[0].status, "Proposed")

        skipped = self.confirm("skip_setup_section", plan=plan, section="Orders")
        self.confirm("apply_setup_section", plan=plan, section="Templates")
        self.refused(
            "undo_change",
            "Changes of later sections are applied (S-02), so the changes of Orders can't be put back.",
            change_id=skipped["change_id"],
        )

    def test_a_step_is_reverted_last_first(self):
        first = step(
            "S-01",
            "Orders",
            ORDER,
            create(ORDER, customer_name="Setup A"),
            # The record of the change before it, in the same step.
            create(ORDER, customer_name="Setup B", previous_order="{{S-01.1.name}}"),
        )
        follow_up = step(
            "S-02", "Follow-ups", ORDER, create(ORDER, customer_name="Setup C", previous_order="{{S-01.2.name}}")
        )
        plan = self.save(first, follow_up)["plan"]
        self.confirm("apply_setup_section", plan=plan, section="Orders")
        self.confirm("apply_setup_section", plan=plan, section="Follow-ups")
        a, b = (row.result_name for row in self.changes(plan, "S-01"))
        self.assertEqual(frappe.db.get_value(ORDER, b, "previous_order"), a)

        # The follow-up links to B.
        self.refused("revert_setup_step", "S-01.2:", plan=plan, step="S-01")
        reverted = self.confirm("revert_setup_step", plan=plan, step="S-02")
        self.assertEqual((reverted["reverted"], reverted["status"]), (["S-02"], "Reverted"))

        preview = self.ask("revert_setup_step", plan=plan, step="S-01")["preview"]
        self.assertEqual(
            [item["action"] for item in preview["steps"]], [f"S-01.2: Delete {ORDER}", f"S-01.1: Delete {ORDER}"]
        )
        reverted = self.confirm("revert_setup_step", plan=plan, step="S-01")
        self.assertEqual((reverted["reverted"], reverted["status"]), (["S-01.2", "S-01.1"], "Reverted"))
        self.assertFalse(frappe.db.exists(ORDER, a) or frappe.db.exists(ORDER, b))
        self.assertEqual({row.status for row in self.changes(plan, "S-01")}, {"Reverted"})
        undone = frappe.get_all(
            ACTION_LOG_DOCTYPE, {"user": PLANNER, "tool": "undo_change", "result": "Success"}, pluck="ref_name"
        )
        self.assertLessEqual({a, b}, set(undone))

        sections = self.ask("show_setup_plan", plan=plan)["sections"]
        self.assertEqual(
            [(item["section"], item["state"]) for item in sections],
            [("Orders", "Ready"), ("Templates", "Done"), ("Follow-ups", "Waiting")],
        )

    def test_a_change_may_call_any_tool_that_changes_data_on_its_sections_approval(self):
        frappe.set_user("Administrator")
        doomed = frappe.get_doc({"doctype": ORDER, "customer_name": "Setup doomed"}).insert().name
        frappe.db.commit()  # nosemgrep
        made = step("S-01", "Orders", ORDER, create(ORDER, customer_name="Setup submitted"))
        submitted = step(
            "S-02",
            "Orders",
            ORDER,
            {"tool": "submit_document", "arguments": {"doctype": ORDER, "name": "{{S-01.name}}"}},
        )
        rows = [{"customer_name": "Setup imported one"}, {"customer_name": "Setup imported two"}]
        imported = step(
            "S-03", "Orders", ORDER, {"tool": "import_documents", "arguments": {"doctype": ORDER, "rows": rows}}
        )
        deleted = step(
            "S-04", "Orders", ORDER, {"tool": "delete_document", "arguments": {"doctype": ORDER, "name": doomed}}
        )

        # Not undo_change, which undoes one change: revert_setup_step undoes the plan's. Nor the plan tools.
        for tool in ("undo_change", "start_plan", "apply_setup_section", "no_such_tool"):
            self.refused(
                "save_setup_plan",
                f"Change 1 of step S-01: {tool} isn't a tool that changes data",
                title=f"{PLAN_TITLE} refused",
                sections=SECTIONS,
                steps=[step("S-01", "Orders", ORDER, {"tool": tool, "arguments": {"doctype": ORDER, "name": doomed}})],
            )
        plan = self.save(made, submitted, imported, deleted)["plan"]

        # The permissions each change needs, by its tool, for a planner the plan is shared with.
        self.share(plan)
        self.refused(
            "apply_setup_section",
            f"To submit {ORDER}, one of these roles: {CLERK_ROLE}, System Manager.",
            f"To delete {ORDER}, one of these roles: {CLERK_ROLE}, System Manager.",
            as_user=NEWCOMER,
            plan=plan,
            section="Orders",
        )

        # What can't be taken back, or deletes, is marked, and made on the section's approval too.
        preview = self.ask("apply_setup_section", plan=plan, section="Orders")["preview"]
        self.assertEqual(
            [(item["action"], item.get("tool_kind")) for item in preview["steps"]],
            [
                (f"S-01: Create {ORDER}", None),
                # By what it does, as it uses the record S-01 makes.
                (f"S-02: Submit Document · {ORDER}", "irreversible"),
                (f"S-03: Import {ORDER}", None),
                (f"S-04: Delete {ORDER}", "destructive"),
            ],
        )
        self.assertFalse(any(item["asks_again"] for item in preview["steps"]))
        self.assertIn("and are made on this approval too: S-02, S-04.", preview["note"])
        progress = self.confirm("apply_setup_section", plan=plan, section="Orders")
        self.assertEqual((progress["status"], progress["done"], progress["of"]), ("finished", 4, 4))

        order = self.changes(plan, "S-01")[0].result_name
        self.assertEqual(frappe.db.get_value(ORDER, order, "docstatus"), 1)
        self.assertEqual(frappe.db.count(ORDER, {"customer_name": ["like", "Setup imported %"]}), 2)
        self.assertFalse(frappe.db.exists(ORDER, doomed))
        logged = frappe.get_all(
            ACTION_LOG_DOCTYPE,
            {"user": PLANNER, "result": "Success", "tool": ("in", ["submit_document", "import_documents"])},
            ["tool", "plan"],
        )
        self.assertEqual({row.tool for row in logged if row.plan}, {"submit_document", "import_documents"})

        [submit] = self.ask("show_setup_plan", plan=plan, detail=True)["sections"][0]["steps"][1]["changes"]
        self.assertEqual((submit["action"], submit["tool_kind"]), (f"Submit Document · {ORDER}", "irreversible"))

        # Each is reverted as undo_change undoes it: a deleted record is restored, an import's are
        # deleted, and a submitted one cancelled.
        self.assertEqual(self.confirm("revert_setup_step", plan=plan, step="S-04")["reverted"], ["S-04"])
        self.assertTrue(frappe.db.exists(ORDER, doomed))
        self.assertEqual(self.confirm("revert_setup_step", plan=plan, step="S-03")["reverted"], ["S-03"])
        self.assertFalse(frappe.db.exists(ORDER, {"customer_name": ["like", "Setup imported %"]}))
        self.assertEqual(self.confirm("revert_setup_step", plan=plan, step="S-02")["reverted"], ["S-02"])
        self.assertEqual(frappe.db.get_value(ORDER, order, "docstatus"), 2)
        # The record has changed since it was made, so it stays, cancelled.
        self.refused("revert_setup_step", f"S-01: {ORDER} {order} has changed since", plan=plan, step="S-01")

    def test_a_plan_shows_what_the_user_needs_first_and_where_each_step_stands(self):
        script = {"dt": ORDER, "script": "frappe.ui.form.on('MCP Test Order', {});"}
        plan = self.save(
            step(
                "S-01",
                "Orders",
                "Client Script",
                create("Client Script", "Setup tools script", **script),
                requirement_ids=["R-01"],
            ),
            {
                "step_id": "S-02",
                "section": "Follow-ups",
                "kind": "Manual",
                "target_doctype": ORDER,
                "summary": "Naming",
                "instructions": GUIDE,
            },
        )["plan"]

        shown = self.ask("show_setup_plan", plan=plan)
        self.assertFalse(shown["prerequisites"]["met"])
        self.assertIn(
            "Before any section is applied, the user needs:\nTo create Client Script, one of these roles:",
            shown["message"],
        )
        [orders, templates, follow_ups] = shown["sections"]
        self.assertEqual((orders["state"], orders["to_do"], templates["description"]), ("Ready", 1, "Mail"))
        [script_step], [manual] = orders["steps"], follow_ups["steps"]
        self.assertEqual(
            script_step["changes"],
            [
                {
                    "change": "S-01",
                    "tool": "create_document",
                    "action": "Create Client Script",
                    "site_state": "Not checked",
                    "status": "Proposed",
                }
            ],
        )
        self.assertEqual((manual["kind"], manual["instructions"]), ("Manual", GUIDE))
        # Done by hand where the plan view links to.
        self.assertEqual(manual["form_url"], get_url_to_list(ORDER))
        self.assertNotIn("requirements", shown)

        detailed = self.ask("show_setup_plan", plan=plan, detail=True)
        [change] = detailed["sections"][0]["steps"][0]["changes"]
        # Created enabled, as approved.
        self.assertEqual(change["arguments"]["values"]["enabled"], 1)
        self.assertEqual(change["code"], {"script": "JS"})
        # What the plan view shows of it, and whether it offers its buttons.
        self.assertEqual((change["labels"]["script"], change["labels"]["dt"]), ("Script", "DocType"))
        self.assertTrue(detailed["may_change"])
        self.assertEqual(detailed["requirements"], REQUIREMENTS)

        self.refused("apply_setup_section", "Set up what the plan needs first:", plan=plan, section="Orders")
