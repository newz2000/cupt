# Deprecation Policy

Starting with v1.0, everything exported from `cupt.__init__` and every documented
CLI command/flag is covered by SemVer.

- Additive changes are allowed in any minor release.
- Deprecated CLI flags emit a warning for at least one minor release before
  removal.
- Deprecated Python APIs remain available until the next major release unless a
  security issue requires faster removal.
- JSON output for read commands is additive within 1.x. Existing keys keep their
  meaning and type unless a new schema version is documented.

## 1.2 migration for unattended writes

The explicit account rule is a deliberate compatibility exception in 1.2.
With multiple configured profiles, scripts that previously wrote through an
implicit default now exit 4 before HTTP. Run `cupt profiles` and set
`CUPT_PROFILE=<name>` in each job, including `CUPT_PROFILE=default` when
that is the intended account. An explicit `CUPT_HOME` still wins. Interactive
use, reads and dry runs are unaffected. Verify the selected ID with
`cupt status --json` before enabling writes.
