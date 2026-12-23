# Lessons learned (living log)

Each entry is written generically: no company, server, database or person names. Newest first. When a lesson repeats, promote it to `CHECKLIST.md` or to a lint rule in `tools/dash_lint.py` (with a fixture in `tests/`), and link it here.

Format: `### YYYY-MM-DD: short title`, then **Seen**, **Why**, **Do**, **Evidence** (the numbers that made it convincing). Mark entries from real reviews with 🧪.

---

## Seed lessons (generic, from the docs and common practice; not yet confirmed in a review here)

These entries start the log. Each one is labelled **seed**. Replace or confirm them with real evidence. Until then, treat them as hypotheses to measure.

### 2026-12-23 (seed): Identical KPI queries are sent once per panel
- **Seen:** KPI rows often have 4–8 stat panels whose SQL differs only in the column they show.
- **Why:** Grafana runs each panel's queries separately, even when the text is the same [SHARE-BLOG].
- **Do:** return all the KPIs from one query (one row, several columns) in one panel. Point the other stat panels at it with `-- Dashboard --` and pick the field in each.
- **Evidence to collect:** queries on load before/after (`dash_lint.py` inventory) and the sum of medians (`compare_timing.py`).

### 2026-12-23 (seed): "Include All" turns into a long IN list
- **Seen:** a variable with thousands of values and *Include All* makes every panel's SQL carry all values.
- **Why:** with no custom all value, All is replaced by every option [VAR].
- **Do:** use a custom all value, such as `ALL`, and `('ALL' IN ($v) OR col IN ($v))` in SQL Server. In ClickHouse, use `$__conditionalAll(col IN ($v), $v)`.
- **Evidence to collect:** query text length in the inspector, and the panel median before/after.

### 2026-12-23 (seed): A cast inside $__timeFilter hides the index
- **Seen:** `$__timeFilter(CAST(created_at AS date))` was used "to be safe" with dates.
- **Why:** the macro filters whatever expression it gets. A function on the column usually makes the predicate non-SARGable in SQL Server, and stops key pruning in ClickHouse [MS-CPU, CH-Q].
- **Do:** pass the raw column. If the column is a date, the macro's datetime bounds still work.
- **Evidence to collect:** logical reads / rows read in the plan, before and after.

### 2026-12-23 (seed): Auto-refresh multiplies by the number of open screens
- **Seen:** a wall-screen dashboard set to 10 s, opened by many people at once.
- **Why:** every browser runs every visible query on each refresh. There is no shared cache in OSS (query caching is Enterprise/Cloud) [CACHE].
- **Do:** match the refresh to how often the data changes, and set `[dashboards] min_refresh_interval` on the server.
- **Evidence to collect:** `grafana_plugin_request_duration_seconds_count` per data source over an hour, before and after.

### 2026-12-23 (seed): The sum of query times is not page time
- **Seen:** the sum of medians fell by 40%, while users saw little change.
- **Why:** panels run in parallel. Page time is set by the slowest panel on the first screen and by browser work (transformations, panel JS), and over HTTP/1.1 by queueing.
- **Do:** report both numbers. Optimise the slowest first-screen panel first.
- **Evidence to collect:** DevTools Network waterfall before/after.

Source keys refer to the table at the end of `CHECKLIST.md`.
