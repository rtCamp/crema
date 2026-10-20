"""
Discovery and execution of saved Frappe reports for the MCP report tools.

Reports run through `frappe.desk.query_report.run`, the same code path as the desk, so the
report's roles, the user's "report" permission on its DocType, and user-permission filtering of
rows all apply.

Prepared (background) reports return the user's stored run with the same filters. When there is
none, `start_stored_run` queues a background job that starts one, as the desk's Generate New
Report button does, and the client is told to wait. The MCP request itself still writes nothing:
the job, running as the same user, creates the Prepared Report, which Frappe then runs on the
long queue. A caller can also run such a report directly, during the request.

Filters are prepared the way the desk prepares them (defaults filled in, empty values dropped),
so results, and lookups of stored runs, match what users see in the ERP.
"""

import hashlib
import re
from typing import NamedTuple

import frappe
from frappe import _
from frappe.core.doctype.prepared_report.prepared_report import (
    make_prepared_report,
    process_filters_for_prepared_report,
)
from frappe.desk.desk_views import DeskViews
from frappe.desk.query_report import get_column_as_dict, get_report_doc, get_script, validate_filters_permissions
from frappe.desk.query_report import run as run_query_report
from frappe.utils.background_jobs import is_job_enqueued

from rtcamp_mcp.mcp.defaults import UNRESOLVED, resolve_js_default
from rtcamp_mcp.mcp.query import FIELDNAME, SCALAR_TYPES
from rtcamp_mcp.mcp.settings import hidden_doctypes
from rtcamp_mcp.utils.contants import MAX_QUEUED_REPORT_RUNS

IN_PROGRESS = ("Queued", "Started")
PREPARE_JOB = "rtcamp_mcp.mcp.reports.prepare_stored_run"

# Report code sometimes builds SQL from filter values by hand. Refusing quotes, backslashes,
# statement separators and comments keeps such code from being turned against the database.
UNSAFE_FILTER_VALUE = re.compile(r"['\"`\\;]|--|/\*")

# A `filters: [` array, or `...["filters"].push(` / `.filters.push(` in report JS.
FILTER_CONTAINER = re.compile(r"""\bfilters\s*:\s*\[|\bfilters["']?\]?\s*\.push\s*\(""")
# Signs that some filters are defined in shared JS and cannot be read from this file.
SHARED_FILTERS = re.compile(
    r"""\$\.extend|Object\.assign|\.\.\.\w|add_dimensions|\.concat\(|\bfilters\s*:(?!\s*[\[{])"""
)
MAX_DEFAULT_EXPRESSION = 120
_NOT_LITERAL = object()


def get_runnable_reports() -> list[dict]:
    """Return the enabled reports the session user may run, sorted by name."""
    allowed = DeskViews.get_allowed_report_names()
    if not allowed:
        return []

    reports = frappe.get_all(
        "Report",
        filters={"name": ["in", list(allowed)], "disabled": 0},
        fields=["name", "report_type", "ref_doctype", "module", "prepared_report"],
        order_by="name asc",
    )

    doctypes = {report.ref_doctype for report in reports} - hidden_doctypes()
    reportable = {doctype for doctype in doctypes if frappe.has_permission(doctype, "report")}
    return [report for report in reports if report.ref_doctype in reportable]


def get_permitted_report(report_name: str):
    """Return the report after the same checks the desk makes before running it."""
    if not frappe.db.exists("Report", report_name):
        frappe.throw(_("Report {0} not found").format(report_name), frappe.DoesNotExistError)

    report = get_report_doc(report_name)
    if report.ref_doctype in hidden_doctypes():
        frappe.throw(_("Report {0} is not available over MCP").format(report_name), frappe.PermissionError)
    if report.report_type == "Report Builder":
        frappe.throw(
            _("{0} is a Report Builder report; use list_documents on {1} instead").format(
                report_name, report.ref_doctype
            )
        )
    return report


