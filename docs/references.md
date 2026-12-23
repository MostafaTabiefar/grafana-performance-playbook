# References

Collected and checked on 2026-12-23. The per-item sources for the checklist are in the table at the end of [CHECKLIST.md](CHECKLIST.md). This page covers the wider material and a review of AI skills and tools.

## AI agent skills, MCP servers and tools for Grafana performance

No skill, MCP server or linter found on 2026-12-23 has dashboard or query **performance** as its main job. The ones below help with parts of it.

| Resource | License | What it gives for performance | Verdict |
|---|---|---|---|
| [grafana/mcp-grafana](https://github.com/grafana/mcp-grafana) v2.10.0 (2026-12-18) | Apache-2.0 | Read tools: `get_dashboard_by_uid`, `get_dashboard_panel_queries`, `search_dashboards`, `list_datasources`. `run_panel_query` is an opt-in category. | **Adopt, read-only.** Run it with `--disable-write` (also removes the raw-SQL tools `query_sql` / `query_influxdb`, which could run DDL). Anonymous usage statistics are **on by default**: add `--usage-stats=disabled` or `DO_NOT_TRACK=1`. Use `--enable-query` only with a read-only data source login. It fetches dashboards and queries for this kit; timings still come from `ds_timing.py`, so they are repeatable. |
| [grafana/skills](https://github.com/grafana/skills) | Apache-2.0 | 52 skills. `grafana-core/dashboarding` has no performance guidance. `promql` and `prometheus-cardinality-troubleshooter` help Prometheus stacks, and `k6-browser-test` helps page timing. | **Reference.** Do not install wholesale. Its dashboarding examples save with `overwrite: true` straight to live, which conflicts with the approval flow here. |
| [grafana/gcx](https://github.com/grafana/gcx) v1.12.0 | Apache-2.0 | CLI for Grafana 12+. Built-in dashboard lint rules (`panel-title-description`, `panel-units`, `target-valid-promql`, `uneditable-dashboard`): none about performance. | **Reference.** Telemetry is on by default (`GCX_TELEMETRY=disabled` or `DO_NOT_TRACK=1`), its skills push live without an approval gate, and it overlaps the workflow repo. |
| [grafana/dashboard-linter](https://github.com/grafana/dashboard-linter) | Apache-2.0 | 19 rules, mostly for Prometheus/Loki correctness (`target-rate-interval-rule`, `template-on-time-change-reload-rule`, `panel-datasource-rule`, …). Nothing on panel count, refresh, duplicates or SQL. | **Optional in CI**, next to `dash_lint.py`. They do not overlap. |
| Grafana Assistant (Cloud; dashboarding mode on self-managed) | proprietary | "Optimize this query" for PromQL/LogQL, and "Suggest improvements" per panel. No whole-dashboard performance audit. | **Reference** (needs Cloud). |
| Usage insights (Enterprise/Cloud) | proprietary | Queries, errors and average load time per dashboard and data source over 30 days ([docs](https://grafana.com/docs/grafana/latest/dashboards/assess-dashboard-usage/)). | **Use if you have it** to choose which dashboards to review. Not in OSS. |
| k6 + browser module | AGPL-3.0 (license not re-checked) | Repeatable page-load timings. Grafana's own blog uses k6 to load-test dashboards ([blog](https://grafana.com/blog/2021/08/23/how-we-use-the-k6-load-testing-tool-for-developing-grafana)). | **Reference**, run as an external tool only. Do not copy its code or docs into this MIT repository. |
| Community skills (wshobson/agents `grafana-dashboards`, javiermolinar `make-grafana-dashboards`, directory listings) | mixed or none | General dashboard building, Prometheus-centric, with a few tips such as `topk()` and noisy panels in collapsed rows. | **Skip.** Generic, unaudited, and some have no license. |

## Grafana documentation
- Query options (max data points, min interval, relative time, cache timeout): https://grafana.com/docs/grafana/latest/panels-visualizations/query-transform-data/
- Variables (refresh, Include All, custom all value, chained): https://grafana.com/docs/grafana/latest/dashboards/variables/add-template-variables/
- Data sources (Dashboard and Mixed): https://grafana.com/docs/grafana/latest/datasources/
- Dashboard best practices: https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/best-practices/
- Panel inspector: https://grafana.com/docs/grafana/latest/panels-visualizations/panel-inspector/
- Data source HTTP API (`POST /api/ds/query`): https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/data_source/
- Configure Grafana (all `[section] key` settings): https://grafana.com/docs/grafana/latest/setup-grafana/configure-grafana/ and the defaults file https://github.com/grafana/grafana/blob/main/conf/defaults.ini
- Monitoring Grafana itself: https://grafana.com/docs/grafana/latest/setup-grafana/set-up-grafana-monitoring/
- Alerting performance: https://grafana.com/docs/grafana/latest/alerting/set-up/performance-limitations/
- Image rendering: https://grafana.com/docs/grafana/latest/setup-grafana/image-rendering/
- Query caching (Enterprise/Cloud): https://grafana.com/docs/grafana/latest/administration/data-source-management/#query-and-resource-caching
- What's new in 13.0 (dynamic dashboards GA, gzip on by default): https://grafana.com/docs/grafana/latest/whatsnew/whats-new-in-v13/whats-new-in-v13-0/
- MSSQL query editor and macros: https://grafana.com/docs/grafana/latest/datasources/mssql/query-editor/
- ClickHouse plugin macros (plugin v4.26.0, 2026-12-18): https://grafana.com/docs/plugins/grafana-clickhouse-datasource/latest/query-editor/

## Grafana blog
- Lazy loading: https://grafana.com/blog/2019/07/08/a-closer-look-at-lazy-loading-grafana-dashboards
- Share query results between panels: https://grafana.com/blog/learn-grafana-share-query-results-between-panels-to-reduce-load-time
- Tips for optimizing query performance: https://grafana.com/blog/grafana-dashboards-tips-for-optimizing-query-performance
- Business Charts / Business Text support update (Dec 2026): https://grafana.com/blog/business-intelligence-plugins-for-grafana-a-support-update

## Databases
- ClickHouse: PREWHERE https://clickhouse.com/docs/optimize/prewhere · FINAL performance https://clickhouse.com/docs/resources/support-center/knowledge-base/performance-optimization/replacingmergetree-final-query-performance · SAMPLE https://clickhouse.com/docs/sql-reference/statements/select/sample
- SQL Server: index design guide https://learn.microsoft.com/en-us/sql/relational-databases/sql-server-index-design-guide · table hints (NOLOCK) https://learn.microsoft.com/en-us/sql/t-sql/queries/hints-transact-sql-table · columnstore https://learn.microsoft.com/en-us/sql/relational-databases/indexes/columnstore-indexes-overview
- Sibling playbooks for deep tuning: [clickhouse-performance-playbook](../../../../clickhouse-performance-playbook), [sql-server-query-store-tuning](../../../../sql-server-query-store-tuning)

## Related kits
- [grafana-dashboard-workflow](../../../../grafana-dashboard-workflow): the only way approved dashboard changes are applied (check → stage `[PREVIEW]` → promote).
- [grafana-echarts-design-kit](../../../../grafana-echarts-design-kit): ECharts / Business Text panel code. Keep panel functions small, and keep data shaping in SQL.

## Not verified (open questions)
- Whether panels in a collapsed row are queried before the row is expanded in 12.x/13.x. Current docs state it only for annotations, and community reports conflict. Measure it with DevTools.
- Whether each repeated panel copy always sends its own request: assumed by the timing tool, but not stated in the docs.
- The exact labels on the inspector Stats tab, which vary by version.
- Business Charts re-running its function on every data change, refresh and resize: reasonable, but not documented.
- How much HTTP/2 gains for Grafana specifically.
