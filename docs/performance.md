# Performance Notes

## List request costs in 1.2

ClickUp returns up to 100 candidates per page. The CLI uses
`TaskService.list_matches` and stops at a short page or after finding more
than the requested number of matches. With no local exclusions, `-n 250`
usually costs three task requests. The default 100 can require a second
request to distinguish exactly 100 from a truncated result. Fetching all
400 matches with `-n 1000` costs five requests including the empty final page.
A cutoff warning goes to stderr even with JSON.

Local tag exclusions, stacked tags, list names, teams, hidden subtasks and
custom fields can require every page. Numeric `--sort` always scans to the
end before slicing. Server filters such as status and tag reduce candidates.
Type lookup costs one extra request on a cache miss. Text lists can also
fetch missing parent names in batches. Neither output mode automatically
fetches task details or comments.

### Costs at the mocked HTTP boundary

| Command | Before | With 1.2 request controls |
| --- | ---: | ---: |
| Text list, 50 tasks, one page, no missing parents | 101 | 1 |
| JSON list, same tasks | 1 | 1 |
| Move with note, same list and identity | 6 | 4 after first use |
| Add a note, same identity | 2 | 1 after first use |

A move still reads the current task, changes it and verifies the result before
posting the note. Use `cupt prefetch -n 5` to opt into a list plus two calls
per selected task for details and comments, plus any missing parents.
Use `cupt --stats list` to measure
your own query and `cupt usage` to find frequent commands.

### Metadata and pacing

Each profile stores metadata in a private `metadata.sqlite3` file keyed by
credential fingerprint and resource. The identity used for attribution lasts
24 hours. Workspace members, teams and list or space statuses last one hour.
Type definitions last six hours. Missing member, status and type names trigger
a refresh. `status` and `profiles` always check the user live. Use
`cupt config --clear-cache` after a rename or permission change to discard
cached metadata and offline data. Usage history and cooldowns survive.

CLI processes under one OS account share per-token reservations in
`~/.cache/cupt/limits.sqlite3` using a token fingerprint. The initial budget
is 100 requests per minute. Server limit, remaining and reset headers refine
it. cupt spaces the final 10% across the remaining window. HTTP 429 applies
the longer of Retry-After and the reset delay, falling back to a minute.
Each reservation waits up to 65 seconds before failing with an API error.
A rejected request may be retried once. cupt never automatically repeats a
POST after a timeout or server error. Library clients use response hints
in memory without creating CLI state.

## Earlier benchmarks

The historical measurements below predate these changes. The bounded
`TaskService.list_tasks` entry point retains its library defaults.

## `TaskService.list_tasks`

The primary hot path is paginated task listing. The current implementation keeps
server-side filters for due dates, assignees, and tags, then applies client-side
AND tag narrowing and team filtering where the ClickUp API does not expose an
equivalent server-side filter.

Before adding new caches, profile a real workspace with:

```bash
python -m cProfile -o /tmp/cupt-list.prof -m cupt.main list --all --team <team>
python - <<'PY'
import pstats
pstats.Stats('/tmp/cupt-list.prof').strip_dirs().sort_stats('cumtime').print_stats(30)
PY
```

## Local v1.0 verification

Measured on 2026-06-11 against a real authenticated ClickUp workspace using the
v1.0 checkout at `976b26c`. Workspace, team, tag, task names, task IDs, and user
details are intentionally redacted.

Because this machine also had an older `cupt` on PATH, commands were run with
`PATH=venv/bin:$PATH` so the editable v1.0 checkout was measured. Task output
went to `/tmp`; only aggregate counts, page-walk footers, and timing summaries
were retained.

| Scenario | Returned | Pages | Cap hit | Wall time (`real`, 3 runs) |
| --- | ---: | ---: | :---: | --- |
| `cupt list --mine --json` | 100 | n/a | n/a | 3.23s, 2.02s, 2.58s |
| `cupt list --all --json` | 100 | n/a | n/a | 4.10s, 2.09s, 3.09s |
| `cupt list --all --team [TEAM]` | 41 | 10 | yes | 37.30s, 35.46s, 30.80s |
| `cupt list --all --team [TEAM] --tag [TAG]` | 11 | <=1 | no | 2.51s, 3.23s, 3.09s |
| `cupt work --all --team [TEAM] --json` | 41 | 10 | yes | 28.94s, 22.42s, 21.65s |
| `cupt summary --json` | 7 summary items | n/a | n/a | 0.81s, 1.04s, 0.89s |

`cProfile` on `cupt list --all --team [TEAM]` reported 28.033s total runtime.
The hot path was network-bound:

- `TaskService.list_tasks`: 25.759s cumulative.
- `ClickUpClient.get_workspace_tasks`: 10 calls, 25.757s cumulative.
- `requests`/SSL socket reads dominated the remaining cumulative time.

The team-filter cost is therefore the expected ClickUp pagination cost: the CLI
must fetch candidate task pages before applying the client-side team filter.
Selective tags materially reduce that cost because `tags[]` narrows the
candidate set server-side before team filtering runs.

## v1.0 lazy-loading choice

`cupt show` no longer fetches comments unless the caller asks for notes or JSON.
That keeps the common human detail view cheaper while preserving the complete
machine-readable `show --json` shape.

## Deferred

A persisted team-to-task cache remains deferred to a dedicated performance
design. The verification above shows the page walk can be painful for
workspace-wide team queues, but this patch records the evidence and corrects the
documentation rather than adding a speculative cache contract.