class ReportCall(NamedTuple):
    """A call to a report, with its filters resolved the way the desk resolves them."""

    report: str
    runs_in_background: bool
    applied: dict  # the filters it runs with, echoed back to the client
    run_filters: dict | None  # the filters sent to query_report.run
    use_saved_filters: bool  # a custom report's saved filters apply instead
    link_filters: list[dict]  # lets Frappe check the user may read what Link filters point to

    @property
    def stored_run_filters(self) -> dict | None:
        """The filters Frappe matches this report's stored runs on (exactly, as JSON)."""
        return self.applied if self.use_saved_filters else self.run_filters


def resolve_report_call(report: str, filters: dict | None = None) -> ReportCall:
    """Check the user may run `report`, and resolve `filters` as the desk would."""
    report_doc = get_permitted_report(report)
    given = parse_report_filters(filters)
    definitions, may_be_incomplete = get_report_filters(report)
    link_filters = [d for d in definitions if d.get("fieldtype") == "Link"]
    in_background = bool(report_doc.prepared_report)

    # A custom report run without filters uses the filters saved with it, as in the desk.
    if not given and report_doc.get("custom_filters"):
        saved = frappe.parse_json(report_doc.custom_filters)
        return ReportCall(report, in_background, saved, None, True, link_filters)

    prepared = prepare_report_filters(definitions, given, definitions_complete=not may_be_incomplete)
    return ReportCall(report, in_background, dict(prepared), prepared or None, False, link_filters)


def execute_report(call: ReportCall, *, run_now: bool = False) -> dict:
    """Run the report as the desk does; a background report returns the user's stored run, if any.

    `run_now` runs a background report directly instead.
    """
    return run_query_report(
        call.report,
        filters=call.run_filters,
        are_default_filters=call.use_saved_filters,
        js_filters=call.link_filters,
        ignore_prepared_report=run_now,
    )


def read_stored_run(report: str, filters: dict | None, run: str) -> tuple[dict, dict]:
    """Read stored run `run` of background report `report`; return (its filters, the output)."""
    report_doc = get_permitted_report(report)
    if parse_report_filters(filters):
        frappe.throw(_("Pass either filters or stored_run, not both"))
    if not report_doc.prepared_report:
        frappe.throw(_("{0} runs live, so it has no stored runs").format(report))

    definitions, _incomplete = get_report_filters(report)
    applied = get_stored_run_filters(report, run)
    data = run_query_report(
        report,
        filters={**applied, "prepared_report_name": run},
        are_default_filters=False,
        js_filters=[d for d in definitions if d.get("fieldtype") == "Link"],
    )
    return applied, data


def start_stored_run(call: ReportCall, *, refresh: bool = False) -> dict:
    """Make sure a stored run of a background report is on its way, and tell the client.

    Reports a run already queued or running, or the last run's error (unless `refresh`).
    Otherwise queues `prepare_stored_run`, at most once at a time per user, report and filters.

    First it refuses Link filter values the user may not read, as query_report.run does before it
    runs a report: a run started here doesn't go through it, and the job that starts it doesn't
    check them either.
    """
    filters = call.stored_run_filters
    validate_filters_permissions(call.report, filters, frappe.session.user, call.link_filters)
    job_id = _prepare_job_id(call.report, filters)
    latest = _latest_run(call.report, filters)

    # On its way: running or queued as a stored run, or still waiting for our job to create one.
    if (latest and latest.status in IN_PROGRESS) or is_job_enqueued(job_id):
        preparing = {
            "status": "preparing",
            "message": _(
                "This report is prepared in the background, and a run with these filters is already on "
                "its way. Tell the user it can take a few minutes, then call run_report again with the "
                "same filters to get the result."
            ),
        }
        if latest and latest.status in IN_PROGRESS:
            preparing |= {"stored_run": latest.name, "queued_at": latest.creation}
        return preparing

    if latest and latest.status == "Error" and not refresh:
        return {
            "status": "failed",
            "stored_run": latest.name,
            "error": (latest.error_message or "")[:300],
            "message": _(
                "The last background run of this report with these filters failed. Tell the user the "
                "error. Call run_report again with refresh=true to try again."
            ),
        }

    queued = frappe.db.count("Prepared Report", {"owner": frappe.session.user, "status": ("in", IN_PROGRESS)})
    if queued >= MAX_QUEUED_REPORT_RUNS:
        return {
            "status": "busy",
            "message": _(
                "This report is prepared in the background, but {0} of the user's reports are already "
                "being prepared, the most allowed at once. Tell the user to wait for them to finish "
                "(list_report_runs shows them), then ask again."
            ).format(queued),
        }

    frappe.enqueue(
        PREPARE_JOB,
        queue="short",
        job_id=job_id,
        deduplicate=True,
        report_name=call.report,
        filters=filters,
    )
    return {
        "status": "queued",
        "message": _(
            "This report is prepared in the background. A run with these filters has been started and "
            "can take a few minutes. Tell the user to wait, then call run_report again with the same "
            "filters to get the result. Do not use run_now=true for it unless the user asks: it may "
            "time out."
        ),
    }


