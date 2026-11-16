"""
Who may use the MCP server, and how its tools are run.

Every tool is served through `as_server_tool`, which re-checks access on each call. A read tool
runs inside `read_only_transaction`, so the database rejects any write the tool attempts. A tool
of any other kind, which only users who may write get (see `can_write`), runs in a transaction of
its own, rolled back if the tool fails, and only once the user has confirmed its preview (see
confirm.py). Both stop any single query that runs longer than the max_statement_seconds setting.
The planner's tools are served only to users who may use the planner (see `may_use_planner`), and
a tool an admin has switched off in Crema Settings to no one (see `check_tool_enabled`).
Each call, whatever came of it, is logged in the Crema Action Log (see log.py).
"""

import functools
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.permissions import get_role_permissions
from frappe.utils import strip_html
from jsonschema import ValidationError as SchemaValidationError
from jsonschema import validate

from crema.mcp.card import TOOL_META
from crema.mcp.confirm import (
    TOKEN_ARGUMENT,
    check_confirmation,
    confirmation_id,
    reply_token,
    request_confirmation,
    token_schema,
)
from crema.mcp.log import (
    CONFIRMATION,
    FRAPPE_PERMISSION,
    PLANNER,
    SUCCESS,
    TOOL,
    WRITE_ACCESS,
    Call,
    current_call,
    log_call,
)
from crema.mcp.server import Tool
from crema.mcp.settings import disabled_tools, get_setting, planner_enabled, writes_paused
from crema.mcp.tool import MCPTool
from crema.utils.contants import CHANGE_ID, CONSOLE_ROLES, MCP_PLANNER_ROLE, MCP_USER_ROLE, MCP_WRITE_ROLE


def check_mcp_access(user: str | None = None) -> None:
    """Raise an error unless `user` may use the MCP server.

    A user is authorised when they are logged in, enabled, and have the Crema User role.
    Administrator is always authorised, without the role. Guests get `frappe.AuthenticationError`
    (HTTP 401) and everyone else `frappe.PermissionError` (HTTP 403).
    """
    user = user or frappe.session.user

    if user == "Guest":
        # 401 rather than 403, so MCP clients start OAuth sign-in. When OAuth Settings publish the
        # protected-resource metadata, Frappe adds the header that tells them where to sign in.
        frappe.throw(_("Login is required to use the Crema MCP server."), frappe.AuthenticationError)

    # Exempt explicitly, as `frappe.only_for` does, rather than relying on Administrator's
    # cached role list, which predates the Crema User role on sites that installed the app later.
    if user == "Administrator":
        return

    if not frappe.get_cached_value("User", user, "enabled"):
        frappe.throw(_("User {0} is disabled.").format(user), frappe.PermissionError)

    if MCP_USER_ROLE not in frappe.get_roles(user):
        frappe.throw(
            _("The '{0}' role is required to use the Crema MCP server.").format(MCP_USER_ROLE),
            frappe.PermissionError,
        )


def has_roles(*roles: str, user: str | None = None) -> bool:
    """Whether `user` has every one of `roles`. Administrator needs none, as for the MCP server."""
    user = user or frappe.session.user
    return user == "Administrator" or set(roles) <= set(frappe.get_roles(user))


def has_console_role(user: str | None = None) -> bool:
    """Whether `user` may open the admin console at all: Administrator, Crema Managers and System
    Managers. Each of its screens, and each change made on one, also needs the user's permissions on
    what it shows (whitelist_for_permission)."""
    user = user or frappe.session.user
    return user == "Administrator" or bool(set(CONSOLE_ROLES) & set(frappe.get_roles(user)))


def can_write(user: str | None = None) -> bool:
    """Whether `user` may have the AI create or change data, through the tools that change data.
    They need both the Crema User role, which lets them use the MCP server at all, and the Crema Write
    User role. Administrator needs neither.

    Users with just the Crema User role can only read, and the Crema Write User role alone grants
    nothing. Either way, the user's own permissions decide what they may create or change. While an
    admin has paused writes in Crema Settings, no one may, Administrator included.
    """
    return not writes_paused() and has_roles(MCP_USER_ROLE, MCP_WRITE_ROLE, user=user)


def not_allowed_to_write() -> str:
    """What users who may not write through the AI are told: only that they are not allowed."""
    return _("You are not allowed to create or change records through the AI assistant.")


def may_use_planner(user: str | None = None) -> bool:
    """Whether `user` may use the planner's tools (MCPTool.planner), which plan and apply a site's
    setup: only on a site where an admin has turned the planner on in Crema Settings, and only with
    the Crema User and Crema Planner roles. Administrator needs neither role, but the switch still
    applies. The planner's tools that change data also need what `can_write` does.
    """
    return planner_enabled() and has_roles(MCP_USER_ROLE, MCP_PLANNER_ROLE, user=user)


