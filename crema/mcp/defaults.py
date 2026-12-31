"""
Server-side values for the JavaScript defaults of report filters.

The desk evaluates expressions such as `frappe.datetime.add_months(frappe.datetime.get_today(), -1)`
or `frappe.defaults.get_user_default("Company")` in the browser. This module understands that
small, fixed vocabulary (dates, user defaults, fiscal year, session user) so MCP runs use the same
filters the desk would. It never executes JavaScript: anything outside the vocabulary is reported
as unresolved. The names of ERPNext's JS helpers are understood, for its reports' filters, but
answered from the site's data: no other app's code is imported.
"""

import re

import frappe
from frappe.utils import (
    add_days,
    add_months,
    get_first_day,
    get_first_day_of_week,
    get_last_day,
    get_last_day_of_week,
    get_quarter_ending,
    get_quarter_start,
    get_year_ending,
    get_year_start,
    getdate,
    now_datetime,
    today,
)

UNRESOLVED = object()

TOKEN = re.compile(
    r"""\s*(?:
        (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
      | (?P<number>-?\d+(?:\.\d+)?)
      | (?P<name>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*)
      | (?P<punct>[()\[\],])
    )""",
    re.VERBOSE,
)


def resolve_js_default(expression: str):
    """Return the value of a supported JS default expression, or UNRESOLVED."""
    try:
        tokens = _tokenize(expression)
        value, position = _parse(tokens, 0)
    except _Unsupported:
        return UNRESOLVED
    return value if position == len(tokens) else UNRESOLVED


def get_user_defaults() -> dict:
    """The defaults the desk uses to fill report filters for the session user."""
    user = frappe.session.user
    company = frappe.defaults.get_user_default("Company")
    # Company, Employee and Fiscal Year come from other apps (ERPNext, HRMS): their values are only
    # given on sites that have those DocTypes.
    defaults = {
        "user": user,
        "today": today(),
        "time_zone": frappe.utils.get_system_timezone(),
        "date_format": frappe.db.get_default("date_format"),
        "company": company,
        "currency": _currency(company),
        "employee": frappe.db.get_value("Employee", {"user_id": user}, "name") if _has_doctype("Employee") else None,
    }
    if (fiscal_year := _fiscal_year(today(), with_dates=True)) is not None:
        defaults["fiscal_year"] = dict(zip(("name", "start_date", "end_date"), fiscal_year, strict=False))
    return {k: v for k, v in defaults.items() if v not in (None, "")}


class _Unsupported(Exception):
    pass


def _tokenize(expression: str) -> list[tuple[str, str]]:
    tokens, position = [], 0
    expression = expression.strip()
    while position < len(expression):
        match = TOKEN.match(expression, position)
        if not match or match.end() == position:
            raise _Unsupported
        kind = match.lastgroup
        tokens.append((kind, match.group(kind)))
        position = match.end()
    return tokens


def _parse(tokens, i):
    if i >= len(tokens):
        raise _Unsupported
    kind, text = tokens[i]

    if kind == "string":
        return text[1:-1].replace('\\"', '"').replace("\\'", "'"), i + 1
    if kind == "number":
        return (float(text) if "." in text else int(text)), i + 1
    if kind != "name":
        raise _Unsupported
    if text in ("true", "false"):
        return text == "true", i + 1
    if text == "null":
        return None, i + 1

    i += 1
    if i < len(tokens) and tokens[i] == ("punct", "("):
        args, i = _parse_args(tokens, i + 1)
        value = _call(text, args)
    elif text in VALUES:
        value = VALUES[text]()
    else:
        raise _Unsupported

    while i < len(tokens) and tokens[i] == ("punct", "["):
        index, i = _parse(tokens, i + 1)
        if not (i < len(tokens) and tokens[i] == ("punct", "]")) or not isinstance(index, int):
            raise _Unsupported
        try:
            value = value[index]
        except (IndexError, KeyError, TypeError):
            raise _Unsupported
        i += 1
    return value, i


def _parse_args(tokens, i):
    args = []
    if i < len(tokens) and tokens[i] == ("punct", ")"):
        return args, i + 1
    while True:
        value, i = _parse(tokens, i)
        args.append(value)
        if i < len(tokens) and tokens[i] == ("punct", ","):
            i += 1
            continue
        if i < len(tokens) and tokens[i] == ("punct", ")"):
            return args, i + 1
        raise _Unsupported


