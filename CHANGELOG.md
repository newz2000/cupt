# Changelog

All notable changes to `cupt` are recorded here. Versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Entry style: each release lists user-visible changes grouped under
**Added** (new features), **Changed** (behavior changes), **Fixed**
(bug fixes), and **Removed** (deletions). Internal refactors with no
user impact are not listed.

## [Unreleased]

## [1.2.0] — 2026-12-20

### Upgrade note for scripts

With multiple profiles configured, non-interactive ClickUp writes now exit
4 before making any request unless you select an account. Set
`CUPT_PROFILE=default` or another profile name in each script, or use
`cupt --profile NAME COMMAND`. An explicit `CUPT_HOME` still takes precedence.

### Added

- `cupt profiles` lists accounts and sign-in errors. `cupt profiles add NAME`
  sets up a personal token or OAuth in `~/.cupt/profiles/NAME/`. The default
  account stays in `~/.cupt/`.
- `cupt move` and `cupt edit` verify changes after writing. Both `add` and
  `edit` accept Markdown via `-d` or `--description-file`, including stdin.
- `show --brief` and `context --brief` provide compact task data. Raw option
  fields now include a resolved `value_name`.
- `cupt usage [--json]` reports local REST attempts per profile, including
  retries. Global `--stats` reports each command's request count on stderr.

### Changed

- Successful writes identify the acting account on stderr. Use `--quiet`
  or `CUPT_QUIET=1` to suppress the notice.
- Text lists save the displayed rows without fetching details and comments
  for every task. Use `cupt prefetch -n 5` to prepare five tasks for offline use.
- cupt reuses short-lived identity, team, member, status and type lookups
  within each profile and token. `status` and `profiles` still verify users live.
- Local processes sharing a token coordinate request pacing and respect
  rate-limit cooldowns, including uploads.

### Fixed

- `list -n` counts matches after filtering, defaults to 100 and warns on
  stderr about overflow. Closed tasks are requested when selected. Partial
  lists preserve existing short IDs.
- Zero and negative limits fail before a bulk prefetch can start.
- cupt avoids repeating POSTs after timeouts or server errors and prevents
  malformed authentication headers from exposing tokens in errors.

## [1.1.0] — 2026-09-15

### Added
- `cupt field list|set|clear` — read and write ClickUp custom fields by name.
  Fields and dropdown options are addressed by their human names; no caller ever
  handles a field uuid. Setting an unknown dropdown option fails with the valid
  options listed instead of writing nothing and reporting success.
- `cupt list` gained `--field NAME=VALUE` (repeatable, AND semantics),
  `--sort NAME` (ascending by a numeric custom field, applied before `--limit`),
  `--status NAME` and `--list NAME` (both repeatable, OR semantics). Together
  these cover the work-selection queries that were being approximated with tags.
- `cupt dep list|add|rm` — read and edit task dependencies. `dep list --json`
  reports `blocked`, so an automated caller can skip a task whose blocker is not
  yet done.
- `cupt status --json` — machine-readable identity: the user **id** as well as
  the display name, the workspace, the `config_home` actually in use, and the
  cupt version. Names are not reliable identifiers, and a caller needs to
  confirm which `CUPT_HOME` profile it loaded before acting.
- `TaskService.list_tasks` gained `statuses=` (pushed to ClickUp's server-side
  `statuses[]` filter) and `deep_scan=`, the general form of the existing
  `teams_filter` flag: it suppresses the 100-task pagination early-exit so a
  client-side filter cannot be silently starved. Both are keyword arguments with
  defaults, so existing callers are unaffected.
- `cupt types` lists the workspace's task types, and `cupt list --type NAME`
  filters on them (repeatable, OR semantics, case-insensitive). `cupt show`
  reports a task's type, staying quiet for ordinary tasks so the line only
  appears when it says something. Types are addressed by name throughout; the
  `custom_item_id` integers stay an implementation detail. `--type` is pushed
  to ClickUp's server-side `custom_items[]` filter, so unlike `--field` and
  `--list` it needs no deeper pagination walk. An unknown type name exits 4
  listing the valid ones rather than returning an empty result that reads as
  "nothing matched".
