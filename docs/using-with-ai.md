# Using this playbook with an AI assistant

[AGENTS.md](../AGENTS.md) holds every rule. The skill `grafana-performance-review` is the short task checklist. It exists twice with identical text: [.claude/skills/](../.claude/skills/grafana-performance-review/SKILL.md) for Claude Code, and [.agents/skills/](../.agents/skills/grafana-performance-review/SKILL.md) for Codex and OpenCode. Keep the two copies the same.

Whatever the tool, the safety rules stay the same:
- read-only by default
- no write without explicit approval, and dashboard edits only through the grafana-dashboard-workflow preview-and-promote flow
- the token only in the environment, never printed

## Claude Code
- Open the repository folder. `CLAUDE.md` imports `AGENTS.md`, and the skill is found in `.claude/skills/`.
- Ask, for example: *"Use the grafana-performance-review skill on work/sales/base.json, the slow case is last 30 days with region = All."*
- Put `GRAFANA_URL` and `GRAFANA_TOKEN` in your shell or a git-ignored `.env` before you start the session. Do not type the token into the chat.
- Optional, read-only Grafana MCP server:
  ```
  claude mcp add grafana -e GRAFANA_URL=https://grafana.example.com -e GRAFANA_SERVICE_ACCOUNT_TOKEN=... \
      -e DO_NOT_TRACK=1 -- mcp-grafana --disable-write --usage-stats=disabled
  ```
  Use a Viewer-role token, and check the flags against the MCP server's README for your version.

## Codex
- Codex reads `AGENTS.md` and discovers `.agents/skills/grafana-performance-review/`. `agents/openai.yaml` gives its display name and default prompt.
- Example: *"Use $grafana-performance-review to lint this Grafana dashboard export, list the queries to time, and draft a change package for approval."*
- Codex's sandbox may block network access. `ds_timing.py --dry-run` and all the other tools work offline, so mark live timings as pending and run them yourself.

## OpenCode
- OpenCode reads `AGENTS.md` and the `.agents/skills/` folder.
- Small, offline jobs suit a local model: summarising `lint.md`, translating a report, or filling the review template from numbers you give it.
- Do not give a model real dashboard SQL, timings or tokens unless it runs locally and you trust where its session history is stored.

## Plain chat (no files, no commands)
- Attach `AGENTS.md`, the `SKILL.md`, `docs/CHECKLIST.md`, and a dashboard export with names replaced by synthetic ones.
- Ask for findings against the checklist, plus the exact commands to run.
- The model cannot run anything, so every timing, preview and browser check stays **pending** until you run it. Do not paste tokens or real query results.

## Evaluating the skill
[evals/evals.json](../evals/evals.json) has realistic prompts with the expected behaviours, including one that must refuse to write without approval and one that must not repeat a pasted token. Run them by hand or with your eval harness after you change the skill or `AGENTS.md`.