def prepare_stored_run(report_name: str, filters: dict | None = None) -> None:
    """Background job, run as the user who asked: start a stored run of a background report.

    Does what the desk's Generate New Report button does, unless a run with these filters is
    already queued or running.
    """
    latest = _latest_run(report_name, filters)
    if latest and latest.status in IN_PROGRESS:
        return
    make_prepared_report(report_name, filters)


def _latest_run(report_name: str, filters: dict | None):
    """The user's newest stored run of `report_name` with exactly these filters, if any."""
    runs = frappe.get_list(
        "Prepared Report",
        filters={
            "report_name": report_name,
            "filters": process_filters_for_prepared_report(filters),
            "owner": frappe.session.user,
        },
        fields=["name", "status", "creation", "error_message"],
        order_by="creation desc",
        limit=1,
    )
    return runs[0] if runs else None


def _prepare_job_id(report_name: str, filters: dict | None) -> str:
    """The same id for the same user, report and filters, so the job is queued only once."""
    key = "\n".join([frappe.session.user, report_name, process_filters_for_prepared_report(filters)])
    return f"rtcamp_mcp_prepare_report_{hashlib.sha256(key.encode()).hexdigest()[:32]}"


def get_report_filters(report_name: str) -> tuple[list[dict], bool]:
    """Return the report's filter definitions, and whether some may be missing.

    Standard reports declare filters in their JavaScript file, so they are read from its
    source. Filters inherited from shared JS (e.g. ERPNext's financial statements) cannot be
    read this way; the report itself then reports which required filter is missing.
    """
    script_info = get_script(report_name)
    script = script_info.get("script") or ""

    filters = {}
    rows = [_report_filter_row(row) for row in script_info.get("filters") or []]
    for definition in [*extract_js_filters(script), *rows]:
        filters.setdefault(definition["fieldname"], definition)

    return list(filters.values()), bool(SHARED_FILTERS.search(script))


def parse_report_filters(filters: dict | None) -> dict:
    """Validate report filter values: plain scalars, or lists of them for multi-select filters."""
    for fieldname, value in (filters or {}).items():
        if not FIELDNAME.match(fieldname):
            frappe.throw(_("Invalid report filter name {0}").format(fieldname))

        for item in value if isinstance(value, list) else [value]:
            if not isinstance(item, SCALAR_TYPES):
                frappe.throw(_("Report filter {0} must be a string, number or list of them").format(fieldname))
            if isinstance(item, str) and UNSAFE_FILTER_VALUE.search(item):
                frappe.throw(
                    _(
                        "Report filter {0} contains quotes, backslashes, semicolons or SQL comments, which are not allowed"
                    ).format(fieldname)
                )
    return filters or {}


