"""
Who may use the MCP server, and how its tools are run.

Every tool is registered through `read_only_tool` or `write_tool`, which re-check access on each
call. A read-only tool runs inside `read_only_transaction`, so the database rejects any write the
tool attempts. A write tool, which only users who may write get (see `can_write`), runs in a
transaction of its own, rolled back if the tool fails. Both stop any single query that runs longer
than the max_statement_seconds setting. Each call is logged to the call_log file (user, tool,
arguments, outcome, duration), never to the database.

Write tools are listed in apps' rtcamp_mcp_write_tools hook, this app's own (mcp/write_tools.py)
included, and served only to users who may write (see get_server in mcp/__init__.py).
"""

import functools
import json
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import strip_html
from frappe_mcp import MCP, ToolAnnotations
from frappe_mcp.server.tools import ToolOptions, get_tool
from jsonschema import ValidationError as SchemaValidationError
from jsonschema import validate

from rtcamp_mcp.mcp.settings import get_setting
from rtcamp_mcp.utils.contants import MCP_USER_ROLE, MCP_WRITE_ROLE


def check_mcp_access(user: str | None = None) -> None:
    """Raise an error unless `user` may use the MCP server.

    A user is authorised when they are logged in, enabled, and have the MCP User role.
    Administrator is always authorised, without the role. Guests get `frappe.AuthenticationError`
    (HTTP 401) and everyone else `frappe.PermissionError` (HTTP 403).
    """
    user = user or frappe.session.user

    if user == "Guest":
        # 401 rather than 403, so MCP clients start OAuth sign-in. When OAuth Settings publish the
        # protected-resource metadata, Frappe adds the header that tells them where to sign in.
        frappe.throw(_("Login is required to use the rtCamp MCP server."), frappe.AuthenticationError)

    # Exempt explicitly, as `frappe.only_for` does, rather than relying on Administrator's
    # cached role list, which predates the MCP User role on sites that installed the app later.
    if user == "Administrator":
        return

    if not frappe.get_cached_value("User", user, "enabled"):
        frappe.throw(_("User {0} is disabled.").format(user), frappe.PermissionError)

    if MCP_USER_ROLE not in frappe.get_roles(user):
        frappe.throw(
            _("The '{0}' role is required to use the rtCamp MCP server.").format(MCP_USER_ROLE),
            frappe.PermissionError,
        )


def has_roles(*roles: str, user: str | None = None) -> bool:
    """Whether `user` has every one of `roles`. Administrator needs none, as for the MCP server."""
    user = user or frappe.session.user
    return user == "Administrator" or set(roles) <= set(frappe.get_roles(user))


def can_write(user: str | None = None) -> bool:
    """Whether `user` may have the AI create or change data: prefill forms, and call the tools
    that change data. They need both the MCP User role, which lets them use the
    MCP server at all, and the MCP Write User role. Administrator needs neither.

    Users with just the MCP User role can only read, and the MCP Write User role alone grants
    nothing. Either way, the user's own permissions decide what they may create or change.
    """
    return has_roles(MCP_USER_ROLE, MCP_WRITE_ROLE, user=user)


def not_allowed_to_write() -> str:
    """What users who may not write through the AI are told: only that they are not allowed."""
    return _("You are not allowed to create or change records through the AI assistant.")


def whitelist_for_roles(*roles: str, methods: list[str] | None = None) -> Callable:
    """`frappe.whitelist` for an HTTP endpoint that only users with every one of `roles` may call.

    Anyone else gets HTTP 403 before the endpoint runs, and guests are refused by frappe.whitelist
    itself. The endpoint keeps the roles as `required_roles`, so a test can check that every
    endpoint of the app is gated.
    """

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def gated(*args, **kwargs):
            if not has_roles(*roles):
                frappe.throw(_("You are not allowed to do this."), frappe.PermissionError)
            return fn(*args, **kwargs)

        endpoint = frappe.whitelist(methods=methods)(gated)
        endpoint.required_roles = roles
        return endpoint

    return decorator


@contextmanager
def read_only_transaction() -> Iterator[None]:
    """Run the block in a database transaction that rejects every write.

    This mirrors how Frappe serves requests in maintenance mode. While `frappe.flags.read_only`
    is set, `frappe.db.begin()` also starts READ ONLY transactions, so even a commit inside the
    block cannot open a writable one. On MariaDB each statement is also limited to
    the max_statement_seconds setting, so one heavy report or aggregate cannot hold a web worker.
    """
    was_read_only = frappe.flags.read_only

    # A manual commit is needed here: starting the read-only transaction would implicitly commit
    # whatever the request has done so far anyway. Committing explicitly also runs Frappe's commit
    # hooks, which the rollback at the end of the block would otherwise discard.
    frappe.db.commit()  # nosemgrep
    frappe.flags.read_only = True
    frappe.db.begin(read_only=True)
    try:
        with statement_time_limit():
            yield
    except frappe.InReadOnlyMode:
        frappe.throw(
            _("The rtCamp MCP server is read-only; this request tried to modify data."),
            frappe.PermissionError,
        )
    finally:
        frappe.flags.read_only = was_read_only
        frappe.db.rollback()


@contextmanager
def write_transaction() -> Iterator[None]:
    """Run the block in a transaction of its own: committed if it succeeds, rolled back if not.

    frappe-mcp turns a tool's error into a normal response, which Frappe would commit, so without
    the rollback a failed call would keep whatever it wrote before failing. Whatever the request
    did before the block is committed first, so the rollback can't undo it.
    """
    frappe.db.commit()  # nosemgrep
    try:
        with statement_time_limit():
            yield
    except BaseException:
        frappe.db.rollback()
        raise
    frappe.db.commit()  # nosemgrep


