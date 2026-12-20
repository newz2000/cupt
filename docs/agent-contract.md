# cupt v1.2 Agent Contract

This document is the stable scripting contract for agents and other automation.
It covers stdout/stderr discipline, exit codes, non-interactive behavior, and the
JSON shapes for read commands.

## Output discipline

- stdout is data.
- stderr is diagnostics, warnings, progress, and success decoration.
- Commands that support `--json` print only JSON to stdout on success.

## Exit codes

| Code | Meaning |
| ---: | ------- |
| 0 | Success. |
| 1 | Generic failure. |
| 2 | Authentication or missing workspace/configuration failure. |
| 3 | Requested object or short ID was not found. |
| 4 | Invalid user input or validation failure. |
| 5 | ClickUp API or network failure. |

Every code in this table is asserted by `tests/test_exit_codes.py`. Two notes:

- Click emits its own exit code 2 for usage errors (unknown flag, missing
  argument). It overlaps code 2 here; both mean "cannot proceed as asked", and
  the stderr message distinguishes them.
- A failure never writes to stdout, so `cupt list --json | jq` on a dead token
  yields nothing *and* a non-zero status rather than silently empty success.
- Closing the read end of the pipe early (`| head`) is not a failure. cupt uses
  the default SIGPIPE disposition, so it dies quietly like any other filter
  instead of reporting an API error.

## Non-interactive mode

Set `CUPT_INTERACTIVE=0` or pass `--no-interactive` to disable stateful UX:
short-ID resolution, active-task fallback, and prompts. Commands that require a
prompt fail cleanly instead of blocking.

`active`, `tags`, and `time status` have no `--json`: they report interactive
session state rather than ClickUp data. `cupt active` exits 0 and prints nothing
in a non-interactive session, so it is safe as a probe.

## Account selection and remote writes

Selection order is `CUPT_HOME`, global `--profile NAME`, `CUPT_PROFILE`, then
`~/.cupt` (reserved name `default`). A named directory is
`~/.cupt/profiles/NAME` with a `config.yaml`. Unknown names exit 2.
Use `CUPT_HOME` to select a specific path.

`cupt profiles add NAME [--no-browser]` is interactive. It uses the same
personal token or OAuth prompts as `auth` and always creates the named
directory under `~/.cupt/profiles/`, regardless of the selected account.
The new profile appears only after sign-in succeeds. Creation leaves the
current selection unchanged. Names start with an ASCII letter or digit and
may contain letters, digits, dots, hyphens and underscores. The reserved
name `default`, invalid names, existing directories and non-interactive use
exit 4 before authentication. The inventory flag `profiles --json` cannot
be combined with `add`.

When two or more profiles exist, unattended writes require a selection.
An ambiguous invocation exits 4 before HTTP and lists locally cached users
when available. Set `CUPT_PROFILE=<name>` to fix the script. An explicit
`CUPT_HOME` already qualifies. Reads, dry runs, local settings, interactive
sessions and single-profile installations keep their previous defaults.

Task changes, comments, uploads, tags, fields, dependencies and time entries
print one line such as `cupt: acted as Bot (42) [profile: bot]` to stderr on
the first successful write. This includes a write followed by a verification
or comment error. Global `--quiet` or `CUPT_QUIET=1` suppresses the line.
Do not switch identities automatically after a permission failure.

## JSON schemas

Schemas below are intentionally permissive for ClickUp-owned task fields: cupt
preserves ClickUp objects unless noted.

### `cupt usage --json`

```json
{"profile":"bot","today":8,"last_hour":6,"last_minute":1,"by_command":{"move":6,"tag add":2}}
```

This command works offline, including before authentication. Counts are
attempts by the local CLI for the selected profile. `today` and `by_command`
start at local midnight. The other totals count rolling intervals of 3600
and 60 seconds. A custom `CUPT_HOME` may appear as a path. Empty history
returns zero counts and an empty object. The profile's `usage.sqlite3`
stores seconds, command names and counts. New writes prune records at
48 hours. A local storage failure can leave totals incomplete.

Global `--stats` prints the invocation total to stderr even with `--json`
or `--quiet`. For `profiles`, the invocation total spans accounts and each
profile records its own calls. Retries and uploads count. OAuth exchanges,
signed downloads, library calls and other clients including MCP are excluded.
These figures cannot establish the provider's remaining quota.