- `FieldService`, `DependencyService` and `TypeService` are exported from `cupt`.
  `cupt.services.field_service.display_value` is the single implementation of a
  custom field's human-readable value, shared by `cupt field list` and the
  `--field` / `--sort` filters so display and filtering cannot disagree. A value
  matching no current option reads as unset rather than exposing the id ClickUp
  still stores.

### Changed
- API errors now carry ClickUp's own error code verbatim (e.g. `[FIELD_220]`)
  alongside its prose. The codes are specific and are what a script should
  branch on.
- A 401 or 403 now names the authenticated identity that was refused. Permission
  failures are identity-specific and a caller may be running as a service
  account, so a bare "403" sends them auditing the wrong profile. cupt states who
  was refused and never guesses which other account would have succeeded.
- `cupt status` exits 2 when not authenticated, instead of warning and exiting 0.
  Signed out is a failure, not an empty result: a script that read it as "no
  data" would carry on acting as nobody at all. This matches the change already
  made to `cupt teams` in 1.0.0.

## [1.0.0] — 2026-08-24

### Added
- `cupt work` sequential focus mode for walking a filtered queue with work, skip, done, and quit actions.
- `cupt summary --json` for agent-readable daily summary data.
- v1.0 agent contract and deprecation policy docs.
- GitHub Actions CI for Ruff, tests with coverage, non-interactive contract checks, translation catalog checks, and package builds.
- gettext/Babel-compatible i18n scaffold with `--lang`, `CUPT_LANG`, a source catalog, and a Spanish proof-of-concept catalog.
- Added `CUPT_HOME`, which relocates the config, cache, and state directory
  (default `~/.cupt`) so one install can hold several ClickUp accounts, each
  with its own token, default workspace, caches, and active task.
- `cupt auth` can now complete OAuth on a machine the browser can't reach. Press
  `x` during the wait, or pass `--no-browser`, to paste the redirect URL by
  hand; on a remote host a timeout offers the same. The pasted URL's `state` is
  validated exactly as a real callback's would be, so remote sign-in keeps the
  CSRF protection rather than trading it away.
- Added `scripts/check_coverage.py`, which enforces the per-module coverage
  floors in PLAN.md's v1.0 readiness criteria. The existing `--cov-fail-under`
  gate only checks the project total, so a critical module could fall below 80%
  without CI noticing — `auth.py` had drifted to 73%.
- Added `--json` to `cupt context` and `cupt notes`, the two read commands an
  agent would plausibly script. `active`, `tags`, and `time status` remain
  human-only by design, and the README no longer claims every read command has
  it.
- Added sanitized ClickUp payload fixture tests and an opt-in live ClickUp E2E
  test for comment rendering, status resolution, and read command contracts.

### Changed
- Development tooling now exposes a `dev` extra for CI/test dependencies.
- **Security:** `cupt auth`'s OAuth flow now sends an unguessable `state` value
  and rejects any callback that doesn't carry it. The local callback server
  previously accepted any request to `localhost:4321` bearing a `code`, so a
  page visited during the 120-second sign-in window could bind the install to
  an attacker's ClickUp account. A rejected callback aborts the flow
  immediately instead of waiting out the timeout.
- **Security:** the OAuth callback's failure page now escapes the `error` query
  parameter instead of interpolating it into HTML, closing a reflected-XSS hole
  on the `localhost:4321` origin during the sign-in window.
- The bundled agent skill now documents the exit codes and how to branch on
  them, notes which commands actually have `--json`, and covers using
  `CUPT_HOME` to act as a separate ClickUp identity. `docs/agent-contract.md`
  does not ship with the skill, so agents installing it had no exit-code
  guidance at all.
- Documented local real-workspace performance verification and corrected
  `--all --team` timing guidance.
- Expanded the Spanish beta localization proof of concept with translated CLI
  command help, common human-facing messages, and catalog drift checks.

### Fixed
- `ConfigManager` no longer caches file contents for the lifetime of the
  instance. Two managers open on one config would each save a snapshot taken
  before the other's write, silently erasing it; the cache is now invalidated
  when the file changes on disk, and `set()` re-reads first since it rewrites
  the whole file.
