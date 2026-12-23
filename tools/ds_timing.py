#!/usr/bin/env python3
"""Time each panel's queries by replaying them through Grafana's /api/ds/query (read-only).

    python -I tools/ds_timing.py dashboard.json --dry-run [--var name=value ...]
    GRAFANA_URL=https://grafana.example.com GRAFANA_TOKEN=... \\
    python -I tools/ds_timing.py dashboard.json --from now-7d --to now --runs 3 \\
        --var region=north --var 'channel=web,app' --out work/timing-before.json

What it does
- Reads the exported dashboard JSON (classic, or schema v2 best effort). Panels in collapsed rows are
  timed too, marked `lazy`, because they run when someone expands the row.
- Replaces dashboard variables from --var (multi values: comma separated; formats csv, sqlstring,
  singlequote, doublequote, pipe, regex, raw, plus the default SQL quoting) and $__interval,
  $__interval_ms, $__from, $__to, $__range*. Grafana's own macros ($__timeFilter, $__timeGroup ...) are
  left for the server to expand, exactly as a panel does.
- Sends one POST /api/ds/query per panel (all its visible queries together, as the panel does), --runs
  times, and records wall time, frames, rows and errors per panel.

Safety (also in AGENTS.md and the skill)
- The only request this tool can make is POST <GRAFANA_URL>/api/ds/query. There is no other endpoint
  and no write endpoint in the code.
- The token is read from the environment variable named by --token-env (default GRAFANA_TOKEN). It is
  never printed, logged or written to the output file.
- Queries whose text contains INSERT/UPDATE/DELETE/MERGE/DROP/ALTER/TRUNCATE/CREATE/EXEC/... are refused.
- Queries still cost the data source: time out of business hours, keep --runs small, and narrow --from.
- --dry-run lists what would be sent (interpolated SQL included) and makes no request at all.

Standard library only.
"""
import argparse
import json
import os
import re
import ssl
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gfdash  # noqa: E402
from dash_lint import WRITE_SQL, strip_comments  # noqa: E402

ENDPOINT = "/api/ds/query"
SKIP_TYPES = {"row", "text", "news", "dashlist", "alertlist", "annolist", "welcome", "library-panel"}
UNIT_MS = {"s": 1000, "m": 60000, "h": 3600000, "d": 86400000, "w": 604800000, "M": 2592000000, "y": 31536000000}


VAR_PATTERN = re.compile(r"\$\{(\w+)(?::(\w+))?\}|\$(\w+)|\[\[(\w+)(?::(\w+))?\]\]")


class UsageError(Exception):
    pass


# ---------------------------------------------------------------- time

def to_epoch_ms(text, now_ms):
    """now, now-6h, now-7d/d (rounding ignored), epoch ms, or ISO 8601 -> epoch ms."""
    s = str(text).strip()
    if s.isdigit():
        return int(s)
    m = re.fullmatch(r"now(?:([+-])(\d+)([smhdwMy]))?(?:/[smhdwMy])?", s)
    if m:
        if not m.group(1):
            return now_ms
        delta = int(m.group(2)) * UNIT_MS[m.group(3)]
        return now_ms - delta if m.group(1) == "-" else now_ms + delta
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise UsageError(f"cannot read time '{s}': use now-7d, epoch ms or ISO 8601")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def interval_ms(from_ms, to_ms, max_points, min_interval):
    """Approximation of Grafana's $__interval: range / max data points, not below min interval, rounded."""
    raw = max(1, (to_ms - from_ms) // max(1, max_points))
    floor = 0
    if min_interval:
        m = re.fullmatch(r">?(\d+)(ms|s|m|h|d)", str(min_interval).strip())
        if m:
            floor = int(m.group(1)) * ({"ms": 1} | UNIT_MS)[m.group(2)]
    raw = max(raw, floor)
    steps = [1, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 15000, 20000, 30000, 60000, 120000, 300000,
             600000, 900000, 1200000, 1800000, 3600000, 7200000, 10800000, 21600000, 43200000, 86400000, 604800000]
    return next((s for s in steps if s >= raw), raw)


def ms_text(ms):
    for unit, size in (("d", 86400000), ("h", 3600000), ("m", 60000), ("s", 1000)):
        if ms >= size and ms % size == 0:
            return f"{ms // size}{unit}"
    return f"{ms}ms"


# ---------------------------------------------------------------- variables

def _fmt(values, fmt, kind, multi=False):
    q = lambda v: "'" + v.replace("'", "''") + "'"  # noqa: E731
    if fmt == "csv":
        return ",".join(values)
    if fmt in ("sqlstring", "singlequote"):
        return ",".join(q(v) for v in values)
    if fmt == "doublequote":
        return ",".join('"' + v.replace('"', '\\"') + '"' for v in values)
    if fmt == "pipe":
        return "|".join(values)
    if fmt == "regex":
        return values[0] if len(values) == 1 else "(" + "|".join(re.escape(v) for v in values) + ")"
    if fmt in ("raw", "text"):
        return ",".join(values)
    # default for SQL data sources: a single value is inserted as is, several are quoted and comma separated
    # (Grafana quotes when the variable is multi-value or has "Include All", even for one selected value)
    if kind in ("mssql", "clickhouse", "sql") and (multi or len(values) > 1):
        return ",".join(q(v) for v in values)
    return ",".join(values)


def interpolate(text, values, builtins, kind, known=None, multi_vars=()):
    """Return (text, missing names). Unknown $words that are not dashboard variables are left as they are."""
    missing = set()

    def sub(name, fmt):
        if name in builtins:
            return builtins[name]
        if name in values:
            return _fmt(values[name], fmt, kind, name in multi_vars)
        if known is None or name in known:
            missing.add(name)
        return None

    def repl(m):
        name, fmt = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), None) if m.group(3) else (m.group(4), m.group(5))
        out = sub(name, fmt)
        return m.group(0) if out is None else out

    result = VAR_PATTERN.sub(repl, text)
    return result, {n for n in missing if not n.startswith("__")}