Text lists save a snapshot. JSON lists leave it unchanged. For full offline
data, use `prefetch -n N` or `show TASK --notes`. A prefetch limit below one
exits 2 before any request. See [request costs](performance.md)
for metadata lifetimes and HTTP 429 handling.

### `cupt list --json`

```json
[{"id": "task_id", "name": "Task name", "status": {"status": "open", "type": "open"}}]
```

Filters, all repeatable unless noted:

| Option | Semantics |
| ------ | --------- |
| `--tag NAME` | AND across names. |
| `--no-tag NAME` | Excluded if the task bears any. |
| `--team NAME\|ID` | OR across teams (user-groups). |
| `--status NAME` | OR. Pushed to ClickUp's server-side `statuses[]`. |
| `--list NAME` | OR, matched on the task's own `list.name`. |
| `--field NAME=VALUE` | AND across distinct names. Compared case-insensitively against the field's human-readable value. |
| `--type NAME` | OR. Pushed to ClickUp's server-side `custom_items[]`. Names come from `cupt types`; an unknown one exits 4 rather than matching nothing. |
| `--sort NAME` | Not repeatable. Ascending by a numeric custom field; missing or non-numeric values sort last. Applied before `--limit`, so `--sort size -n 5` is the five smallest. |

`--offline --type` uses cached type definitions when available. Missing
or expired definitions require a network lookup. If it fails, cupt exits 4.

`--field` splits on the first `=` only, so a value may contain `=`. A `--field`
argument with no `=` is a usage error and exits 4 rather than silently matching
nothing.

The online list collects up to `-n N` matches (positive integer, default 100).
It applies local filters on each page and checks for overflow. A cutoff
prints a warning to stderr and leaves exit 0 and the JSON array intact.
`--include-closed` also requests closed tasks from ClickUp. Numeric sorts
scan the full query. Offline results are limited to the last cached snapshot. A known truncated
snapshot triggers an offline warning. A repeated full page with no new
IDs fails with exit 5 to avoid looping or counting duplicates.

Raw task JSON across list, show, context and other commands preserves
`custom_fields[].value`. Dropdowns add `"value_name":"Web"` next to the
raw index or ID. Labels and multi-selects add an array of resolved names.
Missing or wholly unresolved options yield `null`. The normalized
`field list` uses its existing resolved `value`. Use option names with
`--field`. Raw option numbers and IDs are not lookup keys.

### `cupt show TASK --brief`

`--brief` implies JSON and takes precedence over `--json`. Example output

```json
{
  "id": "t1", "name": "Check links", "status": "open",
  "list": {"id": "l1", "name": "Work"}, "parent": {"id": "p1", "name": "Launch"},
  "assignees": [{"id": 7, "name": "Bot"}], "tags": ["ready"],
  "priority": "normal", "due": "1750000000000", "url": "https://app.clickup.com/t/t1",
  "description": "**Check links**", "custom_fields": {"Area": "Web", "Size": 0},
  "dependencies": [{"task_id": "t1", "depends_on": "t2"}]
}
```

`parent`, `priority` and `due` can be null. Due dates retain ClickUp's epoch
milliseconds. Online descriptions request Markdown. Offline output uses the
cached description. Empty fields are omitted and zero and false retained.
`--notes` adds `comments` with entries such as
`{"author":"Bot","date":"1750000000000","text":"Ready"}`. Without it, brief
reads skip the comment request. Descriptions are never truncated.

### `cupt context TASK --brief`

Returns `{"task":{…},"parent":null,"siblings":[],"subtasks":[]}`. The task
uses the brief shape above, including optional comments. The parent (when
available) and each relative carry only `id`, `name` and `status`. Siblings
exclude the selected task. Use `--show-completed` to include closed relatives.

### `cupt profiles --json`

Returns an array. Each working profile includes the fields of `status --json`
plus `name`, `default` (boolean) and `error` (null). Failed profiles return
`name`, `default`, `config_home` and an error string. Inspect each row even
when the command succeeds.

### `cupt move TASK STATUS --json`

```json
{"task_id":"t1","status":"Review","dry_run":false,"note_added":true}
```

The status must match exactly, ignoring case, in the task's own available
statuses. Unknown or ambiguous choices exit 4 and list valid names.
`--dry-run` validates without writing. Interactive use may omit TASK.
A real move verifies the saved status before posting `--note TEXT`.
If the comment fails after the move, inspect the task and retry only the note.

### `cupt edit TASK --json`