- Fixed the test suite writing to the developer's real `~/.cupt`. Any test that
  exercised a CLI command persisted an active task and short IDs to the home
  directory of whoever ran `pytest`; tests now run against a per-test
  `CUPT_HOME`.
- Fixed `cupt work` logging time against the wrong task. Choosing `[w]ork` on a
  second task moved the active pointer but left the timer running on the first,
  because the running-timer check is workspace-scoped rather than per-task. The
  timer now follows the active task, and `[d]one` no longer stops a timer that
  belongs to a different task.
- Fixed `cupt auth` reporting a successful OAuth sign-in without storing the
  token. `OAuthManager` built its own `ConfigManager`, and since each instance
  caches file contents for its lifetime, the workspace/user ids written
  afterwards by the command's separate instance overwrote the freshly saved
  credentials from a pre-token snapshot. The OAuth path has not persisted a
  token since the cache was introduced in 0.3.0.
- Corrected the OAuth app setup steps printed by `cupt auth`: ClickUp moved app
  creation behind a "ClickUp API Settings" tab, and the button is "Create an
  App", so the old steps dead-ended at the settings page.
- Fixed `cupt <read command> --json | head` reporting `Failed to list tasks:
  [Errno 32] Broken pipe`. Python ignores SIGPIPE and raises `BrokenPipeError`
  instead, which the command handlers treated as an API failure; cupt now uses
  the default SIGPIPE disposition and exits quietly like any other filter.
- **Agent contract:** commands now exit with the codes `docs/agent-contract.md`
  documents. Only code 2 was ever raised; 3, 4, and 5 appeared nowhere in the
  code, so a dead token, a missing task, and an empty result set were all
  indistinguishable exit 0. `cupt work` and `cupt prefetch` additionally leaked
  a raw Python traceback on API failure.
- `cupt teams` warned and exited 0 when unauthenticated, where every sibling
  command errors and exits 2. It now uses the shared authentication guard.
- `ClickUpClient.get_running_timer` swallowed every exception and returned
  `None`, so `cupt time status` reported "no timer running" on an expired
  token. Only a 404 now means "nothing running".
- Fixed `cupt time add <id> <duration> -m "<note>"` erroring after the entry was
  already created. The note confirmation passed `message=` to `format_message`,
  whose own first parameter is `message`, raising `TypeError`. The command
  exited 0 despite printing an error, so the failure went unnoticed.
- Fixed `cupt context`, `cupt notes`, and `cupt show --notes` rendering blank
  comments for ClickUp API payloads that carry note bodies in `comment_text`
  or rich `comment` segments.

### Removed
- Removed `cupt done --auto-note` and the local Apple Intelligence helper so v1.0 does not freeze an unsupported AI-note contract.

## [0.8.0] — 2026-06-09

### Added
- **Short IDs in interactive sessions.** `cupt list` now prints a `#`
  column with Taskwarrior-style stable integers (1, 2, 3…) for each
  "my pending" task. Any command that takes a task ID accepts the
  short form: `cupt show 3`, `cupt note 3 "..."`, `cupt done 3`.
  Numbers are reconciled on each unfiltered list (filtered lists
  like `--today` are additive only) and freed when a task is closed.
- **Active task pointer.** `cupt start <id>` marks a task as active
  for the session; `cupt note`, `cupt done`, `cupt show`, `cupt
  context`, `cupt notes`, and `cupt time start` / `time add` fall
  back to it when no ID is given. `cupt done` clears it on success;
  `cupt stop` clears it without closing the task. `cupt active`
  shows the current pointer.
- **`--interactive` / `--no-interactive` global flag** and
  `CUPT_INTERACTIVE=1|0` env var to force the mode (default: enabled
  when stdout is a TTY).

### Changed
- Both stateful features are hidden in non-interactive use (piped
  output, `CI=true`, `--no-interactive`). Scripts always get the
  classic stateless behavior — short IDs and the active pointer are
  never consulted, and pure-integer args pass through to the API
  rather than silently resolving to a short ID.
- `cupt note` now accepts a single positional argument (the note
  text) when an active task is set. The two-arg form
  (`cupt note <id> <text>`) still works.

### Added (capture)
- **`cupt add "task name"`** — low-friction quick capture during
  work. Defaults in interactive sessions: list inferred from the
  active task (falls back to `user.default_list_id`), assignee is
  you, no relationship to anything else.
