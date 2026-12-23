# Grafana performance checklist

Each item names its sources (the keys are listed at the end), the editions and versions it applies to, and, in brackets, the tool or check that gives the evidence:
`lint GXnn` = `tools/dash_lint.py`, `time` = `tools/ds_timing.py`, `cmp` = `tools/compare_timing.py`, `ini GSnn` = `tools/ini_check.py`, `metrics` = `tools/metrics_summary.py`, `inspect` = the panel's query inspector, `plan` = the database's own plan or EXPLAIN.
🧪 = confirmed in a real review (see `LESSONS.md`). ⚠ = not confirmed in official docs; treat it as a hypothesis and measure it.

Editions: **OSS** = Grafana open source, **Ent** = Grafana Enterprise, **Cloud** = Grafana Cloud. Version notes refer to Grafana 11.x, 12.x and 13.x (13.4.1 and 12.4.18 were the latest releases on 2026-12-22 [REL]). Sources were checked on 2026-12-23.

Thresholds are rules of thumb, not limits. Change them in `LIMITS` at the top of `tools/dash_lint.py`.

## a. Measure first
- [ ] Record a baseline before changing anything: the same dashboard, time range and variable values, 3 runs, out of the busiest hours. [DSAPI, `time`] (OSS/Ent/Cloud, all versions)
- [ ] Use the query inspector's Stats tab for one panel (how long the query took, how many queries ran, how many rows came back) and its Query tab for the request that was sent. [INSPECT, `inspect`] (all)
- [ ] Separate **query time** (`time`, data source) from **page time** (browser DevTools Network/Performance, or the k6 browser module [K6-BLOG]). The sum of panel query times is load on the data sources, not what the user waits for: panels run in parallel. (all)
- [ ] On the server, read `/metrics` for request and plugin durations by handler. [MON, SRC-HTTP, SRC-PLUGIN, `metrics`] (OSS/Ent, all)
- [ ] In Ent/Cloud, usage insights give query counts, errors and average load time per dashboard and data source over 30 days. They are not in OSS. [INSIGHTS] (Ent/Cloud only)

## b. Dashboard level
- [ ] **Panels on the first screen.** Lazy loading (on by default since 6.2) queries only panels that are in view. A long page of panels still queries everything as the user scrolls. Grafana 13 sources also have a per-dashboard "preload" option (`[dashboards] default_preload`), which loads every panel at once. [LAZY, DEF, lint GD01] (all; preload ⚠ 13.x source only)
- [ ] **Collapsed rows and tabs** hold secondary sections. Panels in a collapsed row are fetched when the row is expanded ⚠. Official docs confirm this only for row and tab annotations. Measure it on your version. [LAZY, lint GD01 counts collapsed panels separately]
- [ ] **Number of queries.** Grafana sends one query per panel, even when two panels send the same SQL. Share it: keep one panel with the query and point the others at it with the `-- Dashboard --` data source (Grafana then runs one query). [DS, SHARE-BLOG, lint GD02, GP08] (all)
- [ ] **Auto-refresh** matches how often the data changes. "Avoid unnecessary dashboard refreshing"; hourly warehouse data does not need 30 s. Set a floor on the server with `[dashboards] min_refresh_interval` (default 5s). [BP, CFG, lint GD03, ini GS06] (all)
- [ ] **Default time range.** A long default range with auto-refresh re-reads months of rows. Shorten it, or serve long ranges from a pre-aggregated table. [OPT-BLOG, lint GD04]
- [ ] **Repeated panels and rows.** Each repeated copy is its own panel with its own queries ⚠. With "Include All", one copy per option. Cap the selection, or use one panel grouped by the variable's column. [VAR, CREATE, lint GP01, `time` expands repeats per value]
- [ ] **Library panels.** A change applies to every dashboard that uses one. List those dashboards and time them too. [LIB, lint GP06] (all)
- [ ] **Max data points / Min interval.** Max data points defaults to the panel width in pixels. Min interval is the floor for `$__interval`. Do not raise max data points above what the panel can draw. [QO, lint GP02] (all)
- [ ] **Relative time / Time shift** on a panel override the dashboard range. A panel with "last 1 year" next to a "last 24 h" dashboard is a hidden slow query. Time shift: use `1M/M`, not `1M`. [QO]
- [ ] **Transformations run in the browser.** Joins, group-by and calculated fields over many rows cost the viewer's CPU. Do them in SQL when the database can, and keep transformations for presentation. The inner join "is not optimized for large time series datasets". [TRANS, TRANS-BLOG, lint GP03] (all; "prefer SQL" is this playbook's advice ⚠)
- [ ] **Table panels.** Pagination "doesn't affect queries": cap rows in SQL (TOP/LIMIT + ORDER BY) or aggregate. With *dynamic height*, turn pagination on, because dynamic height disables virtualization. [TABLE, lint GQ07] (all)
- [ ] **Row limit.** `[dataproxy] row_limit` (default 1,000,000) caps rows that Grafana processes from SQL data sources. Raising it is a smell. [CFG, ini GS08] (all)
- [ ] **Business Charts (ECharts) and Business Text panel code.** Keep data shaping in SQL and the function small. No timers, `fetch` or workers in panel code. The plugin (7.3.0) is maintained by Grafana Labs on a best-effort basis, and Grafana Labs will not debug user-provided JavaScript. 7.x targets Grafana 11/12; Grafana 13 support is stated in the Dec 2026 blog. [ECH, ECH-BLOG, lint GP04] (all; plugin)
- [ ] **Mixed data source** panels run their queries in parallel, up to `[query] concurrent_query_limit` (default: number of CPUs). The slowest query sets the panel time. [DS, DEF, lint GP07] (all)
- [ ] **Legacy panel alerts** in old dashboard JSON are gone in Grafana 11+. Grafana-managed alert rules are reviewed in section e. [ALERT-PERF, lint GP05]

