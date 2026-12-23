# Copilot instructions

Before making any change, read `AGENTS.md` at the repository root and follow it. It is the single source of truth for every AI tool in this repository.

The essentials, in case you can only see this file:
- Read-only by default: never save dashboards, change data sources or server config. Changes go into a change package and are applied only after explicit approval, through the grafana-dashboard-workflow repository (stage a `[PREVIEW]`, then promote).
- The only network tool, `tools/ds_timing.py`, can only `POST /api/ds/query`. Run it with `--dry-run` first.
- Never print, log or commit `GRAFANA_TOKEN`. Real exports and timings stay in `work/`.
- Test with `python -I tests/test_tools.py` after changing a tool.