- `--blocks <id|short-id|this>` and `--parent <id|short-id|this>`
  flags. The `this` sentinel resolves to the active task; an
  explicit ID (or short ID like `3`) links to that task. `--blocks`
  uses ClickUp's dependency API; the create still succeeds even if
  the dependency call fails (e.g. workspace doesn't have
  dependencies enabled) — a warning is printed.
- `--description`, `--due`, `--tag` (repeatable), `--json`. Due-date
  accepts `today`, `tomorrow`, `+Nd` / `+Nw` / `+Nh`, `YYYY-MM-DD`,
  `YYYY-MM-DD HH:MM`, or raw epoch ms (so agent callers can pass
  timestamps without formatting).
- `ClickUpClient.create_task(list_id, data)` and
  `ClickUpClient.add_task_dependency(task_id, depends_on)` library
  methods.

## [0.7.1] — 2026-05-30

### Changed
- **`cupt list --team` now walks all available pages** instead of
  stopping at the 100-task early-exit. ClickUp's API has no
  server-side filter for team (user-group) assignments, so the
  previous behavior silently truncated matches that lived on later
  pages. Benchmarks against a real workspace showed `--all --team`
  was undercounting by up to 22× for some teams. The `--mine --team`
  path is also affected, but typically finds nothing new because
  the assignee filter already narrows server-side.
- The `--all` page cap is bumped from 5 to 10 when a team filter is
  active, giving the worst case more headroom. Worst-case latency
  is now ~15–20s on a large workspace; pair `--team` with a `--tag`
  to keep things snappy.

### Added
- `cupt list --team` prints a quiet stderr footer showing pages
  walked and wall time (e.g. `(team filter: searched 5 pages in
  8.5s)`). When the page cap is hit, the footer adds a hint
  suggesting `--tag` for full coverage.
- `TaskService.list_tasks(..., teams_filter=True)` library parameter
  exposes the same behavior to library callers.
- `TaskService.last_pages_walked` instrumentation attribute for
  callers that want to report search cost.

### Docs
- README tutorial now calls out the `--team` + `--tag` pattern as
  the fast path for large workspaces, and explains the footer.
- New `skill/cupt-clickup/` agent skill — portable SKILL.md + examples
  for AI agents (Claude Code, OpenCode, Codex, etc.) that need to use
  cupt as a token-efficient alternative to the ClickUp MCP server or
  raw REST API. Includes a self-check that prompts the user to install
  or authenticate cupt rather than failing silently. README documents
  per-agent install paths.

## [0.7.0] — 2026-05-30

### Added
- `cupt list --team <name|id>` filter — scope the list to tasks
  assigned to a ClickUp **team** (user-group; e.g. `MattTech`,
  `AI Agent`). Repeatable; OR semantics. Stacks with `--tag`,
  `--no-tag`, `--mine`/`--all`, and the date filters.
- `cupt teams` command — discovery for the IDs and names of teams
  in the current workspace.
- `cupt statuses <task-id>` (or `--list <list-id>`) — print all
  statuses available for a task's list and mark the one `cupt done`
  would apply. Supports `--json` for agent consumption.
- `cupt done --dry-run` — resolve and print the target status
  without mutating the task. Lets agents confirm "which status name
  exists in this list" before writing.
- `TaskService.resolve_completion_status(task_id)` — pure helper
  that returns `{"target", "list_id", "list_name", "all_statuses"}`
  with no side effects. Canonical entry point for any caller (CLI
  or library) that needs to know "what does done mean for this
  task's list".
- `ClickUpClient.get_teams(workspace_id)` and
  `TaskService.filter_by_teams(tasks, required=)` library APIs.
- Legacy config fallback: `user.team_id` written by pre-0.7 installs
  is still read transparently as the workspace ID, so existing users
  don't need to re-run `cupt auth` after upgrading.

### Changed (BREAKING — pre-1.0 rename to match ClickUp's current UI)
ClickUp historically called workspaces "teams" and user-groups
"groups"; the current UI uses **Workspace** and **Team** respectively.
`cupt`'s names now match the UI. Underlying REST URLs (`/team`,
`/group`) are unchanged; this is purely a naming alignment.