def substitute(obj, values, builtins, kind, missing, known=None, multi_vars=()):
    if isinstance(obj, str):
        out, miss = interpolate(obj, values, builtins, kind, known, multi_vars)
        missing |= miss
        return out
    if isinstance(obj, list):
        return [substitute(x, values, builtins, kind, missing, known, multi_vars) for x in obj]
    if isinstance(obj, dict):
        return {k: substitute(v, values, builtins, kind, missing, known, multi_vars) for k, v in obj.items()}
    return obj


# ---------------------------------------------------------------- plan

def plan(dash, var_values, from_ms, to_ms, default_ds=None, panel_ids=None):
    """Build the request body per panel. Returns a list of dicts (also what --dry-run prints)."""
    items = []
    known = {v.name for v in dash.variables}
    multi = {v.name for v in dash.variables if v.multi or v.include_all}
    for p in dash.panels:
        if p.type in SKIP_TYPES or (panel_ids and p.id not in panel_ids):
            continue
        if p.repeat and p.repeat in var_values:
            # one copy per selected value, each with the variable bound to that single value, as Grafana does
            for value in var_values[p.repeat]:
                bound = dict(var_values)
                bound[p.repeat] = [value]
                items.extend(_plan_panel(p, bound, from_ms, to_ms, default_ds, known, multi - {p.repeat}, value))
        else:
            items.extend(_plan_panel(p, var_values, from_ms, to_ms, default_ds, known, multi, None))
    return items


