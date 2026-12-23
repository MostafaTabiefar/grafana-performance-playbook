# Change package: <dashboard title> (<uid>)

Copy this file to `work/<uid>/change_package.md`. Keep the filled-in copy out of git: it describes a real system.

- Grafana version / edition: <e.g. 12.4.x OSS>
- Baseline file: `work/<uid>/timing-before.json` (range <now-30d to now>, variables <...>, runs <3>)
- Lint: `work/<uid>/lint.md`
- Prepared on: <date>, by: <role, not a name if this file will be shared>

## Approval
| Change | Group | Approved? | By / when |
|---|---|---|---|
| C1 | A dashboard | ☐ yes ☐ no | |
| C2 | B database | ☐ yes ☐ no | |
| C3 | C server | ☐ yes ☐ no | |

Approval covers exactly the changes and texts below. Any edit to this file needs a new approval.

---

## C1 – <short title, e.g. "Share the KPI query through the Dashboard data source">
- **Group:** A (dashboard JSON, applied through grafana-dashboard-workflow: prepare → check → stage → promote)
- **What:** <panel ids, the exact new SQL / setting; paste the before and after>
- **Why (evidence):** <lint rule id + timing numbers + plan/inspector note>
- **Expected gain:** <e.g. 6 queries → 1, -1.8 s of data source time per load>
- **Risk:** <result change? feature removed? other dashboards (library panels)?>
- **Result check:** <same row count / totals for range X and variables Y; how>
- **Verify:** `python -I tools/ds_timing.py <candidate.json> <same args> --label after --out work/<uid>/timing-after.json` then `compare_timing.py`
- **Rollback:** restore dashboard version <N> (Dashboard settings → Versions) or `backups/` from the workflow repo

## C2 – <e.g. "Index for the order list panel">
- **Group:** B (database; the database owner runs it; see the SQL Server or ClickHouse playbook)
- **What:** <DDL as a proposal; size and build time estimate>
- **Why:** <plan evidence: scans, rows read, missing-index / key pruning>
- **Expected gain:** <ms>
- **Risk:** <write overhead, build time, locks, disk>
- **Rollback:** <DROP ...>

## C3 – <e.g. "Raise min_refresh_interval to 1m">
- **Group:** C (Grafana server; the admin applies it in a maintenance window)
- **What:** `[section] key = new` (old value: <...>)
- **Why:** <ini_check / metrics evidence>
- **Expected gain:** <requests per minute, data source load>
- **Risk:** <who loses what; restart needed?>
- **Rollback:** set `key = <old>` and restart

## Not checked
- <e.g. browser timing on the preview; alert rules on the same data source; collapsed-row behaviour on this version>
