# Grafana performance playbook

[فارسی](README.fa.md)

A kit of docs, tools, templates and an AI skill. It finds out **why a self-hosted Grafana is slow**, then applies the fixes **only after explicit approval**. It covers the dashboard, its SQL Server and ClickHouse queries, and the Grafana server (OSS 11, 12 and 13).

```
scope ─► inventory ─► baseline ─► causes ─► change package ─► approval ─► apply (via grafana-dashboard-workflow) ─► measure again ─► lessons
```

## What is in it

| Path | What |
|---|---|
| [docs/PLAYBOOK.md](docs/PLAYBOOK.md) | The step-by-step workflow, with commands |
| [docs/CHECKLIST.md](docs/CHECKLIST.md) | About 50 checks. Each one has a source URL, the edition/version it applies to, and the tool that gives the evidence |
| [docs/LESSONS.md](docs/LESSONS.md) | A living log. It starts with clearly labelled generic seed lessons |
| [docs/references.md](docs/references.md) | Docs, plus a review of AI skills, MCP servers and linters for Grafana performance (license and verdict) |
| [docs/using-with-ai.md](docs/using-with-ai.md) | Claude Code, Codex, OpenCode, plain chat |
| `tools/` | Python 3 standard library only; run with `python -I` |
| `templates/` | Change package (what, why, expected gain, risk, rollback) and review report |
| `tests/` | `unittest` with synthetic dashboards; no network |
| `.claude/skills/`, `.agents/skills/` | The `grafana-performance-review` skill (identical copies) |

## Tools

| Tool | Network | What it does |
|---|---|---|
| `dash_lint.py` | none | Static lint of dashboard JSON (classic; schema v2 best effort). It gives an inventory (panels on load vs collapsed, queries, variables, repeats, library panels, refresh) and findings with a severity and a fix. Findings cover too many panels or queries, fast auto-refresh, variables refreshing on time change, Include All without a custom value, chained and unused variables, repeats, duplicate queries (use `-- Dashboard --`), browser transformations, ECharts code with timers, SQL without a time macro, functions inside `$__timeFilter`, fixed time buckets, `SELECT *`, unbounded tables, NOLOCK, and ClickHouse FINAL/SAMPLE/PREWHERE. |
| `ds_timing.py` | `POST /api/ds/query` only | Replays each panel's own queries for a time range and variable values, and reports the median ms, rows and errors per panel. Repeated panels are timed per value. `--dry-run` only lists the queries. The token comes from an environment variable and is never printed. It refuses SQL that writes. |
| `compare_timing.py` | none | Compares before/after timing files per panel and flags regressions and changed row counts. |
| `ini_check.py` | none | Checks `grafana.ini` (plus `GF_*` overrides): SQLite vs MySQL/Postgres, WAL, metrics, router logging, refresh floor, HTTP/2, renderer, alerting interval, and caching (Enterprise only). |
| `metrics_summary.py` | none | Summarises saved `/metrics` dumps: HTTP handlers, data source plugin requests, Grafana DB queries, and alert evaluations (delta between two dumps). |

```bash
python -I tools/dash_lint.py tests/fixtures/classic_slow.json
python -I tools/ds_timing.py tests/fixtures/classic_slow.json --var region=north,south --var store=s1 --dry-run
python -I tests/test_tools.py
```

## Safety model
- **Read-only by default.** The only network call in this repository is the read request a panel makes anyway: `POST /api/ds/query`.
- **Approval first.** Changes are written as a change package. Approved dashboard edits go through [grafana-dashboard-workflow](../../../grafana-dashboard-workflow), which works in four steps: check, stage a separate `[PREVIEW]` dashboard, review it, then promote with a version guard. Database and server changes are handed to their owners with a rollback.
- **Secrets.** Keep the token in the environment or a git-ignored `.env`, with Viewer role. Real exports and timings stay in `work/`, which is git-ignored.

## Related repositories
- [grafana-dashboard-workflow](../../../grafana-dashboard-workflow): the safe way to apply dashboard changes
- [grafana-echarts-design-kit](../../../grafana-echarts-design-kit): Business Charts / Business Text panels
- [clickhouse-performance-playbook](../../../clickhouse-performance-playbook) and [sql-server-query-store-tuning](../../../sql-server-query-store-tuning): deep database tuning

## Status
The facts were checked on 2026-12-23 against the Grafana 13 docs, `conf/defaults.ini` on `main` and the plugin pages. Open questions are listed at the end of `docs/references.md`. Tested on synthetic fixtures only; the tools have not yet been run against a live Grafana.

## Install the agent skill

```bash
npx skills add MostafaTabiefar/grafana-performance-playbook
```

This adds the skill to Claude Code, Codex, Cursor, Gemini CLI or another agent through the open [skills CLI](https://skills.sh). The skill uses this repository's tools and docs, so also clone the repository (`git clone https://github.com/MostafaTabiefar/grafana-performance-playbook`) and open your agent in that folder.

## License
[MIT](LICENSE)