def prepare_report_filters(definitions: list[dict], filters: dict, definitions_complete: bool) -> dict:
    """Check `filters` against the report's filter definitions and fill in what the desk would.

    Reports silently ignore filters they do not know, and treat a multi-select filter given a
    plain string as a list of its characters. Either way the result looks valid but is wrong,
    so unknown names are refused (when every filter is known) and single values are wrapped in
    a list. Fixed defaults are then added, and the remaining required filters must be given: the
    desk enforces them in the browser, so many reports return nothing when one is missing.
    """
    by_name = {d["fieldname"]: d for d in definitions}
    if definitions_complete and (unknown := set(filters) - set(by_name)):
        frappe.throw(
            _("Unknown filters for this report: {0}. Its filters are: {1}").format(
                ", ".join(sorted(unknown)), ", ".join(by_name) or _("none")
            )
        )

    filters = {
        name: _as_list(value) if by_name.get(name, {}).get("fieldtype") == "MultiSelectList" else value
        for name, value in filters.items()
    }
    filled = {}
    for definition in definitions:
        if "default" in definition:
            filled[definition["fieldname"]] = definition["default"]
        elif definition.get("fieldtype") == "MultiSelectList":
            filled[definition["fieldname"]] = []
    filled |= filters

    missing = [d for d in definitions if d.get("required") and filled.get(d["fieldname"]) in (None, "", [])]
    if missing:
        frappe.throw(_("Missing required report filters: {0}").format("; ".join(_describe_filter(d) for d in missing)))

    # Like the desk: send only filters that have a value (an empty multi-select still counts),
    # and wrap wildcard filters in %...%.
    return {
        name: f"%{value}%" if by_name.get(name, {}).get("wildcard") and isinstance(value, str) else value
        for name, value in filled.items()
        if isinstance(value, list) or value
    }


def get_report_runs(report_name: str, limit: int) -> list[dict]:
    """The user's own stored runs of a background report, newest first.

    Frappe lets anyone with the Prepared Report User role read every run of a report they can
    open, but a run's output was produced with the permissions of whoever started it (an HR user's
    run lists every employee). So only the user's own runs are offered, as the desk does when it
    picks a stored run for the user automatically.
    """
    runs = frappe.get_list(
        "Prepared Report",
        filters={"report_name": report_name, "owner": frappe.session.user},
        fields=["name", "status", "filters", "creation", "report_end_time", "error_message"],
        order_by="creation desc",
        limit=limit,
    )
    return [
        {
            "run": run.name,
            "status": run.status,
            "filters": parse_stored_filters(run.filters),
            "requested_at": run.creation,
            "finished_at": run.report_end_time,
            **({"error": run.error_message[:300]} if run.error_message else {}),
        }
        for run in runs
    ]


def get_stored_run_filters(report_name: str, run: str) -> dict:
    """Return the filters of a completed stored run of `report_name` that the user started.

    Someone else's run is refused the same way as a missing one (see get_report_runs).
    """
    stored = frappe.db.get_value("Prepared Report", run, ["report_name", "owner", "status", "filters"], as_dict=True)
    if not stored or stored.report_name != report_name or stored.owner != frappe.session.user:
        frappe.throw(
            _("Stored run {0} is not one of your runs of report {1}").format(run, report_name),
            frappe.DoesNotExistError,
        )
    if stored.status != "Completed":
        frappe.throw(_("Stored run {0} is {1}, not Completed").format(run, stored.status))
    return parse_stored_filters(stored.filters)


def parse_stored_filters(value: str | None) -> dict:
    """The filters a stored run was started with, as a dict.

    Frappe stores the filters of a run started without any as the JSON `null`, which reads as no
    filters, like an empty value.
    """
    filters = frappe.parse_json(value) if value else None
    return filters if isinstance(filters, dict) else {}


