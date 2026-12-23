# Grafana performance review: <dashboard title or instance>

Keep the filled-in report in `work/` unless it has been made generic.

## 1. Scope
- Dashboards: <uid, title>; users/complaint: <"first screen takes ~20 s on last 30 days, region = All">
- Grafana: <version, OSS/Enterprise>, own database: <sqlite3/mysql/postgres>, data sources: <MSSQL, ClickHouse plugin version>
- Measurement conditions: range <...>, variables <...>, runs <3>, time of day <...>

## 2. Baseline
| Measure | Value | How |
|---|---|---|
| Panels on load / in collapsed rows | | `dash_lint.py` |
| Queries on load | | `dash_lint.py` |
| Slowest panel (median) | | `ds_timing.py` |
| Sum of medians on load (data source load) | | `ds_timing.py` |
| Page time to last `ds/query` (DevTools) | | browser |
| `/api/ds/query` avg ms (server, window) | | `metrics_summary.py` |

## 3. Findings (by impact)
| # | Finding | Evidence | Rule / checklist | Proposed change |
|---|---|---|---|---|
| 1 | | | | C1 |

Correctness hazards first (writes in panels, NOLOCK totals, sampled panels without a label).

## 4. Changes applied (from the approved change package)
| Change | Applied how | When | Preview URL / version |
|---|---|---|---|
| C1 | grafana-dashboard-workflow promote --approved | | |

## 5. After
Paste `compare_timing.py --md` output here, plus the browser timing after.

| Measure | Before | After | Change |
|---|---|---|---|
| Sum of medians on load | | | |
| Slowest panel | | | |
| Page time | | | |

`rows changed` flags and how each was explained:

## 6. Not checked / open
- 

## 7. Lessons added
- `docs/LESSONS.md`: <titles>