- **CLI flags**
  - `--team-id` → `--workspace-id` (on `cupt list`, `cupt prefetch`,
    `cupt config`, `cupt teams`)
  - `cupt list --group` → `cupt list --team`
- **CLI commands**
  - `cupt groups` → `cupt teams`
- **Output / messages**
  - `cupt status` prints `Workspace:` (was `Team:`)
  - `cupt config --show` prints `Workspace ID:` (was `Team ID:`)
  - `cupt summary --all` prints `WORKSPACE SUMMARY` (was `TEAM SUMMARY`)
- **Library API**
  - `ClickUpClient.get_teams()` (returned workspaces) →
    `ClickUpClient.get_workspaces()`
  - `ClickUpClient.get_user_groups(team_id)` → `get_teams(workspace_id)`
    (returns user-groups, i.e. ClickUp UI "Teams")
  - `ClickUpClient.get_team_tasks(team_id, ...)` →
    `get_workspace_tasks(workspace_id, ...)`
  - `TaskService.list_tasks(team_id=...)` → `list_tasks(workspace_id=...)`
  - `TaskService.resolve_parent_names(team_id, ...)` →
    `resolve_parent_names(workspace_id, ...)`
  - `TaskService.get_task_context(task_id, team_id, ...)` →
    `get_task_context(task_id, workspace_id, ...)`
  - `TaskService.filter_by_groups(...)` → `filter_by_teams(...)`
  - `TimeService(client, team_id)` → `TimeService(client, workspace_id)`
  - All `team_id`-named parameters across `ClickUpClient`'s timer,
    time-entry, and space methods are now `workspace_id`.
- **Config key**
  - On disk: `user.team_id` → `user.workspace_id`. Existing
    `user.team_id` is read transparently as a fallback (see Added).
    Re-running `cupt config --workspace-id <id>` writes the new key.

## [0.6.2] — 2026-05-16

No functional or library changes. First release published automatically
via GitHub Actions Trusted Publishing (OIDC) — verifies the pipeline
introduced in commit `ceaab8a` works end to end. Future releases now
happen by tagging `v*` on `main`.

## [0.6.1] — 2026-05-16

Library-readiness pass. No CLI behavior changes; the public API surface
is now stable and importable.

### Added
- Top-level package exports: `from cupt import ClickUpClient, TaskService,
  TimeService, NoteService, APIError, AuthError, ConfigError, CuptError`.
- `TaskService.filter_by_tags(tasks, required=, excluded=)` — pure,
  reusable tag filter, promoted from a private CLI helper.
- `TaskService.list_tasks(..., tags=[...])` parameter — pushes tag
  filtering to the ClickUp API as `tags[]` (server-side OR). Replaces
  the silently-truncated client-side-only path: previously the 100-task
  pagination cap could hide matches on `--all` queries with rare tags.
- Regression tests guarding (a) the per-request `Content-Type`
  placement that prevents upload corruption and (b) the top-level
  library imports.

### Changed
- **`ConfigManager` is lazy**: constructing one no longer creates
  `~/.cupt/` or writes a default config file. Directories are
  materialized on the first write. Reads of a missing config return
  empty defaults. Library users get no surprise filesystem side
  effects from `import cupt`.
- **Error/success messages now go to stderr**, so piping
  `cupt list --json` no longer risks decorative output mixing into
  JSON consumers.
- **Emojis are TTY-only** in error/warning output; piped output gets
  plain `ERROR:` / `WARN:` prefixes.
- **`Content-Type: application/json` is now set per-request** inside
  `_make_request` instead of on the shared `requests` session. Removes
  the footgun that made attachment uploads fragile.
- **429 rate limits are retried** with exponential backoff honoring
  the `Retry-After` header (previously treated as a hard error).

### Fixed
- Silent `Exception` swallowing in cache writes now logs a warning.

## [0.6.0] — 2026-05-16

### Added
- `cupt attach list <task_id>` — show index, size, and filename for
  each attachment on a task.
- `cupt attach get <task_id> <selector> [-o path]` — download by
  1-based index or filename substring. Ambiguous matches are rejected
  rather than silently picking one.