def split_report_rows(data: dict) -> tuple[list[dict], list[dict], dict | None]:
    """Return (columns, data rows as dicts, total row or None) from `query_report.run` output."""
    columns = [get_column_as_dict(c) for c in data.get("columns") or []]
    fieldnames = [c.get("fieldname") for c in columns]
    rows = [_row_as_dict(row, fieldnames) for row in data.get("result") or []]
    total_row = rows.pop() if _ends_with_total_row(data, rows, fieldnames) else None
    return columns, rows, total_row


def shape_report_result(data: dict, columns: list[str] | None, limit: int, offset: int) -> dict:
    """Turn the output of `query_report.run` into one page of rows, optionally fewer columns."""
    report_columns, rows, total_row = split_report_rows(data)
    fieldnames = [c.get("fieldname") for c in report_columns]

    if columns and (unknown := set(columns) - set(fieldnames)):
        frappe.throw(
            _("Unknown report columns: {0}. Available: {1}").format(
                ", ".join(sorted(unknown)), ", ".join(f for f in fieldnames if f)
            )
        )
    if columns:
        keep = set(columns)
        rows = [{k: v for k, v in row.items() if k in keep} for row in rows]
        total_row = total_row and {k: v for k, v in total_row.items() if k in keep}
        report_columns = [c for c in report_columns if c.get("fieldname") in keep]

    shaped = {
        "columns": [
            {k: c[k] for k in ("fieldname", "label", "fieldtype", "options") if c.get(k)} for c in report_columns
        ],
        "rows": rows[offset : offset + limit],
        "total_rows": len(rows),
        "has_more": offset + limit < len(rows),
    }
    if total_row:
        shaped["total_row"] = total_row
    for key in ("report_summary", "chart", "message"):
        if data.get(key):
            shaped[key] = data[key]
    return shaped


def extract_js_filters(script: str) -> list[dict]:
    """Read literal filter definitions out of a report's JavaScript source."""
    filters = []
    for match in FILTER_CONTAINER.finditer(script):
        open_at = match.end() - 1
        close_at = _find_close(script, open_at)
        for item in _split_top_level(script, open_at + 1, close_at):
            if item.startswith("{") and item.endswith("}"):
                if definition := _js_filter_definition(item[1:-1]):
                    filters.append(definition)
    return filters


def _js_filter_definition(body: str) -> dict | None:
    properties = {}
    for prop in _split_top_level(body, 0, len(body)):
        if match := re.match(r"""["']?([A-Za-z_$][\w$]*)["']?\s*:\s*(.*)\Z""", prop, re.DOTALL):
            properties[match.group(1)] = match.group(2).strip()

    fieldname = _js_literal(properties.get("fieldname", ""))
    if not isinstance(fieldname, str) or not fieldname:
        return None

    definition = {"fieldname": fieldname}
    for key in ("label", "fieldtype"):
        if isinstance(value := _js_literal(properties.get(key, "")), str):
            definition[key] = value

    if options := _js_options(properties.get("options", ""), definition.get("fieldtype")):
        definition["options"] = options
    if _js_literal(properties.get("reqd", "")) in (1, True):
        definition["required"] = True
    if default := properties.get("default"):
        literal = _js_literal(default)
        if literal is _NOT_LITERAL:
            definition["default_expression"] = default[:MAX_DEFAULT_EXPRESSION]
            if (resolved := resolve_js_default(default)) is not UNRESOLVED and resolved not in (None, ""):
                definition["default"] = resolved
        else:
            definition["default"] = literal
    return definition


def _js_options(text: str, fieldtype: str | None):
    literal = _js_literal(text)
    if isinstance(literal, str):
        if fieldtype == "Select":
            return [option for option in literal.split("\n") if option]
        return literal

    if text.startswith("[") and text.endswith("]"):
        options = []
        for item in _split_top_level(text, 1, len(text) - 1):
            if item.startswith("{"):
                value = re.search(r"""\bvalue\s*:\s*(["'`])(.*?)\1""", item)
                item_value = value.group(2) if value else _NOT_LITERAL
            else:
                item_value = _js_literal(item)
            if not isinstance(item_value, str):
                return None
            if item_value:
                options.append(item_value)
        return options
    return None


