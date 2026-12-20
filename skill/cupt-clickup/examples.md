# cupt 1.2 workflows

## Choose the account before working

For a new account, have the user run `cupt profiles add bot` in their
terminal. Option 2 accepts a personal token at a hidden prompt. Keep tokens
out of chat and command arguments. The new configuration lives in
`~/.cupt/profiles/bot/config.yaml`.

```bash
cupt profiles
export CUPT_PROFILE=bot   # replace bot with the listed name
cupt status --json
```

Compare the user ID and workspace against the assignment. Check for an existing
`CUPT_HOME` if the selected account differs. Stop and report any permission
failure. Credentials are never a reason to switch accounts silently.

## Check request costs

```bash
cupt --stats list --json
cupt usage --json
```

The first command reports its cost on stderr. The second reads this profile’s
local REST attempts offline, including retries. MCP and other clients have
separate activity. Text lists save rows only. Fetch specific details with
`cupt show t1 --notes` or prepare offline data with `cupt prefetch -n 5`.

## Inspect a queue

```bash
cupt teams --json
cupt list --all --team "Engineering" --tag ready --field "Area=Web" --sort Size -n 250 --json
cupt show t1 --brief --notes
cupt context t1 --brief
cupt dep list t1 --json
```

Repeated tags require all names. Teams, lists, statuses and types each match
any supplied choice. Group assignments can be absent from the default personal
list. A numeric sort scans every page. Keep stderr visible for cutoff warnings.
Use full task JSON to inspect raw values or unusually complex fields.

## Create and edit

```bash
cupt add "Check links" --list list1 --parent t1 --description-file plan.md --json
cupt edit t2 --assign me --unassign 123 --priority high --due tomorrow --json
cupt edit t2 --description-file - < revised.md
cupt edit t2 --no-due --priority none
```

A description replaces the whole Markdown body. Resolve ambiguous names using
a numeric user ID. Read the task again if verification fails before deciding
whether any further write is needed.

## Hand off for review

```bash
cupt statuses t2 --json
cupt move t2 review --dry-run
cupt move t2 review --note "All links checked. Ready for acceptance." --json
```

Use the exact review status of that task's list. If the move succeeds and its
comment fails, check existing comments and retry only the missing note.
Leave closure to a human.