## c. Variables
- [ ] **Refresh "On time range change"** only when the variable query uses the time range. Otherwise use "On dashboard load". Both block the dashboard until the query returns. [VAR, lint GV01] (all)
- [ ] **"Include All" with a long list.** The default All value "can become very long and can have performance problems". Use a custom all value and let the SQL short-cut it: `('ALL' IN ($v) OR col IN ($v))` for MSSQL, `$__conditionalAll(col IN ($v), $v)` for ClickHouse. [VAR, CH-Q, lint GV02] (all; the SQL pattern is this playbook's)
- [ ] **Chained variables** refresh one after another. Use custom (static) variables where the list is fixed: "this would reduce the number of queries Grafana must send when you update chained variables". [VAR, lint GV04] (all)
- [ ] **Unused variables** still run their query. Remove them. [VAR, lint GV05]
- [ ] **Many query variables** (more than about 8) delay the first panel. [VAR, lint GV03]

## d. Queries (SQL Server and ClickHouse)
- [ ] **Every time series query has a time macro** on the raw time column. [MSSQL-Q, CH-Q, lint GQ01] (all)
- [ ] **No function around the column inside the macro.** MSSQL `$__timeFilter(col)` expands to `col BETWEEN '<from>' AND '<to>'`, and ClickHouse to `col >= toDateTime(<from>) AND col <= toDateTime(<to>)`. Both use the index or the ORDER BY key, but only on the bare column. `$__timeFilter(CAST(col AS date))` does not. [MSSQL-Q, CH-Q, MS-CPU, lint GQ02] (all)
- [ ] **SARGable WHERE.** "Applying any function or computation on the column(s) in the search predicate generally makes the query non-sargable." Move the computation to the constant side, or use a persisted computed column. [MS-IDX, MS-CPU, lint GQ03, `plan`] (SQL Server)
- [ ] **Aggregate in the database** by `$__interval` buckets: MSSQL `$__timeGroup(col, $__interval)`, ClickHouse `$__timeInterval(col)`. A fixed bucket such as `'1m'` over 90 days returns 129,600 points. [MSSQL-Q, CH-Q, QO, lint GQ04, GQ06] (all)
- [ ] **Select only the needed columns**, with no `SELECT *`. [lint GQ05]
- [ ] **Leading-wildcard LIKE** scans the column. [MS-IDX, lint GQ08]
- [ ] **NOLOCK / READ UNCOMMITTED** can show uncommitted rows, or rows twice or not at all. It is not a performance fix. Prefer `READ_COMMITTED_SNAPSHOT`. [MS-HINT, lint GQ09] (SQL Server 2017–2025, Azure SQL)
- [ ] **Columnstore** for large fact tables that dashboards scan ("the standard for storing and querying large data warehousing fact tables"; batch mode). Ordered CCI is in 2022+. [MS-CS] (SQL Server)
- [ ] **ClickHouse PREWHERE** is applied automatically (`optimize_move_to_prewhere`). Write it by hand only if EXPLAIN shows a gain. [CH-PRE, lint GQ11]
- [ ] **ClickHouse FINAL.** Since 23.12, ranges of non-overlapping parts skip the merge step, and later versions improved it further. `do_not_merge_across_partitions_select_final` is safe only if all versions of a row stay in one partition. Check the version and time it. [CH-FINAL, lint GQ10]
- [ ] **ClickHouse SAMPLE** works only if the table was created with `SAMPLE BY`, and gives approximate results. Label the panel. [CH-SAMPLE, lint GQ12]
- [ ] **Panels never write.** A panel query with INSERT/UPDATE/DELETE/EXEC is a finding of its own, and `ds_timing.py` refuses to replay it. [lint GQ00]
- [ ] For deep database tuning, see [clickhouse-performance-playbook](../../../../clickhouse-performance-playbook) and [sql-server-query-store-tuning](../../../../sql-server-query-store-tuning).

## e. Server (Grafana OSS 11/12/13)
- [ ] **Grafana's own database.** SQLite is the default, and the docs say it "isn't recommended for production environments; use MySQL or PostgreSQL". If you stay on SQLite, set `[database] wal = true`. Alert state writes are write-heavy on SQLite. [CFG, DEF, ALERT-PERF, ini GS01/GS02] (OSS/Ent)
- [ ] **Its connection pool.** `[database] max_open_conn` (default 0 = no limit), `max_idle_conn` (2), `conn_max_lifetime` (14400 s). The sum over all Grafana instances must stay under the database server's limit. [DEF, ini GS03]
- [ ] **SQL data source pools.**
  - MSSQL: Max open (0 = unlimited), Max idle, Auto max idle, Max lifetime, Connection timeout (0 = none).
  - Global defaults in `[sql_datasources]`: `max_open_conns_default` 100, `max_idle_conns_default` 100, `max_conn_lifetime_default` 14400.
  - ClickHouse plugin defaults: dial timeout 10 s, query timeout 60 s, max open 50, max idle 25, max lifetime 5 min.
  - Too few connections queue panels; too many overload the database.

  [MSSQL-C, CH-C, DEF] (OSS/Ent; ClickHouse plugin 4.x)
- [ ] **Data proxy timeouts.** `[dataproxy] timeout` (30 s) applies to HTTP-based data sources. A dashboard that needs more is a query problem. [CFG, DEF]
- [ ] **Query caching** is an **Enterprise/Cloud** feature (`[caching]`, TTL per data source and per panel). In OSS, reduce queries instead. [CACHE, ini GS11] (Ent/Cloud only)
- [ ] **HTTP/2 to browsers.** Over HTTP/1.1, browsers open about 6 parallel connections per host, so many panels queue. HTTP/2 multiplexes requests. Use `[server] protocol = h2` or a reverse proxy that speaks HTTP/2, and measure the effect. [MDN-H1, CFG, ini GS09] (all; the gain for Grafana ⚠)
- [ ] **Compression.** `[server] enable_gzip` is on by default from 13.0. On 11/12, turn it on or compress at the proxy. [V13, CFG]
- [ ] **Image rendering.** The renderer plugin is deprecated; use the remote rendering service on its own host (16 GiB RAM / 4 cores suggested). `[rendering] concurrent_render_request_limit` (30) protects `/render`. [RENDER, DEF, ini GS07] (all)
- [ ] **Alerting load.** "Alerting queries are often the vast majority of queries handled by monitoring databases." Every rule evaluation queries its data source. Check rule intervals against `[unified_alerting] min_interval` (10s), `evaluation_timeout` (30s), and `grafana_alerting_rule_evaluation_duration_seconds` / `rate(grafana_alerting_rule_evaluations_total[5m])`. [ALERT-PERF, SRC-ALERT, DEF, ini GS10, metrics] (OSS/Ent)
- [ ] **Instrumentation.**
  - `[metrics] enabled` (default true), protected with `basic_auth_username` / `basic_auth_password`.
  - Useful metrics: `grafana_http_request_duration_seconds` (by handler), `grafana_plugin_request_duration_seconds` (backend data source plugins such as MSSQL and ClickHouse), `grafana_datasource_request_duration_seconds` (HTTP-based data sources), and `grafana_database_queries_duration_seconds` (Grafana's own DB, with `instrument_queries`).

  [MON, SRC-HTTP, SRC-PLUGIN, DEF, ini GS05, metrics]
- [ ] **Request log.** `[server] router_logging = true` logs every request with `time_ms` and `duration`. With `[database] instrument_queries = true`, it also logs `db_call_count` and `db_query_time`. It is verbose, so turn it on only for the measurement window. [CFG, SRC-LOG, ini GS04]

## Sources
| Key | URL |
|---|---|
| ALERT-PERF | https://grafana.com/docs/grafana/latest/alerting/set-up/performance-limitations/ |
| BP | https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/best-practices/ |
| CACHE | https://grafana.com/docs/grafana/latest/administration/data-source-management/#query-and-resource-caching |
| CFG | https://grafana.com/docs/grafana/latest/setup-grafana/configure-grafana/ |
| CH-C | https://grafana.com/docs/plugins/grafana-clickhouse-datasource/latest/configure/ |
| CH-FINAL | https://clickhouse.com/docs/resources/support-center/knowledge-base/performance-optimization/replacingmergetree-final-query-performance |
| CH-PRE | https://clickhouse.com/docs/optimize/prewhere |
| CH-Q | https://grafana.com/docs/plugins/grafana-clickhouse-datasource/latest/query-editor/ |
| CH-SAMPLE | https://clickhouse.com/docs/sql-reference/statements/select/sample |
| CREATE | https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/create-dashboard/ |
| DEF | https://github.com/grafana/grafana/blob/main/conf/defaults.ini |
| DS | https://grafana.com/docs/grafana/latest/datasources/ |
| DSAPI | https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/data_source/ |
| ECH | https://grafana.com/grafana/plugins/volkovlabs-echarts-panel/ |
| ECH-BLOG | https://grafana.com/blog/business-intelligence-plugins-for-grafana-a-support-update |
| INSIGHTS | https://grafana.com/docs/grafana/latest/dashboards/assess-dashboard-usage/ |
| INSPECT | https://grafana.com/docs/grafana/latest/panels-visualizations/panel-inspector/ |
| K6-BLOG | https://grafana.com/blog/2021/08/23/how-we-use-the-k6-load-testing-tool-for-developing-grafana |
| LAZY | https://grafana.com/blog/2019/07/08/a-closer-look-at-lazy-loading-grafana-dashboards |
| LIB | https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/manage-library-panels/ |
| MDN-H1 | https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Connection_management_in_HTTP_1.x |
| MON | https://grafana.com/docs/grafana/latest/setup-grafana/set-up-grafana-monitoring/ |
| MS-CPU | https://learn.microsoft.com/en-gb/troubleshoot/sql/database-engine/performance/troubleshoot-high-cpu-usage-issues |
| MS-CS | https://learn.microsoft.com/en-us/sql/relational-databases/indexes/columnstore-indexes-overview |
| MS-HINT | https://learn.microsoft.com/en-us/sql/t-sql/queries/hints-transact-sql-table |
| MS-IDX | https://learn.microsoft.com/en-us/sql/relational-databases/sql-server-index-design-guide |
| MSSQL-C | https://grafana.com/docs/grafana/latest/datasources/mssql/configure/ |
| MSSQL-Q | https://grafana.com/docs/grafana/latest/datasources/mssql/query-editor/ |
| OPT-BLOG | https://grafana.com/blog/grafana-dashboards-tips-for-optimizing-query-performance |
| QO | https://grafana.com/docs/grafana/latest/panels-visualizations/query-transform-data/ |
| REL | https://github.com/grafana/grafana/releases |
| RENDER | https://grafana.com/docs/grafana/latest/setup-grafana/image-rendering/ |
| SHARE-BLOG | https://grafana.com/blog/learn-grafana-share-query-results-between-panels-to-reduce-load-time |
| SRC-ALERT | https://github.com/grafana/grafana/blob/main/pkg/services/ngalert/metrics/scheduler.go |
| SRC-HTTP | https://github.com/grafana/grafana/blob/main/pkg/middleware/request_metrics.go |
| SRC-LOG | https://github.com/grafana/grafana/blob/main/pkg/middleware/loggermw/logger.go |
| SRC-PLUGIN | https://github.com/grafana/grafana/blob/main/pkg/services/pluginsintegration/clientmiddleware/metrics_middleware.go |
| TABLE | https://grafana.com/docs/grafana/latest/panels-visualizations/visualizations/table/ |
| TRANS | https://grafana.com/docs/grafana/latest/panels-visualizations/query-transform-data/transform-data/ |
| TRANS-BLOG | https://grafana.com/blog/new-in-grafana-7-0-data-transformations-for-all-visualizations-that-support-queries/ |
| V13 | https://grafana.com/docs/grafana/latest/whatsnew/whats-new-in-v13/whats-new-in-v13-0/ |
| VAR | https://grafana.com/docs/grafana/latest/dashboards/variables/add-template-variables/ |