def _plan_panel(p, var_values, from_ms, to_ms, default_ds, known, multi, repeat_value):
    key = str(p.id) if repeat_value is None else f"{p.id}[{repeat_value}]"
    item = {"key": key, "panel_id": p.id, "title": p.title, "type": p.type, "lazy": p.collapsed_row is not None,
            "repeat": p.repeat, "repeat_value": repeat_value, "queries": [], "skipped": []}
    max_points = int(p.max_data_points or 1000)
    ivl = interval_ms(from_ms, to_ms, max_points, p.interval)
    builtins = {"__interval": ms_text(ivl), "__interval_ms": str(ivl), "__from": str(from_ms), "__to": str(to_ms),
                "__range_ms": str(to_ms - from_ms), "__range_s": str((to_ms - from_ms) // 1000),
                "__range": ms_text(to_ms - from_ms), "__rate_interval": ms_text(max(ivl * 4, 60000))}
    for t in p.targets:
        if t.hidden:
            continue
        if t.panel_ref is not None or t.ds_uid == gfdash.DASHBOARD_DS:
            item["skipped"].append(f"{t.ref_id}: reuses panel {t.panel_ref} (Dashboard data source)")
            continue
        if t.ds_type in gfdash.EXPR_TYPES or t.ds_uid in ("__expr__", "-100"):
            item["skipped"].append(f"{t.ref_id}: server-side expression (timed with the queries it reads)")
            continue
        raw_sql = t.sql or ""
        if WRITE_SQL.search(strip_comments(raw_sql)):
            item["skipped"].append(f"{t.ref_id}: refused - the query text contains a write/EXEC statement")
            continue
        ds_type, ds_uid = t.ds_type, t.ds_uid
        if not ds_uid or ds_uid == gfdash.MIXED_DS:
            ds_type, ds_uid = ds_type or p.ds_type, p.ds_uid
        if (not ds_uid or ds_uid == gfdash.MIXED_DS) and default_ds:
            ds_uid = default_ds
        missing = set()
        ds_uid = substitute(ds_uid, var_values, builtins, gfdash.kind_of(ds_type), missing, known, multi)
        if not ds_uid or ds_uid == gfdash.MIXED_DS:
            item["skipped"].append(f"{t.ref_id}: no data source uid (default data source?) - pass --default-ds-uid")
            continue
        kind = gfdash.kind_of(ds_type)
        body = {k: v for k, v in t.raw.items() if k not in ("datasource", "hide")}
        body = substitute(body, var_values, builtins, kind, missing, known, multi)
        if missing:
            item["skipped"].append(f"{t.ref_id}: needs --var for {', '.join(sorted(missing))}")
            continue
        sql = body.get("rawSql") or body.get("rawQuery") or body.get("query") or ""
        if isinstance(sql, str) and WRITE_SQL.search(strip_comments(sql)):
            item["skipped"].append(f"{t.ref_id}: refused - the query text contains a write/EXEC statement")
            continue
        body.update({"refId": t.ref_id, "datasource": {"type": ds_type, "uid": ds_uid} if ds_type else {"uid": ds_uid},
                     "intervalMs": ivl, "maxDataPoints": max_points})
        item["queries"].append(body)
    return [item] if item["queries"] or item["skipped"] else []


# ---------------------------------------------------------------- run

class Client:
    """POSTs to /api/ds/query and nothing else."""

    def __init__(self, base_url, token, timeout=120, insecure=False):
        u = urllib.parse.urlsplit(base_url)
        if u.scheme not in ("http", "https") or not u.netloc:
            raise UsageError("GRAFANA_URL must look like https://grafana.example.com")
        self.url = urllib.parse.urlunsplit((u.scheme, u.netloc, u.path.rstrip("/") + ENDPOINT, "", ""))
        self._token = token
        self.timeout = timeout
        self.ctx = ssl._create_unverified_context() if insecure else None

    def post(self, body):
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.url, data=data, method="POST", headers={
            "Content-Type": "application/json", "Accept": "application/json", "Authorization": "Bearer " + self._token})
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:
                payload = r.read()
                code = r.status
        except urllib.error.HTTPError as e:
            payload, code = e.read(), e.code
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return (time.perf_counter() - start) * 1000, 0, {"_error": type(e).__name__ + ": " + str(getattr(e, "reason", e))}
        elapsed = (time.perf_counter() - start) * 1000
        try:
            doc = json.loads(payload or b"{}")
        except ValueError:
            doc = {"_error": f"non-JSON response ({len(payload)} bytes)"}
        return elapsed, code, doc


def summarize_response(code, doc):
    frames = rows = 0
    errors = []
    if code and code >= 400:
        errors.append(f"HTTP {code}: " + str(doc.get("message") or doc.get("error") or "")[:200])
    if doc.get("_error"):
        errors.append(doc["_error"][:200])
    for ref, res in (doc.get("results") or {}).items():
        if res.get("error"):
            errors.append(f"{ref}: {str(res['error'])[:200]}")
        for fr in res.get("frames") or []:
            frames += 1
            vals = (fr.get("data") or {}).get("values") or []
            rows += len(vals[0]) if vals and isinstance(vals[0], list) else 0
    return frames, rows, errors


def run(items, client, runs, from_ms, to_ms, sleep_s=0.0, log=print):
    out = []
    for it in items:
        rec = {k: it[k] for k in ("key", "panel_id", "title", "type", "lazy", "repeat", "repeat_value")}
        rec.update({"refIds": [q["refId"] for q in it["queries"]], "skipped": it["skipped"], "runs_ms": [], "frames": 0,
                    "rows": 0, "errors": []})
        if it["queries"]:
            for _ in range(runs):
                ms, code, doc = client.post({"from": str(from_ms), "to": str(to_ms), "queries": it["queries"]})
                frames, rows, errors = summarize_response(code, doc)
                rec["runs_ms"].append(round(ms, 1))
                rec["frames"], rec["rows"] = frames, rows
                rec["errors"] = sorted(set(rec["errors"]) | set(errors))
                if sleep_s:
                    time.sleep(sleep_s)
            rec["median_ms"] = round(statistics.median(rec["runs_ms"]), 1)
            rec["min_ms"] = min(rec["runs_ms"])
            log(f"  panel {rec['key']:>8} {rec['median_ms']:>9.1f} ms  rows {rec['rows']:>8}  {rec['title'][:50]}"
                + ("  [lazy]" if rec["lazy"] else "") + ("  ERROR" if rec["errors"] else ""))
        out.append(rec)
    return out


