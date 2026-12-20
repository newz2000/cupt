---
name: cupt-clickup
description: Use the cupt CLI to inspect, select, create, edit and move ClickUp tasks, manage dependencies, track time and hand work to a reviewer.
---

# cupt 1.2 quick reference

Run `cupt profiles` once. Choose the bot profile for bot work and set
`CUPT_PROFILE=bot` using its actual name. Check `cupt status --json` for the
expected user ID. An explicit `CUPT_HOME` wins over every other selection.
If refused with 401 or 403, report which account was refused. Never silently
switch profiles. Only write when authorized.

Replace the sample IDs, paths, statuses and field names with real values.

| Example | Purpose |
| --- | --- |
| `cupt usage --json` | Read this profile’s local request totals |
| `cupt profiles --json` | Discover accounts and errors |
| `cupt profiles add bot` | Human setup in a terminal. Enter credentials at the prompt. |
| `cupt status --json` | Confirm the selected identity |
| `cupt list --all --tag ready -n 250 --json` | Find up to 250 matching tasks |
| `cupt show t1 --brief` | Read a compact task |
| `cupt context t1 --brief --notes` | Read relatives and comments |
| `cupt notes t1 --json` | Read comments |
| `cupt note t1 "Tests passed"` | Post a comment |
| `cupt statuses t1 --json` | Discover valid list statuses |
| `cupt move t1 review --note "Ready for review"` | Verify a move and post a note |
| `cupt edit t1 --name Updated` | Change only selected fields |
| `cupt add "New task" --list list1 --json` | Create a task |
| `cupt field list t1 --json` | Inspect resolved custom fields |
| `cupt field set t1 Size 3` | Set a field |
| `cupt field clear t1 Size` | Clear a field |
| `cupt dep list t1 --json` | Check blocked status |
| `cupt dep add t1 --waiting-on t2` | Add a blocker |
| `cupt dep rm t1 --waiting-on t2` | Remove a blocker |
| `cupt tag add t1 ready` | Add a tag |
| `cupt tag remove t1 ready` | Remove a tag |
| `cupt attach list t1` | List attachments |
| `cupt attach get t1 1` | Download by index |
| `cupt attach add t1 README.md` | Upload a file |
| `cupt teams --json` | Look up groups |
| `cupt types --json` | Look up task types |
| `cupt summary --json` | Read the daily summary |
| `cupt time status` | Check the running timer |
| `cupt time start t1` | Start timing |
| `cupt time stop` | Stop timing |
| `cupt time add t1 15m` | Log time |
| `cupt work --json` | Preview the focus queue |
| `cupt prefetch --limit 5` | Prepare offline details |
| `cupt active` | Inspect interactive state |
| `cupt start t1` | Set the active task interactively |
| `cupt stop` | Clear the active task interactively |
| `cupt done t1 --dry-run` | Preview closure for a human |
| `cupt config --show` | Inspect local configuration |
| `cupt auth` | Human sign-in |
| `cupt logout` | Human sign-out |

## Agent workflow

- Check `cupt --version` first. If missing or signed out, ask the user to install or authenticate.
- Prefer `--brief` for show and context. Add `--notes` for comments. Use `--json` for full data. Read dropdown names from `value_name`.
- List defaults to your tasks and 100 matches. Use `--all --team NAME` for group assignments. Increase `-n` when stderr warns about a cutoff. Never infer completion from absence in a partial list.
- Check each task's statuses. Preview with `cupt move t1 review --dry-run`. Leave finished work in review for human acceptance.
- Multiple profiles require an explicit choice for scripted writes. Exit 4 means invalid input. Check stderr before retrying. See [examples](examples.md) for workflows.