def _js_literal(text: str):
    """Return the Python value of a JS string, number, boolean or `__("...")`, else _NOT_LITERAL."""
    text = text.strip()
    if match := re.fullmatch(r"""__\(\s*(["'`])(.*?)\1\s*\)""", text, re.DOTALL):
        return match.group(2)
    if match := re.fullmatch(r"""(["'`])(.*)\1""", text, re.DOTALL):
        return match.group(2)
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d*\.\d+", text):
        return float(text)
    if text in ("true", "false"):
        return text == "true"
    return _NOT_LITERAL


OPENING, CLOSING = "([{", ")]}"


def _skip_string_or_comment(src: str, i: int) -> int | None:
    """If a string or comment starts at `i`, return the index just after it."""
    if src[i] in "\"'`":
        j = i + 1
        while j < len(src):
            if src[j] == "\\":
                j += 2
                continue
            if src[j] == src[i]:
                return j + 1
            j += 1
        return len(src)
    if src.startswith("//", i):
        end = src.find("\n", i)
        return len(src) if end == -1 else end
    if src.startswith("/*", i):
        end = src.find("*/", i + 2)
        return len(src) if end == -1 else end + 2
    return None


def _find_close(src: str, open_at: int) -> int:
    depth, i = 0, open_at
    while i < len(src):
        if (skipped := _skip_string_or_comment(src, i)) is not None:
            i = skipped
            continue
        if src[i] in OPENING:
            depth += 1
        elif src[i] in CLOSING:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(src)


def _split_top_level(src: str, start: int, end: int) -> list[str]:
    """Split src[start:end] on commas outside brackets, strings and comments."""
    parts, depth, i, part_start = [], 0, start, start
    while i < end:
        if (skipped := _skip_string_or_comment(src, i)) is not None:
            i = skipped
            continue
        if src[i] in OPENING:
            depth += 1
        elif src[i] in CLOSING:
            depth -= 1
        elif src[i] == "," and depth == 0:
            parts.append(src[part_start:i])
            part_start = i + 1
        i += 1
    parts.append(src[part_start:end])
    return [stripped for part in parts if (stripped := _strip_comments(part))]


def _strip_comments(text: str) -> str:
    text = text.strip()
    while text.startswith(("//", "/*")):
        text = text[_skip_string_or_comment(text, 0) :].strip()
    return text


def _describe_filter(definition: dict) -> str:
    text = f"{definition['fieldname']} ({definition.get('label')}, {definition.get('fieldtype')})"
    if expression := definition.get("default_expression"):
        text += f", which the ERP defaults to {expression}"
    return text


def _report_filter_row(row) -> dict:
    """Convert a Report Filter child row (filters defined in the Report form) to a definition."""
    definition = {"fieldname": row.fieldname, "label": row.label, "fieldtype": row.fieldtype}
    if row.options:
        definition["options"] = row.options
    if row.mandatory:
        definition["required"] = True
    if row.default:
        definition["default"] = row.default
    if row.wildcard_filter:
        definition["wildcard"] = True
    return definition


def _row_as_dict(row, fieldnames: list[str]) -> dict:
    return row if isinstance(row, dict) else dict(zip(fieldnames, row, strict=False))


def _ends_with_total_row(data: dict, rows: list[dict], fieldnames: list[str]) -> bool:
    """Whether the last row is the total row Frappe appends for reports that add one.

    A live run always ends with it. A stored (prepared) result may not, depending on how it was
    generated, so there the row must also carry Frappe's "Total" label; otherwise a real data row
    would be passed off as the total.
    """
    if not data.get("add_total_row") or not rows:
        return False
    if not data.get("prepared_report"):
        return True
    return bool(fieldnames) and rows[-1].get(fieldnames[0]) == _("Total")


def _as_list(value):
    if isinstance(value, list):
        return value
    return [] if value in (None, "") else [value]