def not_allowed_to_plan() -> str:
    """What users who may not use the planner are told: only that they are not allowed."""
    return _("You are not allowed to use the planner through the AI assistant.")


def tool_enabled(name: str) -> bool:
    """Whether the tool `name` is served: unless an admin has switched it off in Crema Settings."""
    return name not in disabled_tools()


def check_tool_enabled(tool: MCPTool) -> None:
    """Refuse `tool` if an admin has switched it off: a call of it, or a step of a plan that calls
    it. The call being run is logged as Denied at the Tool gate."""
    if tool_enabled(tool.name):
        return
    if call := current_call():
        call.gate = TOOL
    frappe.throw(
        _("You are not allowed to use {0} through the AI assistant.").format(tool.name), frappe.PermissionError
    )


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


def has_permissions(*permissions: tuple[str, str], user: str | None = None) -> bool:
    """Whether `user` has every one of `permissions`, as (DocType, permission type) pairs, on the
    DocType as a whole (see has_doctype_permission)."""
    return all(has_doctype_permission(doctype, ptype, user=user) for doctype, ptype in permissions)


def has_doctype_permission(doctype: str, ptype: str, user: str | None = None) -> bool:
    """Whether `user`'s roles give them `ptype` on `doctype` as a whole, as the Role Permission
    Manager sets it. Unlike frappe.has_permission without a record, records shared with the user
    don't count, since every user's own User record is shared with them, and neither does a
    permission only on the records they own (If Owner)."""
    permissions = get_role_permissions(doctype, user=user)
    return bool(permissions.get(ptype)) and ptype not in (permissions.get("if_owner") or {})


def whitelist_for_permission(*permissions: tuple[str, str], methods: list[str] | None = None) -> Callable:
    """`frappe.whitelist` for an HTTP endpoint that only users with every one of `permissions`, as
    (DocType, permission type) pairs such as ("Crema Settings", "write"), may call: the admin
    console's (crema/api/console/), which follow the DocTypes they show, for users who may open the
    console at all (has_console_role). The permissions are on the DocType as a whole (see
    has_doctype_permission); what the endpoint reads is then limited to the records the user may read.

    Anyone else gets HTTP 403 before the endpoint runs, and guests are refused by frappe.whitelist
    itself. The endpoint keeps the permissions as `required_permissions`, so a test can check that
    every endpoint of the app is gated.
    """

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def gated(*args, **kwargs):
            if not has_console_role() or not has_permissions(*permissions):
                frappe.throw(_("You are not allowed to do this."), frappe.PermissionError)
            return fn(*args, **kwargs)

        endpoint = frappe.whitelist(methods=methods)(gated)
        endpoint.required_permissions = permissions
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
            _("The Crema MCP server is read-only; this request tried to modify data."),
            frappe.PermissionError,
        )
    finally:
        frappe.flags.read_only = was_read_only
        frappe.db.rollback()


