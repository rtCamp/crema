"""
Server-side values for the JavaScript defaults of report filters.

The desk evaluates expressions such as `frappe.datetime.add_months(frappe.datetime.get_today(), -1)`
or `frappe.defaults.get_user_default("Company")` in the browser. This module understands that
small, fixed vocabulary (dates, user defaults, fiscal year, session user) so MCP runs use the same
filters the desk would. It never executes JavaScript: anything outside the vocabulary is reported
as unresolved.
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
    defaults = {
        "user": user,
        "today": today(),
        "time_zone": frappe.utils.get_system_timezone(),
        "date_format": frappe.db.get_default("date_format"),
        "company": company,
        "currency": (company and frappe.get_cached_value("Company", company, "default_currency"))
        or frappe.db.get_default("currency"),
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
    try:
        from erpnext.accounts.utils import get_fiscal_year
    except ImportError:
        return None
    fiscal_year = get_fiscal_year(
        date or today(),
        company=frappe.defaults.get_user_default("Company"),
        raise_on_missing=False,
        verbose=0,
    )
    if not fiscal_year:
        # No fiscal year covers the date; the desk leaves such a filter empty too.
        return None
    name, start, end = fiscal_year[:3]
    return [name, _date(start), _date(end)] if with_dates else name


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
    return frappe.get_cached_value("Company", company, "default_currency")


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
    "frappe.session.user_email": lambda: frappe.session.user,
}