Returns the freshly read task. Supply at least one of `--name`, `--description`,
`--description-file PATH` (use `-` for stdin), repeatable `--assign` or
`--unassign`, `--due` (same forms as add), `--no-due` or `--priority`
(urgent, high, normal, low or none). Both add and edit send Markdown.
Assignees accept numeric ID, email, unique name or `me`. Conflicts, ambiguous
users and empty edits exit 4. A move or edit read-back mismatch exits 5.
Markdown verification accepts ClickUp’s standard bullet formatting.
The write may have succeeded in part. Inspect the task before retrying.

### `cupt show --json`

```json
{"task": {}, "parent": null, "comments": [], "type_name": null}
```

`type_name` is the resolved name of the task's type. It is `null` for an
ordinary task, and also `null` when the lookup fails — resolving it costs an
API call, so a task with no non-default type never pays for one and a failed
lookup degrades rather than failing the command. The raw `custom_item_id`
stays on the task object either way. `cupt show --offline` omits `type_name`
entirely and uses only the stored task snapshot.

### `cupt context --json`

```json
{"task": {}, "notes": [], "parent_task": null, "siblings": [], "is_subtask": false}
```

`siblings` excludes completed tasks unless `--show-completed` is passed.

### `cupt notes --json`

```json
{"task_id": "task_id", "notes": []}
```

An empty `notes` array is a successful result, not a warning.

### `cupt statuses --json`

```json
{"list_id": "list_id", "list_name": "List name", "target": "Done", "statuses": []}
```

### `cupt status --json`

Identity, for a caller that checks once at startup. The `id` is the identifier,
not the name: a workspace can hold several accounts for one human or bot, and
display names are neither unique nor stable. `config_home` is the profile
actually loaded (see `CUPT_HOME`), so a caller can confirm which identity it is
about to act as before it writes anything.

```json
{
  "user": {"id": 0, "username": "name", "email": "name@example.com"},
  "workspace": {"id": "workspace_id", "name": "Workspace name"},
  "config_home": "/home/you/.cupt",
  "version": "1.2.0"
}
```

Being signed out is a failure, not an empty success: `status` exits 2 and writes
nothing to stdout. (Before v1.1 it warned and exited 0.)

### `cupt field list --json`

```json
[{"id": "field_id", "name": "Size", "type": "number", "value": 3}]
```

`value` is always the human-readable form — a dropdown reports its option
*name*, a label/multi-select a list of option names, an unset field `null`.
Field and option uuids never appear in a value. A stored value matching no
current option (its option was deleted or renamed after the value was written)
also reads as `null` rather than exposing the id ClickUp still holds; the same
`null` is what `--field` sees, so such a task declines to match instead of
matching on an id nobody typed. Fields are addressed by name
everywhere in the CLI; an unknown field name or an unknown dropdown option
exits 4 and lists the valid choices rather than writing nothing and reporting
success.

### `cupt dep list --json`

```json
{
  "task_id": "task_id",
  "waiting_on": [{"id": "task_id", "name": "Other task", "status": "to do", "complete": false}],
  "blocking": [],
  "blocked": true
}
```

`blocked` is true when any `waiting_on` entry is not `complete`, which is the
field an automated caller branches on to skip a task whose blocker is unfinished.
Direction is derived structurally from each dependency record's `task_id` /
`depends_on` pair, never from its `type` field, whose encoding ClickUp does not
document.

### `cupt types --json`

The task types available to `cupt list --type`. ClickUp calls these "custom
items" in its API and "task types" in its UI.

```json
[{"id": 0, "name": "Task", "description": "Default ClickUp task"}]
```

The default type (`id` 0, the `custom_item_id` most tasks carry) leads the
list. ClickUp's own endpoint omits it, so cupt supplies it — without it the
most common type in a workspace could be neither named nor filtered.

### `cupt teams --json`

```json
[{"id": "team_id", "name": "Team name", "members": []}]
```

### `cupt summary --json`

```json
{
  "scope": "mine",
  "date": "YYYY-MM-DD",
  "time_tracked_ms": 0,
  "running_timer": null,
  "due_today": [],
  "overdue": [],
  "completed_today": [],
  "time_entries": []
}
```

### `cupt add --json`

The created task with the additive option names described above. `id` and `name` are
always present; everything else is whatever ClickUp returns for a new task.

```json
{"id": "task_id", "name": "Task name"}
```

### `cupt work --json`

`cupt work` is interactive by default. With `--json`, it prints the candidate
queue and exits without prompting:

```json
{"tasks": [], "count": 0}
```