def _call(name: str, args: list):
    function = FUNCTIONS.get(name)
    if function is None:
        raise _Unsupported
    try:
        return function(*args)
    except TypeError:
        raise _Unsupported


def _date(value=None) -> str:
    return str(getdate(value))


def _fiscal_year(date=None, with_dates=False):
    """The enabled Fiscal Year that covers `date` for the user's default company, the latest if
    several do: one that lists no companies covers them all. Read from the DocType, so no other
    app's code is needed. None when the site has no Fiscal Year DocType, or no year covers the
    date (the desk leaves such a filter empty too)."""
    if not _has_doctype("Fiscal Year"):
        return None
    date = getdate(date or today())
    years = frappe.get_all(
        "Fiscal Year",
        filters={"disabled": 0, "year_start_date": ["<=", date], "year_end_date": [">=", date]},
        fields=["name", "year_start_date", "year_end_date"],
        order_by="year_start_date desc",
    )
    if not years:
        return None

    companies: dict[str, set[str]] = {}
    for row in frappe.get_all(
        "Fiscal Year Company",
        filters={"parenttype": "Fiscal Year", "parent": ["in", [year.name for year in years]]},
        fields=["parent", "company"],
    ):
        companies.setdefault(row.parent, set()).add(row.company)
    company = frappe.defaults.get_user_default("Company")
    for year in years:
        listed = companies.get(year.name)
        if not listed or company in listed:
            return [year.name, _date(year.year_start_date), _date(year.year_end_date)] if with_dates else year.name
    return None


def _has_doctype(doctype: str) -> bool:
    return bool(frappe.db.exists("DocType", doctype))


def _user_default(key):
    return frappe.defaults.get_user_default(key)


def _default(key):
    return frappe.defaults.get_user_default(key) or frappe.db.get_default(key)


def _global_default(key):
    return frappe.db.get_default(key)


def _currency(company=None):
    company = company or frappe.defaults.get_user_default("Company")
    if company and _has_doctype("Company"):
        return frappe.get_cached_value("Company", company, "default_currency")
    return frappe.db.get_default("currency")


FUNCTIONS = {
    "frappe.datetime.get_today": lambda: today(),
    "frappe.datetime.nowdate": lambda: today(),
    "frappe.datetime.now_date": lambda *_: today(),
    "frappe.datetime.now_datetime": lambda *_: str(now_datetime()),
    "frappe.datetime.str_to_obj": lambda value: _date(value),
    "frappe.datetime.obj_to_str": lambda value: _date(value),
    "frappe.datetime.add_days": lambda date, days: _date(add_days(date, days)),
    "frappe.datetime.add_months": lambda date, months: _date(add_months(date, months)),
    "frappe.datetime.month_start": lambda date=None: _date(get_first_day(date or today())),
    "frappe.datetime.month_end": lambda date=None: _date(get_last_day(date or today())),
    "frappe.datetime.week_start": lambda date=None: _date(get_first_day_of_week(date or today())),
    "frappe.datetime.week_end": lambda date=None: _date(get_last_day_of_week(date or today())),
    "frappe.datetime.quarter_start": lambda date=None: _date(get_quarter_start(date or today())),
    "frappe.datetime.quarter_end": lambda date=None: _date(get_quarter_ending(date or today())),
    "frappe.datetime.year_start": lambda date=None: _date(get_year_start(date or today())),
    "frappe.datetime.year_end": lambda date=None: _date(get_year_ending(date or today())),
    "frappe.defaults.get_user_default": _user_default,
    "frappe.defaults.get_default": _default,
    "frappe.defaults.get_global_default": _global_default,
    "erpnext.utils.get_fiscal_year": lambda date=None, with_dates=False: _fiscal_year(date, with_dates),
    "erpnext.get_currency": _currency,
}

VALUES = {
    "frappe.session.user": lambda: frappe.session.user,
    # The desk's user_email is the address; from Frappe v17 the user ID is not the email
    "frappe.session.user_email": lambda: frappe.get_cached_value("User", frappe.session.user, "email"),
}
