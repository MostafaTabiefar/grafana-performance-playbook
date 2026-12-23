#!/usr/bin/env python3
"""Check a Grafana server config file (grafana.ini / custom.ini) for performance-related settings.

    python -I tools/ini_check.py /etc/grafana/grafana.ini [--env-file grafana.env] [--edition oss|enterprise]

Reads the file only. Values of keys that look secret (password, secret, token, key, cert, url with
credentials) are never printed. Settings that are not in the file are reported with the Grafana default
from conf/defaults.ini (checked on the main branch, 2026-12-23; older 11.x/12.x builds can differ).
Environment overrides (GF_<SECTION>_<KEY>=...) can be given with --env-file.
Standard library only; no network.
"""
import argparse
import configparser
import re
import sys

SECRET = re.compile(r"pass|secret|token|key|cert|credential|auth", re.I)

# (section, key): default, when not set in the file
DEFAULTS = {
    ("database", "type"): "sqlite3",
    ("database", "wal"): "false",
    ("database", "max_open_conn"): "0",
    ("database", "max_idle_conn"): "2",
    ("database", "conn_max_lifetime"): "14400",
    ("database", "instrument_queries"): "false",
    ("server", "router_logging"): "false",
    ("server", "protocol"): "http",
    ("server", "enable_gzip"): "false (true from 13.0)",
    ("dashboards", "min_refresh_interval"): "5s",
    ("dataproxy", "timeout"): "30",
    ("dataproxy", "row_limit"): "1000000",
    ("metrics", "enabled"): "true",
    ("rendering", "server_url"): "",
    ("rendering", "concurrent_render_request_limit"): "30",
    ("unified_alerting", "min_interval"): "10s",
    ("unified_alerting", "evaluation_timeout"): "30s",
    ("query", "concurrent_query_limit"): "(number of CPUs)",
    ("sql_datasources", "max_open_conns_default"): "100",
    ("sql_datasources", "max_idle_conns_default"): "100",
    ("caching", "enabled"): "(Enterprise/Cloud only)",
}


def seconds(text):
    m = re.fullmatch(r"\s*(\d+)\s*(ms|s|m|h|d)?\s*", str(text or ""))
    if not m:
        return None
    return int(m.group(1)) * {"ms": 0.001, None: 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def load(path, env_file=None):
    cp = configparser.ConfigParser(interpolation=None, strict=False, inline_comment_prefixes=(";", "#"))
    cp.optionxform = str.lower
    with open(path, encoding="utf-8-sig") as fh:
        text = fh.read()
    # grafana.ini allows keys before the first section header
    cp.read_string("[_root]\n" + text)
    values = {(s, k): v.strip() for s in cp.sections() for k, v in cp.items(s)}
    if env_file:
        with open(env_file, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"\s*(?:export\s+)?GF_([A-Z0-9_]+?)_([A-Z0-9_]+)\s*=\s*(.*)", line)
                if m:
                    values[(m.group(1).lower(), m.group(2).lower())] = m.group(3).strip().strip('"')
    return values


def get(values, section, key):
    return values.get((section, key), DEFAULTS.get((section, key), ""))


def check(values, edition="oss"):
    f = []
    add = lambda sev, rule, msg, fix: f.append((sev, rule, msg, fix))  # noqa: E731
    db = get(values, "database", "type")
    if db == "sqlite3":
        add("medium", "GS01", "Grafana's own database is SQLite.",
            "Grafana docs recommend MySQL or PostgreSQL for production; required for HA. Migrate in a maintenance window.")
        if get(values, "database", "wal").lower() != "true":
            add("low", "GS02", "SQLite without WAL: writes (alert state, sessions) lock readers.",
                "Set [database] wal = true while you stay on SQLite.")
    elif not values.get(("database", "max_open_conn")):
        add("info", "GS03", f"{db}: max_open_conn not set (no limit).",
            "Set it below the database server's connection limit for all Grafana instances together.")
    if get(values, "server", "router_logging").lower() != "true":
        add("info", "GS04", "router_logging is off: successful requests and their durations are not logged.",
            "Turn it on for the measurement window (it is verbose), then off again.")
    if get(values, "metrics", "enabled").lower() == "false":
        add("medium", "GS05", "[metrics] enabled = false: no /metrics to see request and data source durations.",
            "Enable it, protect it with basic_auth_username/basic_auth_password, and scrape it.")
    mri = seconds(get(values, "dashboards", "min_refresh_interval"))
    if mri is not None and mri < 30:
        add("low", "GS06", f"min_refresh_interval is {get(values, 'dashboards', 'min_refresh_interval')}: dashboards may refresh every few seconds.",
            "Raise it (e.g. 1m) for SQL-backed instances; dashboards with a lower refresh are clamped.")
    if not get(values, "rendering", "server_url"):
        add("info", "GS07", "No remote image renderer configured.",
            "If you render images/reports, use the remote renderer service (the renderer plugin is deprecated) on its own host.")
    rl = get(values, "dataproxy", "row_limit")
    if rl.isdigit() and int(rl) > 1000000:
        add("low", "GS08", f"row_limit raised to {rl}.", "Large result sets are processed in Grafana and the browser; fix the query instead.")
    if get(values, "server", "protocol") in ("http", "https"):
        add("info", "GS09", "HTTP/1.1: browsers open about 6 connections per host, so many panels queue.",
            "Consider protocol = h2 (needs TLS) or a reverse proxy that speaks HTTP/2 to browsers. Measure before/after.")
    ui = seconds(get(values, "unified_alerting", "min_interval"))
    if ui is not None and ui < 60:
        add("info", "GS10", f"Alert rules may evaluate as often as every {get(values, 'unified_alerting', 'min_interval')}.",
            "Each evaluation queries the data source. Check rule intervals and grafana_alerting_rule_evaluation_duration_seconds.")
    if edition == "oss" and any(s == "caching" for s, _ in values):
        add("info", "GS11", "A [caching] section is present, but query caching is an Enterprise/Cloud feature.",
            "In OSS it has no effect; reduce queries instead (Dashboard data source, fewer refreshes).")
    return f


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ini")
    ap.add_argument("--env-file")
    ap.add_argument("--edition", choices=("oss", "enterprise"), default="oss")
    a = ap.parse_args(argv)
    try:
        values = load(a.ini, a.env_file)
    except (OSError, configparser.Error) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print("setting                                   value (default if not set)")
    for (s, k), d in DEFAULTS.items():
        v = values.get((s, k))
        shown = "***" if v and SECRET.search(k) else (v if v is not None else f"{d} (default)")
        print(f"  [{s}] {k:<36} {shown}")
    for sev, rule, msg, fix in check(values, a.edition):
        print(f"[{sev.upper():6}] {rule} {msg}\n         fix: {fix}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