- `cupt attach add <task_id> <file> [--name override]` — upload a
  local file as a task attachment.
- `cupt show` now prints an `Attach:` line when the task has
  attachments.
- `ClickUpClient.upload_task_attachment` — upload helper that bypasses
  the shared session to prevent multipart `Content-Type` corruption.
  This is the historically fragile part of the ClickUp API; two
  regression tests guard the implementation.

## [0.5.1] — 2026-05-16

### Added
- `cupt tag add <task_id> <name>` and `cupt tag remove <task_id> <name>`
  for managing tags on a task.

### Fixed
- `setup.py` now reads `__version__` from `cupt/__init__.py` instead
  of duplicating it. Installed-package version can no longer drift
  from source — a real bug observed during the 0.5.0 install.

## [0.5.0] — 2026-05-16

### Added
- `cupt list --tag NAME` and `--no-tag NAME` (both repeatable) —
  client-side tag filtering. `--tag` requires all named tags (AND);
  `--no-tag` excludes any task with any named tag.
- `cupt list --json` and `cupt show --json` — pipeable raw-JSON
  output for scripting. JSON mode suppresses headers, warnings, and
  background detail-caching so stdout stays clean for downstream
  consumers like `jq`.
- `cupt show` displays a `Tags:` line when tags are present.

### Note
The server-side push of `--tag` to the ClickUp API came in 0.6.1.
In 0.5.0 the filter ran purely client-side on the 100-task list view.

## [0.4.1] — 2026-04-27

### Added
- `cupt show` includes an `Assignee:` line combining individual
  usernames and team (group_assignees) names. Renders `Unassigned`
  when neither is set.

## [0.4.0] — 2026-04-27

### Changed
- List and summary output is **terminal-width aware**. The task-name
  column uses the live terminal width via `shutil.get_terminal_size()`
  (respects the `COLUMNS` env var). When stdout is piped or
  redirected, truncation is disabled entirely so downstream programs
  receive complete names.

## [0.3.0] — 2026-04-07

The big async + offline release.

### Added
- **Offline mode.** `cupt prefetch` explicitly populates per-task
  detail cache; `cupt list` transparently seeds it after display
  (≤2s budget, 8 worker threads); `cupt show --offline` reads from
  cache and falls back to the list cache with a partial-data warning.
- **`cupt summary` command** with concurrent data fetching.
- **Custom exception hierarchy:** `CuptError`, `APIError`,
  `AuthError`, `ConfigError` in `cupt/exceptions.py`.
- **Structured logging** with `--debug` / `CUPT_DEBUG` env var.
- **Verbose list columns:** Assignee (including group_assignees),
  Est, Tracked.
- Per-task JSON cache files under `~/.cupt/task_cache/`.

### Changed
- Many CLI commands now run their independent API calls in parallel
  via `ThreadPoolExecutor` (notably `cupt show`, `cupt context`,
  `cupt done`, and the new offline prefetcher).
- Version string now read from `__init__.py` rather than hardcoded
  in `main.py`.
- `clear-cache` now clears all cache layers (parent names, task list,
  per-task details).

## [0.2.0] — 2026-04-08

### Added
- Improved support for ClickUp **teams / group assignees**.
- **Phase 2 refactor:** extracted `get_client_context()` into
  `cupt/context.py`, eliminating ~6 lines of auth/client boilerplate
  per command. Moved status-finding logic from `tasks.py` into
  `TaskService`.

### Fixed
- Subtask name resolution issues when parents fell outside the
  current filter view.
- Performance improvements via in-memory config caching (load YAML
  once per `ConfigManager` instance instead of on every `get()`).

## [0.1.0] — 2026-01-03

Initial public-ready release. Covers the work from the project's
"Initial import" through "Improved test coverage and prepared for
release".

### Added
- Core CLI commands: `cupt list`, `cupt show`, `cupt done`,
  `cupt note`, `cupt context`, `cupt time start/stop`.
- ClickUp authentication via OAuth or Personal API Token.
- Subtask display (`↳`) with parent name resolution and a persistent
  parent-name cache.
- Verbose listing mode and overdue/today/week filters.
- System-wide install support via `pip install -e .` / `pipx`.
- Initial test suite with `pytest` and HTTP mocking.