def parse_vars(pairs):
    values = {}
    for p in pairs or []:
        if "=" not in p:
            raise UsageError(f"--var needs name=value, got '{p}'")
        k, v = p.split("=", 1)
        values[k.strip().lstrip("$")] = [x.strip() for x in v.split(",")] if v else [""]
    return values


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dashboard")
    ap.add_argument("--from", dest="time_from", default="now-6h")
    ap.add_argument("--to", dest="time_to", default="now")
    ap.add_argument("--var", action="append", help="name=value or name=v1,v2 (repeatable)")
    ap.add_argument("--panel", type=int, action="append", help="only these panel ids (repeatable)")
    ap.add_argument("--default-ds-uid", help="uid used when a panel uses the default data source")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--sleep", type=float, default=0.5, help="seconds between requests (be kind to the data source)")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--url-env", default="GRAFANA_URL")
    ap.add_argument("--token-env", default="GRAFANA_TOKEN")
    ap.add_argument("--insecure", action="store_true", help="skip TLS verification (self-signed test servers only)")
    ap.add_argument("--label", default="", help="free text stored in the output, e.g. 'before' or 'after change 2'")
    ap.add_argument("--out", help="write the timing JSON here (compare two with compare_timing.py)")
    ap.add_argument("--dry-run", action="store_true", help="print the interpolated queries; send nothing")
    a = ap.parse_args(argv)
    try:
        if a.runs < 1 or a.runs > 20:
            raise UsageError("--runs must be 1..20")
        dash = gfdash.load(a.dashboard)
        now_ms = int(time.time() * 1000)
        from_ms, to_ms = to_epoch_ms(a.time_from, now_ms), to_epoch_ms(a.time_to, now_ms)
        if from_ms >= to_ms:
            raise UsageError("--from must be before --to")
        items = plan(dash, parse_vars(a.var), from_ms, to_ms, a.default_ds_uid, set(a.panel or []))
        if a.dry_run:
            for it in items:
                print(f"panel {it['key']} \"{it['title']}\" ({it['type']})" + (" [lazy: collapsed row/tab]" if it["lazy"] else ""))
                for q in it["queries"]:
                    sql = q.get("rawSql") or q.get("rawQuery") or q.get("query") or q.get("expr") or "(non-SQL query)"
                    print(f"  {q['refId']} ds={q['datasource'].get('type', '?')}/{q['datasource']['uid']} intervalMs={q['intervalMs']} maxDataPoints={q['maxDataPoints']}")
                    print("    " + str(sql).strip().replace("\n", "\n    "))
                for s in it["skipped"]:
                    print(f"  skipped {s}")
            print(f"\n{sum(len(i['queries']) for i in items)} queries in {sum(1 for i in items if i['queries'])} panels would be sent "
                  f"as POST {ENDPOINT}, from={from_ms} to={to_ms}. Nothing was sent (--dry-run).")
            return 0
        base, token = os.environ.get(a.url_env, ""), os.environ.get(a.token_env, "")
        if not base or not token:
            raise UsageError(f"set {a.url_env} and {a.token_env} in the environment (the token is never printed)")
        client = Client(base, token, a.timeout, a.insecure)
        print(f"timing {len(items)} panels, {a.runs} run(s) each, POST {ENDPOINT} only")
        results = run(items, client, a.runs, from_ms, to_ms, a.sleep)
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    timed = [r for r in results if r.get("median_ms") is not None]
    total = round(sum(r["median_ms"] for r in timed if not r["lazy"]), 1)
    print(f"sum of medians for panels on load: {total} ms (panels run in parallel in a browser; this is load on the data sources, not page time)")
    doc = {"tool": "ds_timing.py", "version": 1, "label": a.label, "dashboard_title": dash.title, "dashboard_uid": dash.uid,
           "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "from_ms": from_ms, "to_ms": to_ms,
           "range": f"{a.time_from} to {a.time_to}", "runs": a.runs, "variables": sorted((parse_vars(a.var)).keys()),
           "sum_median_ms_on_load": total, "panels": results}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        print(f"wrote {a.out}")
    return 1 if any(r["errors"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