@contextmanager
def write_transaction() -> Iterator[None]:
    """Run the block in a transaction of its own: committed if it succeeds, rolled back if not.

    The server turns a tool's error into a normal response, which Frappe would commit, so without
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


def as_server_tool(tool: MCPTool) -> Tool:
    """`tool` as the server offers it, with every call guarded.

    Each call is re-authorised (for a tool that changes data, `can_write` as well, and for one of
    the planner's, `may_use_planner`), refused if an admin has switched the tool off, validated
    against the input schema, which allows no other arguments, and logged in the Crema Action Log,
    with the gate that refused it if one did (but for the successful calls of a tool that turns
    off MCPTool.log_success). A read tool runs inside `read_only_transaction`, on
    the read replica when one is configured.

    A tool that changes data also takes a confirmation_token (see confirm.py). Without one, the call
    changes nothing: it returns the tool's preview, made in a read-only transaction, and a new
    token, unless the user has already approved the call, as the steps of a plan (see
    MCPTool.approval). With one, the token is checked and used up. Either way the tool then runs in
    `write_transaction`, so a call that fails leaves nothing behind. A change the tool recorded how
    to undo gets a change_id in its result, to undo it by (see undo.py). Clients that support MCP
    Apps show its results in the approval card (see card.py). The result is converted to plain JSON
    types, so dates and decimals reach the client as strings and numbers.
    """
    description = tool.describe()[0]
    input_schema = arguments_schema(tool)
    meta = tool.meta
    if tool.writes:
        input_schema.setdefault("properties", {})[TOKEN_ARGUMENT] = token_schema()
        meta = {**TOOL_META, **(meta or {})}

    def guarded(**arguments):
        call = Call(tool, arguments)
        outer_call, frappe.flags.mcp_call = frappe.flags.get("mcp_call"), call
        try:
            check_mcp_access()
            check_tool_enabled(tool)
            if tool.writes:
                call.gate = WRITE_ACCESS
                if not can_write():
                    frappe.throw(not_allowed_to_write(), frappe.PermissionError)
            if tool.planner:
                call.gate = PLANNER
                if not may_use_planner():
                    frappe.throw(not_allowed_to_plan(), frappe.PermissionError)
            call.gate = None
            check_arguments(input_schema, arguments)

            token = arguments.get(TOKEN_ARGUMENT)
            if token is not None:
                call.confirmation = confirmation_id(token)
            # A tool that changes data doesn't get the token, which isn't one of its own arguments. A
            # read tool that takes one, as discard_confirmation does, gets it.
            values = arguments
            if tool.writes:
                values = {name: value for name, value in arguments.items() if name != TOKEN_ARGUMENT}
            call.gate = CONFIRMATION
            approval = tool.approval(**values) if tool.writes and token is None else None
            if not tool.writes:
                call.gate = FRAPPE_PERMISSION
                result = _read_only(tool.execute, values)
            elif token is None and approval is None:
                # Nothing changes until the user confirms the preview.
                call.gate = FRAPPE_PERMISSION
                preview, version = _read_only(lambda **v: (tool.preview(**v), tool.version(**v)), values)
                result = request_confirmation(tool, values, preview, version)
                call.previewed, call.confirmation = True, confirmation_id(reply_token(result))
            else:
                if token is not None:
                    check_confirmation(tool, values, token)
                else:
                    call.confirmation = approval
                call.gate = FRAPPE_PERMISSION
                with write_transaction():
                    result = tool.execute(**values)
                if call.undo and isinstance(result, dict):
                    result = {**result, CHANGE_ID: call.confirmation}

            response = frappe.as_json(result, indent=None)
            call.response_bytes = len(response)
            return json.loads(response)
        except Exception as e:
            call.error = with_message(e)
            if call.error is e:
                raise
            raise call.error from e
        except BaseException as e:
            # A timeout or a shutdown: logged as an error on the way out.
            call.error = e
            raise
        finally:
            frappe.flags.mcp_call = outer_call
            if tool.log_success or call.result != SUCCESS:
                log_call(call)

    return Tool(tool.name, description, input_schema, guarded, tool.get_annotations(), meta)


@contextmanager
def call_within(tool: MCPTool, arguments: dict, confirmation: str) -> Iterator[Call]:
    """Run the block as a call of its own, within the tool call running it, for a change the user
    has already approved: as run_plan runs each step of a plan (see plans.py). Like a confirmed call,
    it runs in a transaction of its own and is logged in a row of its own, which is committed at
    once, so it is kept whatever comes of the calls after it."""
    call = Call(tool, arguments, gate=FRAPPE_PERMISSION, confirmation=confirmation)
    outer_call, frappe.flags.mcp_call = frappe.flags.get("mcp_call"), call
    try:
        with write_transaction():
            yield call
    except BaseException as e:
        call.error = e
        raise
    finally:
        frappe.flags.mcp_call = outer_call
        log_call(call)
        # The row, kept whatever comes of the calls after it.
        frappe.db.commit()  # nosemgrep


def arguments_schema(tool: MCPTool) -> dict:
    """The JSON Schema of `tool`'s own arguments, which allows no others."""
    return {**tool.describe()[1], "additionalProperties": False}


def check_arguments(schema: dict, arguments: dict) -> None:
    """Raise, saying what is wrong, unless `arguments` fit `schema`."""
    try:
        validate(instance=arguments, schema=schema)
    except SchemaValidationError as e:
        frappe.throw(_("Invalid arguments: {0}").format(e.message))


def _read_only(method: Callable, arguments: dict):
    """Call `method` in a read-only transaction, on the read replica when one is configured."""

    def read():
        with read_only_transaction():
            return method(**arguments)

    return frappe.read_only()(read)()


def with_message(error: Exception) -> Exception:
    """`error`, or, for a permission error raised without a message, one carrying the message
    Frappe left for the desk to show, e.g. "You need the 'write' permission on ToDo ...". Frappe's
    document permission checks raise that way, which would leave the AI no reason to give.

    A validation error's message loses the HTML Frappe writes for the desk, such as links to the
    records that stop a record being cancelled: the AI and the approval card show it as text."""
    if isinstance(error, frappe.PermissionError) and not str(error) and frappe.flags.error_message:
        message = strip_html(frappe.flags.error_message)
        frappe.flags.error_message = None
        return frappe.PermissionError(message)
    if isinstance(error, frappe.ValidationError) and "<" in str(error):
        return type(error)(strip_html(str(error)))
    return error


def _limit_statement_time(seconds: float | None) -> float | None:
    """Set MariaDB's per-statement time limit for this connection; return the previous limit."""
    if seconds is None or frappe.db.db_type != "mariadb":
        return None
    previous = frappe.db.sql("select @@session.max_statement_time")[0][0]
    frappe.db.set_execution_timeout(seconds)
    return previous
