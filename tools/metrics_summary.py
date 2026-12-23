#!/usr/bin/env python3
"""Summarize a saved Grafana /metrics text dump (Prometheus text format).

    curl -s -u "$METRICS_USER:$METRICS_PASS" https://grafana.example.com/metrics > work/metrics-1.txt
    ... wait 15-60 minutes of normal use ...
    curl -s -u "$METRICS_USER:$METRICS_PASS" https://grafana.example.com/metrics > work/metrics-2.txt
    python -I tools/metrics_summary.py work/metrics-2.txt [--since work/metrics-1.txt] [--top 15]

For each histogram family it knows (HTTP requests by handler, data source and plugin requests, Grafana
database queries, alert rule evaluations) it prints count, total seconds and average ms per label set,
sorted by total time. With --since it uses the difference between two dumps, which is what happened
in between; without it, the totals since the Grafana process started.
Reads local files only. Standard library only.
"""
import argparse
import re
import sys
from collections import defaultdict

FAMILIES = [
    ("grafana_http_request_duration_seconds", ("handler", "method", "status_code")),
    ("grafana_plugin_request_duration_seconds", ("plugin_id", "endpoint", "status", "target")),
    ("grafana_datasource_request_duration_seconds", ("datasource", "datasource_type", "code", "method")),
    ("grafana_database_queries_duration_seconds", ("status",)),
    ("grafana_alerting_rule_evaluation_duration_seconds", ("org",)),
]
LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{(.*)\})?\s+([-+0-9.eEInfNa]+)")
LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def parse(text):
    """-> {(metric, frozenset(labels)): value} for _sum and _count samples."""
    out = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = LINE.match(line)
        if not m or not (m.group(1).endswith("_sum") or m.group(1).endswith("_count")):
            continue
        labels = frozenset((k, v) for k, v in LABEL.findall(m.group(3) or "") if k != "le")
        try:
            out[(m.group(1), labels)] = float(m.group(4))
        except ValueError:
            continue
    return out


def summarize(now, since=None, top=15):
    report = []
    for family, keys in FAMILIES:
        agg = defaultdict(lambda: [0.0, 0.0])
        for (metric, labels), value in now.items():
            if metric not in (family + "_sum", family + "_count"):
                continue
            base = value - (since.get((metric, labels), 0.0) if since else 0.0)
            lab = dict(labels)
            key = tuple(lab.get(k, "") for k in keys)
            agg[key][0 if metric.endswith("_sum") else 1] += base
        rows = [(k, s, c) for k, (s, c) in agg.items() if c > 0]
        rows.sort(key=lambda r: -r[1])
        if rows:
            report.append((family, keys, rows[:top]))
    return report


def render(report):
    if not report:
        return "no known Grafana histogram families found (is this a Grafana /metrics dump?)"
    out = []
    for family, keys, rows in report:
        out.append(f"\n{family}  (by {', '.join(keys)})")
        out.append(f"  {'count':>10} {'total s':>10} {'avg ms':>9}  labels")
        for k, s, c in rows:
            out.append(f"  {int(c):>10} {s:>10.1f} {1000 * s / c:>9.1f}  " + " ".join(f"{n}={v}" for n, v in zip(keys, k) if v))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dump")
    ap.add_argument("--since", help="an earlier dump from the same Grafana process")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args(argv)
    try:
        with open(a.dump, encoding="utf-8") as fh:
            now = parse(fh.read())
        since = None
        if a.since:
            with open(a.since, encoding="utf-8") as fh:
                since = parse(fh.read())
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(render(summarize(now, since, a.top)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
