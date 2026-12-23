#!/usr/bin/env python3
"""Static performance lint for Grafana dashboard JSON (classic, or schema v2 best effort).

Reads exported dashboard files only. It never contacts a server.

    python -I tools/dash_lint.py dashboard.json [more.json ...] [--json out.json] [--md out.md]
                                 [--fail-on high|medium|low] [--quiet]

Prints an inventory (panels, queries, variables) and findings with a severity, the reason and the fix.
Rule ids map to docs/CHECKLIST.md. A finding is a question to confirm with timings
(tools/ds_timing.py), not a verdict. Exit code: 0, or 1 when a finding reaches --fail-on.
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gfdash  # noqa: E402

SEVERITIES = ("high", "medium", "low", "info")
RANK = {s: i for i, s in enumerate(SEVERITIES)}

# Thresholds are rules of thumb (docs/CHECKLIST.md explains each one). Change them here, in one place.
LIMITS = {
    "panels_visible_medium": 25,
    "panels_visible_high": 50,
    "queries_on_load_medium": 40,
    "refresh_min_seconds": 60,         # auto-refresh faster than this is flagged
    "query_variables_low": 8,
    "chain_depth_low": 3,
    "transformations_low": 3,
    "echarts_code_chars": 6000,
    "max_data_points_high": 2000,
    "variable_options_all": 200,       # "All" over more options than this builds a long IN list
}

TIME_MACROS = re.compile(r"\$__(timeFilter|timeFrom|timeTo|unixEpochFilter|unixEpochNanoFilter|dateFilter|dateTimeFilter|dt|"
                         r"fromTime|toTime|fromTime_ms|toTime_ms|timeFilter_ms|from|to)\b|\$\{__from|\$\{__to")
TIME_GROUP_FIXED = re.compile(r"\$__(timeGroup|timeGroupAlias|unixEpochGroup|unixEpochGroupAlias)\s*\(\s*[^,()]+(?:\([^()]*\))?\s*,\s*'(\d+[smhd])'", re.I)
FUNC_IN_TIMEFILTER = re.compile(r"\$__(timeFilter|unixEpochFilter|dateFilter|dateTimeFilter|dt|timeFilter_ms)\s*\(\s*(CAST|CONVERT|TRY_CAST|DATEADD|SWITCHOFFSET|"
                                r"toDate|toDateTime|toDateTime64|toStartOf\w+|parseDateTime\w*|FORMAT|LEFT|SUBSTRING|ISNULL|COALESCE)\s*\(", re.I)
FUNC_ON_COLUMN_WHERE = re.compile(r"\b(WHERE|AND)\s+(CAST|CONVERT|DATEADD|DATEDIFF|YEAR|MONTH|DAY|FORMAT|ISNULL|COALESCE|LEFT|UPPER|LOWER|"
                                  r"toDate|toYYYYMM|toStartOf\w+)\s*\(", re.I)
SELECT_STAR = re.compile(r"\bSELECT\s+(TOP\s*\(?\s*\d+\s*\)?\s+)?(DISTINCT\s+)?\*", re.I)
NOLOCK = re.compile(r"\bNOLOCK\b|READ\s+UNCOMMITTED", re.I)
FINAL = re.compile(r"\bFINAL\b", re.I)
SAMPLE = re.compile(r"\bSAMPLE\s+\d", re.I)
PREWHERE = re.compile(r"\bPREWHERE\b", re.I)
GROUP_BY = re.compile(r"\bGROUP\s+BY\b", re.I)
ROW_CAP = re.compile(r"\bTOP\s*\(?\s*\$?\w+|\bLIMIT\s+\$?\w+|\bFETCH\s+(FIRST|NEXT)\b|\bOFFSET\b", re.I)
LEADING_WILDCARD = re.compile(r"\bLIKE\s+N?'%", re.I)
AGG = re.compile(r"\b(SUM|COUNT|AVG|MIN|MAX|uniq\w*|quantile\w*|argMax|argMin|any)\s*\(", re.I)
WRITE_SQL = re.compile(r"^\s*(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|EXEC|EXECUTE|OPTIMIZE|SYSTEM|KILL)\b"
                       r"|;\s*(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|EXEC|EXECUTE)\b", re.I | re.M)
TIMESERIES_TYPES = {"timeseries", "graph", "barchart", "state-timeline", "trend", "candlestick", "heatmap"}
TABLE_TYPES = {"table", "table-old"}
ECHARTS_TYPES = {"volkovlabs-echarts-panel"}
HTML_JS_TYPES = {"marcusolsson-dynamictext-panel"}
HEAVY_TRANSFORMS = {"joinByField", "merge", "groupBy", "seriesToRows", "concatenate", "calculateField", "regression",
                    "partitionByValues", "groupingToMatrix", "joinByLabels"}


def interval_seconds(text):
    m = re.fullmatch(r"\s*(\d+)\s*(ms|s|m|h|d|w|M|y)\s*", text or "")
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    return n * {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "M": 2592000, "y": 31536000}[unit]


def relative_range_seconds(start):
    m = re.fullmatch(r"now-(\d+)([smhdwMy])(/\w)?", start or "")
    return interval_seconds(m.group(1) + m.group(2)) if m else None


def strip_comments(sql):
    sql = re.sub(r"/\*.*?\*/", " ", sql or "", flags=re.S)
    return re.sub(r"--[^\n]*", " ", sql)


def norm_sql(sql):
    return re.sub(r"\s+", " ", strip_comments(sql)).strip().lower()


class Finding:
    def __init__(self, rule, severity, where, message, fix):
        self.rule, self.severity, self.where, self.message, self.fix = rule, severity, where, message, fix

    def as_dict(self):
        return {"rule": self.rule, "severity": self.severity, "where": self.where, "message": self.message, "fix": self.fix}


def panel_label(p):
    return f"panel {p.id} \"{p.title}\"" if p.title else f"panel {p.id}"


def is_sql_kind(kind):
    return kind in ("mssql", "clickhouse", "sql")


def inventory(dash):
    loads = [p for p in dash.panels if p.collapsed_row is None and p.type != "row"]
    live = [t for p in loads for t in p.targets if not t.hidden]
    reuse = [t for t in live if t.panel_ref is not None or t.ds_uid == gfdash.DASHBOARD_DS]
    ds_count = Counter(gfdash.kind_of(t.ds_type) or "(panel default)" for p in dash.panels for t in p.targets if not t.hidden)
    return {
        "title": dash.title,
        "schema": dash.schema,
        "panels_total": len(dash.panels),
        "panels_on_load": len(loads),
        "panels_in_collapsed_rows": len(dash.panels) - len(loads),
        "queries_total": sum(1 for p in dash.panels for t in p.targets if not t.hidden),
        "queries_on_load": len(live) - len(reuse),
        "queries_reusing_a_panel": len(reuse),
        "rows": len(dash.rows),
        "repeated_panels": sum(1 for p in dash.panels if p.repeat),
        "library_panels": sum(1 for p in dash.panels if p.library_uid),
        "variables": len(dash.variables),
        "query_variables": sum(1 for v in dash.variables if v.type == "query"),
        "auto_refresh": dash.refresh or "off",
        "default_range": f"{dash.time_from or '?'} to {dash.time_to or '?'}",
        "datasource_kinds": dict(ds_count),
        "panel_types": dict(Counter(p.type for p in dash.panels)),
    }


def lint(dash):
    f = []
    add = lambda *a: f.append(Finding(*a))  # noqa: E731
    inv = inventory(dash)

    # ---- dashboard level
    n = inv["panels_on_load"]
    if n > LIMITS["panels_visible_high"]:
        add("GD01", "high", "dashboard", f"{n} panels outside collapsed rows. Lazy loading helps only for panels below the fold, and a tall screen or 'preload' loads them all.",
            "Split by audience or put secondary sections in collapsed rows (or tabs in Grafana 12+ dynamic dashboards).")
    elif n > LIMITS["panels_visible_medium"]:
        add("GD01", "medium", "dashboard", f"{n} panels outside collapsed rows.",
            "Move detail sections into collapsed rows or a drill-down dashboard; keep the first screen small.")
    q = inv["queries_on_load"]
    if q > LIMITS["queries_on_load_medium"]:
        add("GD02", "medium", "dashboard", f"{q} queries can run on load (collapsed rows excluded).",
            "Share identical queries with the Dashboard data source, merge KPI queries into one row-per-KPI query, or remove unused queries.")
    secs = interval_seconds(dash.refresh) if dash.refresh else None
    if secs is not None and secs < LIMITS["refresh_min_seconds"]:
        add("GD03", "high" if secs < 30 else "medium", "dashboard",
            f"Auto-refresh is {dash.refresh}: every open browser re-runs every visible query that often.",
            "Match the refresh to how often the data changes (often 5m-1h for warehouse data); set [dashboards] min_refresh_interval on the server.")
    rng = relative_range_seconds(dash.time_from)
    if rng and rng >= 90 * 86400 and secs is not None:
        add("GD04", "low", "dashboard", f"Default range {dash.time_from} combined with auto-refresh {dash.refresh}.",
            "Use a shorter default range, or pre-aggregate (daily table / materialized view) for long ranges.")
    if dash.schema == "v2":
        add("GD00", "info", "dashboard", "Schema v2 dashboard: parsed best effort (elements, layout, variables).",
            "The classic-only apply flow in ../grafana-dashboard-workflow cannot stage v2; see that repo's docs/schema-v2-and-tabs.md.")

    # ---- variables
    names = {v.name for v in dash.variables}
    deps = {v.name: (gfdash.variables_used(v.query) & names) - {v.name} for v in dash.variables}
    query_vars = [v for v in dash.variables if v.type == "query"]
    if len(query_vars) > LIMITS["query_variables_low"]:
        add("GV03", "low", "variables", f"{len(query_vars)} query variables run before panels can load.",
            "Turn fixed lists into custom variables; drop variables no panel uses.")
    used_anywhere = " ".join(t.sql for p in dash.panels for t in p.targets) + " " + " ".join(v.query for v in dash.variables) + \
        " ".join(json.dumps(p.options) for p in dash.panels) + " ".join(p.title for p in dash.panels) + \
        " ".join(p.repeat or "" for p in dash.panels) + " ".join(r[2] or "" for r in dash.rows)
    for v in dash.variables:
        where = f"variable ${v.name}"
        if v.type == "query" and v.refresh == "time" and not TIME_MACROS.search(v.query or ""):
            add("GV01", "medium", where, "Refreshes on every time-range change but its query does not use the time range.",
                "Set Refresh to 'On dashboard load'.")
        if v.include_all and not v.all_value and v.type == "query":
            big = v.option_count > LIMITS["variable_options_all"]
            add("GV02", "medium" if big or v.option_count == 0 else "low", where,
                "'Include All' without a custom all value: All sends every value (a long IN list or regex)"
                + (f"; {v.option_count} options saved." if v.option_count else "."),
                "Set a custom all value the query can short-cut (e.g. a sentinel handled as `$var = 'ALL' OR col IN ($var)`, "
                "or ClickHouse $__conditionalAll), or remove All.")
        depth, seen, cur = 0, set(), deps.get(v.name, set())
        while cur and depth < 10:
            depth += 1
            seen |= cur
            cur = set().union(*(deps.get(c, set()) for c in cur)) - seen
        if depth >= LIMITS["chain_depth_low"]:
            add("GV04", "low", where, f"Chained {depth} levels deep: each parent change re-runs the chain in sequence.",
                "Flatten the chain or use custom variables for the fixed levels.")
        if v.name and not re.search(r"\$\{?" + re.escape(v.name) + r"\b|\[\[" + re.escape(v.name) + r"\b", used_anywhere) \
                and v.type in ("query", "custom", "datasource"):
            add("GV05", "low" if v.type == "query" else "info", where, "No panel, variable or repeat references it.",
                "Remove it (a query variable still runs its query).")

    # ---- panels and queries
    by_sql = defaultdict(list)
    for p in dash.panels:
        where = panel_label(p)
        lazy = p.collapsed_row is not None
        live = [t for t in p.targets if not t.hidden]
        if p.repeat:
            rv = next((v for v in dash.variables if v.name == p.repeat), None)
            sev = "high" if rv and rv.include_all else "medium"
            add("GP01", sev, where, f"Repeats per value of ${p.repeat}: each copy runs its own queries"
                + (" and 'All' can create one copy per option." if sev == "high" else "."),
                "Cap the selection, or replace the repeat with one panel grouped by the variable's column.")
        if p.max_data_points and p.max_data_points > LIMITS["max_data_points_high"]:
            add("GP02", "low", where, f"maxDataPoints = {p.max_data_points}: more points than pixels.",
                "Leave Max data points empty (= panel width) unless the panel really needs more.")
        heavy = [x for x in p.transformations if x in HEAVY_TRANSFORMS]
        if len(p.transformations) >= LIMITS["transformations_low"] or heavy:
            add("GP03", "low", where, f"Transformations run in the browser: {', '.join(p.transformations)}.",
                "Do joins, grouping and calculated fields in SQL when the data source can; keep transformations for presentation.")
        if p.type in ECHARTS_TYPES or p.type in HTML_JS_TYPES:
            code = json.dumps(p.options)
            if len(code) > LIMITS["echarts_code_chars"]:
                add("GP04", "low", where, f"Custom panel code/options are {len(code)} characters.",
                    "Move data shaping into SQL; keep the function to mapping rows to the chart option.")
            if re.search(r"setInterval|setTimeout|fetch\s*\(|XMLHttpRequest|new\s+Worker", code):
                add("GP04", "high", where, "Panel JavaScript starts timers or network calls.",
                    "Remove them: Grafana re-runs panel code on data, refresh and resize; timers and fetches pile up.")
        if p.legacy_alert:
            add("GP05", "info", where, "Legacy dashboard alert in the panel JSON.",
                "Grafana 11+ uses Grafana-managed alert rules; review their evaluation interval separately (docs/PLAYBOOK.md step 4).")
        if p.library_uid:
            add("GP06", "info", where, "Library panel: a change applies to every dashboard that uses it.",
                "List its other dashboards before changing it, and time them too.")
        if len({t.ds_uid for t in live if t.ds_uid}) > 1 and p.ds_uid == gfdash.MIXED_DS:
            add("GP07", "info", where, f"Mixed data source with {len(live)} queries.",
                "Queries run in parallel up to [query] concurrent_query_limit; the slowest one sets the panel time.")
        for t in live:
            kind = gfdash.kind_of(t.ds_type or p.ds_type)
            sql = strip_comments(t.sql)
            if not sql or t.panel_ref is not None or not (is_sql_kind(kind) or "SELECT" in sql.upper()):
                continue
            tw = f"{where} query {t.ref_id}"
            if not lazy:
                by_sql[(t.ds_uid or p.ds_uid, norm_sql(sql))].append(tw)
            if WRITE_SQL.search(sql):
                add("GQ00", "high", tw, "The query text contains a write or EXEC statement.",
                    "Panels should only read. Review it with the data source owner; ds_timing.py refuses to replay it.")
            if p.type in TIMESERIES_TYPES and not TIME_MACROS.search(sql):
                add("GQ01", "high", tw, "Time series query without a time macro: it reads all history on every refresh.",
                    "Filter with $__timeFilter(<raw time column>) (or the ClickHouse/epoch variant).")
            if FUNC_IN_TIMEFILTER.search(sql):
                add("GQ02", "high", tw, "A function is wrapped around the column inside the time macro: the index / ORDER BY key cannot be used.",
                    "Pass the raw column; convert the bounds instead (or add a persisted computed column / matching key).")
            elif FUNC_ON_COLUMN_WHERE.search(sql):
                add("GQ03", "medium", tw, "A function on a column in WHERE may block index seeks or key pruning.",
                    "Rewrite as a range on the raw column (SARGable); check the plan.")
            m = TIME_GROUP_FIXED.search(sql)
            if m:
                add("GQ04", "medium", tw, f"Fixed time bucket '{m.group(2)}': long ranges return too many points, short ranges too few.",
                    "Use $__interval (e.g. $__timeGroup(col, $__interval)) with a Min interval in query options.")
            if SELECT_STAR.search(sql):
                add("GQ05", "medium", tw, "SELECT *: reads and ships every column.",
                    "Select only the columns the panel shows.")
            if p.type in TIMESERIES_TYPES and not GROUP_BY.search(sql) and not AGG.search(sql):
                add("GQ06", "medium", tw, "Time series without GROUP BY: raw rows go to the browser.",
                    "Aggregate in the database by $__interval buckets.")
            if p.type in TABLE_TYPES and not GROUP_BY.search(sql) and not ROW_CAP.search(sql):
                add("GQ07", "medium", tw, "Table query with no aggregation and no TOP/LIMIT: row count grows with the data.",
                    "Add TOP/LIMIT (and an ORDER BY), aggregate, or link to a detail dashboard. Pagination does not reduce the query.")
            if LEADING_WILDCARD.search(sql):
                add("GQ08", "low", tw, "LIKE with a leading wildcard scans the column.",
                    "Use an exact match, a prefix match, or a search-friendly column/index.")
            if kind == "mssql" and NOLOCK.search(sql):
                add("GQ09", "low", tw, "NOLOCK / READ UNCOMMITTED: dirty reads can show rows twice or miss them.",
                    "Prefer READ_COMMITTED_SNAPSHOT on the database; keep NOLOCK only where wrong totals are acceptable.")
            if kind == "clickhouse":
                if FINAL.search(sql):
                    add("GQ10", "info", tw, "FINAL: cost depends on the ClickHouse version and on overlapping parts.",
                        "Check the version (23.12+ skips the merge step for non-overlapping parts) and time it; see the ClickHouse playbook.")
                if PREWHERE.search(sql):
                    add("GQ11", "info", tw, "Hand-written PREWHERE.",
                        "ClickHouse moves filters to PREWHERE automatically (optimize_move_to_prewhere); keep it only if EXPLAIN shows a gain.")
                if SAMPLE.search(sql):
                    add("GQ12", "info", tw, "SAMPLE: works only if the table has SAMPLE BY, and results are approximate.",
                        "Label the panel as sampled.")
    for (_, sql), places in by_sql.items():
        if len(places) > 1:
            add("GP08", "medium", places[0], f"The same query runs {len(places)} times: {', '.join(places)}.",
                "Keep one panel with the query and point the others at it with the '-- Dashboard --' data source.")
    f.sort(key=lambda x: (RANK[x.severity], x.rule, x.where))
    return inv, f


def render_text(path, inv, findings):
    out = [f"== {path}", f"   {inv['title']} [{inv['schema']}]"]
    for k in ("panels_total", "panels_on_load", "panels_in_collapsed_rows", "queries_on_load", "queries_reusing_a_panel",
              "repeated_panels", "library_panels", "variables", "query_variables", "auto_refresh", "default_range"):
        out.append(f"   {k:<26} {inv[k]}")
    out.append(f"   {'datasource_kinds':<26} {inv['datasource_kinds']}")
    if not findings:
        out.append("   no findings")
    for x in findings:
        out.append(f" [{x.severity.upper():6}] {x.rule} {x.where}: {x.message}\n          fix: {x.fix}")
    return "\n".join(out)


def render_md(results):
    lines = ["# Dashboard lint", ""]
    for path, inv, findings in results:
        lines += [f"## {inv['title'] or path}", "",
                  f"Panels {inv['panels_total']} ({inv['panels_on_load']} on load), queries on load {inv['queries_on_load']}, "
                  f"variables {inv['variables']}, refresh {inv['auto_refresh']}, range {inv['default_range']}.", "",
                  "| Severity | Rule | Where | Finding | Fix |", "|---|---|---|---|---|"]
        for x in findings:
            cell = lambda s: s.replace("|", "\\|")  # noqa: E731
            lines.append(f"| {x.severity} | {x.rule} | {cell(x.where)} | {cell(x.message)} | {cell(x.fix)} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", help="write inventory + findings as JSON")
    ap.add_argument("--md", help="write a markdown report")
    ap.add_argument("--fail-on", choices=SEVERITIES[:3], help="exit 1 if a finding has this severity or worse")
    ap.add_argument("--quiet", action="store_true", help="print only the summary line per file")
    a = ap.parse_args(argv)
    results, worst = [], len(SEVERITIES)
    for path in a.files:
        try:
            dash = gfdash.load(path)
        except (OSError, ValueError) as e:
            print(f"== {path}: cannot read: {e}", file=sys.stderr)
            return 2
        inv, findings = lint(dash)
        results.append((path, inv, findings))
        worst = min([worst] + [RANK[x.severity] for x in findings])
        if a.quiet:
            c = Counter(x.severity for x in findings)
            print(f"{path}: " + ", ".join(f"{s} {c.get(s, 0)}" for s in SEVERITIES))
        else:
            print(render_text(path, inv, findings))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump([{"file": p, "inventory": i, "findings": [x.as_dict() for x in fs]} for p, i, fs in results], fh, indent=2)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as fh:
            fh.write(render_md(results))
    if a.fail_on and worst <= RANK[a.fail_on]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