@contextmanager
def statement_time_limit() -> Iterator[None]:
    """Stop any single query in the block that runs longer than the max_statement_seconds setting,
    on MariaDB, so one heavy report or aggregate cannot hold a web worker."""
    max_seconds = get_setting("max_statement_seconds")
    previous_timeout = _limit_statement_time(max_seconds)
    try:
        yield
    except Exception as e:
        if frappe.db.db_type == "mariadb" and frappe.db.is_statement_timeout(e):
            frappe.throw(
                _("A query took longer than {0} seconds and was stopped. Narrow the filters or date range.").format(
                    max_seconds
                ),
                frappe.QueryTimeoutError,
            )
        raise
    finally:
        _limit_statement_time(previous_timeout)


def read_only_tool(mcp: MCP, *, title: str, read_only_hint: bool = True, meta: dict | None = None) -> Callable:
    """Register the decorated function on `mcp` as a read-only tool.

    Each call is re-authorised, validated against the tool's input schema, and run inside
    `read_only_transaction` (on the read replica when one is configured). The result is
    converted to plain JSON types, since frappe-mcp cannot serialise dates or decimals.

    `read_only_hint=False` tells clients that the tool can start background work (run_report
    queues runs of background reports). Its own database access is read-only all the same.

    `meta` is the tool's MCP `_meta`, e.g. `{"ui": {"resourceUri": ...}}` to have MCP Apps
    clients show its result in that UI resource.
    """
    annotations = ToolAnnotations(
        title=title,
        readOnlyHint=read_only_hint,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )

    def run(fn: Callable, arguments: dict):
        def read():
            with read_only_transaction():
                return fn(**arguments)

        return frappe.read_only()(read)()

    return _tool(mcp, annotations, run, meta=meta)


def write_tool(mcp: MCP, *, title: str) -> Callable:
    """Register the decorated function on `mcp` as a tool that changes data.

    Only users who may write (`can_write`) may call it: anyone else is told only that they are not
    allowed. It is annotated as changing data, so clients ask the user before calling it, and the
    server instructions name it as a tool the AI must confirm with the user first (see
    build_server in mcp/__init__.py). Each call runs in `write_transaction`, so a call that fails
    leaves nothing behind. Otherwise it is handled like a read-only tool: access, arguments, time
    limit and call log.
    """
    annotations = ToolAnnotations(
        title=title,
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=False,
        openWorldHint=False,
    )

    def run(fn: Callable, arguments: dict):
        with write_transaction():
            return fn(**arguments)

    return _tool(mcp, annotations, run, writes=True)


def _tool(
    mcp: MCP, annotations: ToolAnnotations, run: Callable, *, meta: dict | None = None, writes: bool = False
) -> Callable:
    """Register the decorated function on `mcp` as a tool whose calls `run` runs.

    Each call is re-authorised (for a write tool, `can_write` as well), validated against the
    tool's input schema, and logged. The result is converted to plain JSON types, since
    frappe-mcp cannot serialise dates or decimals.
    """

    def decorator(fn: Callable) -> Callable:
        tool = get_tool(fn, ToolOptions(annotations=annotations, meta=meta))
        tool["input_schema"]["additionalProperties"] = False

        @functools.wraps(fn)
        def guarded(**arguments):
            started, outcome, size = time.monotonic(), "ok", 0
            try:
                check_mcp_access()
                if writes and not can_write():
                    frappe.throw(not_allowed_to_write(), frappe.PermissionError)
                try:
                    validate(instance=arguments, schema=tool["input_schema"])
                except SchemaValidationError as e:
                    frappe.throw(_("Invalid arguments: {0}").format(e.message))

                response = frappe.as_json(run(fn, arguments), indent=None)
                size = len(response)
                return json.loads(response)
            except Exception as e:
                error = _with_message(e)
                outcome = f"{type(error).__name__}: {error}"
                if error is e:
                    raise
                raise error from e
            finally:
                _log_call(tool["name"], arguments, outcome, started, size, writes)

        tool["fn"] = guarded
        mcp.add_tool(tool)
        return fn

    return decorator


def _with_message(error: Exception) -> Exception:
    """`error`, or, for a permission error raised without a message, one carrying the message
    Frappe left for the desk to show, e.g. "You need the 'write' permission on ToDo ...". Frappe's
    document permission checks raise that way, which would leave the AI no reason to give."""
    if isinstance(error, frappe.PermissionError) and not str(error) and frappe.flags.error_message:
        message = strip_html(frappe.flags.error_message)
        frappe.flags.error_message = None
        return frappe.PermissionError(message)
    return error


def _limit_statement_time(seconds: float | None) -> float | None:
    """Set MariaDB's per-statement time limit for this connection; return the previous limit."""
    if seconds is None or frappe.db.db_type != "mariadb":
        return None
    previous = frappe.db.sql("select @@session.max_statement_time")[0][0]
    frappe.db.set_execution_timeout(seconds)
    return previous


def _log_call(tool: str, arguments: dict, outcome: str, started: float, size: int, writes: bool) -> None:
    entry = {
        "user": frappe.session.user,
        "tool": tool,
        "writes": writes,
        "arguments": arguments,
        "outcome": outcome[:500],
        "ms": round((time.monotonic() - started) * 1000),
        "response_bytes": size,
    }
    logger = frappe.logger(get_setting("call_log"), allow_site=True)
    # Frappe's loggers default to WARNING (ERROR in production), which would drop these entries.
    logger.setLevel(logging.INFO)
    logger.info(json.dumps(entry, default=str))
