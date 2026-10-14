"""
Context tools: what a record is connected to, what happened to it, finding records by text,
and browsing hierarchies.

Unlike some desk helpers these rely on (the Connections counts and the tree view skip
permission checks), every query here goes through `frappe.get_list`, so users only see records
they can read.
"""

import frappe
from frappe import _
from frappe.desk.form import load
from frappe.utils import cint, strip_html_tags

from rtcamp_mcp.mcp.query import (
    get_listable_meta,
    get_readable_doc,
    get_readable_fieldnames,
    get_readable_table_fields,
    parse_page,
)
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.utils.contants import BLOCKED_DOCTYPES, BLOCKED_FIELDS

MAX_LINK_COUNT = 100
MAX_TREE_DEPTH = 3
MAX_TREE_NODES = 500
MAX_TEXT = 1000


@register
class GetLinkedDocuments(MCPTool):
    """List the records connected to a document, as in the Connections section of its page.

    For example a Project's tasks, timesheets and invoices. Counts and records only include what
    the user can read.
    """

    name = "get_linked_documents"
    title = "Get linked documents"

    def execute(self, doctype: str, name: str, limit: int = 5) -> dict:
        """
        Args:
            doctype: DocType of the document, e.g. "Project".
            name: The document's name (ID).
            limit: Maximum number of records to list per connected DocType (at most 20).
        """
        doc = get_readable_doc(doctype, name)
        limit = max(1, min(limit, 20))
        links = doc.meta.get_dashboard_data()

        connections = []
        for group in links.get("transactions") or []:
            for linked_doctype in group.get("items") or []:
                if connection := _connection(doc, links, linked_doctype, limit):
                    connections.append({"group": group.get("label"), **connection})
        return {"doctype": doctype, "name": doc.name, "connections": connections}


@register
class GetDocumentHistory(MCPTool):
    """Return a document's history: field changes, comments, assignments and emails.

    Changes to fields the user cannot read are left out.
    """

    name = "get_document_history"
    title = "Get document history"

    def execute(self, doctype: str, name: str, limit: int = 20) -> dict:
        """
        Args:
            doctype: DocType of the document, e.g. "Task".
            name: The document's name (ID).
            limit: Maximum number of entries of each kind, newest first (capped at the site's max_page_length, 500 by default).
        """
        doc = get_readable_doc(doctype, name)
        limit, _offset = parse_page(limit, 0)
        readable = set(get_readable_fieldnames(doc.meta)) - BLOCKED_FIELDS.get(doctype, frozenset())
        tables = set(get_readable_table_fields(doc.meta))

        changes = []
        # Looked up at call time so apps that override it (rtcamp does) still apply.
        for version in sorted(load.get_versions(doc), key=lambda v: v.get("creation"), reverse=True)[:limit]:
            data = frappe.parse_json(version.get("data")) or {}
            fields = [
                {"field": field, "from": old, "to": new}
                for field, old, new in data.get("changed") or []
                if field in readable
            ]
            rows_changed = [row[0] for row in data.get("row_changed") or [] if row and row[0] in tables]
            rows_added = [row[0] for row in data.get("added") or [] if row and row[0] in tables]
            rows_removed = [row[0] for row in data.get("removed") or [] if row and row[0] in tables]
            if fields or rows_changed or rows_added or rows_removed:
                entry = {"by": version.get("owner"), "at": version.get("creation"), "fields": fields}
                for key, tables in (
                    ("rows_changed_in", rows_changed),
                    ("rows_added_to", rows_added),
                    ("rows_removed_from", rows_removed),
                ):
                    if tables:
                        entry[key] = sorted(set(tables))
                changes.append(entry)

        comments = [
            {"by": c.get("comment_email") or c.get("owner"), "at": c.get("creation"), "text": _text(c.get("content"))}
            for c in load.get_comments(doctype, doc.name)[:limit]
        ]
        assignments = [
            {k: a.get(k) for k in ("allocated_to", "owner", "status", "creation") if a.get(k)}
            for a in load.get_assignments(doctype, doc.name)[:limit]
        ]
        emails = [
            {
                "subject": c.get("subject"),
                "from": c.get("sender"),
                "to": c.get("recipients"),
                "at": c.get("communication_date") or c.get("creation"),
                "direction": c.get("sent_or_received"),
                "text": _text(c.get("content")),
            }
            for c in load.get_communications(doctype, doc.name, start=0, limit=limit)
            if c.get("communication_type") in (None, "Communication")
        ]
        return {
            "doctype": doctype,
            "name": doc.name,
            "changes": changes,
            "comments": comments,
            "assignments": assignments,
            "emails": emails,
        }


