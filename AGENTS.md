Development guidelines for Crema, for people and for coding agents (Claude Code, Codex,
Cursor). The first part is rtCamp's Core Development Standards; the second covers what is specific
to this app. [README.md](README.md) covers what the app does and how to set it up.

# Core Development Standards

## General

- Set up every local environment through `fm` (Frappe Manager), unless instructed otherwise.
- Follow the frappe-skeleton structure at all times.
  - New apps are generated from the skeleton, existing apps converge toward it. A predictable layout lets anyone open any app and immediately know where hooks, APIs, tests, and config live.
- Every newly initialized app must include a `.pre-commit-config.yaml` file.
  - When creating a new app from the skeleton template, this file will already be included. Any app-specific pre-commit configurations should be added to the respective app.
- Every commit follows [Conventional Commits](https://www.conventionalcommits.org/) and passes the pre-commit step.
- Never disable Semgrep silently. Always state the reason:

  ```python
  # nosemgrep: reason — status is a fixed enum validated above, not user input
  ```

- Type-hint every method or API.
- Route every user-facing string through the translation function.
- Keep secrets out of the codebase.
  - Credentials, keys, and tokens should be stored either in the site configuration or in an app-specific settings page.
  - If the credentials need to be configurable at any time by a defined user or role, they should be stored in the app's settings page. Otherwise, they should be stored in `site_config.json`.
- Every external dependency defined in `pyproject.toml` must be pinned to a specific version and should not be loosely specified.

  ```toml
  dependencies = ["requests==2.32.4"]  # ✅
  dependencies = ["requests"]          # ❌
  ```

- Design methods to be concise and focused on a single responsibility, utilizing intent-based naming.

## API

- Bind every whitelisted method to explicit HTTP methods.
  - `@frappe.whitelist(methods=["POST"])` for writes, `["GET"]` for reads. The default whitelist accepts any verb — being explicit stops a create endpoint from firing on a GET and documents intent at a glance.
- Wrap every read/fetch API with `@frappe.read_only()`.

  ```python
  @frappe.whitelist(methods=["GET"])
  @frappe.read_only()
  def get_tickets(status: str | None = None) -> list[dict]:
      ...
  ```

- Name APIs for what they do, with a verb prefix.
  - `create_`, `get_`, `update_`, `delete_`, `assign_`. No loose names like `handle` or `data`. The name is the contract: `get_ticket_summary` is self-documenting.
- Every API has a docstring stating what it does, its parameters, and its return value.
- Return only what the caller needs.
  - Select explicit fields; never return whole rows or internal columns by default. Over-fetching leaks internal fields, bloats payloads, and creates accidental coupling.

  ```python
  # ✅
  fields=["name", "subject", "status"]
  # ❌
  fields=["*"]
  ```

- Check permissions before any data is fetched.
  - Prefer permission-aware calls such as `frappe.get_list` and `frappe.has_permission` over permission-bypassing methods for any user-triggered operation.
  - When using the Query Builder to fetch data from multiple sources:
    - Clearly define which table is the primary source of truth.
    - Permission checks must be performed against the primary source of truth.
    - Return only the fields required by the end-user use case.
    - Do not expose additional fields from joined tables or related sources unless they are explicitly required and authorized.
- Validate and sanitize every input.
  - Never trust client data. Check required fields, types, and allowed values up front, and fail with a clear message rather than deep in the logic.
- Guest-accessible endpoints are a security surface. Any guest access must be intentional and called out in review.

## Database Queries

- Never write raw SQL. Use the query builder (`frappe.qb`).

  ```python
  # ❌
  frappe.db.sql(f"select name from `tabHD Ticket` where status = '{status}'")

  # ✅
  Ticket = frappe.qb.DocType("HD Ticket")
  (
      frappe.qb.from_(Ticket)
      .select(Ticket.name)
      .where(Ticket.status == status)
      .run(as_dict=True)
  )
  ```

- Never run queries inside loops. Fetch as one set-based query, then process in memory. A query-per-row loop (the classic N+1) is the single most common cause of slow endpoints.

  ```python
  # ❌ one query per row
  for name in names:
      frappe.db.get_value("HD Ticket", name, "status")

  # ✅ one query total
  frappe.get_all("HD Ticket", filters={"name": ["in", names]}, fields=["name", "status"])
  ```

- Limit report queries by default and expose filters in the report's JS.
  - A report should never fetch the whole table on load. Ship a sensible default limit and let users narrow via filters, so the first render is fast and the DB isn't scanned needlessly.
- Index frequently-accessed columns (single or composite), guided by Frappe's Recorder.
  - Profile with Recorder first rather than guessing. Composite indexes must match the query's column order to be used.
- Don't use `self.db_update()` for direct updates. Use `db_set()` for a single field, or a proper `save()` when controller logic should run.
  - `db_update()` rewrites the whole row and obscures intent; `db_set` is explicit, updates `modified`, and reads clearly.
- In cron / scheduled jobs, use `frappe.get_all` with filters and skip permission checks.
- Batch your writes.
  - For bulk insert/update, prefer set-based operations over a save-per-row loop, and be deliberate about where you `frappe.db.commit()`.

## DocTypes

- Put validation in controller hooks, not in API or util functions.
- Use random hash-based document names and provide a correct title field for the DocType. Avoid using expression-based naming series.
- Export all customizations via fixtures only.

## Permissions & Security

- DocType permissions should not include Guest user permissions unless explicitly required.
  - If Guest access is required:
    - Grant only Create permission. Read, Write, and Delete permissions must not be granted.
    - Enable **If Owner** so that Guest users can access only records they own.
    - Do not grant any other permissions to Guest users unless there is an explicit and documented requirement.
- Rate-limit sensitive endpoints.
- Any use of `ignore_permissions` to bypass permission checks must be explicitly justified and accompanied by a clear code comment explaining why the permission check is intentionally being bypassed.
- Every CRUD operation and API must be tested against the following three scenarios:
  1. **Owner without the required role:** Verify that being the document owner alone does not grant access when the appropriate role/permission is not provided.
  2. **Unauthenticated user:** Verify that unauthenticated users cannot access or modify protected data.
  3. **User permissions:** Verify that when user-level permissions are configured, the user cannot access data beyond the scope defined by those permissions.

# Crema

Crema exposes the ERP to AI clients over MCP, as the signed-in user, with that user's
permissions. It implements the MCP server itself (`crema/mcp/server.py`); it does not use
frappe-mcp or any MCP SDK, and must not start to.

## Testing

```bash
bench --site <site> run-tests --app crema
bench --site <site> run-tests --module crema.tests.test_mcp
bench --site <site> run-tests --module crema.tests.test_mcp --test test_tool_calls_are_logged
```

Plain `pytest` does not work: the tests need a Frappe site.

- **A run prints two summaries**, one for unit tests and one for integration tests. Read both
  before calling the suite green.
- **Tool calls commit.** A read-only tool commits whatever is pending before it opens its READ
  ONLY transaction, and a write tool commits its own transaction. So integration tests cannot rely
  on Frappe's per-test rollback: create fixtures in `setUpClass`, commit them, and delete them in a
  class cleanup, matching them by a unique prefix (see `TestMCP` in `tests/test_mcp.py`).
- **Call tools the way a client does**: through the server, with the `rpc` and `call_tool` helpers
  in `tests/test_mcp.py` (`confirmed_call` for a tool that changes data: the preview, then the call
  with its token), not by calling the Python function. Calling it directly skips the access
  checks, argument validation, transaction and action log row you are meant to be testing.
- **Tool calls write Crema Action Log rows**, which later calls commit. A class that calls tools
  deletes its users' rows in a class cleanup, with `delete_call_logs` from `tests/test_mcp.py`.
- The protocol layer (JSON-RPC, versions, error codes, schemas) is tested in `tests/test_server.py`
  on a server of its own. Other apps' tools are simulated by `tests/sample_app_tools.py`.
- **Keep the `test_<doctype>.py` files in DocType folders**, even when they are empty stubs.
- **Don't write tests for patches** (`crema/patches/`).

## Linting and pull requests

- Ruff targets Python 3.13 although the app runs on 3.14 (see the comment in `pyproject.toml`).
  `crema/public/client/` is the launcher that runs on users' machines and must stay
  Python 3.9 compatible.
- Commit subjects are capitalised and imperative, e.g. `feat: Add tools for comments, assignments, tags and notifications`.
  PR titles are checked the same way by CI.
- Open pull requests against `develop`.

## Rules for tools

**Every tool is an `MCPTool` class marked with `@register`** (`mcp/tool.py`), in a module listed in
`OWN_TOOL_MODULES` (`mcp/registry.py`). The modules are in `mcp/tools/`, one per topic: put a tool
with the others on its topic whatever its kind, and add a module only for a new topic. Never add a tool to a server any other way: the registry
wraps each one with `as_server_tool` (`mcp/access.py`), which re-checks access on every call,
validates the arguments against the schema, runs the call in a read-only or a write transaction
with the statement time limit, converts the result to plain JSON, and logs the call in the Crema
Action Log (`mcp/log.py`). The only calls left out of the log are the successful ones of a tool
with `log_success = False`, which is for a tool the approval card or the plan view calls over and
over to refresh what it shows (`get_plan_progress`, `get_section_progress`); never set it on a tool
the AI calls.

- **`kind` decides how a tool runs.** A `read` tool runs in a read-only transaction, where any
  write fails. Every other kind (`write`, `irreversible`, `destructive`) is offered only to users
  who may write and runs in a transaction of its own. A tool never commits.
- **Tools that change data are confirmed first** (`mcp/confirm.py`). Called without a
  `confirmation_token`, the server runs the tool's `preview()` read-only and returns it with a
  single-use token; only a second call with the token and the same arguments runs `execute()`.
  Give every such tool a `preview()` built with `mcp/preview.py`, which checks the permission
  `execute()` needs (`record_preview` does), so the user never confirms a change that is then
  refused. A tool without one, such as a plain function from another app, falls back to a preview
  of its arguments as they are. A newer preview of the same change replaces the older one.
  Its result includes the ERP link to what changed, as `form_url` for a record.
  The model gets the token too, so it could confirm without asking: with **Confirm Changes Only in
  the Approval Card** on (Crema Settings), `request_confirmation` puts the token under `VIEW_ONLY`
  instead, so only the card's Confirm makes the change. Never put a token anywhere else the model
  reads, such as a message the card sends it.
- **The record tools** (`create_document`, `update_document`, `submit_document`,
  `cancel_document`, `delete_document`) go through `mcp/changes.py`, which keeps them off the
  DocTypes Crema Settings keeps read-only and off Crema Settings itself, off its Planner-only DocTypes
  (Client Script and Server Script, to start with) for users who may not use the planner, and off
  fields the user couldn't fill in on the form. A value for a field the form fills in itself is left
  out, unless the AI names the field in `set_form_filled`, where a change needs what the form's
  script would set (the tools don't run form scripts): its call, for each change, never a rule in
  code. The preview shows those values apart, and an admin can keep them from the AI in Crema Settings.
  Settings pages (Singles) are updated like any record, never created or deleted. Then they
  insert, save, submit, cancel and delete through Frappe, as the user, so its permissions,
  validations and workflows apply. On a DocType with an active Workflow, submit and cancel are
  refused, and so is its state field: the record moves only through the workflow's actions
  (`tools/workflows.py`, `apply_workflow_action`), which can't be undone. A change to a record whose
  state lets only another role edit it (Only Allow Edit For) is refused too
  (`check_editable_in_state`), as the form refuses it: Frappe's server doesn't check it. Each record they create,
  change, submit or cancel, or a workflow action moves, and each undo of those, gets a note on its
  timeline in Desk, with the change ID (`note_on_timeline`, `mcp/timeline.py`): call it after the
  write in any new tool that changes a record. A workflow action whose submit Frappe queues in the
  background gets none, as the submit is made later, outside the call. A tool whose preview
  shows a record returns its `modified` from `version()`, so a confirmation is refused once
  someone else has changed it. `import_documents` (`mcp/imports.py`) does the same for many records
  of one DocType at once, each row through these same functions, all rows in the call's one
  transaction; keep it so when you change how one record is checked or saved.
- **Every change a tool makes should be undoable.** In `execute()`, once the change is made, call
  `remember_undo(...)` (`mcp/undo.py`) with what reverting it needs, such as the record's
  `modified` and its old values, and implement `undo_preview()` and `undo()`, which take those
  arguments. The log keeps them on the change's row and the server adds a `change_id` to the
  result; `undo_change` (`mcp/tools/undo.py`) finds the change and hands over to the tool.
  `undo_preview()` refuses, saying why, when what the change touched has changed since, and the
  undo goes through Frappe as the user, so it needs the permissions the reverse action needs.
- **A request with two or more changes runs as a plan** (`mcp/plans.py`, `mcp/tools/plans.py`),
  unless it sets a site up from a client's requirements, which is a setup plan: planners have both,
  so the server instructions (`SETUP_PLAN_TEXT`), both tools' descriptions and their guides say
  which a request takes. Keep them saying the same when you change one.
  `start_plan` previews every step with its tool's own `preview()` and, once confirmed, keeps the
  plan in Redis; `run_plan` then runs the steps in order, in one call, each as a call of its own
  within it (`access.call_within`). A call runs without a `confirmation_token` when the tool's
  `approval()` says the user already approved it: `run_plan`, for steps whose tool's
  `asks_again_in_plan()` is false (kind `write`, by default), and `apply_setup_section`, for a
  section run the user approved, which a later call carries on. `run_plan` stops before any other
  step, which it previews to confirm like any change; a section's approval covers every change in
  it, and its preview marks those whose tool's kind isn't `write`. The step is logged as a call of
  its own tool (`Call.run_as`), so its row, `change_id` and undo are the same as for the tool on its
  own. When the user approves the plan in the approval card, the card calls `run_plan` itself and
  shows each step as it runs. A new tool that changes data needs nothing more to be a step; override
  `asks_again_in_plan()` only when its kind alone doesn't say whether the user should confirm it
  again, as `undo_change` does, and implement `check_planned()` to check, before approval, what it
  can of a step whose arguments use an earlier step's result, as the record tools do. A setup
  plan's change may call it too (`setup_plans.change_tools`), and so may the planner's own tools,
  such as `import_documents`, but not `undo_change`: set `permission_type`, or override
  `permissions_needed()`, so the plan's prerequisites list the roles that let the user make it. A
  tool that deletes or cancels a record says so in `planned_removal()` (or `undo_removal()` for its
  undo), so the steps after it are checked before approval as they will be once it is done; a check
  of links that stop a delete or cancel must count those (`plans.removed_before`), as
  `_check_not_linked` in `tools/documents.py` does.
- **Clients that support MCP Apps show the preview in the approval card** (`mcp/card.py`,
  `mcp/ui/approval_card.html`), which every tool that changes data names in its `_meta`. On
  Confirm it calls the tool again with the token; on Decline, `discard_confirmation`. Put any text it
  shows in `card_labels()`, which translates it when a client reads the card, and set values with
  `textContent`, never as HTML: they come from records. The test suite covers only what the server
  sends the card, so check the card itself in an MCP Apps client after changing it.
- **The planner's tools name the plan view instead** (`mcp/plan_view.py`, `mcp/ui/setup_plan.html`),
  served only with them. It loads the whole plan with `show_setup_plan(detail=True)`, and its
  buttons preview, approve and decline through the tools as the card does. The same rules apply:
  its text in `view_labels()`, values only as text, and a check in an MCP Apps client after a change.
  The AI's messages name tools, so the view shows the user its own outcome instead and passes the
  message on to the AI.
- **What only a view needs goes under `VIEW_ONLY`** in a tool's result, or its preview's, which
  `request_confirmation` lifts. `tool_result` sends it in the result's `_meta`, which MCP Apps
  clients give the view and no client gives the model, and leaves it out of both the text and the
  structured content, which some clients pass to the model. `save_setup_plan`'s preview
  puts the whole draft plan there, so the view shows it in full while the AI's context stays small.
  The view writes to the AI with `ui/update-model-context`, for what the user did, and `ui/message`,
  for what they ask, which appears in the chat as their message.
- **The class docstring is what the AI reads.** `execute()`'s type hints give the JSON Schema and
  its `Args:` section describes each argument (`mcp/schema.py`); set `input_schema` only for what
  type hints can't express. Unknown arguments are rejected, so an argument like
  `ignore_permissions` can never be passed in.
- **Keep descriptions short.** Clients put every tool's description and arguments in the AI's
  context in every conversation, while a guide is read only when a request needs it. Say what the
  tool does and what each argument takes, in a line or two; put how and when to use it in the
  guide for its topic (`crema/mcp_skills/`). Leave out what the server checks and explains
  when it refuses a call, such as permissions, limits and caps.
- **Other apps' tools** come from their `crema_tools` and `crema_write_tools` hooks:
  modules, single classes, or plain functions (which apps such as next_pms use, so they need not
  import this app). Keep all three working. This app's own tools load first, so no app can replace
  one.
- **Redis keys that hold state, not cache, must survive `bench clear-cache`.** `frappe.clear_cache()`
  deletes every key of the site except those matching `persistent_cache_keys` in `hooks.py`. Keep
  such keys under a prefix listed there, as pending confirmations (`crema:confirmation:`) and
  plans (`crema:plan:`) are. Leave real caches out, such as `crema:registry_version`,
  whose clearing makes every worker load the tools again.
- **The registry is cached per site in each worker**, and reloaded when the site's hooks change or
  when `bump_registry_version()` changes the version in Redis. Call it whenever something that
  decides the served tools is saved; `after_migrate` already does.
- **Roles:** `Crema User` to connect at all, plus `Crema Write User` for the tools that change
  data. Administrator needs neither. `Crema Manager` (a Desk role) edits skills. `Crema Planner` is
  for the planner's tools (`MCPTool.planner`), served only where **Enable Planner** is on in Crema
  Settings (`access.may_use_planner`), even to Administrator. Anything that runs another tool's
  calls for the user, as plan steps and undo do, must not reach the planner's tools without that
  check: only a run of a setup plan's section (`plans.Plan.planner`), which a planner's tool
  starts, calls them. Whitelisted endpoints are gated with `whitelist_for_roles`, or the admin
  console's with `whitelist_for_permission`; `test_every_endpoint_of_the_app_is_gated_by_role` fails
  for any that isn't.
- **Permissions:** read records with `frappe.get_list` or `get_readable_doc`, and never pass
  `ignore_permissions` in a tool. `frappe.get_all` skips permission checks: use it only on names
  already limited to what the user may read, as `list_doctypes` and `list_reports` do. Validate
  fields, filters and ordering from tool arguments with the helpers in `mcp/query.py`. Frappe masks a
  masked field (its Mask property) only in a query's column of that name, so a tool that returns
  one under another name, as an aggregate does, or from elsewhere, as a version's data is, refuses
  or masks it itself (`get_masked_fields`).
- **Refusals say only "not allowed".** When the user may not see or do something, the message says
  so and nothing more: no workaround, and no roles or people who could do it. The server
  instructions tell the AI the same.
- **Generic, not per DocType.** Tools work for any DocType from its metadata and permissions at
  runtime. Fix a gap found with one DocType in the generic code; don't
  add DocType-specific branches. The few rules that follow from what a DocType is stay in one place
  each: `mcp/changes.py` says what creating or undoing a Custom Field or Workflow leaves behind
  (`created_note`, `removed_note`), refuses a Property Setter that would replace another
  (`check_not_replacing`) and works out a new Custom Field's fieldname from its label, as its form
  does (`custom_fieldname`); `mcp/field_references.py` knows the fields a Custom Field or Workflow
  adds and the field a Property Setter is for; and `setup_plans.CREATE_DEFAULTS` creates a plan's
  Client Scripts enabled, as Frappe's default is off.
- **Server instructions** are the standard skill `crema/mcp_skills/erp-tools.md`; only the list
  of tools that change data, and what plans and setup plans are for, are written in
  `mcp/instructions.py`. Tests assert their key phrases, so update the tests when you change the
  wording.
- **The action log names the record a call was about** from its arguments: `doctype` and `name`,
  or `report`. Use those argument names for the record a tool works on.
- When you add or remove a tool, update the tool table in the README.

## Rules for skills

- **Skills are data, edited in Desk** (`Crema Skill`, `mcp/skills.py`). Standard ones are `.md` files
  in the folders apps list in `crema_skills`; the sync never overwrites a customised skill,
  and never changes whether an existing one is enabled or who gets it.
- **Crema Manager is admin-equivalent, by decision.** Skill text reaches every user's AI as its
  instructions, System Managers' included, and targeting roles can't keep it from them (a System
  Manager holds other roles too). So whoever edits skills steers what the AI does with each user's
  permissions. This is documented for admins rather than enforced in code: the README tells them to
  grant Crema Manager only as they would System Manager. Don't widen what Crema Manager may do
  without revisiting that.
- **Standard skills stay generic:** how to use the tools, for any DocType, short, and adding what
  the tool descriptions don't already say. Rules for particular DocTypes or business processes
  belong in Desk, or in the app that owns them (through its own `crema_skills` folder).
  A guide's description says when to use it ("Use when..."): it is all the AI sees until it calls
  `get_skill`.
- **Split a long guide into parts rather than growing it.** A part is a Resource skill whose
  Part of links to its guide (a file gives the guide's slug in `part_of`), with a description of
  its own that says when it's needed. Only the guide is listed in the server instructions.
  `get_skill` returns the guide with its parts, and the AI reads only the parts a request needs.
  Keep in the guide what every request it covers needs, and say in it when to read each part. A
  part is served only with its guide, and has its own size limit.
- **Never run skill content.** Admins write it and it reaches every user's AI: prompts fill in
  their arguments by plain text replacement, never as a template.
- **Serving a skill never writes to it:** no use counts or last-used dates on `Crema Skill`. A write
  would fail in a read tool's read-only transaction, change `modified` under an admin editing the
  form, and (through `on_update`) reload every worker on every read. Count usage from the Crema Action Log.
- **Saving a skill bumps the registry version after the commit** (`Crema Skill.on_update`). Bumping
  before it would let another worker load the old skills under the new version.

## Deliberate exceptions to the standards

Leave these as they are; each is called out here so it isn't "fixed" by mistake.

- **`handle_mcp`** breaks the verb-prefix naming rule. It is the MCP endpoint
  (`/api/method/crema.mcp.handle_mcp`, behind `/mcp`) that clients are configured with, so
  renaming it would break them.
- **Guest access:** `handle_mcp` lets guests through only to answer HTTP 401, which is what starts
  OAuth sign-in in MCP clients; `check_mcp_access` then requires the Crema User role. OAuth client
  registration (`oauth.register_client`) is open because clients register before anyone signs in;
  it is rate-limited. Any other open endpoint must be added to
  `test_every_endpoint_of_the_app_is_gated_by_role` with its reason.
- **The planner's part on ERPNext** (`mcp_skills/frappe-setup-erpnext.md`) names ERPNext's
  settings pages, masters, trees and business processes, though standard skills stay generic. The
  planner is for any Frappe site, whichever apps it runs, so its guide (`frappe-setup-planner.md`)
  and other parts (`frappe-setup-*.md`) say how to map requirements on any of them, and the AI
  reads this part only on a site that runs ERPNext. Their examples use ERPNext's DocTypes: keep
  them ones `save_setup_plan` accepts on a site with ERPNext, and have a consultant review changes.
  Parts for other apps are added in Desk, or shipped by the app they are for.
- **The planner names roles.** Refusals elsewhere say only "not allowed", but a setup plan's
  prerequisites (`setup_runs.plan_prerequisites`) list the roles that would let the user make each
  change, from the DocType's permissions. Only planner users see them, consultants who set the site
  up, and they need to know what to ask for before a section can be applied.
- **Crema Tool is named by the tool's name**, not a random hash: Disabled Tools in Crema Settings
  links to it, and `disabled_tools()`, `check_tool_enabled()` and the console read the tool's name
  from that link. Its records are kept in step with the registry (`registry.sync_tool_records`, on
  install, migrate and app changes), and no one edits them.
- **Raw SQL:** `mcp/access.py` reads `@@session.max_statement_time`, a MariaDB session variable
  the query builder can't express. It reads no data.
- **Commits in tool calls:** `read_only_transaction`, `write_transaction` and `call_within` commit
  on purpose, to isolate each tool call, and each step of a plan, in its own transaction (see
  their docstrings).

## Admin console

- **The console at `/crema`** is a Vue app in `frontend/`, served by `crema/www/crema.py` with the
  boot from `get_console_boot()`. Its contract with the backend is the `crema/api/console/` package:
  the boot (`boot.py`), `PERMISSIONS` (`permissions.py`: what each screen, and each change made on
  it, needs) and the endpoints, one module per screen (`overview`, `tools`, `access`, and `users` for
  the page of one user), with what they share in `common.py`. Put a new endpoint in its screen's
  module, and add a module only for a new screen. Keep the
  frontend in step when you change a response's shape.
- **Only Administrator, Crema Managers and System Managers open the console**
  (`access.has_console_role`, `CONSOLE_ROLES`), checked by the page and by
  `whitelist_for_permission` for every endpoint. Within it, **every screen is gated by Frappe
  permissions on the DocType it shows**, which admins grant in the Role Permission Manager. Check
  them on the DocType as a whole with `has_permissions()` (`mcp/access.py`): `frappe.has_permission`
  without a record also counts records shared with the user, and every user's own User record is.
- **Use Frappe's own endpoints** (`frappe.client`) for what they already do, such as reading log rows
  or saving Crema Settings and skills, so Frappe applies the user's permissions itself. Add an endpoint
  to the console's package only for what they can't, gate it with `whitelist_for_permission`, and test it as
  a user without the permission, as Guest and as a user limited by User Permissions (`tests/test_console.py`).
- **Aggregates read the Crema Action Log through `log_query()`**, which applies the user's
  permissions as `frappe.get_list` does, in one grouped query per figure, never one per day or row. A
  figure that needs another DocType's permission is null for a user without it.
- **The console has three kinds of screen**; keep them apart:
  - **A list page** is `LayoutHeader`, then `ListViewBuilder` with its view controls and footer.
  - **A record page** is `RecordLayout`: tabs under a 45px bar on the left, and on the right a
    352px panel with the record's ID, its `RecordSummary` and collapsible `Section`s of `Field`
    rows, whose editable values are borderless until hovered. A table inside a tab is a
    `RecordTable` (a bordered card), never a `ListViewBuilder`, unless it is a list of its own
    to filter and page through, as a plan's steps are.
  - **Settings are a dialog** (`pages/settings/SettingsDialog.vue`), opened from the user menu,
    as is pausing writes over MCP; `/settings` only opens it.
  A screen has one scroll area: the shell never scrolls, a list scrolls its rows, a record page
  its tab and its side panel, and any other page scrolls in `<main>`.
- **Pause writes and Disabled Tools** in Crema Settings apply to everyone, Administrator included:
  `can_write()` is false while writes are paused, and `check_tool_enabled()` refuses a tool switched
  off, at the Tool gate, in `as_server_tool` and for a plan's steps (`plans.step_call`). Both are read
  on each request, as the planner's switch is. Disabled Tools links to Crema Tool, so a tool needs a
  record there to be switched off: a tool added in code gets one on the next migrate.

## Settings and switches

- Limits live in the **Crema Settings** Single DocType and are read with `get_setting()`
  (`mcp/settings.py`), with defaults in `crema/utils/contants.py`. The module name is
  misspelled; don't rename it as a side change.
- A new setting needs the field and a default: in `SETTINGS_DEFAULTS`, which `get_setting()` falls
  back to and install and every migrate store where there's no value (`create_mcp_settings`), or for
  a table setting such as Read-only DocTypes, in `SETTINGS_LIST_DEFAULTS`, which install adds once.
- **A new table setting also gets a one-time patch**, because install doesn't run again on sites
  that already have the app, and an empty list there may leave something open to the AI. The patch
  calls `create_mcp_settings()` and then `set_settings_lists_default("<fieldname>")`, as
  `patches/v1_0/set_planner_only_doctypes_default.py` does. `create_mcp_settings()` comes first
  because patches run before `after_migrate`, and Crema Settings can't be saved until new settings
  have their defaults. Never have migrate add a list's rows instead: an admin may clear a list, and
  it must stay that way. Other settings and new DocTypes need no patch, since every migrate fills
  in the settings' defaults.
- **Which DocTypes and fields are kept from the AI is the admin's call, in Crema Settings, never a
  list in code.** Read them with `read_only_doctypes()`, `planner_only_doctypes()`,
  `hidden_doctypes()` and `hidden_fields()`
  (`mcp/settings.py`); a new tool that reads or writes records goes through `get_meta_for_mcp()`,
  `get_readable_fieldnames()` or `mcp/changes.py`, which apply them. Rules that follow from what a
  DocType or field is, such as Crema Settings never being written by the AI, child tables being read
  through their parent, or Password fields never being set, stay in code. Don't start a list with
  more than a few DocTypes: the user's own permissions decide the rest.
- **Never switch behaviour on `developer_mode`.** Staging and production don't run in it. When
  something must be switchable per site, add a named site config key (read with
  `frappe.conf.get(...)`), or a field in Crema Settings, and document it.

## Where things live

| Path | What |
| --- | --- |
| `crema/mcp/server.py` | The MCP protocol: JSON-RPC over HTTP POST, tools, prompts, resources |
| `crema/mcp/schema.py` | Tool descriptions and input schemas from docstrings and type hints |
| `crema/mcp/__init__.py` | The MCP endpoint |
| `crema/mcp/tool.py` | The `MCPTool` base class, `@register`, kinds and their annotations |
| `crema/mcp/registry.py` | Which tools and skills a site serves and to whom, the per-site cache |
| `crema/mcp/skills.py` | Skills: standard skill files, their sync to Crema Skill, loading them |
| `crema/mcp/instructions.py` | The server instructions, from the skills |
| `crema/mcp/access.py` | Roles, `as_server_tool`, transactions |
| `crema/mcp/log.py` | The Crema Action Log: one row per tool call |
| `crema/mcp/confirm.py`, `preview.py` | Confirmation tokens for the tools that change data, and their previews |
| `crema/mcp/changes.py` | Which DocTypes and fields the record tools may write, checking their values, and their previews |
| `crema/mcp/timeline.py` | The note on a record's timeline of each change the AI made to it |
| `crema/mcp/undo.py`, `mcp/tools/undo.py` | Undoing changes: what a tool records, finding the change, and `undo_change` |
| `crema/mcp/imports.py` | Importing many records of one DocType at once (`import_documents`, a planner's tool): matching rows to records, checking every row, saving them together, and undoing it |
| `crema/mcp/plans.py`, `mcp/tools/plans.py` | Plans: two or more changes the user approves at once, `start_plan`, `run_plan`, and the card's `get_plan_progress` |
| `crema/mcp/card.py`, `ui/approval_card.html` | The approval card, the MCP Apps view in which the user confirms or declines a change |
| `crema/mcp/plan_view.py`, `ui/setup_plan.html` | The plan view, in which a consultant reviews a setup plan and applies, skips and reverts it |
| `crema/mcp/endpoint.py`, `auth.py`, `oauth.py` | The `/mcp` route, API key headers, OAuth client registration |
| `crema/mcp/query.py` | Validation of untrusted fields, filters and ordering |
| `crema/mcp/reports.py`, `defaults.py` | Report runs, live and in the background; the user's defaults |
| `crema/mcp/tools/` | The tools, one module per topic: `user`, `documents`, `context`, `analytics`, `reports`, `collaboration` (comments, assignments, tags, notifications), `workflows` (records waiting for the user's workflow action, and a record's workflow actions), `undo`, `plans`, `setup` (the planner's), and `confirmation` (the approval card's Decline) |
| `crema/mcp_skills/` | This app's standard skills |
| `crema/crema/` | The Crema Settings, Crema Skill, Crema Tool, Crema Action Log, Crema Setup Plan and Crema Setup Step DocTypes, and their child tables |
| `crema/mcp/setup_plans.py` | The planner's setup plans: sections, steps, the tools a change may call, and the earlier records a step uses |
| `crema/mcp/setup_runs.py` | Applying a setup plan: prerequisites, which section is next, running a section's changes as runs of `plans.py`, skipping sections and reverting steps |
| `crema/mcp/setup_proposals.py` | Saving a setup plan: what a call gives merged with the plan, checked as a whole against the site, and each change's site_state |
| `crema/api/console/`, `crema/www/crema.py` | The admin console's endpoints, its permissions and boot, and its page at `/crema` |
| `frontend/` | The admin console's Vue app |
| `crema/tests/` | Tests |