@register
class GlobalSearch(MCPTool):
    """Search for text across all record types the user can read, like the ERP's search bar."""

    name = "global_search"
    title = "Global search"

    def execute(self, text: str, doctype: str | None = None, limit: int = 20) -> dict:
        """
        Args:
            text: What to look for (at least 3 characters), e.g. a person's or client's name.
            doctype: Only search this DocType.
            limit: Maximum number of results (capped at the site's max_page_length, 500 by default).
        """
        limit, _offset = parse_page(limit, 0)
        if len(text.strip()) < 3:
            frappe.throw(_("Search text must be at least 3 characters"))

        try:
            from frappe_search.api.search import get_global_search_results
        except ImportError:
            from frappe.utils.global_search import search

            results = search(text, limit=limit + 1, doctype=doctype or "")
            has_more = len(results) > limit
        else:
            results, has_more = get_global_search_results(text=text, limit=limit, doctype=doctype or "")

        return {
            "text": text,
            "results": [
                {
                    "doctype": r.get("doctype"),
                    "name": r.get("name"),
                    "title": r.get("title") or r.get("name"),
                    "match": _text(r.get("content"), 300),
                }
                for r in results[:limit]
                if r.get("doctype") not in BLOCKED_DOCTYPES
            ],
            "has_more": bool(has_more),
        }


@register
class GetTree(MCPTool):
    """Browse a hierarchy such as Department, Account, Cost Center or Item Group."""

    name = "get_tree"
    title = "Get tree"

    def execute(self, doctype: str, parent: str | None = None, depth: int = 1, include_disabled: bool = False) -> dict:
        """
        Args:
            doctype: A tree DocType, e.g. "Department".
            parent: Start below this node; leave empty for the top-level nodes.
            depth: How many levels to expand (at most 3).
            include_disabled: Also include disabled nodes.
        """
        meta = get_listable_meta(doctype)
        if not meta.is_tree:
            frappe.throw(_("{0} is not a tree DocType").format(doctype))

        readable = set(get_readable_fieldnames(meta))
        parent_field = meta.get("nsm_parent_field") or f"parent_{frappe.scrub(doctype)}"
        title_field = meta.title_field if meta.title_field in readable and meta.title_field != "name" else None
        fields = ["name", "is_group", *([title_field] if title_field else [])]
        only_enabled = meta.has_field("disabled") and not include_disabled
        budget = {"nodes": MAX_TREE_NODES}

        def children(of: str | None, level: int) -> list[dict]:
            filters = [[parent_field, "=", of] if of else [parent_field, "is", "not set"]]
            if only_enabled:
                filters.append(["disabled", "=", 0])
            rows = frappe.get_list(doctype, filters=filters, fields=fields, order_by="name asc", limit=budget["nodes"])
            budget["nodes"] -= len(rows)

            nodes = []
            for row in rows:
                node = {"name": row.name, "is_group": bool(cint(row.is_group))}
                if title_field and row.get(title_field) not in (None, "", row.name):
                    node["title"] = row.get(title_field)
                if node["is_group"] and level < depth and budget["nodes"] > 0:
                    node["children"] = children(row.name, level + 1)
                nodes.append(node)
            return nodes

        depth = max(1, min(depth, MAX_TREE_DEPTH))
        if parent:
            get_readable_doc(doctype, parent)
        return {
            "doctype": doctype,
            "parent": parent,
            "nodes": children(parent, 1),
            "truncated": budget["nodes"] <= 0,
        }


def _connection(doc, links: dict, linked_doctype: str, limit: int) -> dict | None:
    """Count and list the readable records of `linked_doctype` connected to `doc`."""
    if linked_doctype in BLOCKED_DOCTYPES or not frappe.db.exists("DocType", linked_doctype):
        return None
    if not frappe.has_permission(linked_doctype, "select"):
        return None

    internal = (links.get("internal_links") or {}).get(linked_doctype) or (
        links.get("internal_and_external_links") or {}
    ).get(linked_doctype)
    if internal:
        # The link is a field on this document (or on its child rows) pointing at the other one.
        names = _internal_link_values(doc, internal)
        filters = {"name": ["in", names]} if names else None
    else:
        fieldname = (links.get("non_standard_fieldnames") or {}).get(linked_doctype, links.get("fieldname"))
        if not fieldname:
            return None
        filters = {fieldname: doc.name}
        if dynamic := (links.get("dynamic_links") or {}).get(fieldname):
            doctype_value, doctype_fieldname = dynamic
            if frappe.get_meta(linked_doctype).has_field(doctype_fieldname):
                filters[doctype_fieldname] = doctype_value

    if filters is None:
        return {"doctype": linked_doctype, "count": 0, "records": []}

    try:
        found = frappe.get_list(
            linked_doctype, filters=filters, fields=["name"], distinct=True, order_by=None, limit=MAX_LINK_COUNT + 1
        )
    except Exception:
        # Some dashboards point at fields that do not exist in every setup, as in the desk.
        frappe.clear_last_message()
        return None

    count = len(found)
    records = [row.name for row in found[:limit]]
    return {
        "doctype": linked_doctype,
        "count": f"{MAX_LINK_COUNT}+" if count > MAX_LINK_COUNT else count,
        "records": records,
    }


def _internal_link_values(doc, link) -> list[str]:
    if isinstance(link, str):
        values = [doc.get(link)]
    else:
        table_fieldname, link_fieldname = link
        values = [row.get(link_fieldname) for row in doc.get(table_fieldname) or []]
    return list(dict.fromkeys(v for v in values if v))


def _text(html: str | None, limit: int = MAX_TEXT) -> str:
    text = strip_html_tags(html or "").strip()
    return text if len(text) <= limit else f"{text[:limit]}…"
